# SPDX-License-Identifier: MIT
"""D-Modem software originator lifecycle."""

import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path
from call_summary import enable_reporting, report_lines

import serial

from isdn_profiles import (
    ISDN_PROFILES, configure_isdn, verify_isdn_connect,
)
from compression import configure_compression
import v92_profiles as v92p
from qualification import direct_environment
from mnp10 import configure_mnp10
from etc_profiles import factory_command, configure_etc
from error_control import (
    configure_at, policy_fields,
    observe_lines, require_match,
)

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "servers"),
)

from dmodem import (
    allocate_device,
    wait_device,
    wait_native_pty,
    stop_process,
)


def local_service_uri(port):
    """A numeric direct SIP user cannot be parsed as a legacy dial modifier.

    The pinned core scans its entire dial string for J, K and O, including
    SIP URIs. O in 'anonymous' forces MNP reliable despite +ES settings.
    This helper is only for local D-Modem listeners, not arbitrary SIP
    destinations or physical modems.
    """
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid local SIP port")
    return f"sip:99@127.0.0.1:{port}"


def read_reply(
    port, transcript, timeout,
    connect=False, lines=None,
):
    deadline = time.monotonic() + timeout
    buffer = bytearray()

    while time.monotonic() < deadline:
        byte = port.read(1)

        if not byte:
            continue

        buffer.extend(byte)

        if byte != b"\n":
            continue

        line = buffer.decode(
            "ascii", errors="replace"
        ).strip()

        buffer.clear()

        if not line:
            continue

        print(line, flush=True)
        transcript.write(line + "\n")
        transcript.flush()

        if lines is not None:
            lines.append(line)

        if connect and line.startswith("CONNECT"):
            return line

        if not connect and line == "OK":
            return line

        if (
            line in (
                "ERROR",
                "BUSY",
                "NO ANSWER",
                "NO DIALTONE",
                "NO DIAL TONE",
            )
            or line.startswith("NO CARRIER")
            or line.startswith("+CME ERROR")
        ):
            raise RuntimeError(line)

    raise RuntimeError("AT response timeout")


def at(
    port, command, transcript,
    timeout=5, connect=False, lines=None,
):
    print(f"> {command}", flush=True)

    transcript.write(f"> {command}\n")
    transcript.flush()

    port.write(command.encode("ascii") + b"\r")

    return read_reply(
        port, transcript, timeout, connect,
        lines=lines,
    )


def hangup(port, transcript):
    """Hang up by closing the D-Modem PTY with HUPCL."""

    attributes = termios.tcgetattr(port.fileno())

    attributes[2] |= termios.HUPCL

    termios.tcsetattr(
        port.fileno(),
        termios.TCSANOW,
        attributes,
    )

    current = termios.tcgetattr(port.fileno())

    if not current[2] & termios.HUPCL:
        raise RuntimeError(
            "Unable to enable PTY HUPCL"
        )

    message = "> CLOSE PTY (HUPCL)"

    print(message, flush=True)

    transcript.write(message + "\\n")
    transcript.flush()

    port.close()



class DModemCaller:
    """Own the resources of one independent SIP originator."""

    MODULATION_COMMANDS = {
        "v21": "AT+MS=V21,0",
        "b103": "AT+MS=B103,0",
        "b212": "AT+MS=B212,0",
        "v23c": "AT+MS=V23C,0",
        "v22bis": "AT+MS=V22B,0",
        "v22-1200": "AT+MS=V22,0,1200,1200",
        "v32": "AT+MS=32,0",
        "v32bis": "AT+MS=132,0",
        "v32terbo": "AT+MS=232",
        "zyx": "AT+MS=ZYX",
        "vcvm": "AT+MS=VCVM",
        "v61": "AT+MS=V61",
        "v70": "AT+MS=34,1",
        "hst": "AT+MS=HST",
        "v26ter": "AT+MS=V26T",
        "v26bis": "AT+MS=V26B",
        "vfc": "AT+MS=VFC,0",
        "pep": "AT+MS=PEP,0",
        "v29-fastpos": "AT+MS=V29FP,0,4800,9600",
        "v22-fast": "AT+MS=V22,0,1200,1200",
        "v22bis-fast": "AT+MS=V22B,0",
        "b212-fast": "AT+MS=B212,0",
        "v34": "AT+MS=34,0",
        "v34-aux": "AT+MS=34,0",
        "k56": "AT+MS=56",
        "x2": "AT+MS=X2",
        "x2-symm": "AT+MS=X2",
        "varc": "AT+MS=VARC",
        "varc-qam": "AT+MS=VARCQ",
        "varc-pcm": "AT+MS=VARCP",
        "v90": "AT+MS=90",
        "v92": "AT+MS=92",
        "v91": "AT+MS=91",
        **{
            mode: "AT+MS=CLEAR"
            for mode in ISDN_PROFILES
        },
    }

    def __init__(
        self, binary, directory, sip_port, handshake,
        mode="v34", *, listen=False, voice_command=None,
    ):
        self.binary = Path(binary)
        self.directory = Path(directory)
        self.sip_port = sip_port
        self.handshake = handshake

        if mode not in self.MODULATION_COMMANDS:
            raise ValueError(
                f"Unsupported D-Modem caller mode: {mode}"
            )

        self.mode = mode
        self.listen = listen
        self.voice_command = voice_command

        self.privileged = os.geteuid() == 0

        self.work = None
        self.process = None
        self.port = None
        self.device = None
        self.log = None
        self.transcript = None
        self.native_ec = None

    def start(self):
        name, device = allocate_device()

        self.work = Path(tempfile.mkdtemp(
            prefix="modemlab-caller-"
        ))

        if self.privileged:
            nobody = pwd.getpwnam("nobody")

            os.chown(
                self.work,
                nobody.pw_uid,
                nobody.pw_gid,
            )

        env = direct_environment(os.environ)

        env.update({
            "SIP_LOGIN": "anonymous",
            "SIP_PORT": str(self.sip_port),
            "SIP_LISTEN_ADDR": "127.0.0.1",
            "SIP_ACCEPT_FROM": "127.0.0.1",
            "SIP_TCP": "no",
            "SIP_RED": "no",
            "SIP_T38": "no",
            "SIP_SRTP": (
                "require" if getattr(self, "srtp", False) else "no"
            ),
            "SIP_LOG_LEVEL": "4",
            "DMODEM_NVRAM": "none",
            "DMODEM_REC": str(self.work / "audio"),
        })

        env.update(getattr(self, "sip_media", {}))

        if self.mode == "v34-aux":
            env["DSP_V34_AUX"] = "2"

        self.v92_training_environment = v92p.configure(
            getattr(self, "v92_training", "auto"), "caller", env
        )

        env.update(getattr(self, "native_dsp", {}))
        env.update(getattr(self, "native_sip", {}))
        if getattr(self, "console_network", None):
            env.update(self.console_network)

        self.log = (
            self.directory / "caller.log"
        ).open("wb")

        self.transcript = (
            self.directory / "caller-serial.log"
        ).open("w", encoding="utf-8")

        command = [
            str(self.binary),
            "-d9",
            "--nvram", "none",
            "--perm", "0600",
        ]

        if not self.privileged:
            command.extend([
                "--group", "",
                "--nortpriority",
            ])

        # Hardware transports do not register with a SIP account. The console
        # supplies validated native device switches; ordinary calls are unchanged.
        line_args = getattr(self, "console_line_args", ())
        if self.listen and not getattr(self, "console_hardware", False):
            command.append("-L")
        command.extend(line_args)
        if self.voice_command:
            command.extend(["--dsvd-audio", self.voice_command])
        command.append(name)

        print(
            "Caller startup: "
            + (
                "privileged" if self.privileged
                else "unprivileged"
            ),
            flush=True,
        )

        self.process = subprocess.Popen(
            command,
            cwd=str(self.work),
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        if self.privileged:
            wait_device(self.process, device)
        else:
            device = wait_native_pty(
                self.process,
                self.directory / "caller.log",
                name,
            )

        self.device = device

        print(
            f"Caller PTY: {device}",
            flush=True,
        )

        self.port = serial.Serial(
            str(device),
            baudrate=115200,
            timeout=0.1,
            write_timeout=10,
            rtscts=False,
            xonxoff=False,
        )

        self.port.reset_input_buffer()

        return device

    def initialize(self, etc="off"):
        factory = factory_command(etc, "caller")

        if factory:
            at(self.port, "AT", self.transcript)
            at(self.port, factory, self.transcript)

        # SIP can carry either native PCM role.
        # V.90/V.92 use the analogue role explicitly.
        # V.91 remains digital-to-digital.
        for command in (
            "AT",
            "ATE0Q0V1",
            "ATX3",
            self.MODULATION_COMMANDS[self.mode],
            "AT+MS?",
            "ATS0=0",
            f"ATS7={self.handshake}",
        ):
            at(
                self.port,
                command,
                self.transcript,
            )

        enable_reporting(lambda command: at(self.port, command, self.transcript))

        if self.mode == "v34-aux":
            at(self.port, "AT*S1", self.transcript)

        if self.mode in (
            "v22-fast", "v22bis-fast", "b212-fast",
        ):
            at(
                self.port, "ATS49=1",
                self.transcript,
            )

            lines = []

            at(
                self.port, "ATS49?",
                self.transcript,
                lines=lines,
            )

            values = [
                int(line.strip())
                for line in lines
                if line.strip().isdigit()
            ]

            if values != [1]:
                raise RuntimeError(
                    "FastConnect S49 readback mismatch"
                )

            print(
                "[PASS] FastConnect S49=1 verified",
                flush=True,
            )

        if self.mode in ISDN_PROFILES:
            def isdn_command(text):
                lines = []
                at(
                    self.port, text,
                    self.transcript, lines=lines,
                )
                return lines

            self.isdn_profile = configure_isdn(
                self.mode, isdn_command
            )

        if self.mode == "v70":
            at(
                self.port,
                "AT+A8E=1,1,,1+DSVD=1",
                self.transcript,
            )

            for query, expected in (
                ("AT+A8E?", "+A8E:1,1,0,1"),
                ("AT+DSVD?", "+DSVD:1"),
            ):
                lines = []

                at(
                    self.port, query,
                    self.transcript,
                    lines=lines,
                )

                values = [
                    "".join(line.split()).upper()
                    for line in lines
                ]

                if values.count(expected) != 1:
                    raise RuntimeError(
                        "DSVD readback mismatch: " + query
                    )

            print(
                "[PASS] DSVD configuration verified",
                flush=True,
            )

        if self.mode in ("v90", "v92", "x2-symm"):
            role = 1 if self.mode == "x2-symm" else 2
            at(
                self.port, f"ATS117={role}",
                self.transcript,
            )

            lines = []

            at(
                self.port, "ATS117?",
                self.transcript,
                lines=lines,
            )

            values = [
                int(line.strip())
                for line in lines
                if line.strip().isdigit()
            ]

            if values != [role]:
                raise RuntimeError(
                    "PCM role S117 readback mismatch"
                )

            print(
                f"[PASS] PCM role S117={role} verified",
                flush=True,
            )

        if etc != "off":
            def command(text):
                lines = []
                at(
                    self.port, text,
                    self.transcript, lines=lines,
                )
                return lines

            return configure_etc(etc, "caller", command)

    def configure_compression(self, profile, policy="lapm"):
        def command(text):
            lines = []
            at(
                self.port, text,
                self.transcript, lines=lines,
            )
            return lines

        return configure_compression(
            profile, command, policy=policy, role="caller"
        )

    def configure_mnp10(self, profile):
        def command(text):
            lines = []
            at(
                self.port, text,
                self.transcript, lines=lines,
            )
            return lines

        return configure_mnp10(profile, command)

    def configure_native_raw(self):
        """Configure native RAW and verify AT readback."""
        return self.configure_native_ec("raw")

    def configure_native_ec(self, policy):
        """Configure explicit RAW or LAPM with verified readback."""

        if policy not in ("raw", "lapm", "mnp"):
            raise ValueError("Unsupported explicit native policy")

        self.native_ec = policy_fields(policy)

        def command(text):
            lines = []

            at(
                self.port,
                text,
                self.transcript,
                lines=lines,
            )

            return lines

        configure_at(
            command,
            policy,
            self.native_ec,
        )

        return self.native_ec

    def extra_at(self, commands):
        for command in commands:
            at(self.port, command, self.transcript)

    def dial(self, uri):
        lines = []

        connect = at(
            self.port,
            "ATD" + uri,
            self.transcript,
            timeout=self.handshake + 5,
            connect=True,
            lines=lines,
        )

        self.connect_reports = report_lines(lines)

        if self.native_ec is not None:
            observe_lines(
                self.native_ec, lines,
            )

            require_match(self.native_ec)

        if self.mode in ISDN_PROFILES:
            verify_isdn_connect(self.mode, connect)

        return connect

    def hangup(self):
        hangup(self.port, self.transcript)
        self.port = None

    def close(self, result):
        if hasattr(self, "isdn_profile"):
            result["caller_isdn_profile"] = self.isdn_profile

        if self.native_ec is not None:
            result["caller_native_ec"] = dict(
                self.native_ec
            )

        if self.port is not None:
            try:
                self.port.close()
            except Exception as exc:
                result["serial_close_error"] = str(exc)
            finally:
                self.port = None

        try:
            stop_process(self.process)
        except Exception as exc:
            result["caller_stop_error"] = str(exc)

        if self.process is not None:
            result["caller_returncode"] = (
                self.process.returncode
            )

        if self.work is not None:
            try:
                for item in self.work.iterdir():
                    if (
                        item.is_file()
                        and not item.is_symlink()
                    ):
                        shutil.copy2(
                            item,
                            self.directory
                            / ("caller-" + item.name),
                        )

                shutil.rmtree(self.work)
                self.work = None

            except Exception as exc:
                result["runtime_cleanup_error"] = str(exc)
                result["runtime_directory"] = str(self.work)

        for stream in (self.transcript, self.log):
            if stream is not None:
                try:
                    stream.close()
                except Exception as exc:
                    result["caller_stream_error"] = str(exc)
