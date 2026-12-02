"""Validate live packet capture and PCAP integrity."""

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

from configuration import load_config
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture, inspect_pcap


def run():
    config = load_config()

    directory = new_bundle(
        config, "pcap-selftest"
    )

    test_config = {
        "capture": {
            "enabled": True,
            "rtp": True,
        },
    }

    capture = PacketCapture(
        test_config,
        directory,
        loopback=True,
    )

    result = {
        "success": False,
        "sent_packets": 0,
        "received_packets": 0,
        "observed_test_packets": 0,
        "checks": {},
    }

    token = (
        b"MODEMLAB-PCAP-"
        + secrets.token_hex(16).encode()
    )

    payloads = [
        token + f"-{index:04d}".encode()
        for index in range(20)
    ]

    tcpdump = shutil.which("tcpdump")

    if tcpdump:
        version = subprocess.run(
            [tcpdump, "--version"],
            capture_output=True,
            text=True,
        )

        (directory / "tcpdump-version.txt").write_text(
            version.stdout + version.stderr,
            encoding="utf-8",
        )

    old_override = os.environ.get("MODEMLAB_PCAP")
    os.environ["MODEMLAB_PCAP"] = "1"

    try:
        capture.start()

        if capture.result["status"] != "running":
            raise RuntimeError(
                f"Capture startup failed: {capture.result}"
            )

        result["checks"]["capture_startup"] = True

        print(
            "[PASS] Packet capture startup",
            flush=True,
        )

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        ) as rx, socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        ) as tx:

            rx.bind(("127.0.0.1", 0))
            rx.settimeout(2)

            result["destination_port"] = (
                rx.getsockname()[1]
            )

            for payload in payloads:
                tx.sendto(
                    payload,
                    rx.getsockname(),
                )

                result["sent_packets"] += 1

                data, sender = rx.recvfrom(4096)

                if data != payload:
                    raise RuntimeError(
                        "UDP payload mismatch"
                    )

                result["received_packets"] += 1

                time.sleep(0.02)

        result["checks"]["udp_delivery"] = True

        print(
            "[PASS] All 20 UDP datagrams delivered",
            flush=True,
        )

        deadline = time.monotonic() + 8

        print(
            "Waiting for test packets in capture file",
            flush=True,
        )

        while time.monotonic() < deadline:
            if capture.process.poll() is not None:
                raise RuntimeError(
                    "tcpdump stopped unexpectedly"
                )

            if capture.path.exists():
                data = capture.path.read_bytes()

                observed = sum(
                    payload in data
                    for payload in payloads
                )

                result["observed_test_packets"] = observed

                if observed == len(payloads):
                    break

            time.sleep(0.05)

        if (
            result["observed_test_packets"]
            != len(payloads)
        ):
            raise RuntimeError(
                "Not all test packets reached the PCAP "
                "before capture shutdown"
            )

        result["checks"]["live_packet_delivery"] = True

        print(
            "[PASS] All 20 test packets present in live PCAP",
            flush=True,
        )

    except KeyboardInterrupt:
        result["interrupted"] = True
        result["error"] = "Interrupted"

    except Exception as exc:
        result["error"] = str(exc)
        print(f"[FAIL] {exc}", flush=True)

    finally:
        result["capture"] = capture.stop()

        if old_override is None:
            os.environ.pop("MODEMLAB_PCAP", None)
        else:
            os.environ["MODEMLAB_PCAP"] = old_override

    try:
        if not result["capture"]["success"]:
            raise RuntimeError(
                "Capture shutdown or validation failed"
            )

        result["checks"]["capture_shutdown"] = True

        print(
            "[PASS] Clean tcpdump shutdown",
            flush=True,
        )

        verified = inspect_pcap(capture.path)

        result["pcap"] = verified

        if verified["packets"] < len(payloads):
            raise RuntimeError(
                "Missing packets in final PCAP"
            )

        if verified["truncated_packets"]:
            raise RuntimeError(
                "Truncated packet payload"
            )

        final_data = capture.path.read_bytes()

        if not all(
            payload in final_data
            for payload in payloads
        ):
            raise RuntimeError(
                "Missing test payload in final PCAP"
            )

        result["checks"]["pcap_integrity"] = True

        print(
            "[PASS] PCAP structure and payload validated",
            flush=True,
        )

        if result["capture"].get(
            "tcpdump_kernel_dropped"
        ) != 0:
            raise RuntimeError(
                "Kernel capture drops detected"
            )

        result["checks"]["zero_kernel_drops"] = True

        print(
            "[PASS] No kernel capture drops",
            flush=True,
        )

        broken = directory / "broken.pcap"

        broken.write_bytes(final_data[:-1])

        try:
            inspect_pcap(broken)

        except ValueError:
            result["checks"]["reject_truncated"] = True

            print(
                "[PASS] Truncated PCAP rejected",
                flush=True,
            )

        else:
            raise RuntimeError(
                "Truncated PCAP incorrectly accepted"
            )

        finally:
            broken.unlink(missing_ok=True)

    except Exception as exc:
        result["validation_error"] = str(exc)
        print(f"[FAIL] {exc}", flush=True)

    result["passed"] = sum(
        bool(value)
        for value in result["checks"].values()
    )

    result["total"] = 7

    result["success"] = (
        result["passed"] == result["total"]
        and "error" not in result
        and "validation_error" not in result
    )

    (directory / "result.json").write_text(
        json.dumps(result, indent=2) + "\n",
        encoding="utf-8",
    )

    print("\n===== PCAP SELF-TEST RESULT =====")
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
