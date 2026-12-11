"""Explicit SRTP policy for direct software calls."""

import re
import sip_audio


def add_option(parser):
    sip_audio.add_option(parser)
    parser.add_argument(
        "--sip-l16", action="store_true",
        help="Prefer and require verified L16/8000 on a direct D-Modem V.ARC self-pair",
    )
    parser.add_argument(
        "--sip-red", type=int, choices=range(4), default=0,
        help="Number of RFC 2198 redundant audio blocks",
    )
    parser.add_argument(
        "--sip-jitter", type=int, default=None,
        help="D-Modem jitter buffer in milliseconds (20-1000)",
    )
    parser.add_argument(
        "--srtp", action="store_true",
        help="Require SRTP on a direct D-Modem V.34 or CLEARMODE call",
    )


def validate(enabled, caller, answerer, mode, policy):
    if enabled and (
        (caller, answerer) != ("dmodem", "dmodem")
        or mode not in ("v34", "clear")
        or policy != "lapm"
    ):
        raise ValueError(
            "SRTP requires a D-Modem V.34 or CLEARMODE "
            "self-pair with explicit LAPM"
        )
    return bool(enabled)


def observe(log):
    suites = re.findall(
        r"\bSRTP, (AES_(?:CM_128|256_CM)_HMAC_SHA1_(?:80|32))\b",
        log,
    )
    return {
        "suites": suites,
        "verified": bool(suites),
    }


def media_options(args, caller, answerer, mode, policy):
    red = getattr(args, "sip_red", 0)
    jitter = getattr(args, "sip_jitter", None)

    if red not in range(4):
        raise ValueError("Invalid SIP RED depth")

    if jitter is not None and not 20 <= jitter <= 1000:
        raise ValueError("SIP jitter must be 20-1000 ms")

    if red or jitter is not None:
        validate(True, caller, answerer, mode, policy)

    settings = {}
    if getattr(args, "sip_l16", False):
        if (caller, answerer, mode, policy) != ("dmodem", "dmodem", "varc", "auto"):
            raise ValueError("L16 requires a direct D-Modem V.ARC self-pair with automatic link policy")
        settings["SIP_L16"] = "yes"

    if red:
        settings["SIP_RED"] = str(red)

    if jitter is not None:
        settings["SIP_JITTER"] = str(jitter)

    return settings


def observe_red(log):
    counters = [
        {
            "lost_ms": int(lost),
            "recovered": int(recovered),
            "sent": int(sent),
        }
        for lost, recovered, sent in re.findall(
            r"audio: (\d+) ms lost \(played as silence\), "
            r"(\d+) packets recovered from redundancy, "
            r"(\d+) sent with it",
            log,
        )
    ]

    return {
        "counters": counters,
        "verified": any(c["sent"] > 0 for c in counters),
    }

def observe_l16(log):
    formats = re.findall(
        r"\bmedia up(?: \(early media\))?, (PCMU|PCMA|L16|CLEARMODE)\b", log
    )
    return {"formats": formats, "verified": bool(formats) and set(formats) == {"L16"}}
