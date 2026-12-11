# SPDX-License-Identifier: MIT
"""Shared D-Modem ISDN data call profiles."""

import re

V110_RATES = {
    300: 65,
    1200: 66,
    2400: 68,
    4800: 70,
    9600: 71,
    14400: 75,
    19200: 79,
    28800: 80,
    38400: 81,
    56000: 83,
}

# User rate, CBST speed, bearer name, B2, native link.
ISDN_PROFILES = {
    "clear": (64000, 0, 0, 7, None),
    **{
        f"v110-{rate}": (rate, code, 0, 7, None)
        for rate, code in V110_RATES.items()
    },
    "clear-x75": (64000, 0, 0, 0, "X.75"),
    "clear-v120": (64000, 0, 0, 9, "V.120"),
    "v110-x75-9600": (9600, 71, 1, 0, "X.75"),
    "v110-v120-19200": (19200, 79, 1, 9, "V.120"),
}


def validate_isdn_policy(mode, policy):
    rate, _, _, _, link = ISDN_PROFILES[mode]

    if link is not None:
        if policy != "auto":
            raise ValueError(
                f"{mode} requires its native link policy (auto)"
            )
    elif rate == 56000:
        if policy != "lapm":
            raise ValueError(
                "V.110 56000 currently requires LAPM"
            )
    elif policy not in ("raw", "lapm"):
        raise ValueError(
            "CLEARMODE requires explicit RAW or LAPM policy"
        )


# These rates have an unambiguous framed V.110 rate indication.
AUTO_RATE_MODES = frozenset(
    f"v110-{rate}" for rate in (1200, 2400, 4800, 9600, 19200, 38400)
)


def add_option(parser):
    parser.add_argument(
        "--isdn-auto-rate", action="store_true",
        help="Let a direct D-Modem answerer detect the framed V.110 rate",
    )


def validate_auto_rate(enabled, mode, caller, answerer):
    if enabled and ((caller, answerer) != ("dmodem", "dmodem")
                    or mode not in AUTO_RATE_MODES):
        raise ValueError("Automatic V.110 rate detection requires an unambiguous framed V.110 D-Modem self-pair")
    return bool(enabled)


def configure_isdn(mode, command, *, auto_rate=False):
    rate, speed, bearer, b2, link = ISDN_PROFILES[mode]

    if auto_rate:
        validate_auto_rate(True, mode, "dmodem", "dmodem")
        speed = 0

    for name, value in (
        ("B2", str(b2)),
        ("CBST", f"{speed},{bearer},0"),
    ):
        command(f"AT+{name}={value}")
        response = command(f"AT+{name}?")

        values = [
            "".join(line.split()).upper()
            for line in response
        ]

        if values.count(f"+{name}:{value}") != 1:
            raise RuntimeError(
                f"ISDN {name} readback mismatch: {response!r}"
            )

    if link is not None:
        command(r"AT\V1")

    result = {
        "rate_bps": rate,
        "b2": b2,
        "cbst": [speed, bearer, 0],
        "link": link,
        "configuration_verified": True,
        "automatic_rate": auto_rate,
    }

    print(
        "[PASS] ISDN configuration verified:",
        result,
        flush=True,
    )

    return result


def verify_isdn_connect(mode, connect):
    rate, _, _, _, link = ISDN_PROFILES[mode]

    match = re.match(
        r"^CONNECT\s+(\d+)(?:\b|/)",
        connect.upper(),
    )

    if match is None or int(match.group(1)) != rate:
        raise RuntimeError(
            f"ISDN rate mismatch: expected {rate}, got {connect!r}"
        )

    if link is not None:
        protocols = [
            token.strip()
            for token in connect.upper().split("/")[1:]
        ]

        if link not in protocols:
            raise RuntimeError(
                f"ISDN link mismatch: expected {link}, got {connect!r}"
            )
