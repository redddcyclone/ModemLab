"""Self-tests for the ModemLab binary transfer engine."""

import json
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
        / "runners/common"
    ),
)

from configuration import load_config
from lab_cli import new_bundle, archive_bundle
from roundtrip import transfer, parse_size, parse_rate


class EchoTransport:
    """Simulated serial transport with fault injection."""

    def __init__(
        self,
        partial=False,
        corrupt=None,
        drop=None,
        extra=False,
        stall=False,
        fail=False,
    ):
        self.buffer = bytearray()
        self.position = 0

        self.partial = partial
        self.corrupt = corrupt
        self.drop = drop
        self.extra = extra
        self.stall = stall
        self.fail = fail

    @property
    def in_waiting(self):
        return len(self.buffer)

    def write(self, data):
        if self.fail:
            raise OSError("Simulated serial failure")

        if self.partial:
            data = data[:17]

        for value in data:
            index = self.position
            self.position += 1

            if self.stall or index == self.drop:
                continue

            if index == self.corrupt:
                value ^= 0x01

            self.buffer.append(value)

        if self.extra and data:
            self.buffer.append(0xAA)
            self.extra = False

        return len(data)

    def read(self, count):
        if self.partial:
            count = min(count, 13)

        if not self.buffer:
            time.sleep(0.005)
            return b""

        data = bytes(self.buffer[:count])
        del self.buffer[:count]

        return data


class SocketTransport:
    """Real OS socket stream with the serial transport API."""

    def __init__(self, sock):
        self.sock = sock
        self.sock.settimeout(0.05)

    @property
    def in_waiting(self):
        return 0

    def write(self, data):
        return self.sock.send(data)

    def read(self, count):
        try:
            return self.sock.recv(count)
        except socket.timeout:
            return b""


def socket_echo(sock):
    try:
        with sock:
            while True:
                data = sock.recv(4096)

                if not data:
                    break

                sock.sendall(data)

    except OSError:
        pass


def socket_test(size):
    client, server = socket.socketpair()

    worker = threading.Thread(
        target=socket_echo,
        args=(server,),
        daemon=True,
    )

    worker.start()

    try:
        return transfer(
            SocketTransport(client),
            size,
            timeout=60,
        )

    finally:
        client.close()
        worker.join(timeout=2)


def main():
    config = load_config()
    directory = new_bundle(
        config, "roundtrip-selftest"
    )

    results = []

    def record(name, result, expected_status, check=True):
        passed = (
            result["status"] == expected_status
            and result["success"] == (
                expected_status == "ok"
            )
            and bool(check)
        )

        entry = {
            "test": name,
            "passed": passed,
            "expected_status": expected_status,
            "result": result,
        }

        results.append(entry)

        print(
            f"[{'PASS' if passed else 'FAIL'}] "
            f"{name}: {result['status']}",
            flush=True,
        )

    try:
        assert parse_size("64K") == 65536
        assert parse_size("4M") == 4194304
        assert parse_size("1GiB") == 1073741824
        assert parse_rate("32K") == 32000
        assert parse_rate("0") == 0

        result = transfer(
            EchoTransport(),
            "64K",
        )

        record("64KiB binary echo", result, "ok")

        result = socket_test("4M")

        record(
            "4MiB OS socket echo",
            result,
            "ok",
            result["verified_bytes"] == 4194304,
        )

        result = transfer(
            EchoTransport(partial=True),
            "64K",
            window=128,
        )

        record(
            "Partial reads and writes",
            result,
            "ok",
            result["peak_inflight_bytes"] <= 128,
        )

        result = transfer(
            EchoTransport(),
            4096,
            rate_bps=16000,
        )

        minimum = 4096 * 8 / 16000

        record(
            "16000 bit/s pacing",
            result,
            "ok",
            result["elapsed_seconds"] >= minimum - 0.01,
        )

        result = transfer(
            EchoTransport(corrupt=127),
            1024,
        )

        record(
            "Corruption detection",
            result,
            "data_mismatch",
            result.get("mismatch_offset") == 127,
        )

        result = transfer(
            EchoTransport(drop=1023),
            1024,
            idle_timeout=0.25,
            timeout=2,
        )

        record(
            "Missing final byte",
            result,
            "idle_timeout",
            result["verified_bytes"] == 1023,
        )

        result = transfer(
            EchoTransport(stall=True),
            1024,
            idle_timeout=0.25,
            timeout=2,
        )

        record(
            "No returned data",
            result,
            "idle_timeout",
            result["verified_bytes"] == 0,
        )

        result = transfer(
            EchoTransport(stall=True),
            1024,
            idle_timeout=2,
            timeout=0.1,
        )

        record(
            "Overall timeout",
            result,
            "total_timeout",
        )

        result = transfer(
            EchoTransport(extra=True),
            1,
        )

        record(
            "Unexpected returned byte",
            result,
            "unexpected_data",
        )

        result = transfer(
            EchoTransport(fail=True),
            1024,
        )

        record(
            "Transport failure",
            result,
            "transport_error",
        )

        a = transfer(
            EchoTransport(),
            "64K",
            seed=2026,
        )

        b = transfer(
            EchoTransport(partial=True),
            "64K",
            seed=2026,
        )

        record(
            "Reproducible payload",
            b,
            "ok",
            a["success"]
            and a["sent_sha256"] == b["sent_sha256"],
        )

    except Exception as exc:
        results.append({
            "test": "Test harness",
            "passed": False,
            "error": str(exc),
        })

        print(f"[ERROR] {exc}", flush=True)

    passed = sum(
        bool(test["passed"])
        for test in results
    )

    summary = {
        "passed": passed,
        "total": len(results),
        "success": (
            passed == len(results) == 11
        ),
        "tests": results,
    }

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )

    (directory / "summary.txt").write_text(
        f"Passed: {passed}/{len(results)}\n",
        encoding="utf-8",
    )

    print(
        f"\nPassed: {passed}/{len(results)}",
        flush=True,
    )

    archived = archive_bundle(directory)

    return (
        0 if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
