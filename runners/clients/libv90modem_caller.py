# SPDX-License-Identifier: MIT
"""Direct SIP originator for the libv90modem public API."""

import json
import os
import re
import secrets
import select
import shlex
import socket
import subprocess
import threading
import time

from pathlib import Path

from configuration import ROOT
from compression import LIB_MODES, LIB_PROFILES
from error_control import (
    policy_fields, observe, require_match, LIB_RAW_MODES,
)
from socket_dte import SocketDTE
import library_tuning

from libv90modem import (
    FRAME, PERIOD, silence_for,
    token, parse_sip, header, contact_uri,
    make_response, make_sdp, read_sdp,
    pack_rtp, unpack_rtp,
    exchange_dsp, stop_dsp, DSPStreamEnded,
)


class LibV90Caller:
    """Own the originating DSP, SIP dialog and binary DTE."""

    def __init__(
        self, library, directory, sip_port,
        handshake, data_timeout,
        mode="v34",
    ):
        self.library = Path(library)
        self.directory = Path(directory)
        self.sip_port = sip_port
        self.handshake = handshake
        self.data_timeout = data_timeout

        if mode not in (
            "v21", "b103", "b212", "v22bis", "v22-1200", "v32", "v32bis", "v34", "v90", "v92",
            "v32bis-4800", "v32bis-7200", "v32bis-9600", "v32bis-12000", "v32bis-14400",
            "v32terbo", "vfc", "x2", "k56", "x2-31200", "k56-real", "k56-v2", "k56-60k", "hst-xid", "v23c", "v23-600", "v23-reverse", "v23-reverse-600", "v23-half", "v23-half-600",
        ):
            raise ValueError(
                f"Unsupported libv90modem caller mode: {mode}"
            )

        self.mode = mode
        self.sip_law = "ulaw"
        self.ec_policy = "auto"
        self.compression = "auto"
        self.native_cleardown = False
        self.v23_bytes = 0
        self.native_ec = None

        self.port = None
        self.native_socket = None
        self.process = None
        self.worker = None

        self.hangup_event = threading.Event()
        self.abort_event = threading.Event()

        self.state = {
            "invite_ok": False,
            "ack_sent": False,
            "bye_sent": False,
            "bye_confirmed": False,
            "remote_bye": False,
            "rtp_received": 0,
            "rtp_sent": 0,
            "rtp_invalid": 0,
            "rtp_duplicate": 0,
            "rtp_late": 0,
            "silence_frames": 0,
            "scheduler_overruns": 0,
        }

        self.error = None
        self.bridge = self.directory / "caller-libv90-bridge"

    def event(self, message):
        with (self.directory / "caller-sip.log").open(
            "a", encoding="utf-8"
        ) as log:
            log.write(
                f"{time.monotonic():.3f} {message}\n"
            )

    def start(self):
        repository = self.library.parent.parent

        command = shlex.split(
            os.environ.get("CC", "cc")
        ) + [
            "-O2", "-std=c99", "-Wall", "-Wextra",
            "-I" + str(repository / "include"),
            str(ROOT / "runners/bridges/libv90_bridge.c"),
            str(self.library),
            "-lm", "-o", str(self.bridge),
        ]

        with (self.directory / "caller-build.log").open(
            "wb"
        ) as log:
            subprocess.run(
                command,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=60,
            )

        parent, self.native_socket = socket.socketpair()

        self.port = SocketDTE(parent)

        return "anonymous-unix-socketpair"

    def initialize(self):
        pass

    def configure_compression(self, profile, policy):
        if self.mode not in LIB_MODES or policy != "lapm" or profile not in LIB_PROFILES:
            raise ValueError("Unsupported library compression profile")
        self.compression = profile
        # Native applied evidence is recorded separately after the call.
        return {"requested": profile, "policy": policy}

    def configure_native_ec(self, policy):
        if policy == "raw":
            return self.configure_native_raw()
        if policy != "lapm" or self.mode not in LIB_MODES:
            raise ValueError("Unsupported library link policy")
        self.ec_policy = policy
        self.native_ec = policy_fields(policy)
        return self.native_ec

    def configure_native_raw(self):
        if self.mode not in LIB_RAW_MODES:
            raise ValueError("Native RAW originator requires a legacy V.14 mode")

        self.ec_policy = "raw"
        self.native_ec = policy_fields("raw")
        return self.native_ec

    def dial(self, uri):
        match = re.fullmatch(
            r"sip:[a-zA-Z0-9_-]+@127\.0\.0\.1:(\d+)",
            uri,
        )

        if not match:
            raise ValueError("Direct local SIP URI required")

        remote_port = int(match.group(1))

        if not 1 <= remote_port <= 65535:
            raise ValueError("Invalid SIP destination port")

        self.worker = threading.Thread(
            target=self.run,
            args=(uri, remote_port),
            name="libv90-originator",
            daemon=True,
        )

        self.worker.start()

        deadline = time.monotonic() + self.handshake + 10
        log_path = self.directory / "caller.log"

        while time.monotonic() < deadline:
            if self.error:
                raise RuntimeError(self.error)

            if not self.worker.is_alive():
                raise RuntimeError(
                    "libv90modem caller stopped before DATA"
                )

            if log_path.is_file():
                text = log_path.read_text(errors="replace")

                connect = re.search(
                    r"^CONNECT (.+)$",
                    text, re.MULTILINE,
                )

                if (
                    connect
                    and "MODEMLAB_DTE_READY" in text.splitlines()
                ):
                    if self.native_ec is not None:
                        policy = self.ec_policy
                        markers = (
                            ("MODEMLAB_EC_POLICY raw",
                             "MODEMLAB_V14_RAW_TRANSPORT 1",
                             "MODEMLAB_EC_PROTOCOL raw")
                            if policy == "raw" else
                            ("MODEMLAB_EC_POLICY lapm", "MODEMLAB_EC_PROTOCOL lapm")
                        )

                        evidence = [
                            line for line in markers
                            if line in text.splitlines()
                        ]

                        self.native_ec[
                            "error_control_applied"
                        ] = len(evidence) == len(markers)

                        observe(
                            self.native_ec,
                            policy if len(evidence) == len(markers)
                            else "unknown",
                            evidence,
                        )

                        require_match(self.native_ec)

                    value = "CONNECT " + connect.group(1)
                    print(value, flush=True)
                    return value

            time.sleep(0.05)

        raise RuntimeError("libv90modem CONNECT timeout")

    def run(self, uri, remote_port):
        try:
            self.session(uri, remote_port)

        except Exception as exc:
            self.error = str(exc)
            self.event("ERROR: " + self.error)

        finally:
            try:
                if self.process is not None:
                    stop_dsp(self.process)
            except Exception as exc:
                self.error = str(exc)

            if self.native_socket is not None:
                self.native_socket.close()
                self.native_socket = None

    def session(self, uri, remote_port):
        remote = ("127.0.0.1", remote_port)
        law = self.sip_law

        with socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        ) as sip, socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        ) as media:

            sip.bind(("127.0.0.1", self.sip_port))
            media.bind(("127.0.0.1", 0))

            sip.setblocking(False)
            media.setblocking(False)

            cid = token() + "@modemlab"
            local_uri = (
                f"sip:libv90-caller@127.0.0.1:{self.sip_port}"
            )

            from_value = f"<{local_uri}>;tag={token()}"
            to_value = f"<{uri}>"
            target = uri

            def request(method, cseq, destination, body=""):
                lines = [
                    f"{method} {destination} SIP/2.0",
                    "Via: SIP/2.0/UDP "
                    f"127.0.0.1:{self.sip_port};"
                    f"branch=z9hG4bK{token()};rport",
                    f"From: {from_value}",
                    f"To: {to_value}",
                    f"Call-ID: {cid}",
                    f"CSeq: {cseq} {method}",
                    f"Contact: <{local_uri}>",
                    "Max-Forwards: 70",
                ]

                if body:
                    lines.append(
                        "Content-Type: application/sdp"
                    )

                lines.append(
                    f"Content-Length: {len(body.encode())}"
                )

                return (
                    "\r\n".join(lines)
                    + "\r\n\r\n" + body
                ).encode()

            def receive_sip():
                packet, sender = sip.recvfrom(65535)

                if sender != remote:
                    return None

                status, headers, body = parse_sip(packet)

                if header(headers, "call-id") != cid:
                    return None

                return status, headers, body

            # INVITE transaction: retransmit the same request.
            invite = request(
                "INVITE", 1, uri,
                make_sdp(
                    "127.0.0.1",
                    media.getsockname()[1], law,
                ),
            )

            invite_deadline = time.monotonic() + 20
            next_send = 0.0
            retry = 0.5
            provisional = False
            ack = None
            rtp_peer = None

            self.event("INVITE " + uri)

            while time.monotonic() < invite_deadline:
                if self.abort_event.is_set():
                    raise RuntimeError("Call aborted during SIP setup")

                now = time.monotonic()

                if not provisional and now >= next_send:
                    sip.sendto(invite, remote)
                    next_send = now + retry
                    retry = min(4.0, retry * 2)

                readable, _, _ = select.select(
                    [sip], [], [], 0.1
                )

                if not readable:
                    continue

                response = receive_sip()

                if response is None:
                    continue

                status, headers, body = response

                if header(headers, "cseq") != "1 INVITE":
                    continue

                self.event(status)

                if status.startswith("SIP/2.0 1"):
                    provisional = True
                    continue

                if not status.startswith("SIP/2.0 200"):
                    raise RuntimeError(
                        "SIP INVITE rejected: " + status
                    )

                to_value = header(headers, "to")

                if ";tag=" not in to_value:
                    raise RuntimeError("Missing SIP dialog tag")

                target = (
                    contact_uri(header(headers, "contact"))
                    or uri
                )

                rtp_peer = read_sdp(body, remote[0], law)
                self.state["negotiated_law"] = law

                self.state["invite_ok"] = True

                ack = request("ACK", 1, target)
                sip.sendto(ack, remote)

                self.state["ack_sent"] = True
                self.event("ACK sent")

                break

            if ack is None:
                raise RuntimeError("SIP INVITE timeout")

            def handle_sip():
                response = receive_sip()

                if response is None:
                    return None

                status, headers, body = response
                cseq = header(headers, "cseq")

                if (
                    status.startswith("SIP/2.0 200")
                    and cseq == "1 INVITE"
                ):
                    sip.sendto(ack, remote)

                elif status.startswith("BYE "):
                    sip.sendto(
                        make_response(headers, "200 OK", None),
                        remote,
                    )

                    self.state["remote_bye"] = True
                    self.event("Remote BYE acknowledged")

                return status, cseq

            try:
                # Start the calling DSP only after SIP answer.
                fd = self.native_socket.fileno()

                command = [
                    str(self.bridge),
                    self.mode, self.ec_policy,
                    "--originate", str(fd),
                ]

                (self.directory / "caller-command.json").write_text(
                    json.dumps(command, indent=2) + "\n"
                )

                with (
                    (self.directory / "caller.log").open("wb") as log,
                    (self.directory / f"caller-rx.{law}").open("wb") as rx_log,
                    (self.directory / f"caller-tx.{law}").open("wb") as tx_log,
                ):
                    self.process = subprocess.Popen(
                        command,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=log,
                        bufsize=0,
                        env=dict(os.environ, MODEMLAB_LIB_COMPRESSION=self.compression,
                                 MODEMLAB_LIB_RECOVERY="off",
                                 MODEMLAB_LIB_OPTIONS=format(getattr(self, "library_option_mask", 0), "x"),
                                 MODEMLAB_V23_BYTES=str(self.v23_bytes),
                                 MODEMLAB_LIB_G711=law,
                                 MODEMLAB_LIB_SPEC_RX=str((self.directory / "caller-rx.v9sp").resolve()),
                                 MODEMLAB_LIB_SPEC_TX=str((self.directory / "caller-tx.v9sp").resolve()),
                                 MODEMLAB_LIB_CLEARDOWN="1" if self.native_cleardown else "0",
                                 **library_tuning.environment(getattr(self, "library_tuning", {}))),
                        pass_fds=(fd,),
                        start_new_session=True,
                    )

                    self.native_socket.close()
                    self.native_socket = None

                    frames = {}
                    rx_ssrc = None
                    first_ts = None
                    first_rx_at = None
                    expected_ts = None

                    sequence = secrets.randbits(16)
                    timestamp = secrets.randbits(32)
                    ssrc = secrets.randbits(32)

                    next_tick = time.monotonic()
                    deadline = (
                        next_tick + self.handshake
                        + self.data_timeout + 30
                    )

                    hangup_at = None
                    native_ended = False

                    while time.monotonic() < deadline:

                        if self.abort_event.is_set():
                            raise RuntimeError("Caller aborted")

                        if self.hangup_event.is_set():
                            if hangup_at is None:
                                hangup_at = time.monotonic()

                                if self.native_cleardown:
                                    # Half-close DATA only after the roundtrip succeeds.
                                    # DSP interprets EOF as a release request in this mode.
                                    self.port.connection.shutdown(socket.SHUT_WR)

                            elapsed = time.monotonic() - hangup_at
                            if self.native_cleardown:
                                if native_ended and self.state["remote_bye"]:
                                    break
                                if elapsed >= 12:
                                    raise RuntimeError("Native cleardown timeout")
                            elif elapsed >= 0.4:
                                break

                        if self.process.poll() is not None:
                            if not (self.native_cleardown and hangup_at is not None
                                    and self.process.returncode == 0):
                                raise RuntimeError(
                                    "Originating DSP stopped prematurely: "
                                    + str(self.process.returncode)
                                )
                            native_ended = True

                        now = time.monotonic()

                        readable, _, _ = select.select(
                            [sip, media], [], [],
                            min(
                                0.01,
                                max(0.0, next_tick - now),
                            ),
                        )

                        if sip in readable:
                            handle_sip()

                            if self.state["remote_bye"] and not (self.native_cleardown and hangup_at is not None):
                                raise RuntimeError(
                                    "Remote BYE before local release"
                                )

                        if media in readable:
                            for _ in range(64):
                                try:
                                    packet, sender = media.recvfrom(
                                        65535
                                    )
                                except BlockingIOError:
                                    break

                                if sender != rtp_peer:
                                    continue

                                decoded = unpack_rtp(packet, law)

                                if decoded is None:
                                    self.state["rtp_invalid"] += 1
                                    continue

                                _, ts, incoming_ssrc, data = decoded

                                if rx_ssrc is None:
                                    rx_ssrc = incoming_ssrc
                                    first_ts = ts
                                    first_rx_at = time.monotonic()

                                if incoming_ssrc != rx_ssrc:
                                    self.state["rtp_invalid"] += 1
                                    continue

                                self.state["rtp_received"] += 1

                                if expected_ts is not None:
                                    delta = (
                                        ts - expected_ts
                                    ) & 0xffffffff

                                    if delta >= 0x80000000:
                                        self.state["rtp_late"] += 1
                                        continue

                                    if delta > FRAME * 100:
                                        self.state["rtp_invalid"] += 1
                                        continue

                                if ts in frames:
                                    self.state["rtp_duplicate"] += 1
                                    continue

                                if len(frames) < 100:
                                    frames[ts] = data

                        now = time.monotonic()

                        if now < next_tick:
                            continue

                        if now - next_tick > 0.040:
                            self.state["scheduler_overruns"] += 1
                            next_tick = now

                        next_tick += PERIOD

                        if (
                            expected_ts is None
                            and first_rx_at is not None
                            and now - first_rx_at >= 0.060
                        ):
                            expected_ts = first_ts

                        data = None

                        if expected_ts is not None:
                            data = frames.pop(
                                expected_ts, None
                            )

                            expected_ts = (
                                expected_ts + FRAME
                            ) & 0xffffffff

                        if data is None:
                            data = silence_for(law)
                            self.state["silence_frames"] += 1

                        if native_ended:
                            output = silence_for(law)
                        else:
                            try:
                                output = exchange_dsp(self.process, data)
                            except (DSPStreamEnded, BrokenPipeError):
                                if not (self.native_cleardown and hangup_at is not None
                                        and self.process.wait(timeout=2) == 0):
                                    raise
                                native_ended = True
                                output = silence_for(law)

                        media.sendto(
                            pack_rtp(
                                output, sequence,
                                timestamp, ssrc, law,
                            ),
                            rtp_peer,
                        )

                        sequence = (sequence + 1) & 0xffff
                        timestamp = (
                            timestamp + FRAME
                        ) & 0xffffffff

                        self.state["rtp_sent"] += 1

                        rx_log.write(data)
                        tx_log.write(output)

                    else:
                        raise RuntimeError("Caller runtime timeout")

            finally:
                # Release the established SIP dialog on both
                # successful calls and failed DSP attempts.
                if not self.state["remote_bye"]:
                    bye = request("BYE", 2, target)
                    bye_deadline = time.monotonic() + 4
                    retry_at = 0.0

                    while time.monotonic() < bye_deadline:
                        now = time.monotonic()

                        if now >= retry_at:
                            sip.sendto(bye, remote)
                            self.state["bye_sent"] = True
                            retry_at = now + 0.5

                        readable, _, _ = select.select(
                            [sip], [], [], 0.1
                        )

                        if not readable:
                            continue

                        response = handle_sip()

                        if response is None:
                            continue

                        status, cseq = response

                        if (
                            status.startswith("SIP/2.0 200")
                            and cseq == "2 BYE"
                        ):
                            self.state["bye_confirmed"] = True
                            self.event("BYE -> 200 OK")
                            break

    def hangup(self):
        if self.worker is None or not self.worker.is_alive():
            raise RuntimeError("Caller is not active")

        self.hangup_event.set()
        print("[INFO] Native cleardown requested" if self.native_cleardown
              else "[INFO] SIP hangup requested", flush=True)

    def close(self, result):
        if not self.hangup_event.is_set():
            self.abort_event.set()

        if self.worker is not None:
            self.worker.join(timeout=12)

            if self.worker.is_alive():
                self.abort_event.set()

                if (
                    self.process is not None
                    and self.process.poll() is None
                ):
                    self.process.kill()

                self.worker.join(timeout=5)

                result["caller_shutdown_error"] = (
                    "Caller worker shutdown timeout"
                )

        if self.process is not None:
            result["caller_returncode"] = self.process.poll()

        result["caller_sip"] = dict(self.state)
        result["caller_sip_hangup_requested"] = (
            self.hangup_event.is_set()
        )

        result["caller_sip_bye_confirmed"] = (
            self.state["bye_confirmed"]
        )

        result["caller_natural_shutdown"] = bool(
            self.worker is not None
            and not self.worker.is_alive()
            and self.process is not None
            and self.process.returncode == 0
            and not self.error
        )

        if self.error:
            result["caller_session_error"] = self.error

        log = self.directory / "caller.log"

        if log.exists():
            matches = re.findall(
                r"^STATS rx=(\d+) tx=(\d+)$",
                log.read_text(errors="replace"),
                re.MULTILINE,
            )

            if matches:
                rx, tx = matches[-1]

                result["caller_dsp_stats"] = {
                    "rx_bytes": int(rx),
                    "tx_bytes": int(tx),
                }
            else:
                result["caller_stats_error"] = (
                    "Final DSP counters unavailable"
                )

        for resource in (self.port, self.native_socket):
            if resource is not None:
                try:
                    resource.close()
                except Exception as exc:
                    result["caller_close_error"] = str(exc)

        if self.bridge.exists():
            self.bridge.unlink()
