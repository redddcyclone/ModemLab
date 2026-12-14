"""Operational answerer controls for external peers, not self-pair qualification."""
import re
from compression import validate_compression
from mnp10 import validate_mnp10
from etc_profiles import validate_etc
import library_options
import library_recovery
import bin_link
import sip_audio
import library_tuning


def at_commands(values):
    commands = list(values or [])
    for value in commands:
        if not isinstance(value, str) or not value.upper().startswith("AT") or any(not 32 <= ord(c) <= 126 for c in value):
            raise ValueError("Native AT commands must be single printable ASCII AT command lines")
    return commands


def add_answer_at(parser):
    parser.add_argument("--answer-at", action="append", default=[],
                        help="Extra AT command on D-Modem/v90modem/BinModem before answering (repeatable)")


def add_client_at(parser):
    parser.add_argument("--client-at", action="append", default=[],
                        help="Extra caller AT command before dialing (repeatable)")


def add_answer_dsp(parser):
    parser.add_argument("--answer-dsp", action="append", default=[], metavar="KEY=VALUE",
                        help="Override native DSP environment on the answerer (repeatable)")


def add_caller_dsp(parser):
    parser.add_argument("--caller-dsp", action="append", default=[], metavar="KEY=VALUE",
                        help="Override native DSP environment on a software caller (repeatable)")


def dsp_environment(values, backend):
    prefixes = {"dmodem": ("DSP_",), "v90modem": ("ME_", "VPCM_", "V90_", "V92_"),
                "binmodem": ("BINMODEM_",)}.get(backend, ())
    out = {}
    # Keep transport/role/framing and recording paths owned by the adapter.
    reserved = {"ME_V90_ROLE", "ME_CLEARMODE", "ME_DATA_FRAMING", "VPCM_G711_TAP_DIR"}
    for item in values or []:
        key, sep, value = item.partition("=")
        if (not sep or not prefixes or not key.startswith(prefixes) or key in reserved
                or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or key in out
                or any(not 32 <= ord(c) <= 126 for c in value)):
            raise ValueError(f"Invalid or reserved native DSP setting: {key!r} for {backend}")
        out[key] = value
    return out


def add_sip_options(parser, role):
    parser.add_argument("--" + role + "-sip", action="append", default=[], metavar="KEY=VALUE",
                        help="Native D-Modem SIP/media option (repeatable)")


def sip_environment(values, backend):
    allowed = {
        "SIP_TCP": ("yes", "no"),
        "SIP_RED": ("no", "1", "2", "3"),
        "SIP_L16": ("yes", "no"),
        "SIP_T38": ("yes", "no", "tcp", "rtp"),
        "SIP_V150": ("yes", "no"),
        "SIP_V152": ("yes", "no"),
        "SIP_SRTP": ("require", "no"),
        "SIP_CLEARMODE": ("yes", "no"),
    }
    out = {}
    for item in values or []:
        key, sep, value = item.partition("=")
        if backend != "dmodem" or not sep or key in out:
            raise ValueError("Native SIP overrides require D-Modem and unique KEY=VALUE")
        if key == "SIP_JITTER":
            valid = value.isdigit() and 20 <= int(value) <= 1000
        else:
            valid = value in allowed.get(key, ())
        if not valid:
            raise ValueError(f"Unsupported native SIP setting: {item}")
        out[key] = value
    return out


def dsp_argv(values, flag):
    return [part for key, value in values.items() for part in (flag, f"{key}={value}")]


def v90_compression(profile, policy, mode, command):
    validate_compression(profile, "v90modem", "v90modem", mode, policy)
    if profile == "auto":
        return {}
    ds, ds44, mnp5 = {
        "none": (0, 0, 0), "v42bis": (3, 0, 0),
        "v44": (0, 3, 0), "mnp5": (0, 0, 1),
    }[profile]
    settings = {"DS": f"{ds},0,2048,34",
                "DS44": f"{ds44},0,0,4096,4096,255,255,12288,12288",
                "MNP5": str(mnp5)}
    for key, value in settings.items():
        command(f"AT+{key}={value}")
        # Retain actual native readback; do not require a presentation format.
        command(f"AT+{key}?")
    return settings


def endpoint_at(values, backend, role):
    commands = at_commands(values)
    if commands and backend not in ("dmodem", "v90modem", "binmodem"):
        raise ValueError(f"Extra AT commands require an AT-controlled {role}")
    return commands


def add_bin_answer_options(parser):
    parser.add_argument("--bin-answer-pcm-upstream", choices=("auto", "on", "off"), default="auto",
                        help="Control BinModem answerer V.92 PCM upstream")


def add_bin_caller_options(parser):
    parser.add_argument("--bin-caller-pcm-upstream", choices=("auto", "on", "off"), default="auto",
                        help="Control BinModem caller V.92 PCM upstream")
    parser.add_argument("--bin-caller-qc", choices=("auto", "off", "always"), default="auto",
                        help="Control BinModem caller V.92 Quick Connect")


def bin_environment(backend, mode, pcm="auto", qc="auto"):
    if (pcm != "auto" or qc != "auto") and (backend != "binmodem" or mode != "v92"):
        raise ValueError("BinModem PCM/Quick Connect controls require BinModem V.92")
    env = {}
    if pcm != "auto":
        env["BINMODEM_V92_PCM_UP"] = "1" if pcm == "on" else "0"
    if qc != "auto":
        env["BINMODEM_V92_QC"] = "0" if qc == "off" else "always"
    return env


def bin_answer_argv(args):
    pcm = getattr(args, "bin_answer_pcm_upstream", "auto")
    bin_environment(args.server, args.mode, pcm)
    return [] if pcm == "auto" else ["--bin-answer-pcm-upstream", pcm]


def answer_options(values, mode):
    values = library_options.validate(values, "libv90modem", "libv90modem", mode)
    for value in values:
        if library_options.OPTIONS[value][1] == "caller":
            raise ValueError(f"Library option {value} applies to the caller only")
    return values


def external_options(args, policy, size=None):
    backend, mode = args.server, args.mode
    compression = getattr(args, "compression", "auto")
    mnp10 = getattr(args, "mnp10", "off")
    etc = getattr(args, "etc", "off")
    cls = getattr(args, "bin_mnp_class", None)
    options = getattr(args, "library_option", [])
    recovery = getattr(args, "library_recovery", "off")
    law = getattr(args, "sip_law", None)
    ptime = getattr(args, "sip_ptime", None)
    commands = endpoint_at(getattr(args, "answer_at", []), backend, "answerer")
    out = library_tuning.argv(library_tuning.settings(getattr(args, "library_answer", []), backend, mode, "answerer", policy, compression), "--library-answer")
    if compression != "auto" or policy == "mnp":
        if backend not in ("dmodem", "binmodem", "libv90modem", "v90modem"):
            raise ValueError("Explicit compression/MNP is not implemented for this answerer")
        validate_compression(compression, backend, backend, mode, policy)
        if compression != "auto":
            out += ["--compression", compression]
    if cls is not None:
        if backend != "binmodem":
            raise ValueError("MNP class ceiling requires BinModem")
        bin_link.validate(compression, policy, mode, cls)
        out += ["--bin-mnp-class", str(cls)]
    if mnp10 != "off":
        validate_mnp10(mnp10, backend, backend, mode, policy, compression)
        out += ["--mnp10", mnp10]
    if etc != "off":
        validate_etc(etc, backend, backend, mode, policy, compression, mnp10)
        out += ["--etc", etc]
    if options:
        if backend != "libv90modem":
            raise ValueError("Native library options require libv90modem answerer")
        for option in answer_options(options, mode):
            out += ["--library-option", option]
    if recovery != "off":
        library_recovery.validate(recovery, backend, backend, mode, policy, size)
        out += ["--library-recovery", recovery]
    if law is not None or ptime is not None:
        if backend not in ("binmodem", "libv90modem", "v90modem"):
            raise ValueError("Explicit G.711/ptime is supported by BinModem, libv90modem and v90modem answerers")
        sip_audio.settings(args, backend, backend)
        if law is not None:
            out += ["--sip-law", law]
        if ptime is not None:
            out += ["--sip-ptime", str(ptime)]
    for command in commands:
        out += ["--answer-at", command]
    out.extend(bin_answer_argv(args))
    out.extend(dsp_argv(sip_environment(getattr(args, "answer_sip", []), backend), "--answer-sip"))
    out.extend(dsp_argv(dsp_environment(getattr(args, "answer_dsp", []), backend), "--answer-dsp"))
    return out
