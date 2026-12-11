# SPDX-License-Identifier: MIT
"""Explicit V.92 training and fast parameter exchange profiles."""

import re

CHOICES = (
    "auto", "full", "short", "quick",
    "fpe-caller", "fpe-answerer",
    "moh-caller-grant", "moh-caller-deny",
    "moh-answerer-grant", "moh-answerer-deny",
)


def add_option(parser):
    parser.add_argument(
        "--v92-training", choices=CHOICES, default="auto",
        help="Explicit D-Modem V.92 training/FPE/MOH profile",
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
        "DSP_V92_MOH_REQ", "DSP_V92_MOH", "DSP_V92_RENEG",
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

    if profile.startswith("moh-"):
        _, requester, decision = profile.split("-")

        settings["DSP_V92_MOH"] = (
            "5" if role != requester and decision == "grant"
            else "0"
        )

        if role == requester:
            settings["DSP_V92_MOH_REQ"] = "3000:5"

    env.update(settings)
    return settings


def observe_moh(profile, role, log):
    _, requester, decision = profile.split("-")

    initial = [
        line.strip()
        for line in log.splitlines()
        if "v34: V.92 connect " in line
    ]

    requested = "modem-on-hold request" in log

    if role == requester:
        if decision == "grant":
            marker = "v34: MHack, T1 60 s:"
        else:
            marker = "v34: MHnack: MHfrr"
    else:
        marker = (
            "v34: MHreq: MHack (on hold)"
            if decision == "grant"
            else "v34: MHreq: MHnack"
        )

    index = log.find(marker)
    negotiated = index >= 0

    after = log[index:] if negotiated else ""

    resumed = re.findall(
        r"v34: V\.92 (?:back from hold,|retrained,?) "
        r"(\d+)/(\d+)",
        after,
    )

    before = re.findall(r"v34: V\.92 connect (\d+)/(\d+)",
                        log[:index] if negotiated else log)
    expected = before[-1] if before else None

    request_verified = (
        requested if role == requester else not requested
    )

    return {
        "profile": profile,
        "role": role,
        "requester": requester,
        "decision": decision,
        "native_connect": initial,
        "request_verified": request_verified,
        "negotiated": negotiated,
        "negotiation_marker": marker,
        "resumed_v92": bool(resumed),
        "resumed_rates": [list(pair) for pair in resumed],
        "original_rates": list(expected) if expected else None,
        "original_rates_restored": expected in resumed,
        "verified": bool(
            initial and request_verified and negotiated
            and expected in resumed
        ),
    }


def observe(profile, role, log):
    if profile.startswith("moh-"):
        return observe_moh(profile, role, log)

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
