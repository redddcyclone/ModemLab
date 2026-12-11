"""Shared SIP/RTP packet capture for ModemLab."""

import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import time
from pathlib import Path


def find_tcpdump():
    # Some Linux distributions place tcpdump in sbin,
    # which may be absent from an ordinary user's PATH.
    path = (
        os.environ.get("PATH", "")
        + os.pathsep
        + "/usr/sbin:/usr/bin:/sbin:/bin"
    )

    return shutil.which("tcpdump", path=path)


def inspect_pcap(path):
    """Validate a classic PCAP file without loading it into memory."""

    size = path.stat().st_size

    formats = {
        b"\xd4\xc3\xb2\xa1": "<",
        b"\xa1\xb2\xc3\xd4": ">",
        b"\x4d\x3c\xb2\xa1": "<",
        b"\xa1\xb2\x3c\x4d": ">",
    }

    with path.open("rb") as stream:
        header = stream.read(24)

        if len(header) != 24:
            raise ValueError("Incomplete PCAP global header")

        endian = formats.get(header[:4])

        if endian is None:
            raise ValueError("Unknown PCAP format")

        major, minor, zone, sigfigs, snaplen, linktype = (
            struct.unpack(endian + "HHIIII", header[4:])
        )

        if major != 2 or minor != 4 or snaplen == 0:
            raise ValueError("Invalid PCAP global header")

        packets = 0
        captured_bytes = 0
        truncated_packets = 0

        while stream.tell() < size:
            record = stream.read(16)

            if len(record) != 16:
                raise ValueError("Incomplete PCAP packet header")

            seconds, fraction, captured, original = (
                struct.unpack(endian + "IIII", record)
            )

            if (
                captured > snaplen
                or captured > original
                or stream.tell() + captured > size
            ):
                raise ValueError("Invalid PCAP packet length")

            stream.seek(captured, os.SEEK_CUR)

            packets += 1
            captured_bytes += captured

            if captured < original:
                truncated_packets += 1

    return {
        "file_bytes": size,
        "packets": packets,
        "captured_bytes": captured_bytes,
        "truncated_packets": truncated_packets,
        "snapshot_length": snaplen,
        "link_type": linktype,
    }


class PacketCapture:
    """Own a tcpdump process and preserve its diagnostics."""

    def __init__(
        self,
        config,
        directory,
        server=None,
        smoke=False,
        loopback=False,
        include_tcp=False,
    ):
        self.config = config
        self.directory = Path(directory)
        self.server = server
        self.smoke = smoke
        self.loopback = loopback
        self.include_tcp = include_tcp

        self.process = None
        self.finished = False

        self.path = self.directory / "call.pcap"
        self.log = self.directory / "tcpdump.log"

        self.result = {
            "status": "not_started",
            "success": False,
        }

    def enabled(self):
        override = os.environ.get("MODEMLAB_PCAP")

        if override is not None:
            return override.strip().lower() not in (
                "0", "false", "no", "off",
            )

        settings = self.config.get("capture", {})

        return (
            bool(settings.get("enabled", True))
            and bool(settings.get("rtp", True))
            and (
                not self.smoke
                or bool(settings.get("pcap_smoke", False))
            )
        )

    def capture_settings(self):
        settings = self.config.get("capture", {})

        server = self.config.get(
            "servers", {}
        ).get(self.server, {})

        if self.loopback:
            return "any", "127.0.0.1"

        host = (
            server.get("pcap_peer")
            or settings.get("pcap_peer")
            or self.config["asterisk"]["host"]
        )

        peer = socket.gethostbyname(str(host))

        interface = (
            server.get("pcap_interface")
            or settings.get("pcap_interface")
            or "any"
        )

        return str(interface), peer

    def start(self):
        if not self.enabled():
            self.result["status"] = "disabled"
            return

        try:
            binary = find_tcpdump()

            if not binary:
                raise RuntimeError(
                    "tcpdump unavailable or not executable; "
                    "run ./lab setup --capture"
                )

            interface, peer = self.capture_settings()

            protocol = "(udp or tcp)" if self.include_tcp else "udp"
            expression = f"{protocol} and host {peer}"

            command = [
                binary,
                "-i", interface,
                "-n",
                "-p",
                "-s", "0",
                "-B", "32768",
                "--immediate-mode",
                "-U",
                "-w", "-",
                expression,
            ]

            env = os.environ.copy()
            env["LC_ALL"] = "C"

            self.result.update({
                "interface": interface,
                "peer": peer,
                "filter": expression,
                "buffer_kib_requested": 32768,
                "status": "starting",
            })

            with self.path.open("wb") as output:
                with self.log.open("wb") as errors:
                    self.process = subprocess.Popen(
                        command,
                        stdout=output,
                        stderr=errors,
                        env=env,
                        start_new_session=True,
                    )

            deadline = time.monotonic() + 5

            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError(
                        "tcpdump stopped during startup: "
                        + self.log.read_text(errors="replace").strip()
                    )

                text = self.log.read_text(
                    errors="replace"
                )

                if "listening on" in text:
                    self.result["status"] = "running"

                    print(
                        f"[PCAP] Capturing on {interface}: "
                        f"{expression}",
                        flush=True,
                    )
                    return

                time.sleep(0.05)

            raise RuntimeError("tcpdump startup timeout")

        except Exception as exc:
            self.result["status"] = "failed"
            self.result["error"] = str(exc)

            print(
                f"[PCAP WARNING] {exc}",
                flush=True,
            )

            print(
                "[PCAP INFO] Validate host capture "
                "with ./lab doctor",
                flush=True,
            )

            self.stop()

    def stop(self):
        if self.finished:
            return dict(self.result)

        self.finished = True

        if self.result["status"] in (
            "disabled", "not_started",
        ):
            return dict(self.result)

        try:
            if self.process is not None:
                if self.process.poll() is None:
                    self.process.send_signal(signal.SIGINT)

                    try:
                        self.process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.process.terminate()

                        try:
                            self.process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            self.process.kill()
                            self.process.wait()

                self.result["returncode"] = (
                    self.process.returncode
                )

            if self.log.exists():
                text = self.log.read_text(
                    errors="replace"
                )

                counters = {
                    "tcpdump_captured":
                        r"(\d+) packets? captured",
                    "tcpdump_received":
                        r"(\d+) packets? received by filter",
                    "tcpdump_kernel_dropped":
                        r"(\d+) packets? dropped by kernel",
                }

                for name, pattern in counters.items():
                    match = re.search(pattern, text)

                    if match:
                        self.result[name] = int(
                            match.group(1)
                        )

            if self.path.exists():
                try:
                    self.result.update(
                        inspect_pcap(self.path)
                    )

                except (OSError, ValueError) as exc:
                    # Preserve the original startup or runtime
                    # error rather than replacing it with a
                    # secondary PCAP validation failure.
                    self.result["validation_error"] = str(exc)
                    self.result.setdefault("error", str(exc))
                    self.result["status"] = "failed"
                    self.result["success"] = False

            if self.result["status"] != "failed":
                self.result["success"] = (
                    self.result.get("returncode") == 0
                    and self.result.get("packets", 0) > 0
                    and self.result.get(
                        "truncated_packets", 0
                    ) == 0
                    and self.result.get(
                        "tcpdump_kernel_dropped"
                    ) == 0
                )

                if self.result["success"]:
                    self.result["status"] = "ok"

                elif self.result.get("returncode") != 0:
                    self.result["status"] = "failed"
                    self.result.setdefault(
                        "error",
                        "tcpdump exited with status "
                        + str(self.result.get("returncode")),
                    )

                    print(
                        "[PCAP WARNING] "
                        + self.result["error"],
                        flush=True,
                    )

                elif self.result.get("packets") == 0:
                    self.result["status"] = "empty"

                else:
                    self.result["status"] = "failed"

            print(
                "[PCAP] "
                f"status={self.result['status']} "
                f"packets={self.result.get('packets', 0)} "
                f"kernel_dropped="
                f"{self.result.get('tcpdump_kernel_dropped', '?')}",
                flush=True,
            )

        except Exception as exc:
            self.result["status"] = "failed"
            self.result["success"] = False
            self.result.setdefault("error", str(exc))
            self.result["cleanup_error"] = str(exc)

            print(
                f"[PCAP WARNING] {exc}",
                flush=True,
            )

        return dict(self.result)
