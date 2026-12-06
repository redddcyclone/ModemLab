"""RFC2217 flow control and full-duplex regression tests."""

import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/bridges")
)

import rfc2217_bridge as bridge


class BlockingPort:
    """Model a UART whose transmit path is temporarily blocked."""

    def __init__(self):
        self.port = "mock"
        self.dtr = True
        self.started = threading.Event()
        self.release = threading.Event()
        self.cancelled = threading.Event()
        self.closed = False
        self.writes = []
        self.rx = bytearray()

    @property
    def in_waiting(self):
        return len(self.rx)

    def read(self, count):
        result = bytes(self.rx[:count])
        del self.rx[:count]
        return result

    def write(self, payload):
        self.started.set()

        if not self.release.wait(8):
            raise RuntimeError(
                "Fixture write timeout"
            )

        self.writes.append(bytes(payload))
        return len(payload)

    def cancel_write(self):
        self.cancelled.set()
        self.release.set()

    def close(self):
        self.closed = True


def until(predicate, timeout=3):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


class BridgeFlowTests(unittest.TestCase):

    def test_receive_and_status_during_blocked_write(self):
        port = BlockingPort()
        status = threading.Event()

        class Manager:
            def __init__(self, *args):
                pass

            def filter(self, data):
                yield data

            def escape(self, data):
                yield data

            def check_modem_lines(self):
                if (
                    port.started.is_set()
                    and not port.release.is_set()
                ):
                    status.set()

        args = SimpleNamespace(lease=None)
        errors = []

        with socket.socket(
            socket.AF_INET, socket.SOCK_STREAM
        ) as listener:

            listener.bind(("127.0.0.1", 0))
            listener.listen(2)

            with socket.create_connection(
                listener.getsockname(),
                timeout=4,
            ) as client:

                sock, peer = listener.accept()
                listener.setblocking(False)

                with sock:

                    def run():
                        try:
                            bridge.session(
                                listener, sock,
                                peer, args,
                            )
                        except Exception as exc:
                            errors.append(exc)

                    with patch.object(
                        bridge, "open_serial",
                        return_value=port,
                    ), patch.object(
                        bridge, "PortManager",
                        Manager,
                    ):

                        thread = threading.Thread(
                            target=run,
                            daemon=True,
                        )

                        thread.start()

                        try:
                            client.sendall(b"FIRST")

                            self.assertTrue(
                                port.started.wait(2)
                            )

                            # RX must work even when TX
                            # has been blocked for >2 s.
                            time.sleep(2.2)

                            port.rx.extend(b"RX-DATA")

                            received = bytearray()

                            while len(received) < 7:
                                data = client.recv(
                                    7 - len(received)
                                )

                                if not data:
                                    break

                                received.extend(data)

                            self.assertEqual(
                                received, b"RX-DATA"
                            )

                            self.assertTrue(
                                status.wait(1)
                            )

                            self.assertFalse(
                                port.release.is_set()
                            )

                            client.sendall(b"SECOND")

                            self.assertEqual(
                                port.writes, []
                            )

                            port.release.set()

                            self.assertTrue(
                                until(
                                    lambda: b"".join(
                                        port.writes
                                    ) == b"FIRSTSECOND"
                                )
                            )

                        finally:
                            port.release.set()

                            try:
                                client.shutdown(
                                    socket.SHUT_RDWR
                                )
                            except OSError:
                                pass

                            thread.join(timeout=5)

                        self.assertFalse(
                            thread.is_alive()
                        )

        self.assertEqual(errors, [])
        self.assertFalse(port.dtr)
        self.assertTrue(port.closed)

    def test_cleanup_failures_are_not_silenced(self):
        cases = (
            None,
            "writer_timeout",
            "writer_exception",
            "dtr_exception",
            "close_exception",
            "multiple_failures",
        )

        for failure in cases:
            with self.subTest(failure=failure):
                operations = []

                class Writer:
                    def close(self):
                        operations.append("writer")

                        if failure == "writer_exception":
                            raise RuntimeError("writer failed")

                        return failure != "writer_timeout"

                class Port:
                    @property
                    def dtr(self):
                        return True

                    @dtr.setter
                    def dtr(self, value):
                        operations.append("dtr")
                        assert value is False

                        if failure in (
                            "dtr_exception",
                            "multiple_failures",
                        ):
                            raise OSError("DTR failed")

                    def close(self):
                        operations.append("close")

                        if failure in (
                            "close_exception",
                            "multiple_failures",
                        ):
                            raise OSError("close failed")

                if failure is None:
                    bridge.close_session(Port(), Writer())

                else:
                    with self.assertRaisesRegex(
                        RuntimeError,
                        "Serial session cleanup unconfirmed",
                    ):
                        bridge.close_session(Port(), Writer())

                self.assertEqual(
                    operations,
                    ["writer", "dtr", "close"],
                )

        bridge.close_session(None, None)

    def test_pending_write_is_cancelled(self):
        port = BlockingPort()

        writer = bridge.SerialWriter(
            port, {"network_to_serial": 0}
        )

        try:
            writer.submit(b"PAYLOAD")

            self.assertTrue(
                port.started.wait(2)
            )

            self.assertTrue(writer.close())
            self.assertTrue(
                port.cancelled.is_set()
            )
            self.assertFalse(
                writer.thread.is_alive()
            )

        finally:
            port.release.set()
            writer.close()

    def test_no_duplicate_write_after_failure(self):
        port = BlockingPort()
        attempts = []

        def fail(payload):
            attempts.append(bytes(payload))
            raise RuntimeError("write timeout")

        port.write = fail

        writer = bridge.SerialWriter(
            port, {"network_to_serial": 0}
        )

        try:
            writer.submit(b"PAYLOAD")

            self.assertTrue(
                until(
                    lambda: writer.error is not None
                )
            )

            with self.assertRaises(RuntimeError):
                writer.submit(b"PAYLOAD")

            self.assertEqual(
                attempts, [b"PAYLOAD"]
            )

        finally:
            self.assertTrue(writer.close())

    def test_partial_write_is_failure(self):
        port = BlockingPort()
        port.write = lambda payload: 2

        counts = {"network_to_serial": 0}

        writer = bridge.SerialWriter(
            port, counts
        )

        try:
            writer.submit(b"PAYLOAD")

            self.assertTrue(
                until(
                    lambda: writer.error is not None
                )
            )

            self.assertEqual(
                counts["network_to_serial"], 2
            )

            self.assertIn(
                "Incomplete serial write",
                str(writer.error),
            )

        finally:
            self.assertTrue(writer.close())


if __name__ == "__main__":
    unittest.main(verbosity=2)
