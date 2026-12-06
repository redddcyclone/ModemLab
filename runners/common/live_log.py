"""Display native modem logs while retaining the original files."""

import os
import re
import sys
import threading
from pathlib import Path


def live_log_enabled(default=True):
    value = os.environ.get("MODEMLAB_LIVE_LOG")

    if value is None:
        return default

    return value.strip().lower() not in (
        "0", "false", "no", "off",
    )


DMODEM_NOISE = re.compile(
    rb"^<\d+\.\d+> dsp: v\d+(?:bis)?"
    rb"(?:"
    rb" rx\d+: (?:data|trn) \d+ [-+\d.]"
    rb"| rx\d+ idle \d+ z "
    rb"|: cc [AC] \d+ \d+ p \d+ t \d+"
    rb")"
)


def dmodem_visible(line):
    return DMODEM_NOISE.match(line) is None


class LiveLog:
    """Follow a growing log file without blocking the modem."""

    def __init__(self, path, enabled=True, line_filter=None):
        self.path = Path(path)
        self.enabled = enabled
        self.line_filter = line_filter
        self.pending = b""
        self.hidden_lines = 0
        self.finished = threading.Event()
        self.thread = None
        self.error = None

    def start(self):
        if not self.enabled:
            return

        self.thread = threading.Thread(
            target=self._follow,
            name="modemlab-live-log",
            daemon=True,
        )

        self.thread.start()

    def _display(self, data):
        sys.stdout.flush()

        if hasattr(sys.stdout, "buffer"):
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        else:
            sys.stdout.write(
                data.decode("utf-8", errors="replace")
            )
            sys.stdout.flush()

    def _feed(self, data, final=False):
        if self.line_filter is None:
            if data:
                self._display(data)
            return

        parts = (self.pending + data).split(bytes([10]))
        self.pending = parts.pop()
        output = []

        for line in parts:
            if self.line_filter(line):
                output.append(line + bytes([10]))
            else:
                self.hidden_lines += 1

        if final and self.pending:
            if self.line_filter(self.pending):
                output.append(self.pending)
            else:
                self.hidden_lines += 1
            self.pending = b""

        if output:
            self._display(b"".join(output))

    def _follow(self):
        stream = None

        try:
            while stream is None:
                try:
                    stream = self.path.open("rb")
                except FileNotFoundError:
                    if self.finished.wait(0.05):
                        try:
                            stream = self.path.open("rb")
                        except FileNotFoundError:
                            return

            while True:
                data = stream.read(65536)

                if data:
                    self._feed(data)
                    continue

                if self.finished.is_set():
                    self._feed(b"", final=True)
                    break

                self.finished.wait(0.05)

        except Exception as exc:
            self.error = str(exc)

        finally:
            if stream is not None:
                stream.close()

    def stop(self):
        self.finished.set()

        if self.thread is not None:
            self.thread.join(timeout=5)
