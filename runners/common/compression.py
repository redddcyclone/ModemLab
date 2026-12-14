# SPDX-License-Identifier: MIT
"""Explicit compression and link profiles."""

import re

LIB_MODES = ("v34", "v90", "v92")
LIB_PROFILES = ("auto", "none", "v42bis", "v44")

PROFILES = {
    "none": (0, 0, 0),
    "v42bis": (3, 0, 0),
    "v44": (0, 3, 0),
    "zstd": (3, 3, 1),
}

CHOICES = ("auto", *PROFILES, "adc", "mnp5", "mnp7")

TOKENS = {
    "none": None,
    "v42bis": "V42BIS",
    "v44": "V44",
    "zstd": "ZSTD",
    "adc": "ADC",
    "mnp5": "MNP5",
    "mnp7": "MNP7",
}

MNP_PROFILES = {
    "none": (2, 0),
    "mnp5": (1, 0),
    # The candidate upstream advertises MNP5 and MNP7 together with %C1.
    # Require the negotiated algorithm, not just the common AT setting.
    "mnp7": (1, 0),
    "v42bis": (2, 1),
}


def add_compression_option(parser):
    parser.add_argument(
        "--compression",
        choices=CHOICES,
        default="auto",
        help="Explicit native compression profile",
    )


def validate_compression(profile, caller, answerer, mode, policy):
    if profile not in CHOICES:
        raise ValueError("Unknown compression profile")

    if caller == answerer == "v90modem":
        if profile == "auto":
            return profile
        if mode not in ("v22bis", "v32", "v32bis", "v34", "v90", "v92") or (
            (policy == "lapm" and profile not in ("none", "v42bis", "v44")) or
            (policy == "mnp" and profile not in ("none", "mnp5")) or
            policy not in ("lapm", "mnp")
        ):
            raise ValueError("Unsupported v90modem compression/link profile")
        return profile

    if caller == answerer == "binmodem":
        if profile == "auto" and policy in ("auto", "raw"):
            return profile
        from bin_link import validate
        validate(profile, policy, mode)
        return profile

    if profile == "auto" and policy != "mnp":
        return profile

    if caller == answerer == "libv90modem":
        if policy == "mnp" and profile == "auto":
            from error_control import LIB_MNP_ANSWER_MODES
            if mode in LIB_MNP_ANSWER_MODES:
                # Self-pair planner still rejects MNP origination.
                return profile
        if mode not in LIB_MODES or policy != "lapm" or profile not in LIB_PROFILES:
            raise ValueError("Library compression requires V.34/V.90/V.92 and LAPM (none/v42bis/v44)")
        return profile

    if (
        caller != "dmodem"
        or answerer != "dmodem"
        or mode != "v34"
    ):
        raise ValueError(
            "Explicit compression requires a D-Modem V.34 self-pair"
        )

    if policy == "mnp":
        if profile not in MNP_PROFILES:
            raise ValueError(
                "MNP requires explicit none, mnp5, mnp7 or v42bis"
            )
    elif policy != "lapm" or profile in ("mnp5", "mnp7"):
        raise ValueError("Unsupported compression/link combination")

    return profile


def configure_compression(
    profile, command, policy="lapm", role="caller"
):
    if profile == "auto":
        return None

    settings = {}

    def register(number, value):
        command(f"ATS{number}={value}")
        response = command(f"ATS{number}?")

        values = [
            int(line.strip())
            for line in response
            if line.strip().isdigit()
        ]

        if values != [value]:
            raise RuntimeError(
                f"S{number} readback mismatch: {response!r}"
            )

        settings[f"S{number}"] = value

    if policy == "mnp":
        c, s114 = MNP_PROFILES[profile]

        register(113, 0)
        register(114, s114)

        command(f"AT%C{c}")
        settings["%C"] = c

    else:
        if profile == "adc":
            if role not in ("caller", "answerer"):
                raise ValueError("Invalid ADC endpoint role")

            register(46, 138)

            ds, ds44, dsz = (
                (3, 0, 0) if role == "caller"
                else (0, 3, 0)
            )
        else:
            ds, ds44, dsz = PROFILES[profile]

        command("AT%C2")

        parameters = {
            "DS": f"{ds},0,2048,34",
            "DS44": f"{ds44},0,0,4096,4096,255,255,12288,12288",
            "DSZ": f"{dsz},1",
        }

        for name, value in parameters.items():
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

        settings.update(parameters)

    command(r"AT\V1")

    return {
        "requested": profile,
        "policy": policy,
        "role": role,
        "settings": settings,
        "configuration_verified": True,
    }


def verify_compression(profile, connect, policy="lapm"):
    if profile == "auto":
        return None

    tokens = [
        token.strip().upper()
        for token in connect.split("/")
    ]

    wanted = [policy.upper()]
    expected = TOKENS[profile]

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
        "policy": policy,
        "evidence": connect,
        "verified": True,
    }

def observe_library_compression(profile, log):
    """Require native reset marker and actual CONNECTED status, not a request."""
    if profile == "auto":
        return None
    wanted = {"none": ("none", 0, 0), "v42bis": ("V.42bis", 1, 1),
              "v44": ("V.44", 1, 1)}[profile]
    states = [(alg, int(tx), int(rx)) for alg, tx, rx in re.findall(
        r"^EC state=CONNECTED reason=\d+ compression=(\S+) tx=(\d+) rx=(\d+) ",
        log, re.M)]
    marker = f"MODEMLAB_COMPRESSION_APPLIED {profile}"
    configured = marker in log.splitlines()
    lapm = set(re.findall(r"^MODEMLAB_EC_PROTOCOL (\S+)$", log, re.M)) == {"lapm"}
    return {"requested": profile, "configuration_verified": configured,
            "states": [{"algorithm": alg, "tx": tx, "rx": rx} for alg, tx, rx in states],
            "verified": bool(configured and lapm and states and all(row == wanted for row in states))}
