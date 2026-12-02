"""RFC 2217 integration tests using a virtual serial backend."""

import inspect
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import serial
from serial.rfc2217 import PortManager

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

from configuration import load_config
from lab_cli import new_bundle, archive_bundle
from roundtrip import transfer


def wait_ready(process, path):
    deadline = time.monotonic() + 10

    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                "RFC 2217 bridge stopped"
            )

        text = path.read_text(
            errors="replace"
        )

        match = re.search(
            r"^READY 127\.0\.0\.1:(\d+)$",
            text,
            re.MULTILINE,
        )

        if match:
            return int(match.group(1))

        time.sleep(0.05)

    raise RuntimeError(
        "RFC 2217 startup timeout"
    )


def wait_state(getter, expected, label):
    deadline = time.monotonic() + 4

    while time.monotonic() < deadline:
        if bool(getter()) == expected:
            return

        time.sleep(0.05)

    raise RuntimeError(
        f"{label}: expected {expected}"
    )


def open_client(port):
    return serial.serial_for_url(
        f"rfc2217://127.0.0.1:{port}?timeout=3",
        baudrate=115200,
        timeout=0.05,
        write_timeout=None,
        rtscts=False,
        xonxoff=False,
    )


def stop_bridge(process):
    if process is None:
        return

    if process.poll() is not None:
        return

    process.send_signal(signal.SIGINT)

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.terminate()

        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run():
    config = load_config()

    directory = new_bundle(
        config, "serial-selftest"
    )

    bridge_log = directory / "bridge.log"

    result = {
        "success": False,
        "checks": {},
        "pyserial_version": serial.VERSION,
        "portmanager_signature": str(
            inspect.signature(PortManager)
        ),
        "portmanager_module": inspect.getfile(
            PortManager
        ),
    }

    process = None
    log = None

    def passed(name, description):
        result["checks"][name] = True
        print(
            f"[PASS] {description}",
            flush=True,
        )

    try:
        log = bridge_log.open("wb")

        process = subprocess.Popen(
            [
                sys.executable,
                str(
                    ROOT
                    / "runners/bridges/rfc2217_bridge.py"
                ),
                "--simulate",
                "--bind", "127.0.0.1",
                "--listen-port", "0",
                "--allow", "127.0.0.1/32",
                "--verbose",
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        tcp_port = wait_ready(
            process, bridge_log
        )

        result["tcp_port"] = tcp_port

        passed(
            "startup",
            "RFC 2217 bridge startup",
        )

        with open_client(tcp_port) as port:
            passed(
                "negotiation",
                "PySerial RFC 2217 negotiation",
            )

            # loop:// mirrors RTS to CTS and DTR to DSR.
            port.rts = True

            wait_state(
                lambda: port.cts,
                True,
                "CTS",
            )

            port.rts = False

            wait_state(
                lambda: port.cts,
                False,
                "CTS",
            )

            port.rts = True

            wait_state(
                lambda: port.cts,
                True,
                "CTS",
            )

            passed(
                "rts_cts",
                "RTS control and CTS notifications",
            )

            port.dtr = True

            wait_state(
                lambda: port.dsr,
                True,
                "DSR",
            )

            port.dtr = False

            wait_state(
                lambda: port.dsr,
                False,
                "DSR",
            )

            port.dtr = True

            wait_state(
                lambda: port.dsr,
                True,
                "DSR",
            )

            passed(
                "dtr_dsr",
                "DTR control and DSR notifications",
            )

            # Check that Telnet's IAC byte (0xff) survives
            # the bridge in both directions.
            payload = bytes(range(256)) * 4

            port.write(payload)

            received = bytearray()
            deadline = time.monotonic() + 5

            while (
                len(received) < len(payload)
                and time.monotonic() < deadline
            ):
                received.extend(
                    port.read(
                        len(payload) - len(received)
                    )
                )

            if bytes(received) != payload:
                raise RuntimeError(
                    "Binary transparency test failed"
                )

            passed(
                "binary_transparency",
                "All 256 byte values preserved",
            )

            with socket.create_connection(
                ("127.0.0.1", tcp_port),
                timeout=3,
            ) as second:

                second.settimeout(3)

                try:
                    rejected = second.recv(1) == b""
                except ConnectionResetError:
                    rejected = True

                if not rejected:
                    raise RuntimeError(
                        "Concurrent client was not rejected"
                    )

            passed(
                "exclusive_session",
                "Concurrent serial client rejected",
            )

            rt = transfer(
                port,
                "64K",
                window=1024,
                idle_timeout=10,
                timeout=60,
                seed=2026,
            )

            result["roundtrip"] = rt

            if not rt["success"]:
                raise RuntimeError(
                    f"Roundtrip failed: {rt}"
                )

            passed(
                "roundtrip",
                "64KiB RFC 2217 binary roundtrip",
            )

        # Allow the bridge to finish closing the previous
        # serial session before reconnecting.
        time.sleep(0.3)

        with open_client(tcp_port) as port:
            rt = transfer(
                port,
                "4K",
                window=1024,
                timeout=15,
            )

            result["reconnect_roundtrip"] = rt

            if not rt["success"]:
                raise RuntimeError(
                    "Roundtrip after reconnect failed"
                )

            passed(
                "reconnection",
                "Serial session reconnect",
            )

    except KeyboardInterrupt:
        result["interrupted"] = True
        result["error"] = "Interrupted"

    except Exception as exc:
        result["error"] = str(exc)

        print(
            f"[FAIL] {exc}",
            flush=True,
        )

    finally:
        stop_bridge(process)

        if log is not None:
            log.close()

        if process is not None:
            result["bridge_returncode"] = (
                process.returncode
            )

            if process.returncode == 0:
                passed(
                    "shutdown",
                    "Clean bridge shutdown",
                )

    result["passed"] = sum(
        bool(value)
        for value in result["checks"].values()
    )

    result["total"] = 9

    result["success"] = (
        result["passed"] == result["total"]
        and "error" not in result
    )

    (directory / "result.json").write_text(
        json.dumps(result, indent=2) + "\n",
        encoding="utf-8",
    )

    print("\n===== SERIAL SELF-TEST RESULT =====")
    print(json.dumps(result, indent=2))

    print(
        f"\nPassed: {result['passed']}/{result['total']}",
        flush=True,
    )

    archived = archive_bundle(directory)

    return (
        0 if result["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(run())
