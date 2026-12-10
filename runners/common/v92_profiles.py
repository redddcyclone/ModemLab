# SPDX-License-Identifier: MIT
"""Explicit V.92 training and fast parameter exchange profiles."""

import re

CHOICES = (
    "auto", "full", "short", "quick",
    "fpe-caller", "fpe-answerer",
)


def add_option(parser):
    parser.add_argument(
        "--v92-training", choices=CHOICES, default="auto",
        help="Explicit D-Modem V.92 training/FPE profile",
    )


def validate(profile, caller, answerer, mode, policy, compression, mnp10, etc):
    if profile not in CHOICES:
        raise ValueError("Unknown V.92 training profile")

    if profile != "auto" and (
        (caller, answerer, mode) != ("dmodem", "dmodem", "v92")
        or policy != "auto"
        or compression != "auto"
        or mnp10 != "off"
        or etc != "off"
    ):
        raise ValueError(
            "Explicit V.92 training requires a D-Modem V.92 "
            "self-pair with native link policies"
        )

    return profile


def configure(profile, role, env):
    if profile == "auto":
        return {}

    if profile not in CHOICES or role not in ("caller", "answerer"):
        raise ValueError("Invalid V.92 configuration")

    for key in (
        "DSP_V92A_FPE", "DSP_V92_FPE",
        "DSP_V92_MOH_REQ", "DSP_V92_RENEG",
    ):
        env.pop(key, None)

    settings = {
        "DSP_V92": "1",
        "DSP_V92_PCMUP": "1",
        "DSP_V92A_QC": "1" if profile == "quick" else "0",
        "DSP_V92_QC": "1" if profile == "quick" else "0",
        "DSP_V92_SHORT2": "0" if profile == "full" else "1",
    }

    if profile == "fpe-caller" and role == "caller":
        settings["DSP_V92A_FPE"] = "3000c"

    if profile == "fpe-answerer" and role == "answerer":
        settings["DSP_V92_FPE"] = "3000"

    env.update(settings)
    return settings


def observe(profile, role, log):
    native = [
        line.strip()
        for line in log.splitlines()
        if "v34: V.92 connect " in line
    ]

    short = "v34: V.92 short phase 2" in log

    if role == "caller":
        quick = (
            "v34: V.92 QCA1d: quick connect" in log
            and "v34: V.92 ANSpcm: TONEq" in log
        )
        fpe = "v34: V.92 fast parameter exchange done" in log
    else:
        quick = (
            "v34: TONEq heard" in log
            and "v34: TONEq ended" in log
        )
        fpe = bool(re.search(
            r"v92: fast parameter exchange [1-9]\d* done",
            log,
        ))

    verified = (
        bool(native)
        and short == (profile != "full")
        and quick == (profile == "quick")
        and fpe == profile.startswith("fpe-")
    )

    return {
        "profile": profile,
        "role": role,
        "native_connect": native,
        "short_phase2": short,
        "quick_connect": quick,
        "fpe_completed": fpe,
        "verified": verified,
    }
