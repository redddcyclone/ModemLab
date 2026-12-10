# SPDX-License-Identifier: MIT
"""Explicit D-Modem LAPM compression selection."""

PROFILES = {
    "none": (0, 0, 0),
    "v42bis": (3, 0, 0),
    "v44": (0, 3, 0),
    "zstd": (3, 3, 1),
}

CHOICES = ("auto", *PROFILES)

TOKENS = {
    "none": None,
    "v42bis": "V42BIS",
    "v44": "V44",
    "zstd": "ZSTD",
}


def add_compression_option(parser):
    parser.add_argument(
        "--compression",
        choices=CHOICES,
        default="auto",
        help="Explicit D-Modem LAPM compression profile",
    )


def validate_compression(profile, caller, answerer, mode, policy):
    if profile not in CHOICES:
        raise ValueError("Unknown compression profile")

    if profile != "auto" and (
        caller != "dmodem"
        or answerer != "dmodem"
        or mode != "v34"
        or policy != "lapm"
    ):
        raise ValueError(
            "Explicit compression currently requires "
            "D-Modem V.34 self-pair with LAPM"
        )

    return profile


def configure_compression(profile, command):
    if profile == "auto":
        return None

    ds, ds44, dsz = PROFILES[profile]

    settings = {
        "DS": f"{ds},0,2048,34",
        "DS44": f"{ds44},0,0,4096,4096,255,255,12288,12288",
        "DSZ": f"{dsz},1",
    }

    command("AT%C2")

    for name, value in settings.items():
        command(f"AT+{name}={value}")
        response = command(f"AT+{name}?")
        normalized = [
            "".join(line.split()).upper()
            for line in response
        ]

        if normalized.count(f"+{name}:{value}") != 1:
            raise RuntimeError(
                f"Compression readback mismatch: "
                f"{name}: {response!r}"
            )

    command(r"AT\V1")

    return {
        "requested": profile,
        "settings": settings,
        "configuration_verified": True,
    }


def verify_compression(profile, connect):
    if profile == "auto":
        return None

    tokens = [
        token.strip().upper()
        for token in connect.split("/")
    ]

    expected = TOKENS[profile]

    wanted = ["LAPM"]
    if expected is not None:
        wanted.append(expected)

    if not tokens[0].startswith("CONNECT "):
        raise RuntimeError("Missing native CONNECT evidence")

    if tokens[1:] != wanted:
        raise RuntimeError(
            f"Compression negotiation mismatch: "
            f"requested={profile}, connect={connect!r}"
        )

    return {
        "requested": profile,
        "observed": profile,
        "evidence": connect,
        "verified": True,
    }
