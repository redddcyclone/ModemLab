# SPDX-License-Identifier: MIT
"""Pinned public v90m_cfg.options, not new DSP."""
import re

OPTIONS = {
    "v34-tx-cap": (0x10000, "answerer", ("v34",)),
    "no-qc": (0x100000, "answerer", ("v92",)),
    "x2-server-retrain": (0x400000, "answerer", ("x2",)),
    "k56-v1": (0x40000, "both", ("k56",)),
    "k56-v1-no-trn1b": (0x1040000, "answerer", ("k56",)),
    "no-3429": (0x80000000, "both", ("v34", "v90", "v92",)),
    "no-echo-search": (0x2, "both", ("v34",)),
    "v32-slip-repair": (0x1000, "both", ("v32bis", "v32terbo",)),
    "retrain-clean": (0x40, "both", ("v34",)),
    "v92-rate-up": (0x20, "answerer", ("v92",)),
    "v92-up-lc": (0x4, "answerer", ("v92",)),
    "v90-slip-repair": (0x200, "caller", ("v90", "v92",)),
    "up-slip-repair": (0x100, "answerer", ("v90", "v92",)),
    "v34-slip-repair": (0x100, "both", ("v34",)),
    "click-reneg": (0x8, "caller", ("v90", "v92",)),
    "vfc-courier-training": (0x1, "answerer", ("vfc",)),
    "v23-early": (0x10, "answerer", ("v23c",)),
    "no-v8": (0x8000, "answerer", ("v21", "b103", "v22bis", "v22-1200", "v32", "v32bis", "v23c", "hst")),
    "hst-fwd-full": (0x4000, "both", ("hst", "hst-xid")),
    "hst-full-level": (0x800, "both", ("hst", "hst-xid")),
    "hst-adapt": (0x80, "both", ("hst", "hst-xid")),
    "decision-events": (0x2000, "both", ("v34", "v90", "v92",)),
}

def add_option(parser):
    parser.add_argument("--library-option", action="append", choices=tuple(OPTIONS),
                        default=[], help="Repeatable native role-scoped library option")

def validate(values, caller, answerer, mode):
    values=tuple(values or ())
    if not values:
        return []
    roles = {role for role, backend in (("caller", caller), ("answerer", answerer))
             if backend == "libv90modem"}
    if not roles:
        raise ValueError("Native options require a libv90modem endpoint")
    if len(set(values)) != len(values):
        raise ValueError("Duplicate library option")
    if any(v not in OPTIONS or mode not in OPTIONS[v][2] for v in values):
        raise ValueError("Library option not applicable to modulation")
    for value in values:
        target = OPTIONS[value][1]
        if target != "both" and target not in roles:
            raise ValueError(f"Native option {value} requires libv90modem as {target}")
    if "k56-v1" in values and "k56-v1-no-trn1b" in values:
        raise ValueError("No-TRN1b already includes version-1 acceptance")
    return sorted(values)

def mask(values, role):
    result=0
    for value in values:
        bit,target,_=OPTIONS[value]
        if target in (role,"both"):
            result |= bit
        elif value=="k56-v1-no-trn1b" and role=="caller":
            # The caller offers v1/v2; NO_TRN1B itself is answerer-only.
            result |= OPTIONS["k56-v1"][0]
    return result

def observe(values, role, log, mode):
    wanted=mask(values,role)
    records=re.findall(r"^MODEMLAB_LIBRARY_OPTIONS (caller|answerer) requested=0x([0-9a-f]+) configured=0x([0-9a-f]+)$",log,re.M)
    banners=re.findall(r"^CONNECT ([0-9]+)/([0-9]+) (.+)$",log,re.M)
    names={"v34":"v34","v90":"v90","v92":"v92","x2":"x2","k56":"k56flex","vfc":"vfc",
           "v32bis":"v32bis","v32terbo":"v32terbo","v23c":"v23"}
    accepted={names.get(mode, mode)}
    if mode == "hst-xid":
        accepted = {"hst"}
    if mode == "v22-1200":
        accepted = {"v22", "v22bis"}
    if mode=="k56":
        accepted.add("k56")
    if mode=="v32terbo":
        # The frozen library reports V90M_CONN_V32BIS, with the terbo
        # extension identified by its negotiated 16800 or 19200 bit/s.
        carrier=bool(banners and all(b.lower().replace(".","").replace(" ","")=="v32bis"
            and int(tx) in (16800,19200) and int(rx) in (16800,19200) for tx,rx,b in banners))
    else:
        carrier=bool(banners and all(b.lower().replace(".","").replace(" ","") in accepted for _,_,b in banners))
    applied=bool(len(records)==1 and records[0][0]==role and int(records[0][1],16)==wanted
                 and int(records[0][2],16)&wanted==wanted)
    return {"requested":list(values),"role":role,"mask":wanted,"configuration_verified":applied,
            "carrier_verified":carrier,"verified":applied and carrier}
