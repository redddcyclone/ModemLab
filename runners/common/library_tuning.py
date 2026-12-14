"""Direct access to public libv90modem configuration fields."""
import re
from error_control import LIB_MNP_ANSWER_MODES

# Public v90m_ec_cfg fields, distinct from the DSP configuration.
EC_FIELDS = {
    "ec_detect": (0, 1),
    "ec_fallback": (0, 1),
    "ec_t400_ms": (0, 2147483647),
    "ec_establish_ms": (0, 2147483647),
    "ec_comp_policy": (0, 2),
    "lapm_use_xid": (0, 1),
    "lapm_k_tx": (1, 32),
    "lapm_k_rx": (1, 127),
    "lapm_n401_tx": (1, 256),
    "lapm_n401_rx": (1, 256),
    "lapm_fcs32": (0, 1),
    "lapm_v42bis_tx": (0, 1),
    "lapm_v42bis_rx": (0, 1),
    "lapm_v42bis_p1": (512, 2048),
    "lapm_v42bis_p2": (6, 250),
    "lapm_v44_tx": (0, 1),
    "lapm_v44_rx": (0, 1),
    "lapm_v44_p1_tx": (256, 2048),
    "lapm_v44_p1_rx": (256, 2048),
    "lapm_v44_p2_tx": (32, 255),
    "lapm_v44_p2_rx": (32, 255),
    "lapm_v44_p3_tx": (512, 8192),
    "lapm_v44_p3_rx": (512, 8192),
    "lapm_t401_ms": (1, 2147483647),
    "lapm_t403_ms": (0, 2147483647),
    "lapm_n400": (1, 2147483647),
    "mnp_enable": (0, 1),
    "mnp_k": (1, 8),
    "mnp_n401": (1, 256),
    "mnp_opt": (0, 3),
    "mnp_framing": (2, 3),
    "mnp_t401_min_ms": (500, 60000),
    "mnp_n400": (1, 255),
}
EC_MODES = ("v22-1200", "v22bis", "v32", "v32bis", "v32terbo", "v34",
            "v90", "v92", "vfc", "b212", "hst", "hst-xid", "x2", "k56")
COMPRESSION_FLAGS = ("lapm_v42bis_tx", "lapm_v42bis_rx", "lapm_v44_tx", "lapm_v44_rx")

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
    # Host-side native spectrum attachment, not a v90m_cfg field.
    "startup_spectrum": (0, 1),
    **EC_FIELDS,
}


def add_answer_option(parser):
    parser.add_argument("--library-answer", action="append", default=[], metavar="FIELD=VALUE",
                        help="Set native libv90modem answerer config (repeatable)")


def add_caller_option(parser):
    parser.add_argument("--library-caller", action="append", default=[], metavar="FIELD=VALUE",
                        help="Set native libv90modem software caller config (repeatable)")


def settings(values, backend, mode, role, policy="auto", compression="auto"):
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
    link = {key: value for key, value in out.items() if key in EC_FIELDS}
    if link:
        base_mode = "v32bis" if mode.startswith("v32bis-") else mode
        if base_mode not in EC_MODES or policy == "raw":
            raise ValueError("Library EC fields require a native error-control endpoint")
        hst = base_mode in ("hst", "hst-xid")
        if "ec_establish_ms" in link and role != "answerer":
            raise ValueError("ec_establish_ms applies only to the answerer")
        if "lapm_use_xid" in link and role != "caller":
            raise ValueError("lapm_use_xid applies only to the caller")
        if "ec_fallback" in link and (policy != "auto" or hst):
            raise ValueError("ec_fallback cannot override an explicit link policy or HST")
        if "ec_detect" in link and (policy == "mnp" or hst or base_mode == "v92" or link.get("mnp_enable") == 1):
            raise ValueError("ec_detect cannot override native MNP/HST/V.92 detection")
        if compression != "auto" and any(key in link for key in COMPRESSION_FLAGS):
            raise ValueError("Directional compression flags require --compression auto")
        if "mnp_enable" in link and (role != "answerer" or policy != "auto" or base_mode not in LIB_MNP_ANSWER_MODES):
            raise ValueError("mnp_enable requires auto policy on a conventional MNP answerer")
        mnp_active = hst or (role == "answerer" and base_mode in LIB_MNP_ANSWER_MODES
                            and (policy == "mnp" or link.get("mnp_enable") == 1))
        if any(key.startswith("mnp_") and key != "mnp_enable" for key in link) and not mnp_active:
            raise ValueError("MNP fields require native HST or enabled MNP answering")
        if policy == "mnp" and any(key.startswith("lapm_") or key == "ec_comp_policy" for key in link):
            raise ValueError("LAPM parameters do not configure a required MNP link")
    return out


def environment(values):
    # Set every variable, clearing stale inherited values.
    return {"MODEMLAB_LIB_CFG_" + key.upper(): str(values[key]) if key in values else ""
            for key in FIELDS}


def argv(values, flag):
    return [part for key, value in values.items() for part in (flag, f"{key}={value}")]
