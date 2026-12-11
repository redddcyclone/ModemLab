# SPDX-License-Identifier: MIT
"""Explicit BinModem link controls backed by native AT and final DSP status."""
import re

MODES = ("v22-1200", "v22bis", "v32", "v32bis", "v34")
COMPRESSION = {"auto":None, "none":"none", "v42bis":"V.42bis", "v44":"V.44", "mnp5":"MNP 5"}

def add_option(parser):
    parser.add_argument("--bin-mnp-class", type=int, choices=(2,3,4), default=None,
                        help="Explicit BinModem MNP class ceiling (2, 3, 4)")

def validate(profile, policy, mode, mnp_class=None):
    if policy == "auto" and profile == "auto" and mnp_class is None:
        return None
    if mode not in MODES:
        raise ValueError("Explicit BinModem link profile requires V.22/V.22bis/V.32/V.32bis/V.34")
    if policy == "lapm" and profile in ("auto","none","v42bis","v44") and mnp_class is None:
        return None
    if policy == "mnp" and profile in ("none","mnp5"):
        if mnp_class is None:
            mnp_class=4
        if mnp_class in (2,3,4) and (profile!="mnp5" or mnp_class==4):
            return mnp_class
    raise ValueError("Unsupported BinModem link/compression/class combination")

def observe(profile, policy, mnp_class, native, log):
    expected=COMPRESSION[profile]
    marker=f"MODEMLAB_BIN_LINK_CONFIG {policy} {profile} {mnp_class or 0}"
    applied=log.splitlines().count(marker)==1
    actual=native.get("error_control")
    alg=native.get("compression")
    if policy=="lapm":
        protocol=actual in ("V.42, FCS-16","V.42, FCS-32")
    elif policy=="mnp":
        protocol=actual==f"MNP {5 if profile=='mnp5' else mnp_class}"
    else:
        protocol=False
    return {"requested":profile,"mnp_class":mnp_class,"configuration_verified":applied,
            "protocol":actual,"algorithm":alg,"verified":bool(applied and native.get("connected") is True
               and protocol and (expected is None or alg==expected))}
