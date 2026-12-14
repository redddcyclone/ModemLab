# SPDX-License-Identifier: MIT
"""Direct SIP software modem calls."""

import json
import math
import os
import signal
import socket
import sys
import time

from pathlib import Path
from types import SimpleNamespace

from configuration import ROOT, project_path
from isdn_profiles import ISDN_PROFILES, validate_isdn_policy, validate_auto_rate
from compression import (
    validate_compression, verify_compression, LIB_MODES, observe_library_compression,
)
import v92_profiles as v92p
import bin_link
import srtp_policy
import sip_audio
import library_recovery
import library_options
import library_tuning
import native_controls
import library_pcm
import v90_bearer
from mnp10 import validate_mnp10, observe_mnp10
from etc_profiles import (
    validate_etc, verify_etc_connect, observe_etc,
)
from error_control import select_policy, LIB_RAW_MODES
from packet_capture import PacketCapture
from roundtrip import transfer, parse_size, parse_rate

sys.path.insert(0, str(ROOT / "runners/servers"))
sys.path.insert(0, str(ROOT / "runners/clients"))

from dmodem_caller import DModemCaller, local_service_uri
from v90modem_caller import V90ModemCaller
from binmodem_caller import BinModemCaller
from libv90modem_caller import LibV90Caller
from binmodem_echo import binary_for


def free_sip_port(exclude=()):
    """Choose a loopback port available for BOTH native SIP transports.

    v90modem opens TCP as well as UDP. Hold the candidate TCP socket
    while checking UDP. Native children bind their own sockets, so
    a small unavoidable handoff race remains; startup errors stay fatal.
    """
    for _ in range(64):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp:
            tcp.bind(("127.0.0.1", 0))
            port = tcp.getsockname()[1]
            if port in exclude:
                continue
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                try:
                    udp.bind(("127.0.0.1", port))
                except OSError:
                    continue
                return port
    raise RuntimeError("Could not allocate a free TCP/UDP SIP port")


CALLER_BINARIES = {
    "dmodem": "build/dmodemd/dmodemd",
    "v90modem": "sip_v90_modem",
    "libv90modem": "build/libv90modem.a",
}

from capabilities import PAIR_MODES, SUPPORTED_PAIRS


ANSWERERS = {
    "v90modem": {
        "ready": "[OK] SIP and both PTYs ready",
        "sip_user": "v90modem",
        "bounded_echo": False,
    },
    "dmodem": {
        "ready": "[OK] PTY and SIP ready",
        "sip_user": "anonymous",
        "bounded_echo": True,
    },
    "libv90modem": {
        "ready": "Waiting on extension ",
        "sip_user": "libv90modem",
        "bounded_echo": False,
    },
    "binmodem": {
        "ready": "[OK] SIP socket active",
        "sip_user": "binmodem",
        "bounded_echo": False,
    },
}


def answerer_hangup_evidence(name, result, size):
    """Require evidence appropriate to the native answerer."""

    if name == "dmodem":
        return bool(
            result.get("hangup_observed")
            and result.get("data_end_reason") == "no_carrier"
            and result.get("expected_bytes") == size
        )

    if name == "v90modem":
        return result.get("data_end_reason") in (
            "no_carrier",
            "server_exited",
        )

    if name == "libv90modem":
        return bool(
            result.get("ack_received") is True
            and (
                result.get("bye_received") is True
                or result.get("dsp_end_reason") == 3
            )
        )

    if name == "binmodem":
        native = result.get("native_echo") or {}

        return bool(
            result.get("echo_ready_seen") is True
            and result.get("sip_socket_observed") is True
            and result.get("termination") == "call_ended"
            and native.get("termination") == "call_ended"
            and native.get("connected") is True
            and native.get("success") is True
            and native.get("rx_bytes") == size
            and native.get("tx_bytes") == size
        )

    raise ValueError(f"Unsupported answerer: {name}")


def software_dial_uri(caller, answerer, port):
    # Direct local listeners do not require the account's user part; the
    # v90modem originator already uses 99 for every backend. D-Modem scans
    # the whole URI for J/K/O and thus every named *modem target is unsafe.
    if caller in ("dmodem", "v90modem"):
        return local_service_uri(port)
    return f"sip:{ANSWERERS[answerer]['sip_user']}@127.0.0.1:{port}"


def build_software_plan(config, args):
    pair = (args.modem, args.server)

    if pair not in SUPPORTED_PAIRS:
        raise ValueError(
            f"Unsupported software modem pairing: {pair}"
        )

    allowed_modes = PAIR_MODES[pair]

    if args.mode not in allowed_modes:
        raise ValueError(
            f"Unsupported software server mode: {args.mode}"
        )

    client_mode = (
        args.mode if args.client_mode == "auto"
        else args.client_mode
    )

    if client_mode not in allowed_modes:
        raise ValueError(
            f"Unsupported software caller mode: {client_mode}"
        )

    if client_mode != args.mode:
        raise ValueError(
            "Mixed software modulation requests are not implemented yet"
        )

    for name in ("dial", "wait", "online_diagnostics", "peer_raw"):
        value = getattr(args, name, None)
        if value is not None and value is not False:
            raise ValueError(f"Unavailable software call option: {name}")

    policy = select_policy(config, getattr(args, "error_control", None))

    if policy != "auto" and not (
        pair == ("dmodem", "dmodem")
        and (
            args.mode in ("v32bis", "v34")
            or args.mode in ISDN_PROFILES
        )
        or (pair == ("libv90modem", "libv90modem")
            and ((policy == "lapm" and args.mode in LIB_MODES)
                 or (policy == "raw" and args.mode in LIB_RAW_MODES
                     and client_mode in LIB_RAW_MODES)))
        or (pair == ("binmodem", "binmodem")
            and policy in ("lapm", "mnp") and args.mode in bin_link.MODES)
    ):
        raise ValueError(
            "Explicit software RAW/LAPM currently requires "
            "a D-Modem self-pair using V.32bis, V.34 or CLEARMODE, "
            "or library LAPM using V.34/V.90/V.92, legacy library RAW, "
            "or BinModem explicit native link modes"
        )

    if pair == ("v90modem", "v90modem") and args.mode in v90_bearer.PROFILES:
        if policy != "auto":
            raise ValueError("Native v90modem bearer requires auto link policy")
    elif args.mode in ISDN_PROFILES:
        validate_isdn_policy(args.mode, policy)

    isdn_auto_rate = validate_auto_rate(
        getattr(args, "isdn_auto_rate", False), args.mode, *pair
    )

    compression = validate_compression(
        getattr(args, "compression", "auto"),
        args.modem, args.server, args.mode, policy,
    )

    bin_mnp_class = getattr(args, "bin_mnp_class", None)
    if pair == ("binmodem", "binmodem") and policy in ("lapm", "mnp"):
        bin_mnp_class = bin_link.validate(compression, policy, args.mode, bin_mnp_class)
    elif bin_mnp_class is not None:
        raise ValueError("--bin-mnp-class requires a BinModem MNP self-pair")

    mnp10 = validate_mnp10(
        getattr(args, "mnp10", "off"),
        args.modem, args.server, args.mode, policy, compression,
    )

    etc = validate_etc(
        getattr(args, "etc", "off"),
        args.modem, args.server, args.mode,
        policy, compression, mnp10,
    )

    training = v92p.validate(
        getattr(args, "v92_training", "auto"),
        args.modem, args.server, args.mode,
        policy, compression, mnp10, etc,
    )

    srtp = srtp_policy.validate(
        getattr(args, "srtp", False),
        args.modem, args.server, args.mode, policy,
    )

    media = srtp_policy.media_options(
        args, args.modem, args.server, args.mode, policy
    )

    audio = sip_audio.settings(args, *pair)
    if args.mode in library_pcm.PROFILES:
        library_pcm.validate(args.mode, audio.get("law", "ulaw"), policy)

    for backend in pair:
        if not config.get("servers", {}).get(backend, {}).get("repository"):
            raise ValueError(f"Repository not configured: {backend}")

    settings = config.get("testing", {})

    def setting(name, key, default):
        value = getattr(args, name, None)
        return value if value is not None else settings.get(key, default)

    def positive(value):
        value = float(value)
        if not math.isfinite(value) or value <= 0:
            raise ValueError("Invalid timeout")
        return value

    handshake = math.ceil(positive(
        setting("handshake_timeout", "handshake_timeout", 90)
    ))

    if handshake > 255:
        raise ValueError("Handshake timeout must be 1-255 seconds")

    if args.window <= 0:
        raise ValueError("Invalid transfer window")

    size = parse_size(setting("size", "roundtrip_bytes", 65536))
    if args.mode == "v34-aux" and size < 4096:
        raise ValueError("V.34 auxiliary qualification needs at least 4096 payload bytes")
    if args.mode in ("v23-half", "v23-half-600"):
        from v23_half import validate_burst
        validate_burst(size, args.window, parse_rate(setting("rate", "roundtrip_rate_bps", 0)))
    recovery = library_recovery.validate(getattr(args, "library_recovery", "off"), *pair, args.mode, policy, size)

    return {
        "kind": "software",
        "transport": "direct_sip",
        "modem": args.modem,
        "server_name": args.server,
        "server_mode": args.mode,
        "client_mode": client_mode,
        "client_mode_requested": args.client_mode,
        "listen_address": "127.0.0.1",
        "error_control_policy": policy,
        "compression": compression,
        "bin_mnp_class": bin_mnp_class,
        "mnp10": mnp10,
        "etc": etc,
        "v92_training": training,
        "pcm_upstream_requested": v92p.pcm_offer(args.server, args.mode, getattr(args, "pcm_upstream", None)),
        "srtp": srtp,
        "sip_media": media,
        "sip_audio": {} if pair == ("v90modem", "v90modem") else audio,
        "v90_audio": audio if pair == ("v90modem", "v90modem") else {},
        "answer_sip": native_controls.sip_environment(getattr(args, "answer_sip", []), args.server),
        "caller_sip": native_controls.sip_environment(getattr(args, "caller_sip", []), args.modem),
        "isdn_auto_rate": isdn_auto_rate,
        "size": size,
        "library_options": library_options.validate(getattr(args,"library_option",[]), *pair, args.mode),
        "answer_dsp": native_controls.dsp_environment(getattr(args, "answer_dsp", []), args.server),
        "caller_dsp": native_controls.dsp_environment(getattr(args, "caller_dsp", []), args.modem),
        "answer_at": native_controls.endpoint_at(getattr(args, "answer_at", []), args.server, "answerer"),
        "client_at": native_controls.endpoint_at(getattr(args, "client_at", []), args.modem, "caller"),
        "bin_answer_argv": native_controls.bin_answer_argv(args),
        "bin_caller_environment": native_controls.bin_environment(args.modem, client_mode, getattr(args, "bin_caller_pcm_upstream", "auto"), getattr(args, "bin_caller_qc", "auto")),
        "library_answer": library_tuning.settings(getattr(args, "library_answer", []), args.server, args.mode, "answerer", policy, compression),
        "library_caller": library_tuning.settings(getattr(args, "library_caller", []), args.modem, client_mode, "caller", policy, compression),
        "library_recovery": recovery,
        "library_cleardown": library_recovery.validate_cleardown(
            getattr(args, "library_cleardown", False), *pair, args.mode, policy),
        "rate_bps": parse_rate(setting("rate", "roundtrip_rate_bps", 0)),
        "timeout": positive(setting("timeout", "data_timeout", 3600)),
        "handshake_timeout": handshake,
        "startup_timeout": positive(args.startup_timeout),
        "idle_timeout": positive(args.idle_timeout),
        "window": args.window,
        "seed": args.seed,
    }


def make_direct_config(
    directory, config, answerer_port, handshake_timeout,
    answerer_name, v23_half_bytes=0,
):
    if answerer_name not in ANSWERERS:
        raise ValueError("Unsupported software answerer")

    repository = project_path(
        config["servers"][answerer_name]["repository"]
    )

    path = directory / "direct-config.toml"

    def quoted(value):
        return json.dumps(str(value))

    content = "\n".join([
        "[lab]",
        'name = "ModemLab direct SIP call"',
        "artifact_dir = " + quoted(
            directory / "server"
        ),
        "",
        "[asterisk]",
        'host = "127.0.0.1"',
        "port = 5060",
        "",
        f"[servers.{answerer_name}]",
        "repository = " + quoted(repository),
        'extension = "selftest"',
        f"sip_port = {answerer_port}",
        'listen_address = "127.0.0.1"',
        'accept_from = "127.0.0.1"',
        "direct_sip = true",
        "rtp_port = 0",
        "",
        "[testing]",
        f"handshake_timeout = {handshake_timeout}",
        f"v23_half_bytes = {v23_half_bytes}",
        "",
        "[capture]",
        "audio = true",
        "",
    ])

    path.write_text(content, encoding="utf-8")

    return path


V22_RAW_PAIRS = frozenset({
    ("v90modem", "v90modem"),
    ("v90modem", "binmodem"),
    ("dmodem", "v90modem"),
    ("dmodem", "binmodem"),
})


def v22_raw_profile(caller, answerer, mode):
    """Use native RAW on V.22 routes requiring it."""

    return (
        mode == "v22-1200"
        and (caller, answerer) in V22_RAW_PAIRS
    )


B212_RAW_PAIRS = frozenset({
    ("v90modem", "v90modem"),
    ("dmodem", "v90modem"),
    ("dmodem", "binmodem"),
    ("libv90modem", "v90modem"),
    ("binmodem", "v90modem"),
})


def b212_raw_profile(caller, answerer, mode):
    """Use native RAW on validated Bell 212A routes."""

    return (
        mode == "b212"
        and (caller, answerer) in B212_RAW_PAIRS
    )


def native_software_ec_policy(backend, mode):
    """Native adapter policy under automatic software EC.

    V.21 interoperability with v90modem requires
    explicit RAW selection. This does not change the
    public software error-control policy.
    """

    if backend == "dmodem" and mode in (
        "v29-fastpos",
        "v22-fast", "v22bis-fast", "b212-fast",
    ):
        return "raw"

    if backend == "v90modem" and mode in (
        "v21", "b103", "v23c",
    ):
        return "raw"

    return "auto"


def requires_answerer_data_ready(caller, answerer, mode):
    """Coordinate local DATA readiness when required."""

    if mode in ISDN_PROFILES or (caller == answerer == "v90modem" and mode in v90_bearer.PROFILES):
        return True
    if caller == answerer == "binmodem" and mode == "v91":
        return True

    if mode in (
        "b103", "v23c", "v23-600", "v23-reverse", "v23-reverse-600",
        "v26bis", "b202", "v23s",
        "v26", "v26-altb", "v33",
        "varc", "varc-qam", "varc-pcm",
        "v29-fastpos",
        "v22-fast", "v22bis-fast", "b212-fast",
        "v70", "hst-xid", "v23-half", "v23-half-600",
    ):
        return True

    if (
        v22_raw_profile(caller, answerer, mode)
        or b212_raw_profile(caller, answerer, mode)
    ):
        return True

    return (
        mode == "v21"
        and (
            caller == "libv90modem"
            or "v90modem" in (caller, answerer)
        )
    )


def wait_answerer_data(server, backend, timeout, *, library_policy="raw"):
    """Wait for positive DATA readiness from a local answerer.

    This is a laboratory coordination barrier, not a
    modem protocol message. It never touches DTE data.
    """

    native_markers = {
        "binmodem": b"modem: Data",
        "libv90modem": ("MODEMLAB_EC_PROTOCOL " + library_policy).encode("ascii"),
    }

    if backend == "libv90modem" and library_policy == "hst-xid":
        marker = b"MODEMLAB_HST_XID_READY "
    elif backend == "dmodem":
        marker = b"[OK] Bounded binary echo active:"
    elif backend == "v90modem":
        marker = b"[OK] Binary echo active"
    elif backend in native_markers:
        marker = native_markers[backend]
    else:
        raise ValueError(
            f"Unsupported DATA readiness backend: {backend}"
        )

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:

        if server.process.poll() is not None:
            raise RuntimeError(
                "Answerer exited before DATA readiness"
            )

        if backend in ("dmodem", "v90modem"):
            paths = [Path(server.log)]
        else:
            paths = list(
                Path(server.directory).glob("*/server.log")
            )

            if len(paths) > 1:
                raise RuntimeError(
                    "Ambiguous answerer DATA logs"
                )

        for path in paths:
            try:
                content = path.read_bytes()
            except FileNotFoundError:
                continue

            # Do not accept the initial SIP/PTY or echo
            # service startup markers as carrier DATA.
            if marker in content:
                return {
                    "backend": backend,
                    "marker": marker.decode("ascii"),
                    "source": str(path),
                }

        time.sleep(0.05)

    raise RuntimeError("Answerer DATA readiness timeout")


def finish_software_answerer(server, result):
    """Preserve the answerer's natural failure finalization."""

    if server is None:
        return

    if server.process.poll() is not None:
        return

    # A confirmed BYE is explicit release evidence.
    # Other callers may have released the call while
    # terminating their native process after dialing.
    confirmed_bye = (
        result.get("caller_sip_bye_confirmed") is True
    )

    caller_finished_after_dial = bool(
        result.get("server_ready") is True
        and result.get("dial_uri")
        and result.get("caller_returncode") is not None
    )

    if confirmed_bye or caller_finished_after_dial:
        result["answerer_release_grace_reason"] = (
            "confirmed_bye" if confirmed_bye
            else "caller_stopped_after_dial"
        )
        print(
            "[INFO] Allowing natural answerer "
            "finalization before sending signals",
            flush=True,
        )

        completed = server.wait(timeout=20)

        result["answerer_release_grace_completed"] = (
            completed
        )

        if completed:
            return

    server.stop("software_cleanup", grace=20)


def supervise_software(config, plan, directory, child_factory):
    privileged = os.geteuid() == 0
    directory = Path(directory).resolve()

    args = SimpleNamespace(
        size=plan["size"],
        rate=plan["rate_bps"],
        timeout=plan["timeout"],
        idle_timeout=plan["idle_timeout"],
        window=plan["window"],
        seed=plan["seed"],
    )

    caller_name = plan["modem"]
    answerer_name = plan["server_name"]
    answerer = ANSWERERS[answerer_name]

    repository = project_path(
        config["servers"][caller_name]["repository"]
    )

    binary = (
        None if caller_name == "binmodem"
        else repository / CALLER_BINARIES[caller_name]
    )

    handshake = plan["handshake_timeout"]

    answerer_port = free_sip_port()

    answerer_config = make_direct_config(
        directory, config,
        answerer_port, handshake,
        answerer_name, plan["size"] if plan["client_mode"] in ("v23-half", "v23-half-600") else 0,
    )

    packet_capture = PacketCapture(
        config,
        directory,
        loopback=True,
        include_tcp=any(settings.get("SIP_TCP") == "yes" or settings.get("SIP_T38") == "tcp"
                        for settings in (plan.get("answer_sip", {}), plan.get("caller_sip", {}))),
    )

    result = {
        "kind": "software",
        "transport": "direct_sip",
        "caller": caller_name,
        "answerer": answerer_name,
        "privileged": privileged,
        "effective_uid": os.geteuid(),
        "pty_discovery": (
            None if caller_name in ("binmodem", "libv90modem")
            else "split_pty" if caller_name == "v90modem"
            else "dev_link" if privileged
            else "native_pty"
        ),
        "mode_requested": plan["server_mode"],
        "caller_mode_requested": plan["client_mode"],
        "pcm_upstream_requested": plan.get("pcm_upstream_requested", answerer_name == "v90modem" and plan["server_mode"] == "v92"),
        "answerer_port": answerer_port,
        "requested_bytes": args.size,
        "requested_rate_bps": args.rate,
        "connected": False,
        "hangup_confirmed": False,
        "data_success": False,
        "success": False,
    }

    server = None
    originator = None

    started = time.monotonic()

    try:
        if caller_name == "binmodem":
            binary = binary_for(repository)

        if (
            not binary.is_file()
            or (
                caller_name != "libv90modem"
                and not os.access(binary, os.X_OK)
            )
        ):
            raise RuntimeError(
                f"{caller_name} binary unavailable; run ./lab build {caller_name}"
            )

        if plan.get("srtp") and packet_capture.enabled():
            print("[WARNING] SRTP capture may contain SDES media keys; keep private.", flush=True)
        packet_capture.start()

        caller_policy = native_software_ec_policy(
            caller_name, plan["client_mode"],
        )

        answerer_policy = native_software_ec_policy(
            answerer_name, plan["server_mode"],
        )

        pair_raw = b212_raw_profile(
            caller_name,
            answerer_name,
            plan["client_mode"],
        ) or v22_raw_profile(
            caller_name,
            answerer_name,
            plan["client_mode"],
        )

        explicit_policy = plan["error_control_policy"]
        compression = plan.get("compression", "auto")
        mnp10 = plan.get("mnp10", "off")
        etc = plan.get("etc", "off")
        training = plan.get("v92_training", "auto")
        srtp = plan.get("srtp", False)
        media = plan.get("sip_media", {})
        result["sip_media_requested"] = media
        audio = plan.get("sip_audio", {})
        v90_audio = plan.get("v90_audio", {})
        result["v90_audio_requested"] = v90_audio
        result["sip_audio_requested"] = audio
        result["srtp_requested"] = srtp
        result["v92_training_requested"] = training
        result["etc_requested"] = etc
        result["mnp10_requested"] = mnp10
        result["compression_requested"] = compression

        if explicit_policy != "auto":
            caller_policy = explicit_policy
            answerer_policy = explicit_policy
        elif pair_raw:
            caller_policy = "raw"
            answerer_policy = "raw"

        result["adapter_error_control_requests"] = {
            "caller": caller_policy,
            "answerer": answerer_policy,
        }

        command = [
            sys.executable,
            str(ROOT / "runners/servers" / (answerer_name + ".py")),
            plan["server_mode"],
            "--seconds", str(handshake + 120),
            "--hold", str(math.ceil(args.timeout + 30)),
            "--error-control", answerer_policy,
        ]

        cleardown = plan.get("library_cleardown", False)
        result["library_cleardown_requested"] = cleardown
        recovery = plan.get("library_recovery", "off")
        result["library_recovery_requested"] = recovery
        if recovery != "off":
            command.extend(["--library-recovery", recovery])
        options = plan.get("library_options", [])
        command.extend(library_tuning.argv(plan.get("library_answer", {}), "--library-answer"))
        command.extend(plan.get("bin_answer_argv", []))
        command.extend(native_controls.dsp_argv(plan.get("answer_sip", {}), "--answer-sip"))
        if "law" in v90_audio:
            command.extend(["--sip-law", v90_audio["law"]])
        if "ptime_ms" in v90_audio:
            command.extend(["--sip-ptime", str(v90_audio["ptime_ms"])])
        command.extend(native_controls.dsp_argv(plan.get("answer_dsp", {}), "--answer-dsp"))
        for text in plan.get("answer_at", []):
            command.extend(["--answer-at", text])
        if answerer_name == "libv90modem":
            for option in options:
                command.extend(["--library-option", option])

        if compression != "auto":
            command.extend(["--compression", compression])
        if plan.get("bin_mnp_class") is not None:
            command.extend(["--bin-mnp-class", str(plan["bin_mnp_class"])])

        if mnp10 != "off":
            command.extend(["--mnp10", mnp10])

        if etc != "off":
            command.extend(["--etc", etc])

        if training != "auto":
            command.extend(["--v92-training", training])

        if srtp:
            command.append("--srtp")

        if plan.get("isdn_auto_rate"):
            command.append("--isdn-auto-rate")

        if media.get("SIP_L16") == "yes":
            command.append("--sip-l16")

        for key, option in (
            ("SIP_RED", "--sip-red"),
            ("SIP_JITTER", "--sip-jitter"),
        ):
            if key in media:
                command.extend([option, media[key]])

        if answerer_name == "libv90modem" and "law" in audio:
            command.extend(["--sip-law", audio["law"]])

        if answerer_name == "binmodem":
            if "law" in audio:
                command.extend(["--sip-law", audio["law"]])
            if "ptime_ms" in audio:
                command.extend(["--sip-ptime", str(audio["ptime_ms"])])
            command.append("--echo")

            if pair_raw:
                command.append("--peer-raw")

            seconds_index = command.index("--seconds") + 1

            command[seconds_index] = str(
                math.ceil(handshake + args.timeout + 120)
            )

        if answerer["bounded_echo"]:
            command.extend([
                "--expected-bytes", str(args.size),
            ])

        if (
            answerer_name == "v90modem"
            and plan["server_mode"] == "v92"
        ):
            command.append("--pcm-upstream" if result["pcm_upstream_requested"] else "--no-pcm-upstream")

        server = child_factory(
            directory,
            "server",
            command,
            show=False,
            env_overrides={
                "MODEMLAB_CONFIG": str(answerer_config),
                "MODEMLAB_PCAP": "0",
                "MODEMLAB_LIVE_LOG": "0",
            },
        )

        print(f"Answerer SIP port: {answerer_port}", flush=True)

        server.ready(
            answerer["ready"],
            plan["startup_timeout"],
        )

        result["server_ready"] = True
        print(
            f"[OK] {answerer_name} answerer ready",
            flush=True,
        )

        caller_port = free_sip_port(exclude=(answerer_port,))

        result["caller_port"] = caller_port

        if caller_name == "dmodem":
            originator = DModemCaller(
                binary,
                directory,
                caller_port,
                handshake,
                mode=plan["client_mode"],
            )
        elif caller_name == "binmodem":
            originator = BinModemCaller(
                binary,
                directory,
                caller_port,
                handshake,
                args.timeout,
                mode=plan["client_mode"],
            )
        elif caller_name == "libv90modem":
            originator = LibV90Caller(
                binary,
                directory,
                caller_port,
                handshake,
                args.timeout,
                mode=plan["client_mode"],
            )
        else:
            originator = V90ModemCaller(
                binary,
                directory,
                caller_port,
                handshake,
                answerer_port,
                mode=plan["client_mode"],
            )

        if training != "auto":
            originator.v92_training = training

        if srtp:
            originator.srtp = True

        if media:
            originator.sip_media = media

        if caller_name == "binmodem":
            originator.sip_audio = audio
            originator.native_environment = plan.get("bin_caller_environment", {})
        elif caller_name == "libv90modem":
            originator.sip_law = audio.get("law", "ulaw")

        originator.native_dsp = plan.get("caller_dsp", {})
        originator.native_sip = plan.get("caller_sip", {})
        if caller_name == "v90modem":
            originator.sip_audio = v90_audio
        device = originator.start()

        if training != "auto":
            result["caller_v92_environment"] = (
                originator.v92_training_environment
            )

        if caller_name == "binmodem":
            result["caller_dte"] = "unix_stream"
            result["caller_data_socket"] = str(device)
        elif caller_name == "libv90modem":
            result["caller_dte"] = "unix_socketpair"
        else:
            result["caller_pty"] = str(device)

        if etc != "off":
            result["caller_etc_configuration"] = (
                originator.initialize(etc=etc)
            )
        else:
            originator.initialize()

        if caller_name == "libv90modem":
            originator.native_cleardown = cleardown
            originator.library_option_mask = library_options.mask(options,"caller")
            originator.library_tuning = plan.get("library_caller", {})
            if plan["client_mode"] in ("v23-half", "v23-half-600"):
                originator.v23_bytes = plan["size"]

        if caller_name == "binmodem":
            originator.bin_mnp_class = plan.get("bin_mnp_class")
        if compression != "auto":
            result["caller_compression_configuration"] = (
                originator.configure_compression(compression, explicit_policy)
            )

        if explicit_policy != "auto":
            result["caller_native_ec"] = (
                originator.configure_native_ec(explicit_policy)
            )
        elif pair_raw:
            result["caller_native_ec"] = (
                originator.configure_native_raw()
            )

        elif caller_policy == "raw":
            if plan["client_mode"] in (
                "b103", "v23c", "v29-fastpos",
                "v22-fast", "v22bis-fast", "b212-fast",
            ):
                result["caller_native_ec"] = (
                    originator.configure_native_raw()
                )
            else:
                result["caller_native_ec"] = (
                    originator.configure_v21_raw()
                )

        if mnp10 != "off":
            result["caller_mnp10_configuration"] = (
                originator.configure_mnp10(mnp10)
            )

        if plan.get("client_at"):
            originator.extra_at(plan["client_at"])

        print(
            "\n===== DIALING =====",
            flush=True,
        )

        uri = software_dial_uri(caller_name, answerer_name, answerer_port)

        result["dial_uri"] = uri

        dial_started = time.monotonic()

        result["connect"] = originator.dial(uri)
        result["connect_reports"] = getattr(originator, "connect_reports", [])

        if etc != "off":
            result["caller_etc_connect"] = verify_etc_connect(
                etc, result["connect"]
            )

        if compression != "auto" and caller_name not in ("libv90modem", "binmodem"):
            result["caller_compression"] = verify_compression(
                compression, result["connect"], explicit_policy
            )

        connected_at = time.monotonic()

        result["connected"] = True
        result["caller_connect_seconds"] = round(
            connected_at - dial_started, 6
        )

        # Local CONNECT does not necessarily establish
        # that the remote DTE is ready.
        # Coordinate the validated local adapters
        # without consuming DATA or adding fixed delays.
        if (caller_name == answerer_name == "libv90modem" and explicit_policy == "lapm") or explicit_policy == "raw" or requires_answerer_data_ready(
            caller_name,
            answerer_name,
            plan["client_mode"],
        ):
            result["answerer_data_ready"] = False

            print(
                "[INFO] Waiting for answerer DATA readiness",
                flush=True,
            )

            # Use the remaining handshake budget rather
            # than starting an additional unbounded wait.
            remaining = (
                float(plan["handshake_timeout"])
                - (time.monotonic() - dial_started)
            )

            if remaining <= 0:
                raise RuntimeError(
                    "Handshake budget exhausted before "
                    "answerer DATA readiness"
                )

            evidence = wait_answerer_data(
                server, answerer_name, remaining,
                library_policy=("hst-xid" if plan["client_mode"] == "hst-xid" else
                                "lapm" if explicit_policy == "lapm" else "raw"),
            )

            result["answerer_data_ready"] = True
            result["answerer_data_ready_evidence"] = evidence
            result["answerer_data_ready_seconds"] = round(
                time.monotonic() - dial_started, 6
            )

            result["pretransfer_buffered_bytes"] = (
                originator.port.in_waiting
            )

            print(
                "[OK] Answerer DATA ready: "
                + evidence["marker"],
                flush=True,
            )

        result["caller_transfer_start_seconds"] = round(
            time.monotonic() - dial_started, 6
        )

        print(
            "\n===== BINARY ROUNDTRIP =====",
            flush=True,
        )

        def progress(state):
            print(
                f"TX={state['sent_bytes']} "
                f"RX={state['received_bytes']} "
                f"verified={state['verified_bytes']}"
                f"/{args.size}",
                flush=True,
            )

        rt = transfer(
            originator.port,
            args.size,
            rate_bps=args.rate,
            window=args.window,
            timeout=args.timeout,
            idle_timeout=args.idle_timeout,
            seed=args.seed,
            progress=progress,
        )

        result["roundtrip"] = rt
        result["data_success"] = rt["success"]

        print(
            json.dumps(rt, indent=2),
            flush=True,
        )

        if rt["status"] != "interrupted":
            try:
                if cleardown and not rt["success"]:
                    raise RuntimeError("Native cleardown requires verified payload")
                if caller_name == answerer_name == "v90modem" and plan["client_mode"] in v90_bearer.COMPRESSED:
                    if not rt["success"]:
                        raise RuntimeError("Annex C verification requires completed payload")
                    result["caller_bearer_diagnostics"] = originator.bearer_diagnostics()
                originator.hangup()

                result["hangup_method"] = (
                    "pty_hupcl" if caller_name == "dmodem"
                    else "native_control" if caller_name == "binmodem"
                    else "native_cleardown" if cleardown
                    else "sip_bye" if caller_name == "libv90modem"
                    else "control_ath"
                )
                result["hangup_requested"] = True

                # Wait for the answerer to observe the disconnect
                # before stopping the caller process.
                if not server.wait(timeout=25 if cleardown else 15):
                    raise RuntimeError("Answerer disconnect timeout")

                result["answerer_disconnected"] = True
            except Exception as exc:
                result["hangup_error"] = str(exc)
                print(f"[WARNING] Hangup: {exc}")

    except KeyboardInterrupt:
        result["interrupted"] = True
        print("\n[INFO] Interrupted", flush=True)

    except Exception as exc:
        result["error"] = str(exc)
        print(f"[ERROR] {exc}", flush=True)

    finally:
        if originator is not None:
            originator.close(result)

        result["server"] = {}

        try:
            finish_software_answerer(server, result)
        except Exception as exc:
            result["answerer_stop_error"] = str(exc)

        if server is not None:
            result["answerer_returncode"] = server.process.poll()
            result["answerer_forced"] = server.forced

        try:
            if server is None:
                raise RuntimeError("Answerer not started")

            result["server"] = server.report()

            if result["server"].get("bundle_error"):
                raise RuntimeError(result["server"]["bundle_error"])

            if result["server"].get("console_error"):
                raise RuntimeError(result["server"]["console_error"])

            answer = result["server"]["result"]
            result["answerer_result"] = answer

            caller_native_log = (
                directory / "caller.log"
            ).read_text(errors="replace")

            if options:
                observed = []
                if caller_name == "libv90modem":
                    result["caller_library_options"] = library_options.observe(
                        options, "caller", caller_native_log, plan["client_mode"])
                    observed.append(result["caller_library_options"]["verified"])
                if answerer_name == "libv90modem":
                    observed.append(answer.get("library_options", {}).get("verified"))
                result["library_options_verified"] = bool(observed and all(observed))
                if not result["library_options_verified"]:
                    result["library_options_error"] = "Native library option or carrier evidence missing"

            import library_legacy
            if library_legacy.required(plan):
                result["library_legacy_verified"] = library_legacy.verify(
                    plan, result.get("connect"), answer.get("connect"))
                if not result["library_legacy_verified"]:
                    result["library_legacy_error"] = "Missing exact native library carrier or requested rate"

            if caller_name == answerer_name == "dmodem" and plan["client_mode"] == "v34-aux":
                from v34_aux import observe
                result["caller_v34_aux"] = observe(result.get("connect"), caller_native_log)
                result["v34_aux_verified"] = bool(result["caller_v34_aux"]["verified"]
                    and answer.get("v34_aux", {}).get("verified"))
                if not result["v34_aux_verified"]:
                    result["v34_aux_error"] = "Missing bilateral V.34 auxiliary PRBS evidence"

            if caller_name == answerer_name == "libv90modem" and plan["client_mode"] in library_pcm.PROFILES:
                own = library_pcm.observe(plan["client_mode"], caller_native_log, originator=True,
                    law=audio.get("law", "ulaw"))
                result["caller_library_pcm"] = own
                result["library_pcm_verified"] = library_pcm.bilateral(own, answer.get("library_pcm", {}))
                if not result["library_pcm_verified"]:
                    result["library_pcm_error"] = "Missing bilateral native PCM profile proof"

            if caller_name == answerer_name == "v90modem" and plan["client_mode"] in v90_bearer.PROFILES:
                result["caller_v90_bearer"] = v90_bearer.observe(plan["client_mode"], result.get("connect"), caller_native_log,
                    result.get("caller_bearer_diagnostics", []))
                result["v90_bearer_verified"] = bool(result["caller_v90_bearer"]["verified"] and answer.get("v90_bearer", {}).get("verified"))
                if not result["v90_bearer_verified"]:
                    result["v90_bearer_error"] = "Missing bilateral native digital bearer evidence"

            if caller_name == answerer_name == "binmodem" and plan["client_mode"] == "v91":
                result["binmodem_v91_verified"] = all(v90_bearer.is_v91(banner) for banner in (result.get("connect"), answer.get("connect")))
                if not result["binmodem_v91_verified"]:
                    result["binmodem_v91_error"] = "Missing bilateral V.91 carrier proof"

            from bin_v23 import PROFILES as BIN_V23, observe as observe_bin_v23
            if caller_name == answerer_name == "binmodem" and plan["client_mode"] in BIN_V23:
                result["binmodem_v23_verified"] = observe_bin_v23(plan["client_mode"], result.get("connect"), answer.get("connect"))
                if not result["binmodem_v23_verified"]:
                    result["binmodem_v23_error"] = "Missing bilateral asymmetric V.23 rates"

            if plan["client_mode"] in ("v23-half", "v23-half-600"):
                from v23_half import observe_half
                result["caller_v23_half"] = observe_half(caller_native_log, True, plan["client_mode"], plan["size"])
                result["v23_half_verified"] = bool(result["caller_v23_half"]["verified"]
                    and answer.get("v23_half", {}).get("verified"))
                if not result["v23_half_verified"]:
                    result["v23_half_error"] = "Missing bilateral switched-carrier evidence"

            if plan["client_mode"] == "hst-xid":
                from hst_xid import observe_xid
                result["caller_hst_xid"] = observe_xid(caller_native_log)
                peer = answer.get("hst_xid", {})
                own = result["caller_hst_xid"]
                result["hst_xid_verified"] = bool(own["verified"] and peer.get("verified")
                    and own["rates"] == peer.get("rates", [])[::-1])
                if not result["hst_xid_verified"]:
                    result["hst_xid_error"] = "Missing bilateral native XID/MNP carrier proof"

            if recovery != "off":
                result["caller_recovery"] = library_recovery.observe(recovery, caller_native_log, answerer=False)
                result["library_recovery_verified"] = bool(
                    result["caller_recovery"]["verified"]
                    and answer.get("library_recovery", {}).get("verified")
                )
                if not result["library_recovery_verified"]:
                    result["library_recovery_error"] = "Bilateral native recovery or post-recovery payload evidence missing"

            if caller_name == answerer_name == "binmodem" and explicit_policy in ("lapm","mnp"):
                result["caller_bin_link"] = bin_link.observe(compression, explicit_policy, plan.get("bin_mnp_class"), result.get("caller_native", {}), caller_native_log)
                result["bin_link_verified"] = bool(result["caller_bin_link"]["verified"] and answer.get("bin_link", {}).get("verified"))
                if compression != "auto":
                    result["compression_verified"] = result["bin_link_verified"]
                if not result["bin_link_verified"]:
                    result["bin_link_error"] = "Missing bilateral native BinModem link/class/compression evidence"

            if caller_name == "libv90modem" and compression != "auto":
                result["caller_compression"] = observe_library_compression(compression, caller_native_log)
                result["compression_verified"] = bool(
                    result["caller_compression"]["verified"]
                    and answer.get("compression", {}).get("verified")
                )
                if not result["compression_verified"]:
                    result["compression_error"] = "Bilateral native library compression evidence missing"

            if v90_audio:
                result["caller_v90_audio"] = sip_audio.observe_v90(caller_native_log, v90_audio)
                result["answerer_v90_audio"] = answer.get("sip_audio", {})
            if audio:
                if caller_name == "libv90modem":
                    result["caller_sip_audio"] = sip_audio.observe_library(
                        caller_native_log, result.get("caller_sip", {}), plan["client_mode"])
                else:
                    observe_audio = (sip_audio.observe_binmodem if caller_name == "binmodem"
                                     else sip_audio.observe_dmodem)
                    result["caller_sip_audio"] = observe_audio(caller_native_log)
                result["sip_audio_verified"] = (
                    sip_audio.verified(audio, result["caller_sip_audio"])
                    and sip_audio.verified(audio, answer.get("sip_audio", {}))
                )
                if not result["sip_audio_verified"]:
                    result["sip_audio_error"] = "Bilateral negotiated G.711/ptime evidence missing"

            if plan.get("sip_media", {}).get("SIP_L16") == "yes":
                result["caller_l16"] = srtp_policy.observe_l16(caller_native_log)
                result["l16_verified"] = bool(
                    result["caller_l16"]["verified"]
                    and answer.get("l16", {}).get("verified")
                )
                if not result["l16_verified"]:
                    result["l16_error"] = "Bilateral L16 media evidence missing"

            if "SIP_RED" in plan.get("sip_media", {}):
                result["caller_red"] = srtp_policy.observe_red(
                    caller_native_log
                )
                result["red_verified"] = bool(
                    result["caller_red"]["verified"]
                    and answer.get("red", {}).get("verified")
                )

                if not result["red_verified"]:
                    raise RuntimeError("Bilateral RED evidence missing")

            if plan.get("srtp", False):
                result["caller_srtp"] = srtp_policy.observe(
                    caller_native_log
                )
                remote = answer.get("srtp", {})
                result["srtp_verified"] = bool(
                    result["caller_srtp"]["verified"]
                    and remote.get("verified")
                    and set(result["caller_srtp"]["suites"])
                    == set(remote.get("suites", []))
                )

                if not result["srtp_verified"]:
                    result["srtp_error"] = "Bilateral SRTP evidence missing"

            if plan.get("v92_training", "auto") != "auto":
                profile = plan["v92_training"]
                result["caller_v92_training"] = v92p.observe(
                    profile, "caller", caller_native_log
                )
                result["v92_training_verified"] = bool(
                    result["caller_v92_training"]["verified"]
                    and answer.get("v92_training", {}).get("verified")
                )
                if not result["v92_training_verified"]:
                    result["v92_training_error"] = (
                        "Missing bilateral V.92 training evidence"
                    )

            if plan.get("etc", "off") != "off":
                profile = plan["etc"]

                result["caller_etc"] = observe_etc(
                    profile, "caller", caller_native_log
                )

                result["etc_verified"] = bool(
                    result["caller_etc"]["verified"]
                    and result["caller_etc_connect"]["verified"]
                    and answer.get("etc", {}).get("verified")
                    and answer.get("etc_connect", {}).get("verified")
                )

                if not result["etc_verified"]:
                    result["etc_error"] = "Missing bilateral ETC evidence"

            if plan.get("mnp10", "off") != "off":
                profile = plan["mnp10"]
                result["caller_mnp10"] = observe_mnp10(
                    profile, caller_native_log
                )
                result["mnp10_verified"] = bool(
                    result["caller_mnp10"]["verified"]
                    and answer.get("mnp10", {}).get("verified")
                )

                if not result["mnp10_verified"]:
                    result["mnp10_error"] = (
                        "Bilateral native MNP10 evidence missing"
                    )

            if caller_name == "dmodem":
                result["hupcl_observed"] = (
                    "closed with HUPCL: hanging up"
                    in caller_native_log
                )
                hangup_evidence = result["hupcl_observed"]

            elif caller_name == "binmodem":
                native = result.get("caller_native", {})

                hangup_evidence = bool(
                    result.get("caller_native_hangup_observed")
                    and result.get("caller_natural_shutdown")
                    and result.get("caller_returncode") == 0
                    and native.get("termination") == "call_ended"
                    and native.get("success") is True
                    and native.get("rx_bytes") == args.size
                    and native.get("tx_bytes") == args.size
                )

            elif caller_name == "libv90modem":
                stats = result.get("caller_dsp_stats", {})
                sip = result.get("caller_sip", {})

                hangup_evidence = bool(
                    sip.get("invite_ok")
                    and sip.get("ack_sent")
                    and result.get("caller_sip_hangup_requested")
                    and (sip.get("remote_bye") if cleardown else
                         sip.get("bye_sent") and result.get("caller_sip_bye_confirmed"))
                    and result.get("caller_natural_shutdown")
                    and result.get("caller_returncode") == 0
                    and stats.get("rx_bytes") == args.size
                    and stats.get("tx_bytes") == args.size
                )

            else:
                hangup_evidence = bool(
                    result.get("caller_ath_observed")
                    and result.get("caller_natural_shutdown")
                    and result.get("caller_returncode") == 0
                )

            if cleardown:
                result["caller_cleardown"] = library_recovery.observe_cleardown(caller_native_log)
                result["library_cleardown_verified"] = bool(
                    result["caller_cleardown"]["verified"]
                    and answer.get("dsp_end_reason") == 3
                    and not answer.get("bye_received")
                    and result.get("caller_sip", {}).get("remote_bye")
                    and not result.get("caller_sip", {}).get("bye_sent")
                )
                hangup_evidence = hangup_evidence and result["library_cleardown_verified"]
                if not result["library_cleardown_verified"]:
                    result["library_cleardown_error"] = "Native bilateral cleardown not confirmed"

            result["caller_hangup_evidence"] = hangup_evidence

            remote_hangup = answerer_hangup_evidence(
                answerer_name,
                answer,
                args.size,
            )

            result["answerer_hangup_evidence"] = remote_hangup

            result["hangup_confirmed"] = (
                result.get("hangup_requested", False)
                and result.get("answerer_disconnected", False)
                and hangup_evidence
                and answer.get("connected", False)
                and remote_hangup
                and answer.get("returncode") == 0
            )

            result["answerer_byte_match"] = (
                answer.get("rx_bytes")
                == answer.get("tx_bytes")
                == args.size
            )

        except Exception as exc:
            result["answerer_result_error"] = str(exc)

        result["success"] = (
            result["data_success"]
            and result["hangup_confirmed"]
            and result.get("answerer_byte_match", False)
            and result.get(
                "answerer_result", {}
            ).get("success", False)
            and result.get("caller_returncode") == 0
            and result.get("answerer_returncode") == 0
            and not result.get("interrupted", False)
            and not any(
                key == "error"
                or key.endswith("_error")
                for key in result
            )
        )

        result["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

        result["capture"] = packet_capture.stop()
        from v120_xid import MODES as XID_MODES, observe as observe_xid_wire
        if caller_name == answerer_name == "v90modem" and plan["client_mode"] in XID_MODES:
            try:
                if not result["capture"].get("success"):
                    raise RuntimeError("V.120 XID qualification requires a complete PCAP")
                result["v120_xid"] = observe_xid_wire(packet_capture.path, v90_bearer.PROFILES[plan["client_mode"]][1])
                result["v120_xid_verified"] = result["v120_xid"]["verified"]
                if not result["v120_xid_verified"]:
                    raise RuntimeError("Missing bilateral FCS-valid XID response before UI data")
            except Exception as exc:
                result["v120_xid_error"] = str(exc)
                result["success"] = False


    result["client"] = {
        "returncode": result.get("caller_returncode"),
        "forced": bool(
            result.get("caller_stop_error")
            or result.get("caller_returncode") == -signal.SIGKILL
        ),
        "result": {
            key: result[key]
            for key in (
                "connected", "connect", "connect_reports", "roundtrip",
                "data_success", "hangup_requested",
                "hangup_confirmed", "hangup_error",
                "interrupted", "error",
            )
            if key in result
        },
    }

    if plan["error_control_policy"] != "auto":
        result["client"]["result"].update(
            result.get("caller_native_ec") or {}
        )

    if result.get("answerer_forced"):
        result["server"]["forced"] = True

    if result["client"]["forced"] or result["server"].get("forced"):
        result["success"] = False

    return result
