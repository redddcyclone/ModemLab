"""Operational answerer controls for external peers, not self-pair qualification."""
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
                        help="Extra AT command on D-Modem/v90modem before answering (repeatable)")


def add_client_at(parser):
    parser.add_argument("--client-at", action="append", default=[],
                        help="Extra physical caller AT command before dialing (repeatable)")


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
    commands = at_commands(getattr(args, "answer_at", []))
    out = library_tuning.argv(library_tuning.settings(getattr(args, "library_answer", []), backend, mode, "answerer"), "--library-answer")
    if compression != "auto" or policy == "mnp":
        if backend not in ("dmodem", "binmodem", "libv90modem"):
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
        if backend not in ("binmodem", "libv90modem"):
            raise ValueError("Explicit G.711/ptime is supported by BinModem and libv90modem answerers")
        sip_audio.settings(args, backend, backend)
        if law is not None:
            out += ["--sip-law", law]
        if ptime is not None:
            out += ["--sip-ptime", str(ptime)]
    if commands:
        if backend not in ("dmodem", "v90modem"):
            raise ValueError("Extra answerer AT commands require an AT-controlled answerer")
        for command in commands:
            out += ["--answer-at", command]
    return out
