"""Bounded, isolated PPP over two native SIP modem endpoints."""
import argparse
import json
import hashlib
import http.client
import http.server
import threading
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import time

from binmodem_echo import binary_for, source_identity
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from qualification import install_cancel_handler

PROFILES = ("chap", "pap", "reject", "terminal", "http")
MODES = {"v34": "V34", "v22bis": "V22B"}
FINAL = re.compile(r"^MODEMLAB_PPP_FINAL started=(true|false) up=(true|false) auth=(true|false) refused=(true|false) echoes=(\d+) hangup=(true|false) passed=(true|false)$", re.M)


def evidence(log, profile, caller):
    matches = FINAL.findall(log)
    if len(matches) != 1:
        return {"complete": False, "verified": False}
    started, up, auth, refused, count, hangup, passed = matches[0]
    echoes = re.findall(r"^MODEMLAB_PPP_ECHO (\d+)$", log, re.M)
    expected = ("[10, 77, 0, 2] [10, 77, 0, 1]" if caller else
                "[10, 77, 0, 1] [10, 77, 0, 2]")
    method = "Terminal" if profile == "terminal" else "Pap" if profile == "pap" else "ChapMd5"
    up_lines = re.findall(r"^MODEMLAB_PPP_UP (.*)$", log, re.M)
    positive = (up == auth == "true" and refused == "false"
                and up_lines == [expected + " " + method]
                and sorted(echoes) == ["1", "2", "3"] and count == "3")
    terminal_ok = log.splitlines().count("MODEMLAB_TERMINAL_LOGIN") == 1
    tcp = re.findall(r"^MODEMLAB_PROXY_TCP rx=(\d+) tx=(\d+)$", log, re.M)
    web_ok = len(tcp) == 1 and all(int(n) > 0 for n in tcp[0])
    positive = positive and (profile != "terminal" or terminal_ok) and (profile != "http" or web_ok)
    negative = (up == auth == "false" and refused == "true" and count == "0"
                and not up_lines and not echoes and log.splitlines().count("MODEMLAB_PPP_REFUSED") == 1)
    return {"complete": True, "started": started == "true", "network_up": up == "true",
            "authenticated": auth == "true", "refused": refused == "true", "echoes": int(count),
            "terminal_verified": terminal_ok, "proxy_tcp_verified": web_ok,
            "verified": started == passed == "true" and (negative if profile == "reject" else positive)
            and (not caller or hangup == "true")}


def selftest():
    log = ("MODEMLAB_PPP_UP [10, 77, 0, 2] [10, 77, 0, 1] ChapMd5\n"
           "MODEMLAB_PPP_ECHO 1\nMODEMLAB_PPP_ECHO 2\nMODEMLAB_PPP_ECHO 3\n"
           "MODEMLAB_PPP_FINAL started=true up=true auth=true refused=false echoes=3 hangup=true passed=true\n")
    rejection = ("MODEMLAB_PPP_REFUSED\n"
                 "MODEMLAB_PPP_FINAL started=true up=false auth=false refused=true echoes=0 hangup=true passed=true\n")
    checks = (evidence(log, "chap", True)["verified"],
              not evidence(log, "pap", True)["verified"],
              not evidence(log.replace("ECHO 3", "ECHO 2"), "chap", True)["verified"],
              not evidence(log, "chap", False)["verified"],
              not evidence("", "chap", True)["complete"],
              evidence(rejection, "reject", True)["verified"],
              not evidence(rejection.replace("up=false", "up=true"), "reject", True)["verified"],
              evidence("MODEMLAB_TERMINAL_LOGIN\n" + log.replace("ChapMd5", "Terminal"), "terminal", True)["verified"],
              not evidence(log.replace("ChapMd5", "Terminal"), "terminal", True)["verified"],
              evidence(log + "MODEMLAB_PROXY_TCP rx=3 tx=3\n", "http", True)["verified"],
              not evidence(log + "MODEMLAB_PROXY_TCP rx=0 tx=3\n", "http", True)["verified"])
    print(f"PPP SIP evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def ports():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as a, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as b:
        a.bind(("127.0.0.1", 0))
        b.bind(("127.0.0.1", 0))
        return a.getsockname()[1], b.getsockname()[1]


def account(path, own, peer):
    path.write_text(f"""[modemlab]
registrar = 127.0.0.1:{peer}
username = modemlab
password = unused
register = no
laws = mu
linear = no
local_port = {own}
rtp_port = 0
ptime_ms = 20
transport = udp
t38 = no
""")
    path.chmod(0o600)


def occupied(port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind(("0.0.0.0", port))
        except OSError as exc:
            import errno
            if exc.errno == errno.EADDRINUSE:
                return True
            raise
        return False


HTTP_BODY = bytes((n * 37 + n // 13) % 256 for n in range(2048))
HTTP_PATH = "/modemlab-ppp-test"


class WebFixture:
    """The origin and browser run inside the same isolated network namespace."""
    def __init__(self, directory, timeout):
        self.directory = directory
        self.timeout = timeout
        self.requests = []
        self.result = {"verified": False}
        fixture = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fixture.requests.append(self.path)
                if self.path != HTTP_PATH:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(HTTP_BODY)))
                self.end_headers()
                self.wfile.write(HTTP_BODY)

            def log_message(self, *args):
                pass

        self.origin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.origin.daemon_threads = True
        self.thread = threading.Thread(target=self.origin.serve_forever, daemon=True)
        self.thread.start()
        self.browser = threading.Thread(target=self.request, daemon=True)

    def request(self):
        connection = None
        try:
            deadline = time.monotonic() + self.timeout - 15
            while time.monotonic() < deadline:
                text = (self.directory / "caller.log").read_text(errors="replace")
                found = re.findall(r"^MODEMLAB_PROXY_READY 127\.0\.0\.1:(\d+)$", text, re.M)
                if len(found) == 1:
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("Native proxy did not become ready")
            proxy_port = int(found[0])
            origin_port = self.origin.server_address[1]
            connection = http.client.HTTPConnection("127.0.0.1", proxy_port,
                timeout=max(1, deadline - time.monotonic()))
            connection.request("GET", f"http://127.0.0.1:{origin_port}{HTTP_PATH}")
            response = connection.getresponse()
            body = response.read(len(HTTP_BODY) + 1)
            self.result = {"status": response.status, "bytes": len(body),
                           "sha256": hashlib.sha256(body).hexdigest(),
                           "origin_requests": list(self.requests),
                           "verified": response.status == 200 and body == HTTP_BODY
                                       and self.requests == [HTTP_PATH]}
            (self.directory / "http-body.bin").write_bytes(body)
            if self.result["verified"]:
                (self.directory / "http-verified").write_text("verified\n")
        except Exception as exc:
            self.result["error"] = str(exc)
        finally:
            if connection is not None:
                connection.close()

    def finish(self):
        if self.browser.ident is not None:
            self.browser.join(timeout=5)
        self.origin.shutdown()
        self.origin.server_close()
        self.thread.join(timeout=2)
        if self.browser.is_alive():
            return {"verified": False, "error": "Browser did not finish"}
        return self.result


def run(config, mode, profile, timeout):
    directory = new_bundle(config, "ppp-sip").resolve()
    capture = PacketCapture(config, directory, loopback=True)
    report = {"kind": "native-ppp-sip", "mode": mode, "profile": profile, "success": False}
    processes = {}
    forced = []
    web = None
    try:
        if profile == "http":
            if {name for _, name in socket.if_nameindex()} != {"lo"}:
                raise RuntimeError("HTTP test requires an isolated loopback-only network namespace")
            report["network_isolated"] = True
            web = WebFixture(directory, timeout)
        repo = project_path(config["servers"]["binmodem"]["repository"])
        binary = binary_for(repo)
        report["before"] = source_identity(repo)
        caller_port, server_port = ports()
        capture.start()
        for role, own, peer in (("server", server_port, caller_port), ("caller", caller_port, server_port)):
            cfg = directory / (role + "-sip.txt")
            account(cfg, own, peer)
            cmd = [str(binary)]
            if role == "caller":
                cmd += ["--ppp-originate", f"sip:modemlab@127.0.0.1:{peer}"]
            cmd += [str(cfg), MODES[mode], str(timeout), str(timeout-10), str(directory / (role + ".json"))]
            env = dict(os.environ, MODEMLAB_BINMODEM_EC="auto", MODEMLAB_PPP_PROFILE=profile)
            with (directory / (role + ".log")).open("wb") as log:
                processes[role] = subprocess.Popen(cmd, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            if role == "server":
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if processes[role].poll() is not None:
                        raise RuntimeError("Answerer startup failed")
                    if "MODEMLAB_ECHO_READY" in (directory / "server.log").read_text(errors="replace") and occupied(own):
                        report["server_ready"] = True
                        break
                    time.sleep(.05)
                else:
                    raise RuntimeError("Answerer startup timeout")
        if web is not None:
            web.browser.start()
        deadline = time.monotonic() + timeout + 10
        while any(proc.poll() is None for proc in processes.values()):
            if time.monotonic() >= deadline:
                raise RuntimeError("Native process supervision timeout")
            time.sleep(.1)
        report["endpoints"] = {}
        for role, proc in processes.items():
            log = (directory / (role + ".log")).read_text(errors="replace")
            native = json.loads((directory / (role + ".json")).read_text())
            ev = evidence(log, profile, role == "caller")
            report["endpoints"][role] = {"returncode": proc.returncode, "native": native, "ppp": ev}
            if proc.returncode not in (0, 1) or not ev["complete"] or native.get("ready") is not True:
                raise RuntimeError("Incomplete native process evidence: " + role)
            if native.get("success") != (proc.returncode == 0):
                raise RuntimeError("Native exit/result mismatch: " + role)
        report["after"] = source_identity(repo)
        if report["before"] != report["after"]:
            raise RuntimeError("Source changed during call")
        report["success"] = all(e["returncode"] == 0 and e["ppp"]["verified"]
                                and e["native"]["connected"] and e["native"]["termination"] == "call_ended"
                                for e in report["endpoints"].values())
    except (Exception, KeyboardInterrupt) as exc:
        report["error"] = str(exc) or type(exc).__name__
    finally:
        for role, proc in processes.items():
            if proc.poll() is None:
                forced.append(role)
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        if web is not None:
            report["http"] = web.finish()
            report["success"] = report["success"] and report["http"]["verified"]
        report["forced"] = forced
        report["capture"] = capture.stop()
        if forced or report.get("error"):
            report["success"] = False
        (directory / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    archive = archive_bundle(directory)
    return 0 if archive == 0 and report["success"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=(*PROFILES, "selftest"))
    parser.add_argument("--mode", choices=MODES, default="v34")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    if args.profile == "selftest":
        return 0 if selftest() else 1
    if not 30 <= args.timeout <= 300:
        parser.error("timeout must be 30-300 seconds")
    install_cancel_handler()
    return run(load_config(), args.mode, args.profile, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
