# SPDX-License-Identifier: MIT
"""Explicit MNP10 negotiation and native protocol evidence."""

import re

CHOICES = ("off", "native", "upgrade")


def add_mnp10_option(parser):
    parser.add_argument(
        "--mnp10",
        choices=CHOICES,
        default="off",
        help="Explicit native MNP10 or V.42-to-MNP10 upgrade",
    )


def validate_mnp10(profile, caller, answerer, mode, policy, compression):
    if profile not in CHOICES:
        raise ValueError("Unknown MNP10 profile")

    if profile == "off":
        return profile

    if (caller, answerer, mode) != ("dmodem", "dmodem", "v34"):
        raise ValueError("MNP10 requires a direct D-Modem V.34 self-pair")

    expected = (
        ("mnp", "none") if profile == "native"
        else ("auto", "auto")
    )

    if (policy, compression) != expected:
        raise ValueError(
            f"MNP10 {profile} requires "
            f"error-control={expected[0]}, compression={expected[1]}"
        )

    return profile


def configure_mnp10(profile, command):
    if profile == "off":
        return None

    if profile not in CHOICES:
        raise ValueError("Unknown MNP10 profile")

    settings = {
        "S113": 3,
        "S114": 0,
        "%C": 0,
        "-K": 1 if profile == "upgrade" else 0,
        "+ES": "3,2,4" if profile == "upgrade" else "4,4,6",
    }

    for register in ("S113", "S114"):
        expected = settings[register]
        command(f"AT{register}={expected}")
        lines = command(f"AT{register}?")

        values = [
            int(line.strip())
            for line in lines
            if line.strip().isdigit()
        ]

        if values != [expected]:
            raise RuntimeError(f"{register} readback mismatch: {lines!r}")

    command("AT%C0")
    command(f"AT-K{settings['-K']}")
    command("AT+ES=" + settings["+ES"])

    lines = [
        "".join(line.split()).upper()
        for line in command("AT+ES?")
    ]

    if lines.count("+ES:" + settings["+ES"]) != 1:
        raise RuntimeError("MNP10 +ES readback mismatch")

    command("AT+ER=1")

    lines = [
        "".join(line.split()).upper()
        for line in command("AT+ER?")
    ]

    if lines.count("+ER:1") != 1:
        raise RuntimeError("MNP10 +ER readback mismatch")

    command(r"AT\V1")

    return {
        "requested": profile,
        "settings": settings,
        "readback_verified": ["S113", "S114", "+ES", "+ER"],
        "configuration_verified": True,
    }


def observe_mnp10(profile, log):
    agreed = [
        line.strip()
        for line in log.splitlines()
        if "mnp10: agreed:" in line.lower()
    ]

    rungs = re.findall(
        r"mnp10:\s+(\d+) rungs, on (-?\d+) \(([^)]*)\)",
        log, re.I,
    )

    counters = re.findall(
        r"mnp:\s+(\d+) LTs sent \((\d+) again\), (\d+) received",
        log, re.I,
    )

    upgraded = bool(re.search(
        r"mnp:\s+upgraded from V\.42", log, re.I
    ))

    active = any(
        int(count) > 0 and int(index) >= 0
        for count, index, _ in rungs
    )

    transferred = any(
        int(tx) > 0 and int(rx) > 0
        for tx, _, rx in counters
    )

    verified = bool(
        agreed
        and active
        and transferred
        and upgraded == (profile == "upgrade")
    )

    return {
        "requested": profile,
        "negotiation": agreed,
        "rate_rungs": [
            {
                "count": int(count),
                "index": int(index),
                "carrier": carrier,
            }
            for count, index, carrier in rungs
        ],
        "lt_counters": [
            {
                "sent": int(tx),
                "retransmissions": int(retry),
                "received": int(rx),
            }
            for tx, retry, rx in counters
        ],
        "rate_shifts": [
            int(n) for n in re.findall(
                r"mnp10:\s+(\d+) rate shifts", log, re.I
            )
        ],
        "upgraded_from_v42": upgraded,
        "verified": verified,
    }
