# SPDX-License-Identifier: MIT
"""BinModem originator using separate Unix DATA and control sockets."""

import json
import os
import re
import select
import shutil
import socket
import subprocess
import tempfile
import time

from pathlib import Path

from dmodem import stop_process


class SocketDTE:
    """Expose the transport contract required by roundtrip.transfer."""

    def __init__(self, connection):
        self.connection = connection
        self.connection.setblocking(False)

    @property
    def in_waiting(self):
        try:
            data = self.connection.recv(65536, socket.MSG_PEEK)
        except BlockingIOError:
            return 0

        if not data:
            raise ConnectionError("Native DATA socket closed")

        return len(data)

    def read(self, count):
        readable, _, _ = select.select(
            [self.connection], [], [], 0.1
        )

        if not readable:
            return b""

        try:
            data = self.connection.recv(count)
        except BlockingIOError:
            return b""

        if not data:
            raise ConnectionError("Native DATA socket closed")

        return data

    def write(self, data):
        try:
            return self.connection.send(data)
        except BlockingIOError:
            return 0

    def close(self):
        self.connection.close()


class BinModemCaller:
    """Own the native originator and its private local sockets."""

    def __init__(
        self,
        binary,
        directory,
        sip_port,
        handshake,
        data_timeout,
    ):
        self.binary = Path(binary)
        self.directory = Path(directory)
        self.sip_port = sip_port
        self.handshake = handshake
        self.data_timeout = data_timeout

        self.process = None
        self.port = None
        self.control = None
        self.log = None
        self.work = None
        self.listeners = []
        self.hangup_sent = False

    def start(self):
        self.work = Path(tempfile.mkdtemp(
            prefix="modemlab-binmodem-"
        ))

        for name in ("data.sock", "control.sock"):
            listener = socket.socket(
                socket.AF_UNIX, socket.SOCK_STREAM
            )

            self.listeners.append(listener)

            listener.bind(str(self.work / name))
            listener.listen(1)
            listener.settimeout(0.2)

        return self.work / "data.sock"

    def initialize(self):
        # Initialization occurs in the native adapter:
        # E0, Q1, S2=255 and explicit V.34 selection.
        pass

    def accept(self, listener):
        deadline = time.monotonic() + 10

        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    "Native originator exited during startup: "
                    + str(self.process.returncode)
                )

            try:
                connection, _ = listener.accept()
                return connection
            except socket.timeout:
                continue

        raise RuntimeError("Native socket startup timeout")

    def dial(self, uri):
        match = re.fullmatch(
            r"sip:[a-zA-Z0-9_-]+@127\.0\.0\.1:([0-9]+)",
            uri,
        )

        if not match:
            raise ValueError("Direct SIP destination required")

        remote_port = int(match.group(1))

        if not 1 <= remote_port <= 65535:
            raise ValueError("Invalid remote SIP port")

        accounts = self.directory / "caller-sip.txt"

        accounts.write_text(
            "\n".join([
                "[modemlab]",
                f"registrar = 127.0.0.1:{remote_port}",
                "username = binmodem-caller",
                "password = unused",
                "register = no",
                "laws = mu",
                "linear = no",
                f"local_port = {self.sip_port}",
                "rtp_port = 0",
                "ptime_ms = 20",
                "transport = udp",
                "t38 = no",
                "",
            ]),
            encoding="utf-8",
        )

        accounts.chmod(0o600)

        command = [
            str(self.binary),
            "--originate",
            uri,
            str(self.work / "data.sock"),
            str(self.work / "control.sock"),
            str(accounts),
            "V34",
            str(self.handshake + self.data_timeout + 45),
            str(self.data_timeout + 30),
            str(self.directory / "caller-native.json"),
            str(self.directory / "caller.wav"),
        ]

        (self.directory / "caller-command.json").write_text(
            json.dumps(command, indent=2) + "\n",
            encoding="utf-8",
        )

        self.log = (self.directory / "caller.log").open("wb")

        self.process = subprocess.Popen(
            command,
            cwd=self.directory,
            env=dict(
                os.environ,
                MODEMLAB_BINMODEM_EC="auto",
            ),
            stdin=subprocess.DEVNULL,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        self.port = SocketDTE(self.accept(self.listeners[0]))

        self.control = self.accept(self.listeners[1])
        self.control.settimeout(5)

        deadline = time.monotonic() + self.handshake + 5

        pattern = re.compile(
            r"^\[\s*[0-9.]+\] (CONNECT [^\r\n]+)",
            re.MULTILINE,
        )

        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(
                    "Native originator stopped before CONNECT"
                )

            text = (self.directory / "caller.log").read_text(
                errors="replace"
            )

            match = pattern.search(text)

            if match:
                connect = match.group(1)

                print(connect, flush=True)
                return connect

            time.sleep(0.1)

        raise RuntimeError("BinModem CONNECT timeout")

    def hangup(self):
        self.control.sendall(b"H")
        self.hangup_sent = True

        print("[INFO] Native hangup requested", flush=True)

    def close(self, result):
        result["caller_native_hangup_requested"] = self.hangup_sent

        if self.process is not None and self.hangup_sent:
            try:
                self.process.wait(timeout=8)
                result["caller_natural_shutdown"] = True

            except subprocess.TimeoutExpired:
                result["caller_shutdown_error"] = (
                    "Native originator shutdown timeout"
                )

        try:
            stop_process(self.process)
        except Exception as exc:
            result["caller_stop_error"] = str(exc)

        if self.process is not None:
            result["caller_returncode"] = self.process.returncode

            try:
                native = json.loads(
                    (self.directory / "caller-native.json")
                    .read_text()
                )

                result["caller_native"] = native

                text = (self.directory / "caller.log").read_text(
                    errors="replace"
                )

                result["caller_native_hangup_observed"] = (
                    "MODEMLAB_ORIGINATOR_HANGUP"
                    in text.splitlines()
                )

            except Exception as exc:
                result["caller_result_error"] = str(exc)

        for resource in [
            self.port,
            self.control,
            *self.listeners,
            self.log,
        ]:
            if resource is not None:
                try:
                    resource.close()
                except Exception as exc:
                    result["caller_close_error"] = str(exc)

        if self.work is not None:
            try:
                shutil.rmtree(self.work)
            except Exception as exc:
                result["runtime_cleanup_error"] = str(exc)
