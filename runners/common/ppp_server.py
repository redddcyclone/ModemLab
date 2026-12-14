"""Real Linux PPP service over an already connected asynchronous modem DTE."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import time


def add_options(parser):
    parser.add_argument("--ppp", action="store_true", help="Serve real IPv4 PPP instead of echo")
    parser.add_argument("--ppp-local", default="10.77.0.1")
    parser.add_argument("--ppp-peer", default="10.77.0.2")
    parser.add_argument("--ppp-dns", action="append", default=[], help="DNS offered to caller (up to two)")
    parser.add_argument("--ppp-auth", choices=("pap", "chap", "none"), default="chap")
    parser.add_argument("--ppp-repeat", type=int, default=1, help="Number of sequential PPP calls")


def arguments(args):
    local = ipaddress.IPv4Address(args.ppp_local)
    peer = ipaddress.IPv4Address(args.ppp_peer)
    dns = [ipaddress.IPv4Address(value) for value in args.ppp_dns]
    if local == peer or len(dns) > 2 or any(
        ip.is_unspecified or ip.is_multicast or ip.is_loopback or ip.is_reserved
        for ip in (local, peer, *dns)
    ):
        raise ValueError("Invalid PPP IPv4 addresses (distinct local/peer and at most two DNS)")
    command = ["notty", "nodetach", "nopersist", "local", "logfd", "2",
               "name", "modemlab", "nodefaultroute", "noproxyarp", "noktune", "noipdefault",
               "noipv6", "lcp-echo-interval", "15", "lcp-echo-failure", "3",
               str(local) + ":" + str(peer)]
    if args.ppp_auth == "none":
        command += ["noauth"]
    else:
        command += ["auth", "require-" + args.ppp_auth]
    for ip in dns:
        command += ["ms-dns", str(ip)]
    return command


def validate(args, parser):
    if not args.ppp:
        if args.ppp_repeat != 1:
            parser.error("--ppp-repeat requires --ppp")
        return
    if args.smoke or getattr(args, "echo", False) or getattr(args, "expected_bytes", None) is not None:
        parser.error("--ppp cannot be combined with smoke or echo tests")
    if args.ppp_repeat < 1:
        parser.error("--ppp-repeat must be positive")
    if args.mode not in ("v21", "b103", "b212", "v22", "v22-1200", "v22bis",
                         "v32", "v32bis", "v34", "v90", "v92", "vfc", "x2", "k56", "k56flex", "hst"):
        parser.error("PPP currently supports conventional asynchronous full-duplex modes only")
    try:
        arguments(args)
    except ValueError as exc:
        parser.error(str(exc))


def executable():
    path = next((p for p in ("/usr/sbin/pppd", "/usr/bin/pppd", "/sbin/pppd")
                 if os.path.isfile(p) and os.access(p, os.X_OK)), None)
    if path is None:
        raise RuntimeError("pppd unavailable; install the distribution's ppp package")
    device = Path("/dev/ppp")
    if not device.exists() or not stat.S_ISCHR(device.stat().st_mode):
        raise RuntimeError("/dev/ppp missing or not a character device; Linux kernel PPP support is required (including WSL)")
    if os.geteuid() == 0:
        return [path]
    sudo = shutil.which("sudo")
    if not sudo:
        raise RuntimeError("pppd requires privilege; run sudo -v before starting ModemLab")
    subprocess.run([sudo, "-n", "-v"], check=True)
    return [sudo, "-n", "--", path]


def evidence(text, args):
    local = re.findall(r"^\s*local\s+IP address\s+(\S+)", text, re.M)
    remote = re.findall(r"^\s*remote\s+IP address\s+(\S+)", text, re.M)
    interface = re.findall(r"Using interface (ppp\d+)", text)
    return {"established": bool(local and remote and local[-1] == args.ppp_local
                                 and remote[-1] == args.ppp_peer),
            "local_ip": local[-1] if local else None,
            "peer_ip": remote[-1] if remote else None,
            "interface": interface[-1] if interface else None}


class Session:
    def __init__(self, args, directory, command):
        self.args = args
        self.path = directory / "pppd.log"
        self.command = command + arguments(args)
        self.process = None
        self.parent = self.child = None
        self.started = None
        self.next_report = 0.0
        self.reported_up = False
        self.final_result = None

    def socket_pair(self):
        self.parent, self.child = socket.socketpair()
        return self.child.fileno()

    def close_child(self):
        if self.child is not None:
            self.child.close()
            self.child = None

    def start(self, fd=None):
        if self.process is not None:
            return
        if fd is None:
            fd = self.parent.fileno()
        with self.path.open("wb") as log:
            self.process = subprocess.Popen(self.command, stdin=fd, stdout=fd,
                                            stderr=log)
        self.started = time.monotonic()
        print("[OK] PPP service started; waiting for IPCP", flush=True)

    def poll(self):
        if self.process is None:
            return False
        now = time.monotonic()
        if not self.reported_up and now >= self.next_report:
            self.next_report = now + 0.5
            info = evidence(self.path.read_text(errors="replace"), self.args)
            if info["established"]:
                self.reported_up = True
                print(f"[PPP] UP {info['interface']}: {info['local_ip']} <-> {info['peer_ip']}", flush=True)
        return self.process.poll() is not None

    def finish(self, reason):
        if self.final_result is not None:
            return self.final_result
        forced = False
        self.close_child()
        if self.parent is not None:
            self.parent.close()
            self.parent = None
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                forced = True
                self.process.kill()
                self.process.wait(timeout=5)
        text = self.path.read_text(errors="replace") if self.path.exists() else ""
        result = evidence(text, self.args)
        result.update({"auth_policy": self.args.ppp_auth, "end_reason": reason,
                       "returncode": self.process.returncode if self.process else None,
                       "started": self.process is not None, "forced_cleanup": forced})
        result["success"] = (result["established"] and result["returncode"] in (0, 5, 16)
                             and not forced and reason not in ("error", "interrupted"))
        self.final_result = result
        print("[PPP] IPCP: " + ("UP" if result["established"] else "not established")
              + "; interface: " + str(result["interface"])
              + "; local: " + str(result["local_ip"]) + "; peer: " + str(result["peer_ip"])
              + "; end: " + reason + "; pppd rc: " + str(result["returncode"]), flush=True)
        return result

    def serve_serial(self, port, modem, hold, carrier_lost=None):
        reason = "error"
        try:
            self.start(port.fileno())
            deadline = time.monotonic() + hold
            while time.monotonic() < deadline:
                if self.poll():
                    reason = "pppd_exited"
                    break
                if modem.poll() is not None or (carrier_lost and carrier_lost()):
                    reason = "carrier_lost"
                    break
                time.sleep(0.05)
            else:
                reason = "hold_timeout"
        except KeyboardInterrupt:
            reason = "interrupted"
        finally:
            result = self.finish(reason)
        return result


def run_calls(args, run):
    if not args.ppp:
        return run(args)
    args.ppp_command = executable()
    for index in range(args.ppp_repeat):
        print(f"[PPP] Call {index + 1}/{args.ppp_repeat}", flush=True)
        status = run(argparse.Namespace(**vars(args)))
        if status != 0:
            return status
    return 0
