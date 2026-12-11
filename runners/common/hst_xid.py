# SPDX-License-Identifier: MIT
"""Strict evidence for a V.22bis to HST transition, never a fallback carrier."""
import re

def observe_xid(log):
    lines = log.splitlines()
    boot = [i for i,s in enumerate(lines) if s == "MODEMLAB_HST_XID_BOOTSTRAP 2400/2400"]
    ready = [(i,m) for i,s in enumerate(lines)
             if (m := re.fullmatch(r"MODEMLAB_HST_XID_READY tx=(\d+) rx=(\d+) trigger=([12])",s))]
    connect = [(i,m) for i,s in enumerate(lines)
               if (m := re.fullmatch(r"CONNECT (\d+)/(\d+) HST",s,re.I))]
    rates = list(map(int,ready[0][1].groups()[:2])) if len(ready)==1 else []
    verified = bool(len(boot)==len(ready)==len(connect)==1 and
        lines.count("MODEMLAB_HST_ENDPOINT_LINKED 1")==1 and
        lines.index("MODEMLAB_HST_ENDPOINT_LINKED 1")<boot[0]<ready[0][0]<connect[0][0] and
        "DATA STOPPED" in lines[boot[0]+1:ready[0][0]] and
        "DATA MOVING" in lines[boot[0]+1:ready[0][0]] and
        "MODEMLAB_EC_PROTOCOL mnp" in lines[ready[0][0]+1:connect[0][0]] and
        rates==list(map(int,connect[0][1].groups())) and
        min(rates) in (300,450) and max(rates)>=4800)
    return {"verified":verified,"rates":rates,"trigger":int(ready[0][1][3]) if len(ready)==1 else None}
