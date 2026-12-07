# SPDX-License-Identifier: MIT
"""Binary Unix socket transport for software modem DTEs."""

import select
import socket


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
