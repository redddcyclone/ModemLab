"""Restricted RFC 2217 bridge for local modem laboratories."""

import argparse
import ipaddress
import logging
import os
import select
import queue
import socket
import sys
import threading
import time

import serial
from serial.rfc2217 import PortManager


LOG = logging.getLogger("modemlab.rfc2217")


class Connection:
    """Thread-safe unescaped network writes for PortManager."""

    def __init__(self, sock):
        self.sock = sock
        self.lock = threading.Lock()

    def write(self, data):
        with self.lock:
            self.sock.sendall(data)


class SerialWriter:
    """One outstanding serial write, independent of RX."""

    def __init__(self, port, counts):
        self.port = port
        self.counts = counts
        self.pending = queue.Queue(maxsize=1)
        self.busy = threading.Event()
        self.stopping = threading.Event()
        self.error = None

        self.thread = threading.Thread(
            target=self.run,
            name="serial-writer",
            daemon=True,
        )

        self.thread.start()

    def submit(self, payload):
        if self.error is not None:
            raise RuntimeError(
                "Serial writer failed"
            ) from self.error

        if self.busy.is_set():
            raise RuntimeError(
                "Serial writer already busy"
            )

        self.busy.set()
        self.pending.put_nowait(payload)

    def run(self):
        while not self.stopping.is_set():
            try:
                payload = self.pending.get(
                    timeout=0.1
                )
            except queue.Empty:
                continue

            try:
                if self.stopping.is_set():
                    return

                written = self.port.write(payload)

                self.counts[
                    "network_to_serial"
                ] += written

                if written != len(payload):
                    raise RuntimeError(
                        "Incomplete serial write"
                    )

            except Exception as exc:
                self.error = exc
                return

            finally:
                self.busy.clear()

    def close(self):
        self.stopping.set()

        if self.busy.is_set():
            cancel = getattr(
                self.port, "cancel_write", None
            )

            if cancel is not None:
                try:
                    cancel()
                except Exception as exc:
                    LOG.warning(
                        "Serial write cancellation: %s",
                        exc,
                    )

        self.thread.join(timeout=3)

        return not self.thread.is_alive()


class Lease:
    """Stop serving on EOF or heartbeat expiration."""

    def __init__(self, timeout):
        self.timeout = timeout
        self.updated = time.monotonic()
        self.closed = threading.Event()

        threading.Thread(
            target=self.read,
            daemon=True,
            name="lease-reader",
        ).start()

    def read(self):
        try:
            while True:
                data = os.read(0, 4096)

                if not data:
                    break

                self.updated = time.monotonic()

        except OSError:
            pass

        finally:
            self.closed.set()

    def expired(self):
        return (
            self.closed.is_set()
            or time.monotonic() - self.updated
                >= self.timeout
        )


def stopping(args):
    lease = getattr(args, "lease", None)

    return lease is not None and lease.expired()


def open_serial(args):
    options = {
        "baudrate": args.baudrate,
        "bytesize": serial.EIGHTBITS,
        "parity": serial.PARITY_NONE,
        "stopbits": serial.STOPBITS_ONE,
        "timeout": 0,
        "write_timeout": 30,
        "rtscts": False,
        "xonxoff": False,
        "dsrdtr": False,
    }

    if args.simulate:
        port = serial.serial_for_url(
            "loop://",
            do_not_open=True,
            **options,
        )
    else:
        port = serial.Serial(
            port=None,
            **options,
        )

        port.port = args.device

    port.dtr = False
    port.rts = False

    port.open()

    return port


def allowed(peer, networks):
    address = ipaddress.ip_address(peer[0])

    return any(
        address in network
        for network in networks
    )


def reject_waiting_clients(listener):
    try:
        client, peer = listener.accept()

        with client:
            LOG.warning(
                "Rejected concurrent client: %s",
                peer,
            )

    except BlockingIOError:
        pass


def close_session(port, writer):
    """Attempt all cleanup operations and report failures."""

    errors = []

    if writer is not None:
        try:
            if not writer.close():
                errors.append(
                    "Serial writer shutdown unconfirmed"
                )
        except Exception as exc:
            errors.append(f"Serial writer cleanup: {exc}")

    if port is not None:
        try:
            port.dtr = False
        except Exception as exc:
            errors.append(f"DTR cleanup: {exc}")

        try:
            port.close()
        except Exception as exc:
            errors.append(f"Serial cleanup: {exc}")

    if errors:
        for error in errors:
            LOG.error("%s", error)

        raise RuntimeError(
            "Serial session cleanup unconfirmed: "
            + "; ".join(errors)
        )


def session(listener, sock, peer, args):
    port = None
    writer = None

    counts = {
        "network_to_serial": 0,
        "serial_to_network": 0,
    }

    LOG.info("Client connected: %s", peer)

    try:
        if stopping(args):
            return

        sock.settimeout(2)

        sock.setsockopt(
            socket.IPPROTO_TCP,
            socket.TCP_NODELAY,
            1,
        )

        port = open_serial(args)

        LOG.info(
            "Serial opened: %s",
            port.port,
        )

        connection = Connection(sock)

        # The third argument is the protocol logger.
        # Pass it positionally for compatibility with
        # pySerial releases using different parameter names.
        manager = PortManager(
            port,
            connection,
            LOG.getChild("protocol"),
        )

        writer = SerialWriter(port, counts)

        next_status = time.monotonic()

        while not stopping(args):
            if writer.error is not None:
                raise RuntimeError(
                    f"Serial writer failed: {writer.error}"
                ) from writer.error

            # Do not accept more TCP payload while a write
            # is pending. TCP supplies bounded backpressure,
            # while serial RX and modem-state updates continue.
            #
            # Keep RFC2217 control operations serialized
            # relative to the preceding serial write.
            readers = [listener]

            if not writer.busy.is_set():
                readers.append(sock)

            readable, _, _ = select.select(
                readers, [], [], 0.01
            )

            if listener in readable:
                reject_waiting_clients(listener)

            if sock in readable:
                incoming = sock.recv(1024)

                if not incoming:
                    break

                # PortManager consumes Telnet control messages
                # and returns only the actual serial payload.
                payload = b"".join(
                    manager.filter(incoming)
                )

                if payload:
                    writer.submit(payload)

            waiting = port.in_waiting

            if waiting:
                data = port.read(
                    min(waiting, 4096)
                )

                if data:
                    connection.write(
                        b"".join(
                            manager.escape(data)
                        )
                    )

                    counts["serial_to_network"] += len(data)

            now = time.monotonic()

            if now >= next_status:
                manager.check_modem_lines()
                next_status = now + 0.1

    except (
        OSError,
        serial.SerialException,
        RuntimeError,
    ) as exc:
        LOG.warning(
            "Session ended: %s",
            exc,
        )

    finally:
        close_session(port, writer)

        LOG.info(
            "Session closed: tx=%d rx=%d",
            counts["network_to_serial"],
            counts["serial_to_network"],
        )


def serve(args):
    bind = ipaddress.ip_address(args.bind)

    if bind.version != 4:
        raise ValueError(
            "Only IPv4 is supported"
        )

    if bind.is_unspecified:
        raise ValueError(
            "Use a specific interface address, "
            "not 0.0.0.0"
        )

    if args.allow:
        networks = [
            ipaddress.ip_network(
                value, strict=False
            )
            for value in args.allow
        ]
    elif bind.is_loopback:
        networks = [
            ipaddress.ip_network("127.0.0.1/32")
        ]
    else:
        raise ValueError(
            "--allow is required for non-loopback listeners"
        )

    if any(
        network.version != 4
        or network.prefixlen == 0
        for network in networks
    ):
        raise ValueError(
            "Use restricted IPv4 client networks"
        )

    with socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM,
    ) as listener:

        if sys.platform == "win32":
            listener.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_EXCLUSIVEADDRUSE,
                1,
            )

        listener.bind((
            str(bind),
            args.listen_port,
        ))

        listener.listen(4)
        listener.setblocking(False)

        actual_port = listener.getsockname()[1]

        LOG.info(
            "Allowed clients: %s",
            ", ".join(map(str, networks)),
        )

        print(
            f"READY {bind}:{actual_port}",
            flush=True,
        )

        while not stopping(args):
            readable, _, _ = select.select(
                [listener], [], [], 0.2
            )

            if not readable:
                continue

            try:
                client, peer = listener.accept()
            except BlockingIOError:
                continue

            with client:
                if not allowed(peer, networks):
                    LOG.warning(
                        "Rejected unauthorized client: %s",
                        peer,
                    )
                    continue

                session(
                    listener, client, peer, args
                )


def main():
    parser = argparse.ArgumentParser(
        description="ModemLab RFC 2217 serial bridge",
        epilog=(
            "RFC 2217 is unencrypted and unauthenticated. "
            "Use only on trusted laboratory networks."
        ),
    )

    parser.add_argument("--device")
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=7000)
    parser.add_argument("--baudrate", type=int, default=115200)
    parser.add_argument("--allow", action="append")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--lease-stdin", action="store_true")
    parser.add_argument("--lease-timeout", type=float, default=8.0)

    args = parser.parse_args()

    if bool(args.device) == bool(args.simulate):
        parser.error(
            "Specify either --device or --simulate"
        )

    if not 0 <= args.listen_port <= 65535:
        parser.error("Invalid TCP port")

    if args.baudrate <= 0:
        parser.error("Invalid baud rate")

    logging.basicConfig(
        level=(
            logging.DEBUG
            if args.verbose
            else logging.INFO
        ),
        format="%(asctime)s %(levelname)s %(message)s",
    )

    args.lease = None

    if args.lease_stdin:
        if not 2 <= args.lease_timeout <= 60:
            parser.error("Invalid lease timeout")

        args.lease = Lease(args.lease_timeout)

    try:
        serve(args)

        if args.lease is not None:
            LOG.info("Supervisor lease ended")

    except KeyboardInterrupt:
        LOG.info("Bridge stopped")
        return 0

    except Exception:
        LOG.exception("Bridge failure")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
