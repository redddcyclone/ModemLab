# SPDX-License-Identifier: MIT
"""D-Modem Enhanced Throughput Cellular profiles."""

import re

CHOICES = ("off", "landline", "cellular")


def add_etc_option(parser):
    parser.add_argument(
        "--etc", choices=CHOICES, default="off",
        help="D-Modem Enhanced Throughput Cellular profile",
    )


def validate_etc(profile, caller, answerer, mode, policy, compression, mnp10):
    if profile not in CHOICES:
        raise ValueError("Unknown ETC profile")

    if profile != "off" and (
        (caller, answerer, mode) != ("dmodem", "dmodem", "v32bis")
        or policy != "auto"
        or compression != "auto"
        or mnp10 != "off"
    ):
        raise ValueError(
            "ETC requires a D-Modem V.32bis self-pair "
            "with native link and compression policies"
        )

    return profile


def factory_command(profile, role):
    if role not in ("caller", "answerer"):
        raise ValueError("Unknown ETC endpoint role")

    if profile == "off":
        return None

    if role == "answerer":
        return "AT&F6"

    return "AT&F5" if profile == "cellular" else None


def configure_etc(profile, role, command):
    expected = (
        176 if role == "answerer"
        else 238 if profile == "cellular"
        else 0
    )

    lines = command("ATS116?")

    values = [
        int(line.strip())
        for line in lines
        if line.strip().isdigit()
    ]

    if values != [expected]:
        raise RuntimeError(
            f"ETC S116 readback mismatch: {lines!r}"
        )

    command(r"AT\V1")

    return {
        "profile": profile,
        "role": role,
        "factory_command": factory_command(profile, role),
        "s116": expected,
        "configuration_verified": True,
    }


def verify_etc_connect(profile, connect):
    tokens = connect.upper().split("/")
    cellular = profile == "cellular"

    if (
        not tokens[0].startswith("CONNECT ")
        or "LAPM" not in tokens[1:]
        or ("ETC" in tokens[1:]) != cellular
    ):
        raise RuntimeError(
            f"ETC negotiation mismatch: {profile}: {connect!r}"
        )

    return {
        "profile": profile,
        "connect": connect,
        "active": cellular,
        "verified": True,
    }


def observe_etc(profile, role, log):
    detected = "ETC: the caller's 1500 Hz tone, ETC on" in log

    n401 = [
        [int(tx), int(rx)]
        for tx, rx in re.findall(
            r"ec: XID [^\n]*?N401 (\d+)/(\d+)", log
        )
    ]

    cellular = profile == "cellular"

    verified = bool(n401) and (
        not cellular or n401[-1] == [64, 64]
    )

    if role == "answerer":
        verified = verified and detected == cellular

    return {
        "profile": profile,
        "role": role,
        "calling_tone_detected": detected,
        "n401": n401,
        "verified": verified,
    }
