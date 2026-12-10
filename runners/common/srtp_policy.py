"""Explicit SRTP policy for direct software calls."""

import re


def add_option(parser):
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
