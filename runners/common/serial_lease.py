"""On-demand Windows RFC2217 bridge supervision."""

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from configuration import ROOT, load_config, RESERVED_ORIGINATORS
from lab_cli import new_bundle, archive_bundle, route_prefix, bundle_component

sys.path.insert(0, str(ROOT / "windows"))
from serial_map import read_map

LOCAL = ROOT / "windows/bridge.local.json"
SOURCE = ROOT / "runners/bridges/rfc2217_bridge.py"


def windows_path(path):
    return subprocess.check_output(
        ["wslpath", "-w", str(path)],
        text=True,
    ).strip()


def installation():
    data = json.loads(LOCAL.read_text(encoding="utf-8"))
    kit = Path(data["kit"])

    python = kit / "windows/.venv/Scripts/python.exe"

    if not python.is_file():
        raise RuntimeError("Windows Python unavailable")

    mapping = read_map(kit / "windows/serial.local.json")

    if mapping["bind"] != "127.0.0.1":
        raise RuntimeError("Managed bridges require loopback")

    return python, mapping


class Bridge:
    def __init__(
        self, python, directory, device=None,
        port=0, baudrate=115200, timeout=8,
    ):
        self.python = python
        self.directory = directory
        self.device = device
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout

        self.process = None

        # Never merge native Windows stdout and stderr.
        # WSL interop can interleave their writes.
        self.ready_log = directory / "ready.log"
        self.log = directory / "bridge.log"

        self.stop = threading.Event()
        self.thread = None
        self.closed = False

    def heartbeat(self):
        fd = self.process.stdin.fileno()

        while not self.stop.is_set():
            try:
                os.write(fd, b"\n")

            except BlockingIOError:
                pass

            except OSError:
                break

            self.stop.wait(0.5)

    def pause(self):
        self.stop.set()

        if self.thread is not None:
            self.thread.join(timeout=2)

            if self.thread.is_alive():
                raise RuntimeError(
                    "Heartbeat thread did not stop"
                )

    def start(self):
        command = [
            str(self.python),
            "-u",
            windows_path(SOURCE),
            "--bind", "127.0.0.1",
            "--listen-port", str(self.port),
            "--baudrate", str(self.baudrate),
            "--allow", "127.0.0.1/32",
            "--lease-stdin",
            "--lease-timeout", str(self.timeout),
        ]

        if self.device is None:
            command.append("--simulate")
        else:
            command.extend(["--device", self.device])

        with self.ready_log.open("wb") as stdout, \
             self.log.open("wb") as stderr:

            self.process = subprocess.Popen(
                command,
                cwd=ROOT,
                stdin=subprocess.PIPE,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )

        os.set_blocking(
            self.process.stdin.fileno(), False
        )

        self.thread = threading.Thread(
            target=self.heartbeat,
            daemon=True,
        )

        self.thread.start()

        deadline = time.monotonic() + 15

        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    "Windows bridge exited before READY"
                )

            text = self.ready_log.read_text(
                errors="replace"
            )

            for line in text.splitlines():
                match = re.fullmatch(
                    r"READY 127\.0\.0\.1:(\d+)",
                    line.strip(),
                )

                if not match:
                    continue

                actual = int(match.group(1))

                if not 1 <= actual <= 65535:
                    raise RuntimeError("Invalid READY port")

                if self.port and actual != self.port:
                    raise RuntimeError("Unexpected READY port")

                self.port = actual

                print(
                    f"[OK] RFC2217 "
                    f"{self.device or 'loop://'} "
                    f"127.0.0.1:{self.port}",
                    flush=True,
                )

                return self

            time.sleep(0.05)

        raise RuntimeError(
            f"Windows bridge readiness timeout: "
            f"{self.ready_log}"
        )

    def close(self):
        if self.closed or self.process is None:
            return

        self.pause()

        if self.process.stdin:
            try:
                self.process.stdin.close()
            except OSError:
                pass

        try:
            rc = self.process.wait(timeout=15)

        except subprocess.TimeoutExpired:
            raise RuntimeError(
                "Windows bridge shutdown unconfirmed; "
                "check physical carrier before retrying"
            )

        if rc:
            raise RuntimeError(
                f"Windows bridge failed: rc={rc}; "
                f"log={self.log}"
            )

        self.closed = True

        print("[OK] RFC2217 bridge stopped", flush=True)


def run_plain(command):
    return subprocess.call(command, cwd=ROOT)


def stop_child(child):
    if child.poll() is not None:
        return

    for sig, timeout in (
        (signal.SIGINT, 90),
        (signal.SIGTERM, 10),
        (signal.SIGKILL, 5),
    ):
        try:
            os.killpg(child.pid, sig)

        except ProcessLookupError:
            break

        try:
            child.wait(timeout=timeout)
            return

        except subprocess.TimeoutExpired:
            continue

    if child.poll() is None:
        raise RuntimeError(
            "Managed runner shutdown unconfirmed"
        )


def supervise(bridge, command, directory):
    env = dict(
        os.environ,
        MODEMLAB_ARTIFACT_DIR=str(directory),
    )

    child = subprocess.Popen(
        command,
        cwd=ROOT,
        env=env,
        start_new_session=True,
    )

    try:
        while child.poll() is None:
            if bridge.process.poll() is not None:
                raise RuntimeError(
                    "Windows bridge exited during use"
                )

            time.sleep(0.1)

        return child.returncode

    finally:
        stop_child(child)


def managed_route(name, command, servers):
    # lab invokes Python SCRIPT CALLER ANSWERER [OPTIONS].
    # Do not infer a destination for serial-probe or arbitrary commands.
    if (len(command) < 4 or Path(command[1]).name not in ("orchestrator.py", "serial_modem.py")
            or command[2] != name):
        return bundle_component(name), None, None
    answerer = command[3]
    if answerer not in servers:
        return route_prefix(name, "unknown"), None, None
    mode = None
    if Path(command[1]).name == "orchestrator.py":
        mode = "v90"
        for i, arg in enumerate(command[4:], 4):
            if arg == "--mode" and i + 1 < len(command):
                mode = command[i + 1]
            elif arg.startswith("--mode="):
                mode = arg.split("=", 1)[1]
    return route_prefix(name, answerer, mode), answerer, mode


def managed(name, command):
    if (
        not LOCAL.is_file()
        or name in RESERVED_ORIGINATORS
        or "--help" in command
        or "-h" in command
    ):
        return run_plain(command)

    config = load_config()
    modem = config.get("modems", {}).get(name)

    if modem is None:
        return run_plain(command)

    url = urlsplit(modem.get("serial", ""))

    if (
        url.scheme != "rfc2217"
        or url.hostname != "127.0.0.1"
    ):
        return run_plain(command)

    python, mapping = installation()

    if name not in mapping["ports"]:
        return run_plain(command)

    entry = mapping["ports"][name]

    if url.port != entry["port"]:
        raise RuntimeError(
            f"RFC2217 port mismatch for {name}"
        )

    prefix, answerer, mode = managed_route(name, command, config.get("servers", {}))
    directory = new_bundle(config, prefix).resolve()

    result = {
        "modem": name,
        "answerer": answerer,
        "server_mode": mode,
        "device": entry["device"],
        "port": entry["port"],
        "returncode": None,
        "bridge_stopped": False,
        "success": False,
    }

    bridge = Bridge(
        python,
        directory,
        device=entry["device"],
        port=entry["port"],
        baudrate=entry["baudrate"],
    )

    try:
        bridge.start()

        result["returncode"] = supervise(
            bridge, command, directory
        )

    except (Exception, KeyboardInterrupt) as exc:
        result["error"] = str(exc) or type(exc).__name__
        print(f"[ERROR] {result['error']}")

    finally:
        try:
            bridge.close()
            result["bridge_stopped"] = bridge.closed

        except Exception as exc:
            result["shutdown_error"] = str(exc)
            print(f"[ERROR] {exc}")

        result["success"] = (
            result["returncode"] == 0
            and result["bridge_stopped"]
            and "error" not in result
        )

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

        # Retain files if a process might still be writing.
        if bridge.process is None or bridge.process.poll() is not None:
            status = archive_bundle(directory)
        else:
            status = 1
            print(f"[WARNING] Sources retained: {directory}")

    return int(not result["success"] or status != 0)


def selftest():
    import serial

    python, mapping = installation()

    directory = new_bundle(
        load_config(), "windows-lease-selftest"
    )

    results = []

    def exercise(name, expire):
        sub = directory / name
        sub.mkdir()

        bridge = Bridge(
            python, sub, timeout=3
        )

        port = None

        try:
            bridge.start()

            port = serial.serial_for_url(
                f"rfc2217://127.0.0.1:"
                f"{bridge.port}?timeout=3",
                baudrate=115200,
                timeout=2,
            )

            payload = bytes(range(256)) + b"+++\r\n"

            port.write(payload)
            received = port.read(len(payload))

            if received != payload:
                raise AssertionError(
                    f"Binary mismatch: "
                    f"{len(received)}/{len(payload)}"
                )

            print(
                f"[OK] Binary transfer: "
                f"{len(received)}/{len(payload)} bytes",
                flush=True,
            )

            if expire:
                bridge.pause()

                if bridge.process.wait(timeout=10):
                    raise RuntimeError(
                        "Lease expiration failed"
                    )

            bridge.close()

            text = bridge.log.read_text(
                errors="replace"
            )

            if (
                "Session closed:" not in text
                or "Supervisor lease ended" not in text
            ):
                raise AssertionError(
                    "Graceful session cleanup not recorded"
                )

        finally:
            if port is not None:
                try:
                    port.close()
                except OSError:
                    pass

            bridge.close()

    for name, expire in (
        ("stdin_eof_active_session", False),
        ("heartbeat_timeout_active_session", True),
    ):
        try:
            exercise(name, expire)

            results.append({
                "test": name,
                "passed": True,
            })

            print(f"[PASS] {name}")

        except Exception as exc:
            results.append({
                "test": name,
                "passed": False,
                "error": repr(exc),
            })

            print(f"[FAIL] {name}: {exc}")

    passed = sum(r["passed"] for r in results)

    result = {
        "success": passed == len(results),
        "passed": passed,
        "total": len(results),
        "tests": results,
        "physical_serial_used": False,
    }

    (directory / "result.json").write_text(
        json.dumps(result, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"Passed: {passed}/{len(results)}")

    status = archive_bundle(directory)

    return int(not result["success"] or status != 0)


def main():
    args = sys.argv[1:]

    if args == ["--selftest"]:
        return selftest()

    if len(args) < 3 or args[1] != "--":
        raise ValueError(
            "Expected MODEM -- COMMAND [ARGS]"
        )

    return managed(args[0], args[2:])


if __name__ == "__main__":
    sys.exit(main())
