# SPDX-License-Identifier: MIT
"""v90modem software originator using separate control and data PTYs."""

import os
import subprocess
import time

from pathlib import Path
from call_summary import enable_reporting, report_lines

from dmodem import (
    at_command,
    read_line,
    wait_device,
    stop_process,
)
from v90modem import open_pty, native_mode
import v90_bearer
import sip_audio
from error_control import (
    configure_at, policy_fields,
    observe_lines, require_match,
)


def caller_environment(mode):
    """Configure the native caller without inherited DSP experiments."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith((
            "ME_", "VPCM_", "V90_", "V92_",
        ))
    }

    # SIP direction and V.90/V.92 PCM role are independent.
    # The native upstream defaults to the digital PCM role.
    if mode in ("v90", "v92"):
        env["ME_V90_ROLE"] = "analogue"

    if mode == "v92":
        env["ME_V92_PCM_UPSTREAM"] = "1"

    v90_bearer.apply_environment(env, mode)
    return env


class V90ModemCaller:
    """Own the native SIP caller and its two DTE interfaces."""

    def __init__(
        self, binary, directory, sip_port,
        handshake, answerer_port, mode="v34", *, clear_framing=None,
    ):
        self.binary = Path(binary)
        self.directory = Path(directory)

        self.sip_port = sip_port
        self.handshake = handshake
        self.answerer_port = answerer_port

        if mode not in (
            "v21", "b103", "b212", "v23c", "v22bis", "v22-1200",
            "v32", "v32bis", "v34", "v90", "v92", "x2", "k56", "x2-symm", "v91",
        ) + tuple(v90_bearer.PROFILES):
            raise ValueError(f"Unsupported caller mode: {mode}")

        self.mode = mode
        if clear_framing not in (None, "transparent", "ppp") or (
                clear_framing is not None and mode not in ("clear", "clear-56")) or (
                clear_framing == "transparent" and mode != "clear"):
            raise ValueError("Unsupported clear-channel framing/rate")
        self.clear_framing = clear_framing

        self.control_path = self.directory / "caller-control.pty"
        self.data_path = self.directory / "caller-data.pty"

        self.process = None
        self.control = None
        self.port = None

        self.log = None
        self.transcript = None

        self.native_ec = None

        self.hangup_sent = False
        self.hangup_observed = False

    def start(self):
        env = caller_environment(self.mode)
        if self.clear_framing:
            env["ME_DATA_FRAMING"] = self.clear_framing
        env.update(getattr(self, "native_dsp", {}))
        network = getattr(self, "console_network", None)
        if network and network["listen"] and self.mode in ("v90", "v92"):
            env["ME_V90_ROLE"] = "digital"

        print(
            "Caller PCM role: "
            + env.get("ME_V90_ROLE", "not applicable"),
            flush=True,
        )

        media = self.directory / "caller-media"
        media.mkdir()

        env["VPCM_G711_TAP_DIR"] = str(media)

        command = [
            str(self.binary),
            "--username", "modemlab-caller",
            "--sip-server", network["registrar"] if network else f"127.0.0.1:{self.answerer_port}",
            "--no-register",
            "--bind-addr", network["bind"] if network else "127.0.0.1",
            "--local-port", str(self.sip_port),
            "--rtp-port", "0",
            "--control-link", str(self.control_path),
            "--data-link", str(self.data_path),
            "--mode", native_mode(self.mode),
            "--auto-answer", "0",
            "--connect-timeout", str(self.handshake),
            "--verbose",
        ]

        profile = getattr(self, "native_profile", None)
        if profile is not None:
            command.extend(("--profile", str(Path(profile).resolve())))
        if not network:
            command.append("--exit-after-call")
        command.extend(sip_audio.v90_options(getattr(self, "sip_audio", {}), self.mode, env))

        import json

        (self.directory / "caller-command.json").write_text(
            json.dumps(command, indent=2) + "\n",
            encoding="utf-8",
        )

        self.log = (
            self.directory / "caller.log"
        ).open("wb")

        self.transcript = (
            self.directory / "caller-serial.log"
        ).open("w", encoding="utf-8")

        self.process = subprocess.Popen(
            command,
            cwd=str(self.directory),
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        wait_device(self.process, self.control_path, backend="v90modem")
        wait_device(self.process, self.data_path, backend="v90modem")

        self.control = open_pty(self.control_path)
        self.port = open_pty(self.data_path)

        self.control.reset_input_buffer()
        self.port.reset_input_buffer()

        print(f"Caller control: {self.control_path}", flush=True)
        print(f"Caller data: {self.data_path}", flush=True)

        return self.data_path.resolve()

    def initialize(self):
        for command in (
            "AT",
            "ATE0Q0V1",
            "ATS0=0",
            "AT+MS?",
        ):
            at_command(
                self.control,
                command,
                self.transcript,
            )

        v90_bearer.configure(self.mode, lambda command: at_command(self.control, command, self.transcript))
        enable_reporting(lambda command: at_command(self.control, command, self.transcript))

    def configure_v21_raw(self):
        """Apply and verify the V.21 native RAW profile."""

        if self.mode != "v21":
            raise ValueError(
                "V.21 RAW profile requires V.21 mode"
            )

        return self.configure_native_raw()

    def configure_native_raw(self):
        """Configure native RAW and verify AT readback."""

        self.native_ec = policy_fields("raw")

        configure_at(
            lambda command: at_command(
                self.control,
                command,
                self.transcript,
            ),
            "raw",
            self.native_ec,
        )

        return self.native_ec

    def send_at(self, command):
        print(f"> {command}", flush=True)

        self.transcript.write(f"> {command}\n")
        self.transcript.flush()

        payload = command.encode("ascii") + b"\r"

        if self.control.write(payload) != len(payload):
            raise RuntimeError("Incomplete control write")

    def response(self, deadline):
        line = read_line(self.control, deadline)

        if line is not None:
            print(line, flush=True)

            self.transcript.write(line + "\n")
            self.transcript.flush()

        return line

    def extra_at(self, commands):
        for command in commands:
            at_command(self.control, command, self.transcript)

    def dial(self, uri):
        expected = f"sip:99@127.0.0.1:{self.answerer_port}"

        if uri != expected:
            raise ValueError("Unexpected direct SIP destination")

        # SpanDSP's Hayes parser expects a dial string,
        # not a complete SIP URI.
        self.send_at("ATD99")

        protocol_lines = []

        deadline = time.monotonic() + self.handshake + 5

        while time.monotonic() < deadline:
            line = self.response(deadline)

            if line is None:
                break

            if report_lines([line]):
                protocol_lines.append(line)

            if line.startswith("CONNECT"):
                self.connect_reports = report_lines(protocol_lines)
                if self.native_ec is not None:
                    observe_lines(
                        self.native_ec,
                        protocol_lines + [line],
                    )
                    require_match(self.native_ec)

                return line

            if (
                line in (
                    "ERROR", "BUSY", "NO ANSWER",
                    "NO CARRIER", "NO DIALTONE", "NO DIAL TONE",
                )
                or line.startswith("+CME ERROR")
            ):
                raise RuntimeError(line)

        raise RuntimeError("Caller CONNECT timeout")

    def bearer_diagnostics(self):
        return v90_bearer.read_compression(
            lambda command: at_command(self.control, command, self.transcript))

    def hangup(self):
        self.send_at("ATH")
        self.hangup_sent = True

        deadline = time.monotonic() + 5

        while time.monotonic() < deadline:
            line = self.response(deadline)

            if line is None:
                break

            if line in ("OK", "NO CARRIER"):
                self.hangup_observed = True
                return

            if line == "ERROR":
                raise RuntimeError("Caller rejected ATH")

        raise RuntimeError("Caller ATH response timeout")

    def close(self, result):
        if self.native_ec is not None:
            result["caller_native_ec"] = dict(
                self.native_ec
            )

        result["caller_ath_observed"] = self.hangup_observed

        if self.process is not None and self.hangup_sent:
            try:
                self.process.wait(timeout=8)
                result["caller_natural_shutdown"] = True

            except subprocess.TimeoutExpired:
                result["caller_natural_shutdown"] = False
                result["caller_shutdown_error"] = (
                    "Native caller shutdown timeout"
                )

        try:
            stop_process(self.process)

        except Exception as exc:
            result["caller_stop_error"] = str(exc)

        if self.process is not None:
            result["caller_returncode"] = self.process.returncode

        for port in (self.control, self.port):
            if port is not None:
                try:
                    port.close()

                except Exception as exc:
                    result["serial_close_error"] = str(exc)

        self.control = None
        self.port = None

        for path in (self.control_path, self.data_path):
            try:
                if path.is_symlink():
                    path.unlink()

                elif path.exists():
                    raise RuntimeError(
                        f"Unexpected non-symlink PTY path: {path}"
                    )

            except Exception as exc:
                result["caller_pty_cleanup_error"] = str(exc)

        for stream in (self.transcript, self.log):
            if stream is not None:
                try:
                    stream.close()

                except Exception as exc:
                    result["caller_stream_error"] = str(exc)
