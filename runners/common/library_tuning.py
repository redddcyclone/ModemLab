"""Direct access to public libv90modem configuration fields."""
import re

# Fields and limits from the pinned public v90modem.h. The bridge transports
# G.711, so codec_linear_rx is deliberately not exposed as a user preference.
FIELDS = {
    "tx_level": (0, 16384),
    "max_tx_code": (0, 31),
    "max_down_bps": (0, 60000),
    "max_up_bps": (0, 60000),
    "echo_delay": (-1, 4000),
    "send_ci": (0, 1),
    "k56_shift": (0, 23),
    "qc_level_db10": (-180, 0),
}


def add_answer_option(parser):
    parser.add_argument("--library-answer", action="append", default=[], metavar="FIELD=VALUE",
                        help="Set native libv90modem answerer config (repeatable)")


def add_caller_option(parser):
    parser.add_argument("--library-caller", action="append", default=[], metavar="FIELD=VALUE",
                        help="Set native libv90modem software caller config (repeatable)")


def settings(values, backend, mode, role):
    values = values or []
    if not values:
        return {}
    if backend != "libv90modem":
        raise ValueError(f"Library tuning requires libv90modem {role}")
    out = {}
    for item in values:
        key, sep, raw = item.partition("=")
        if not sep or key not in FIELDS or key in out or not re.fullmatch(r"-?[0-9]+", raw):
            raise ValueError(f"Unknown, duplicate or malformed library config: {item}")
        value = int(raw)
        lo, hi = FIELDS[key]
        if not lo <= value <= hi:
            raise ValueError(f"Library {key} must be in {lo}..{hi}")
        if key == "send_ci" and role != "caller":
            raise ValueError("send_ci applies only to the library caller")
        if key in ("max_tx_code", "qc_level_db10", "k56_shift") and role != "answerer":
            raise ValueError(f"{key} applies only to the library answerer")
        if key == "max_tx_code" and mode not in ("v90", "v92"):
            raise ValueError("max_tx_code requires V.90 or V.92")
        if key == "qc_level_db10" and (mode != "v92" or value not in (0, -95, -120, -150, -180)):
            raise ValueError("qc_level_db10 requires V.92 and one of 0,-95,-120,-150,-180")
        if key == "k56_shift" and not mode.startswith("k56"):
            raise ValueError("k56_shift requires K56flex")
        out[key] = value
    return out


def environment(values):
    # Set every variable, clearing stale inherited values.
    return {"MODEMLAB_LIB_CFG_" + key.upper(): str(values[key]) if key in values else ""
            for key in FIELDS}


def argv(values, flag):
    return [part for key, value in values.items() for part in (flag, f"{key}={value}")]
