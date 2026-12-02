"""Supervise a single physical-to-software modem call."""

import argparse
import importlib
import json
import math
import os
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from configuration import ROOT, load_config, modem_config
from lab_cli import new_bundle, archive_bundle
from live_log import LiveLog
from modem_profiles import resolve_modem
from roundtrip import parse_rate, parse_size

READY = {
    "v90modem": "[OK] SIP and both PTYs ready",
    "dmodem": "[OK] PTY and SIP ready",
    "libv90modem": "Waiting on extension ",
}


class Child:
    def __init__(self, directory, role, command, show):
        self.directory = directory / role
        self.directory.mkdir()
        self.log = directory / (role + "-console.log")
        self.stop_reason = None
        self.forced = False

        env = dict(
            os.environ,
            PYTHONUNBUFFERED="1",
            MODEMLAB_ARTIFACT_DIR=str(self.directory),
        )

        with self.log.open("wb") as stream:
            self.process = subprocess.Popen(
                command,
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

        self.live = LiveLog(
            self.log, enabled=show
        )
        self.live.start()

    def ready(self, marker, timeout):
        deadline = time.monotonic() + timeout
        needle = marker.encode()
        tail = b""

        with self.log.open("rb") as stream:
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError(
                        "Server exited before readiness"
                    )

                chunk = stream.read(65536)

                if chunk:
                    data = tail + chunk

                    if needle in data:
                        return

                    tail = data[-len(needle):]

                else:
                    time.sleep(0.05)

        raise RuntimeError("Server startup timeout")

    def wait(self, timeout):
        try:
            self.process.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def stop(self, reason, grace=45):
        if self.process.poll() is not None:
            return

        self.stop_reason = reason

        try:
            self.process.send_signal(signal.SIGINT)
        except ProcessLookupError:
            return

        if self.wait(grace):
            return

        self.forced = True

        # Native modem/tcpdump processes may use
        # their own sessions. Collect descendants
        # before terminating their wrapper.
        try:
            rows = subprocess.check_output(
                ["ps", "-eo", "pid=,ppid="],
                text=True,
                timeout=5,
            ).splitlines()

            pairs = [
                tuple(map(int, row.split()))
                for row in rows
            ]

            parents = {self.process.pid}

            while True:
                expanded = parents | {
                    pid
                    for pid, ppid in pairs
                    if ppid in parents
                }

                if expanded == parents:
                    break

                parents = expanded

            for pid in parents - {self.process.pid}:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

        finally:
            try:
                os.killpg(
                    self.process.pid,
                    signal.SIGKILL,
                )
            except ProcessLookupError:
                pass

            self.process.wait(timeout=10)

    def report(self):
        self.live.stop()

        result = {
            "returncode": self.process.poll(),
            "stop_reason": self.stop_reason,
            "forced": self.forced,
        }

        if self.live.error:
            result["console_error"] = self.live.error

        try:
            entries = list(self.directory.iterdir())

            if (
                len(entries) != 1
                or entries[0].suffix != ".tgz"
            ):
                raise RuntimeError(
                    "Expected one archived child bundle"
                )

            archive = entries[0]

            with tarfile.open(archive, "r:gz") as stream:
                matches = [
                    member
                    for member in stream.getmembers()
                    if member.isfile()
                    and Path(member.name).name
                    == "result.json"
                ]

                if len(matches) != 1:
                    raise RuntimeError(
                        "Missing or ambiguous child result"
                    )

                with stream.extractfile(matches[0]) as source:
                    payload = json.load(source)

            if not isinstance(payload, dict):
                raise ValueError("Invalid child result")

            result["bundle"] = str(
                archive.relative_to(self.directory.parent)
            )

            result["result"] = payload

        except Exception as exc:
            result["bundle_error"] = str(exc)

        return result


def evaluate(report, server_name, size):
    client = report.get("client", {})
    server = report.get("server", {})

    c = client.get("result", {})
    s = server.get("result", {})

    rt = c.get("roundtrip", {})

    report["client_success"] = bool(
        client.get("returncode") == 0
        and c.get("success")
        and c.get("hangup_confirmed")
        and rt.get("success")
        and rt.get("hash_match")
        and rt.get("verified_bytes") == size
    )

    report["server_byte_match"] = (
        s.get("rx_bytes") == s.get("tx_bytes") == size
    )

    controlled = (
        server_name == "dmodem"
        and server.get("stop_reason") == "client_completed"
        and server.get("returncode") == 1
        and s.get("interrupted")
        and not s.get("success")
        and report["client_success"]
    )

    report["controlled_server_stop"] = bool(controlled)

    report["server_success"] = bool(
        s.get("connected")
        and report["server_byte_match"]
        and (
            controlled
            or (
                server.get("returncode") == 0
                and s.get("success")
            )
        )
        and not any(
            key in s
            for key in (
                "error",
                "close_error",
                "runtime_cleanup_error",
            )
        )
    )

    report["capture"] = s.get(
        "capture",
        {"status": "unavailable"},
    )

    report["success"] = bool(
        report["client_success"]
        and report["server_success"]
        and not report.get("interrupted")
        and not report.get("error")
        and not any(
            child.get("forced")
            or child.get("bundle_error")
            for child in (client, server)
        )
    )

    return report


def supervise(
    directory,
    server_name,
    size,
    server_cmd,
    client_cmd,
    startup,
    client_timeout,
    show=True,
):
    report = {
        "success": False,
        "server_ready": False,
    }

    server = None
    client = None

    started = time.monotonic()

    try:
        server = Child(
            directory, "server", server_cmd, show
        )

        server.ready(
            READY[server_name], startup
        )

        report["server_ready"] = True

        client = Child(
            directory, "client", client_cmd, show
        )

        deadline = (
            time.monotonic() + client_timeout
        )

        while client.process.poll() is None:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Client supervision timeout"
                )

            if server.process.poll() not in (None, 0):
                raise RuntimeError(
                    "Server failed during client session"
                )

            time.sleep(0.05)

        if client.process.returncode != 0:
            server.stop("client_failed")

        elif server_name == "dmodem":
            if not server.wait(1):
                server.stop("client_completed")

        elif not server.wait(60):
            raise RuntimeError(
                "Server did not finish after hangup"
            )

    except KeyboardInterrupt:
        report["interrupted"] = True

    except Exception as exc:
        report["error"] = str(exc)

    finally:
        for role, child in (
            ("client", client),
            ("server", server),
        ):
            if child is None:
                continue

            try:
                child.stop("supervisor_cleanup")
            except Exception as exc:
                report["error"] = "Cleanup: " + str(exc)

            report[role] = child.report()

        report["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

    return evaluate(
        report, server_name, size
    )


def positive(value):
    value = float(value)

    if not math.isfinite(value) or value <= 0:
        raise ValueError(
            "Timeout must be finite and positive"
        )

    return value


def build_plan(config, args):
    if args.server not in READY:
        raise ValueError(
            "BinModem binary echo is not implemented yet"
            if args.server == "binmodem"
            else "Unknown echo server"
        )

    sys.path.insert(
        0, str(ROOT / "runners/clients")
    )
    sys.path.insert(
        0, str(ROOT / "runners/servers")
    )

    from serial_modem import (
        build_initialization,
        validate_dial,
    )

    server = config["servers"][args.server]

    modes = importlib.import_module(
        args.server
    ).MODES

    if args.mode not in modes:
        raise ValueError(
            f"Unsupported {args.server} server mode: "
            f"{args.mode}"
        )

    modem = resolve_modem(
        modem_config(config, args.modem)
    )

    if not modem.get("serial"):
        raise ValueError(
            f"No serial device configured for {args.modem}"
        )

    build_initialization(
        modem, args.client_mode
    )

    dial = validate_dial(
        args.dial
        if args.dial is not None
        else server["extension"]
    )

    settings = config.get("testing", {})

    def setting(name, key, default):
        value = getattr(args, name)

        return (
            value
            if value is not None
            else settings.get(key, default)
        )

    size = parse_size(
        setting("size", "roundtrip_bytes", 65536)
    )

    rate = parse_rate(
        setting("rate", "roundtrip_rate_bps", 0)
    )

    handshake = positive(
        setting(
            "handshake_timeout",
            "handshake_timeout",
            90,
        )
    )

    timeout = positive(
        setting("timeout", "data_timeout", 3600)
    )

    startup = positive(args.startup_timeout)
    idle = positive(args.idle_timeout)

    if args.window <= 0:
        raise ValueError("Invalid transfer window")

    server_cmd = [
        sys.executable,
        str(
            ROOT / "runners/servers"
            / (args.server + ".py")
        ),
        args.mode,
        "--seconds",
        str(math.ceil(handshake + 120)),
        "--hold",
        str(math.ceil(timeout + 30)),
    ]

    client_cmd = [
        sys.executable,
        str(ROOT / "runners/clients/serial_modem.py"),
        args.modem,
        args.server,
        "--mode",
        args.client_mode,
        "--dial",
        dial,
        "--size",
        str(size),
        "--rate",
        str(rate),
        "--handshake-timeout",
        str(handshake),
        "--timeout",
        str(timeout),
        "--idle-timeout",
        str(idle),
        "--window",
        str(args.window),
        "--seed",
        str(args.seed),
    ]

    return {
        "modem": args.modem,
        "server_name": args.server,
        "server_mode": args.mode,
        "client_mode": args.client_mode,
        "size": size,
        "rate_bps": rate,
        "dial": dial,
        "error_control_enforced": False,
        "server_command": server_cmd,
        "client_command": client_cmd,
        "startup_timeout": startup,
        "client_timeout": handshake + timeout + 180,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument("modem")
    parser.add_argument("server")

    parser.add_argument(
        "--mode",
        default="v90",
        help="Server modulation",
    )

    parser.add_argument(
        "--client-mode",
        default="auto",
        help="Physical AT profile mode",
    )

    parser.add_argument("--dial")
    parser.add_argument("--size", type=parse_size)
    parser.add_argument("--rate", type=parse_rate)
    parser.add_argument("--timeout", type=float)

    parser.add_argument(
        "--handshake-timeout",
        type=float,
    )

    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=60,
    )

    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=30,
    )

    parser.add_argument(
        "--window",
        type=int,
        default=4096,
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=2026,
    )

    args = parser.parse_args()

    try:
        config = load_config()
        plan = build_plan(config, args)

        directory = new_bundle(
            config, "call"
        )

        (directory / "plan.json").write_text(
            json.dumps(plan, indent=2) + "\n"
        )

        print(
            "[INFO] Error-control selection "
            "is not enforced yet",
            flush=True,
        )

        report = supervise(
            directory,
            plan["server_name"],
            plan["size"],
            plan["server_command"],
            plan["client_command"],
            plan["startup_timeout"],
            plan["client_timeout"],
        )

        report["plan"] = plan

        (directory / "result.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )

        print(
            "\n===== CALL RESULT =====",
            flush=True,
        )

        print(
            json.dumps(report, indent=2),
            flush=True,
        )

        if any(
            report.get(role, {}).get("forced")
            for role in ("client", "server")
        ):
            print(
                "[ERROR] Forced teardown; "
                f"sources retained: {directory}"
            )
            return 1

        archived = archive_bundle(directory)

        return (
            0
            if report["success"] and archived == 0
            else 1
        )

    except Exception as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
