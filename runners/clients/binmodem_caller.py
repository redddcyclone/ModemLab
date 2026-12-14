# SPDX-License-Identifier: MIT
"""BinModem originator using separate Unix DATA and control sockets."""

import json
import sip_audio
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
from binmodem import MODES as NATIVE_MODES
from socket_dte import SocketDTE
from error_control import (
    policy_fields, observe, require_match, binmodem_protocol,
)


class BinModemCaller:
    """Own the native originator and its private local sockets."""

    def __init__(
        self,
        binary,
        directory,
        sip_port,
        handshake,
        data_timeout,
        mode="v34",
    ):
        self.binary = Path(binary)
        self.directory = Path(directory)
        self.sip_port = sip_port
        self.handshake = handshake
        self.data_timeout = data_timeout

        if mode not in (
            "v21", "b103", "b212", "v23c", "v23-600", "v23-reverse", "v23-reverse-600", "v22bis", "v22-1200",
            "v32", "v32bis", "v32terbo", "v34", "v90", "v91", "v92", "x2", "k56", "hst", "hst96", "varc", "varc-qam", "varc-pcm", "v26ter", "v26bis", "b202", "v23s", "v26", "v26-altb", "v33",
        ):
            raise ValueError(
                f"Unsupported BinModem caller mode: {mode}"
            )

        self.mode = mode
        self.ec_policy = "auto"
        self.compression_profile = "auto"
        self.bin_mnp_class = None
        self.native_ec = None
        self.native_mode = {
            "v23-reverse": "V23C,0,0,1200,0,75",
            "v23-reverse-600": "V23C,0,0,600,0,75",
        }.get(mode, NATIVE_MODES[mode])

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
        # E0, Q1, S2=255 and explicit modulation selection.
        pass

    def configure_native_raw(self):
        if self.mode != "b212":
            raise ValueError(
                "Native RAW originator profile requires Bell 212A"
            )

        self.ec_policy = "raw"
        self.native_ec = policy_fields("raw")
        return self.native_ec

    def configure_compression(self, profile, policy):
        import bin_link
        bin_link.validate(profile, policy, self.mode, self.bin_mnp_class)
        self.compression_profile = profile
        return {"requested":profile,"policy":policy,"configuration_verified":False}

    def configure_native_ec(self, policy):
        import bin_link
        self.bin_mnp_class = bin_link.validate(self.compression_profile, policy, self.mode, self.bin_mnp_class)
        self.ec_policy = policy
        self.native_ec = policy_fields(policy)
        return self.native_ec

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

    def extra_at(self, commands):
        self.native_at_commands = list(commands)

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
                *sip_audio.account_lines(getattr(self, "sip_audio", {})),
                f"local_port = {self.sip_port}",
                "rtp_port = 0",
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
            self.native_mode,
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
                MODEMLAB_BINMODEM_EC=self.ec_policy,
                MODEMLAB_BIN_LINK_COMPRESSION=self.compression_profile,
                MODEMLAB_BIN_LINK_CLASS=str(self.bin_mnp_class or 0),
                MODEMLAB_BIN_EXTRA_AT="\n".join(getattr(self, "native_at_commands", [])),
                **{**getattr(self, "native_environment", {}), **getattr(self, "native_dsp", {})},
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

                if self.native_ec is not None:
                    policy = self.ec_policy
                    method = "MODEMLAB_EC_METHOD " + {"raw":"raw-originator-n0","lapm":"lapm-n4","mnp":"mnp-n2"}[policy]
                    expected = {"raw":"+ES: 1,0,1","lapm":"+ES: 3,3,5","mnp":"+ES: 4,4,6"}[policy]

                    protocol = re.search(
                        r"^\[\s*[0-9.]+\] error control: ([^;\r\n]+)",
                        text, re.MULTILINE,
                    )

                    # CONNECT and the native protocol report
                    # are separate log records.
                    if protocol is None:
                        time.sleep(0.05)
                        continue

                    applied = (
                        method in text.splitlines()
                        and expected in text.splitlines()
                    )

                    self.native_ec[
                        "error_control_applied"
                    ] = applied

                    observe(
                        self.native_ec,
                        binmodem_protocol(protocol.group(1).strip()),
                        [
                            method,
                            protocol.group(0),
                        ],
                    )

                    require_match(self.native_ec)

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

        # If the peer ended during DATA readiness, the native caller may
        # still be writing its final JSON/WAV after observing the remote BYE.
        # Give it a bounded natural exit before sending a process signal.
        if (self.process is not None and not self.hangup_sent
                and result.get("server_ready") is True and result.get("dial_uri")
                and result.get("error") == "Answerer exited before DATA readiness"):
            try:
                self.process.wait(timeout=8)
                result["caller_peer_release_grace_completed"] = True
            except subprocess.TimeoutExpired:
                result["caller_peer_release_grace_completed"] = False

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
