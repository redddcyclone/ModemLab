"""Single-call SIP/G.711 laboratory adapter for libv90modem."""

import argparse
import json
import os
import re
import secrets
import select
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "common"),
)

from configuration import ROOT, load_config, project_path
from compression import add_compression_option, validate_compression, observe_library_compression
import library_recovery
import library_options
import sip_audio
import library_pcm
from error_control import (
    add_option, select_policy, policy_fields,
    observe, validate_server_policy,
)
from lab_cli import new_bundle, archive_bundle
import ppp_server
import dte_service
import native_controls
import library_tuning
import v92_profiles as v92p
from packet_capture import PacketCapture
from live_log import LiveLog, live_log_enabled


MODES = (
    "v90", "v92", "v34", "v32bis",
    "v22bis", "v22-1200", "v32", "v21", "b103", "b212",
    "v32bis-4800", "v32bis-7200", "v32bis-9600", "v32bis-12000", "v32bis-14400",
    "x2", "k56", "x2-31200", "k56-real", "k56-v2", "k56-60k", "hst", "hst-xid",
    "v32terbo", "vfc", "v23c", "v23-600", "v23-reverse", "v23-reverse-600", "v23-half", "v23-half-600",
)

FRAME = 160
PERIOD = 0.020
SILENCE = b"\xff" * FRAME
G711_PAYLOAD = {"ulaw": 0, "alaw": 8}


def silence_for(law):
    return {"ulaw": SILENCE, "alaw": b"\xd5" * FRAME}[law]


def token():
    return uuid.uuid4().hex


def parse_sip(packet):
    raw = packet.decode("utf-8", errors="replace")
    head, _, body = raw.partition("\r\n\r\n")
    lines = head.split("\r\n")

    headers = {}

    aliases = {
        "v": "via",
        "f": "from",
        "t": "to",
        "i": "call-id",
        "m": "contact",
        "l": "content-length",
        "c": "content-type",
    }

    for line in lines[1:]:
        key, sep, value = line.partition(":")
        if not sep:
            continue

        key = key.strip().lower()
        key = aliases.get(key, key)

        headers.setdefault(key, []).append(value.strip())

    return lines[0], headers, body


def header(headers, name):
    return headers.get(name, [""])[0]


def contact_uri(value):
    match = re.search(r"<(sip:[^>]+)>", value)
    if match:
        return match.group(1)

    match = re.search(r"sip:[^\s,>]+", value)
    if match:
        return match.group(0)

    return None


def make_response(headers, status, tag, contact=None, body=""):
    to = header(headers, "to")

    if tag and ";tag=" not in to:
        to += f";tag={tag}"

    lines = [f"SIP/2.0 {status}"]

    lines.extend(
        f"Via: {value}"
        for value in headers.get("via", [])
    )

    lines.extend([
        f"From: {header(headers, 'from')}",
        f"To: {to}",
        f"Call-ID: {header(headers, 'call-id')}",
        f"CSeq: {header(headers, 'cseq')}",
        "Server: ModemLab",
    ])

    if contact:
        lines.append(f"Contact: <{contact}>")

    if body:
        lines.append("Content-Type: application/sdp")

    lines.append(
        f"Content-Length: {len(body.encode('utf-8'))}"
    )

    return ("\r\n".join(lines) + "\r\n\r\n" + body).encode()


def read_sdp(body, peer_ip, law="ulaw"):
    audio = re.search(
        r"^m=audio\s+(\d+)\s+RTP/AVP\s+([^\r\n]+)",
        body, re.MULTILINE,
    )

    address = re.search(
        r"^c=IN IP4\s+([^\s\r\n]+)",
        body, re.MULTILINE,
    )

    if not audio or not address:
        raise ValueError("Unsupported SDP")

    pt = G711_PAYLOAD[law]
    codec = sip_audio.LAWS[law]
    if str(pt) not in audio.group(2).split():
        raise ValueError(f"{codec} not offered")
    mappings = re.findall(rf"^a=rtpmap:{pt}\s+([^\r\n]+)", body, re.M | re.I)
    if any(value.strip().upper() != f"{codec}/8000" for value in mappings):
        raise ValueError("Conflicting static RTP payload mapping")

    ip = socket.gethostbyname(address.group(1))

    if ip != peer_ip:
        raise ValueError(
            "Separate SIP and RTP hosts are not supported"
        )

    port = int(audio.group(1))

    if not 1 <= port <= 65535:
        raise ValueError("Invalid RTP port")

    return ip, port


def make_sdp(ip, port, law="ulaw"):
    pt = G711_PAYLOAD[law]
    sid = secrets.randbelow(2**31)

    return "\r\n".join([
        "v=0",
        f"o=modemlab {sid} {sid} IN IP4 {ip}",
        "s=ModemLab",
        f"c=IN IP4 {ip}",
        "t=0 0",
        f"m=audio {port} RTP/AVP {pt}",
        f"a=rtpmap:{pt} {sip_audio.LAWS[law]}/8000",
        "a=ptime:20",
        "a=sendrecv",
        "",
    ])


def pack_rtp(payload, seq, timestamp, ssrc, law="ulaw"):
    return struct.pack(
        "!BBHII",
        0x80, G711_PAYLOAD[law],
        seq & 0xffff,
        timestamp & 0xffffffff,
        ssrc,
    ) + payload


def unpack_rtp(packet, law="ulaw"):
    if len(packet) < 12:
        return None

    a, b, seq, ts, ssrc = struct.unpack(
        "!BBHII", packet[:12]
    )

    if a >> 6 != 2 or (b & 127) != G711_PAYLOAD[law]:
        return None

    offset = 12 + (a & 15) * 4

    if a & 16:
        if len(packet) < offset + 4:
            return None

        words = struct.unpack(
            "!H", packet[offset + 2:offset + 4]
        )[0]

        offset += 4 + words * 4

    end = len(packet)

    if a & 32:
        padding = packet[-1]
        if not padding:
            return None
        end -= padding

    if offset >= end:
        return None

    payload = packet[offset:end]

    if len(payload) != FRAME:
        return None

    return seq, ts, ssrc, payload


class DSPStreamEnded(RuntimeError):
    """DSP output stream reached EOF."""


def confirm_remote_cleardown(process, log_path):
    try:
        status = process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        raise RuntimeError("DSP stream ended without process exit")

    if status != 0:
        raise RuntimeError(f"DSP exited with status {status}")

    text = log_path.read_text(errors="replace")

    if not re.search(
        r"^NO CARRIER reason=3$", text, re.MULTILINE
    ):
        raise RuntimeError(
            "DSP ended without confirmed remote cleardown"
        )

    if not re.search(
        r"^STATS rx=[0-9]+ tx=[0-9]+$", text, re.MULTILINE
    ):
        raise RuntimeError("DSP final statistics missing")

    return 3


def exchange_dsp(process, payload):
    process.stdin.write(payload)
    process.stdin.flush()

    output = bytearray()
    deadline = time.monotonic() + 2

    while len(output) < FRAME:
        remaining = deadline - time.monotonic()

        if remaining <= 0:
            raise RuntimeError("DSP output timeout")

        ready, _, _ = select.select(
            [process.stdout], [], [], remaining
        )

        if not ready:
            raise RuntimeError("DSP output timeout")

        data = os.read(
            process.stdout.fileno(),
            FRAME - len(output),
        )

        if not data:
            raise DSPStreamEnded("DSP ended")

        output.extend(data)

    return bytes(output)


def stop_dsp(process):
    if process is None:
        return

    try:
        process.stdin.close()
    except (OSError, BrokenPipeError):
        pass

    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.terminate()

        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    process.stdout.close()


def synthetic_caller(server_port, result, law="ulaw"):
    """Exercise SIP and RTP without a PBX or physical modem."""

    try:
        with socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        ) as sip, socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        ) as media:

            sip.bind(("127.0.0.1", 0))
            media.bind(("127.0.0.1", 0))
            sip.settimeout(3)
            media.setblocking(False)

            local_port = sip.getsockname()[1]
            server = ("127.0.0.1", server_port)

            uri = f"sip:libv90modem@127.0.0.1:{server_port}"
            caller = f"sip:smoke@127.0.0.1:{local_port}"

            cid = token() + "@modemlab"
            from_value = f"<{caller}>;tag={token()}"
            to_value = f"<{uri}>"

            def request(method, cseq, body=""):
                branch = "z9hG4bK" + token()

                lines = [
                    f"{method} {uri} SIP/2.0",
                    f"Via: SIP/2.0/UDP 127.0.0.1:{local_port};branch={branch}",
                    f"From: {from_value}",
                    f"To: {to_value}",
                    f"Call-ID: {cid}",
                    f"CSeq: {cseq} {method}",
                    f"Contact: <{caller}>",
                    "Max-Forwards: 70",
                ]

                if body:
                    lines.append(
                        "Content-Type: application/sdp"
                    )

                lines.append(
                    f"Content-Length: {len(body.encode())}"
                )

                sip.sendto(
                    (
                        "\r\n".join(lines)
                        + "\r\n\r\n" + body
                    ).encode(),
                    server,
                )

            request(
                "INVITE", 1,
                make_sdp(
                    "127.0.0.1",
                    media.getsockname()[1], law,
                ),
            )

            while True:
                packet, _ = sip.recvfrom(65535)
                status, headers, body = parse_sip(packet)

                if status.startswith("SIP/2.0 200"):
                    to_value = header(headers, "to")
                    remote = read_sdp(body, "127.0.0.1", law)
                    break

                if not status.startswith("SIP/2.0 1"):
                    raise RuntimeError(status)

            result["invite_ok"] = True
            request("ACK", 1)

            received = 0
            ssrc = secrets.randbits(32)
            next_tick = time.monotonic()

            for index in range(35):
                media.sendto(
                    pack_rtp(
                        silence_for(law),
                        index,
                        index * FRAME,
                        ssrc, law,
                    ),
                    remote,
                )

                next_tick += PERIOD

                while time.monotonic() < next_tick:
                    ready, _, _ = select.select(
                        [media], [], [],
                        max(
                            0,
                            next_tick - time.monotonic(),
                        ),
                    )

                    if not ready:
                        break

                    packet, _ = media.recvfrom(65535)

                    if unpack_rtp(packet, law):
                        received += 1

            result["rtp_received"] = received

            request("BYE", 2)

            while True:
                packet, _ = sip.recvfrom(65535)
                status, headers, _ = parse_sip(packet)

                if header(headers, "cseq") == "2 BYE":
                    result["bye_ok"] = status.startswith(
                        "SIP/2.0 200"
                    )
                    break

            result["success"] = (
                result["invite_ok"]
                and result["bye_ok"]
                and received >= 10
            )

    except Exception as exc:
        result["error"] = str(exc)
        result["success"] = False


def run(args):
    config = load_config()
    law = getattr(args, "sip_law", None) or "ulaw"
    if law not in G711_PAYLOAD:
        raise ValueError("Unsupported G.711 law")

    args.error_control = validate_server_policy(
        "libv90modem",
        select_policy(config, args.error_control),
        args.mode,
    )

    compression = getattr(args, "compression", "auto")
    validate_compression(compression, "libv90modem", "libv90modem", args.mode, args.error_control)
    if compression != "auto" and args.smoke:
        raise ValueError("Explicit compression requires a data call")

    strict_pair = bool(config["servers"]["libv90modem"].get("direct_sip", False))
    requested_options = getattr(args, "library_option", [])
    tuning = library_tuning.settings(getattr(args, "library_answer", []), "libv90modem", args.mode, "answerer", args.error_control, compression)
    options = (library_options.validate(requested_options, "libv90modem", "libv90modem", args.mode)
               if strict_pair else native_controls.answer_options(requested_options, args.mode))
    if options and args.smoke:
        raise ValueError("Native library options require a data call")
    training = v92p.answer_training("libv90modem", args.mode, getattr(args, "v92_answer_training", "auto"))
    if training != "auto" and (args.smoke or options):
        raise ValueError("Explicit answerer training requires a data call without --library-option")
    option_mask = library_options.mask(options, "answerer")
    if training == "full":
        option_mask |= library_options.mask(["no-qc"], "answerer")
    recovery = library_recovery.validate(getattr(args, "library_recovery", "off"),
        "libv90modem", "libv90modem", args.mode, args.error_control)
    if recovery != "off" and args.smoke:
        raise ValueError("Recovery requires a data call")
    v23_bytes = 0
    if args.mode in ("v23-half", "v23-half-600"):
        from v23_half import validate_burst
        v23_bytes = validate_burst(config.get("testing", {}).get("v23_half_bytes", 0))
        if args.smoke:
            raise ValueError("V.23 half duplex requires a bounded binary peer")
    server = config["servers"]["libv90modem"]

    if args.mode in library_pcm.PROFILES:
        library_pcm.validate(args.mode, law, args.error_control)
        if args.smoke or not server.get("direct_sip") or server.get("listen_address") != "127.0.0.1" or server.get("accept_from") != "127.0.0.1":
            raise ValueError("Experimental PCM profiles require a direct localhost library self-pair")

    repository = project_path(server["repository"])
    library = repository / "build/libv90modem.a"
    source = ROOT / "runners/bridges/libv90_bridge.c"

    if not library.is_file():
        raise RuntimeError(
            "Library not built; run ./lab build libv90modem"
        )

    directory = new_bundle(
        config, f"libv90modem-{args.mode}"
    )

    packet_capture = PacketCapture(
        config,
        directory,
        server="libv90modem",
        smoke=args.smoke,
        loopback=args.smoke,
    )

    result = {
        "server": "libv90modem",
        **policy_fields(args.error_control),
        "mode_requested": args.mode,
        "v92_answer_training_requested": training,
        "v92_answerer_option_mask": option_mask,
        "library_tuning": tuning,
        "compression_requested": compression,
        "library_recovery_requested": recovery,
        "extension": server["extension"],
        "smoke_test": args.smoke,
        "sip_socket_observed": False,
        "invite_received": False,
        "ack_received": False,
        "bye_received": False,
        "rtp_received": 0,
        "rtp_sent": 0,
        "rtp_invalid": 0,
        "rtp_duplicate": 0,
        "rtp_late": 0,
        "silence_frames": 0,
        "scheduler_overruns": 0,
        "connected": False,
        "success": False,
    }

    process = None
    ppp = dte_service.session(args, directory) if dte_service.enabled(args) else None
    ppp_reason = "carrier_lost"
    sip = None
    media = None
    worker = None
    peer = None
    peer_headers = None
    tag = token()
    established = False
    remote_bye = False
    smoke = {}
    log = None
    rx_log = None
    tx_log = None

    started = time.monotonic()

    live = LiveLog(
        directory / "server.log",
        enabled=live_log_enabled(default=not args.smoke),
    )

    live.start()

    def event(message):
        text = (
            f"[{time.monotonic() - started:8.3f}] "
            f"{message}"
        )

        print(text, flush=True)

        with (directory / "sip.log").open(
            "a", encoding="utf-8"
        ) as stream:
            stream.write(text + "\n")

    try:
        packet_capture.start()

        result["revision"] = subprocess.check_output(
            [
                "git", "-C", str(repository),
                "rev-parse", "HEAD",
            ],
            text=True,
        ).strip()

        with tempfile.TemporaryDirectory(
            prefix="modemlab-libv90-"
        ) as temporary:

            bridge = Path(temporary) / "bridge"

            compiler = shlex.split(
                os.environ.get("CC", "cc")
            )

            command = compiler + [
                "-O2", "-std=c99",
                "-Wall", "-Wextra",
                "-I" + str(repository / "include"),
                str(source),
                str(library),
                "-lm",
                "-o", str(bridge),
            ]

            with (directory / "build.log").open("wb") as f:
                subprocess.run(
                    command,
                    stdout=f,
                    stderr=subprocess.STDOUT,
                    check=True,
                )

            bind_ip = socket.gethostbyname(
                "127.0.0.1" if args.smoke
                else server.get(
                    "listen_address", "127.0.0.1"
                )
            )

            if bind_ip == "0.0.0.0":
                raise ValueError(
                    "Configure a specific listen_address"
                )

            allowed_ip = socket.gethostbyname(
                "127.0.0.1" if args.smoke
                else server.get(
                    "accept_from",
                    config["asterisk"]["host"],
                )
            )

            sip = socket.socket(
                socket.AF_INET, socket.SOCK_DGRAM
            )

            media = socket.socket(
                socket.AF_INET, socket.SOCK_DGRAM
            )

            sip.bind((
                bind_ip,
                0 if args.smoke else int(server["sip_port"]),
            ))

            media.bind((
                bind_ip,
                0 if args.smoke
                else int(server.get("rtp_port", 0)),
            ))

            sip.setblocking(False)
            media.setblocking(False)

            sip_port = sip.getsockname()[1]
            media_port = media.getsockname()[1]

            contact = (
                f"sip:libv90modem@{bind_ip}:{sip_port}"
            )

            result["sip_port"] = sip_port
            result["rtp_port"] = media_port
            result["sip_socket_observed"] = True

            log = (directory / "server.log").open("wb")

            if config.get("capture", {}).get("audio", True):
                rx_log = (directory / f"rx.{law}").open("wb")
                tx_log = (directory / f"tx.{law}").open("wb")

            event(f"libv90modem mode={args.mode}")
            event(f"SIP {bind_ip}:{sip_port}")
            event(f"RTP {bind_ip}:{media_port} {sip_audio.LAWS[law]}")
            event(f"Accepting calls from {allowed_ip}")

            if args.smoke:
                worker = threading.Thread(
                    target=synthetic_caller,
                    args=(sip_port, smoke, law),
                    daemon=True,
                )
                worker.start()

            else:
                event(
                    "Waiting on extension "
                    + str(server["extension"])
                )

            deadline = time.monotonic() + (
                8 if args.smoke else args.seconds
            )

            answer = None
            answer_at = None
            retransmit = None
            retry_delay = 0.5

            rtp_peer = None
            frames = {}
            expected_ts = None
            first_ts = None
            first_rx_at = None
            rx_ssrc = None

            sequence = secrets.randbits(16)
            timestamp = secrets.randbits(32)
            ssrc = secrets.randbits(32)

            next_tick = None
            connect_at = None

            jitter_ms = int(
                server.get("jitter_ms", 60)
            )

            if not 20 <= jitter_ms <= 500:
                raise ValueError(
                    "jitter_ms must be between 20 and 500"
                )

            while time.monotonic() < deadline:
                now = time.monotonic()
                if ppp and ppp.poll():
                    ppp_reason = "pppd_exited"
                    break

                if answer and not established:
                    if now - answer_at > 32:
                        raise RuntimeError("SIP ACK timeout")

                    if now >= retransmit:
                        sip.sendto(answer, peer)

                        retry_delay = min(
                            retry_delay * 2, 4
                        )

                        retransmit = now + retry_delay

                timeout = 0.01

                if next_tick is not None:
                    timeout = min(
                        timeout,
                        max(0, next_tick - now),
                    )

                readable, _, _ = select.select(
                    [sip, media], [], [], timeout
                )

                if sip in readable:
                    packet, sender = sip.recvfrom(65535)

                    if sender[0] != allowed_ip:
                        continue

                    request, headers, body = parse_sip(packet)
                    method = request.split(" ", 1)[0]

                    same_call = (
                        peer_headers is not None
                        and sender == peer
                        and header(headers, "call-id")
                        == header(peer_headers, "call-id")
                    )

                    if method == "INVITE":
                        if same_call and not established:
                            sip.sendto(answer, peer)
                            continue

                        if peer is not None:
                            sip.sendto(
                                make_response(
                                    headers,
                                    "486 Busy Here"
                                    if not same_call
                                    else "488 Not Acceptable Here",
                                    tag,
                                ),
                                sender,
                            )
                            continue

                        try:
                            rtp_peer = read_sdp(
                                body, sender[0], law
                            )

                        except ValueError as exc:
                            event(f"Rejected SDP: {exc}")

                            sip.sendto(
                                make_response(
                                    headers,
                                    "488 Not Acceptable Here",
                                    tag,
                                ),
                                sender,
                            )
                            continue

                        peer = sender
                        peer_headers = headers

                        result["invite_received"] = True
                        result["negotiated_law"] = law

                        answer = make_response(
                            headers, "200 OK", tag,
                            contact=contact,
                            body=make_sdp(
                                bind_ip, media_port, law
                            ),
                        )

                        sip.sendto(answer, peer)

                        answer_at = time.monotonic()
                        retransmit = answer_at + 0.5

                        event("INVITE -> 200 OK")

                    elif method == "ACK" and same_call:
                        if not established:
                            established = True
                            result["ack_received"] = True

                            command = [str(bridge), args.mode, args.error_control]
                            pass_fds = ()
                            if ppp:
                                fd = ppp.socket_pair()
                                command += ["--answer-dte", str(fd)]
                                pass_fds = (fd,)
                            process = subprocess.Popen(
                                command,
                                pass_fds=pass_fds,
                                env=dict(os.environ, MODEMLAB_LIB_COMPRESSION=compression,
                                         MODEMLAB_LIB_RECOVERY=recovery,
                                         MODEMLAB_LIB_OPTIONS=format(option_mask,"x"),
                                         MODEMLAB_V23_BYTES=str(v23_bytes),
                                         MODEMLAB_LIB_G711=law,
                                         MODEMLAB_LIB_SPEC_RX=str((directory / "server-rx.v9sp").resolve()),
                                         MODEMLAB_LIB_SPEC_TX=str((directory / "server-tx.v9sp").resolve()),
                                         **library_tuning.environment(tuning)),
                                stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,
                                stderr=log,
                                bufsize=0,
                            )

                            if ppp:
                                ppp.close_child()
                            next_tick = (
                                time.monotonic() + PERIOD
                            )

                            event("ACK received; DSP started")

                    elif method == "BYE" and same_call:
                        sip.sendto(
                            make_response(
                                headers, "200 OK", tag
                            ),
                            sender,
                        )

                        result["bye_received"] = True
                        remote_bye = True

                        event("BYE -> 200 OK")
                        break

                    elif method == "OPTIONS":
                        sip.sendto(
                            make_response(
                                headers, "200 OK", tag,
                                contact=contact,
                            ),
                            sender,
                        )

                    elif method in ("CANCEL", "BYE"):
                        sip.sendto(
                            make_response(
                                headers,
                                "481 Call Does Not Exist",
                                tag,
                            ),
                            sender,
                        )

                    elif method not in ("ACK", "SIP/2.0"):
                        sip.sendto(
                            make_response(
                                headers,
                                "501 Not Implemented",
                                tag,
                            ),
                            sender,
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
                            result["rtp_invalid"] += 1
                            continue

                        _, ts, incoming_ssrc, payload = decoded

                        if rx_ssrc is None:
                            rx_ssrc = incoming_ssrc
                            first_ts = ts
                            first_rx_at = time.monotonic()

                        if incoming_ssrc != rx_ssrc:
                            result["rtp_invalid"] += 1
                            continue

                        result["rtp_received"] += 1

                        if expected_ts is not None:
                            delta = (
                                ts - expected_ts
                            ) & 0xffffffff

                            if delta >= 0x80000000:
                                result["rtp_late"] += 1
                                continue

                            if delta > FRAME * 100:
                                result["rtp_invalid"] += 1
                                continue

                        if ts in frames:
                            result["rtp_duplicate"] += 1
                            continue

                        if len(frames) < 100:
                            frames[ts] = payload

                now = time.monotonic()

                if process is None or now < next_tick:
                    continue

                if process.poll() is not None:
                    result["dsp_end_reason"] = confirm_remote_cleardown(
                        process, directory / "server.log"
                    )
                    event("DSP remote cleardown confirmed")
                    break

                if now - next_tick > 0.040:
                    result["scheduler_overruns"] += 1
                    next_tick = now

                next_tick += PERIOD

                if (
                    expected_ts is None
                    and first_rx_at is not None
                    and now - first_rx_at >= jitter_ms / 1000
                ):
                    expected_ts = first_ts

                payload = None

                if expected_ts is not None:
                    payload = frames.pop(
                        expected_ts, None
                    )

                    expected_ts = (
                        expected_ts + FRAME
                    ) & 0xffffffff

                if payload is None:
                    payload = silence_for(law)
                    result["silence_frames"] += 1

                try:
                    tx = exchange_dsp(process, payload)

                except (DSPStreamEnded, BrokenPipeError):
                    result["dsp_end_reason"] = confirm_remote_cleardown(
                        process, directory / "server.log"
                    )
                    event("DSP remote cleardown confirmed")
                    break

                media.sendto(
                    pack_rtp(
                        tx, sequence, timestamp, ssrc, law
                    ),
                    rtp_peer,
                )

                sequence = (sequence + 1) & 0xffff
                timestamp = (
                    timestamp + FRAME
                ) & 0xffffffff

                result["rtp_sent"] += 1

                if rx_log:
                    rx_log.write(payload)
                    tx_log.write(tx)

                if connect_at is None or (ppp and ppp.process is None):
                    text = (
                        directory / "server.log"
                    ).read_text(errors="replace")

                    match = re.search(
                        r"^CONNECT (.+)$",
                        text, re.MULTILINE,
                    )

                    if match and connect_at is None:
                        connect_at = now

                        result["connected"] = True
                        result["connect"] = match.group(1)

                        deadline = now + args.hold

                        event(
                            "CONNECT " + match.group(1)
                        )
                    if ppp and ppp.process is None and "MODEMLAB_DTE_READY" in text.splitlines():
                        ppp.start()
            else:
                ppp_reason = "hold_timeout" if connect_at is not None else "call_timeout"

            if args.smoke and worker is not None:
                worker.join(timeout=4)

            result["success"] = (
                bool(smoke.get("success"))
                and result["ack_received"]
                and result["bye_received"]
                and result["rtp_sent"] >= 10
                if args.smoke
                else result["connected"]
            )

    except KeyboardInterrupt:
        ppp_reason = "interrupted"
        result["interrupted"] = True
        event("Interrupted")

    except Exception as exc:
        ppp_reason = "error"
        result["error"] = str(exc)
        result["success"] = False
        event(f"ERROR: {exc}")

    finally:
        if (
            established and not remote_bye
            and sip is not None and peer_headers is not None
        ):
            uri = contact_uri(
                header(peer_headers, "contact")
            )

            if uri:
                local_to = header(peer_headers, "to")

                if ";tag=" not in local_to:
                    local_to += f";tag={tag}"

                bye = "\r\n".join([
                    f"BYE {uri} SIP/2.0",
                    f"Via: SIP/2.0/UDP {bind_ip}:{sip_port};branch=z9hG4bK{token()}",
                    f"From: {local_to}",
                    f"To: {header(peer_headers, 'from')}",
                    f"Call-ID: {header(peer_headers, 'call-id')}",
                    "CSeq: 1 BYE",
                    "Max-Forwards: 70",
                    "Content-Length: 0",
                    "", "",
                ]).encode()

                try:
                    sip.sendto(bye, peer)
                    event("Local BYE sent")
                except OSError:
                    pass

        stop_dsp(process)
        if ppp:
            result[dte_service.result_key(args)] = ppp.finish(ppp_reason)
            result["success"] = result["success"] and result[dte_service.result_key(args)]["success"]

        if process is not None:
            result["returncode"] = process.returncode

        for stream in (log, rx_log, tx_log):
            if stream is not None:
                stream.close()

        live.stop()

        if live.error:
            result["live_log_error"] = live.error

        for sock in (media, sip):
            if sock is not None:
                sock.close()

        dsp_log = directory / "server.log"

        if dsp_log.exists():
            text = dsp_log.read_text(errors="replace")

            result["dsp_ready"] = bool(
                re.search(r"^READY ", text, re.MULTILINE)
            )

            stats = re.findall(
                r"STATS rx=(\d+) tx=(\d+)", text
            )

            if stats:
                rx, tx = stats[-1]
                result["rx_bytes"] = int(rx)
                result["tx_bytes"] = int(tx)

                if rx != tx and not dte_service.enabled(args):
                    result["success"] = False

            evidence = re.findall(
                r"^MODEMLAB_EC_PROTOCOL "
                r"(raw|lapm|mnp|unknown)$",
                text, re.MULTILINE,
            )

            policy_marker = (
                "MODEMLAB_EC_POLICY "
                + args.error_control
            )

            result["error_control_applied"] = (
                args.error_control != "auto"
                and policy_marker in text.splitlines()
            )

            unique = set(evidence)

            protocol = (
                next(iter(unique))
                if len(unique) == 1
                else "conflict" if unique
                else "unknown"
            )

            observe(result, protocol, evidence)

            if args.error_control != "auto":
                if not result["error_control_applied"]:
                    result["success"] = False

                if (
                    not args.smoke
                    and result["error_control_verified"]
                    is not True
                ):
                    result["success"] = False

            if v23_bytes:
                from v23_half import observe_half
                result["v23_half"] = observe_half(text, False, args.mode, v23_bytes)
                if not result["v23_half"]["verified"]:
                    result["success"] = False

            if args.mode == "hst-xid":
                from hst_xid import observe_xid
                result["hst_xid"] = observe_xid(text)
                if not result["hst_xid"]["verified"]:
                    result["success"] = False

            if options:
                result["library_options"] = library_options.observe(options,"answerer",text,args.mode)
                if strict_pair and not result["library_options"]["verified"]:
                    result["library_options_error"] = "Native option or carrier evidence missing"
                    result["success"] = False

            if recovery != "off":
                result["library_recovery"] = library_recovery.observe(recovery, text, answerer=True)
                if strict_pair and not result["library_recovery"]["verified"]:
                    result["library_recovery_error"] = "Native recovery evidence missing"
                    result["success"] = False

            if compression != "auto":
                result["compression"] = observe_library_compression(compression, text)
                if strict_pair and not result["compression"]["verified"]:
                    result["compression_error"] = "Native library compression evidence missing"
                    result["success"] = False

            if args.mode in library_pcm.PROFILES:
                result["library_pcm"] = library_pcm.observe(args.mode, text, originator=False, law=law)
                if not result["library_pcm"]["verified"]:
                    result["success"] = False
                    result["library_pcm_error"] = "Native PCM profile evidence missing"
            result["sip_audio"] = sip_audio.observe_library(text, result, args.mode, smoke=args.smoke)
            if getattr(args, "sip_law", None) and not sip_audio.verified({"law": law}, result["sip_audio"]):
                result["sip_audio_error"] = "Missing native G.711 or carrier evidence"
                result["success"] = False

            if not result["dsp_ready"]:
                result["success"] = False

        if process is None or process.returncode != 0:
            result["success"] = False

        if args.smoke:
            result["synthetic_caller"] = smoke

        result["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

        result["capture"] = packet_capture.stop()

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n"
        )

    print("\n===== RESULT =====")
    print(json.dumps(result, indent=2))

    archived = archive_bundle(directory)

    return 0 if result["success"] and archived == 0 else 1


def main():
    parser = argparse.ArgumentParser(
        description="libv90modem SIP/G.711 runner"
    )

    parser.add_argument(
        "mode", nargs="?", default="v90",
        choices=MODES,
    )

    parser.add_argument(
        "--seconds", type=int, default=120
    )

    parser.add_argument(
        "--hold", type=int, default=3600
    )

    parser.add_argument(
        "--smoke", action="store_true"
    )

    parser.add_argument("--sip-law", choices=tuple(G711_PAYLOAD), default=None)
    add_option(parser)
    add_compression_option(parser)
    library_options.add_option(parser)
    library_tuning.add_answer_option(parser)
    library_recovery.add_option(parser)

    v92p.add_answer_option(parser)
    dte_service.add_option(parser)
    ppp_server.add_options(parser)
    args = parser.parse_args()
    ppp_server.validate(args, parser)
    dte_service.validate(args, parser)

    if args.seconds <= 0 or args.hold <= 0:
        parser.error("Durations must be positive")

    try:
        return ppp_server.run_calls(args, run)

    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
