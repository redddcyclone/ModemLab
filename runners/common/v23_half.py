# SPDX-License-Identifier: MIT
"""Bounded switched-carrier proof for native V.23 half duplex."""
import re

MODES = ("v23-half", "v23-half-600")


def validate_burst(size, window=256, rate=0):
    if type(size) is not int or not 1 <= size <= 256 or window < size or rate != 0:
        raise ValueError("V.23 half duplex requires one 1-256 byte burst, window >= size and unpaced DTE")
    return size


def observe_half(log, caller, mode, size):
    rate = 600 if mode.endswith("600") else 1200
    lines = log.splitlines()
    connect = [i for i,s in enumerate(lines)
               if re.fullmatch(rf"CONNECT {rate}/{rate} V\.?23",s,re.I)]
    on = [i for i,s in enumerate(lines) if s == f"MODEMLAB_V23_RTS on rc=0 bytes={size}"]
    off = [i for i,s in enumerate(lines) if s == f"MODEMLAB_V23_RTS off rc=0 bytes={size}"]
    final = [i for i,s in enumerate(lines)
             if s == f"MODEMLAB_V23_HALF_FINAL rate={rate} bytes={size} ok=1"]
    turns = [(i,int(m[1])) for i,s in enumerate(lines)
             if (m:=re.fullmatch(r"MODEMLAB_V23_TURN ([012])",s))]
    verified = bool(len(connect)==len(on)==len(off)==len(final)==1
        and connect[0]<on[0]<off[0]<final[0]
        and any(on[0]<i<off[0] and t==1 for i,t in turns)
        and any(connect[0]<i<on[0] and t==0 for i,t in turns)
        and (any(off[0]<i<final[0] and t==2 for i,t in turns) if caller else
             any(connect[0]<i<on[0] and t==2 for i,t in turns))
        and lines.count("MODEMLAB_ASYNC_FRAME_ERRORS 0")==1
        and lines.count(f"STATS rx={size} tx={size}")==1
        and "MODEMLAB_EC_PROTOCOL raw" in lines)
    return {"verified":verified,"rate":rate,"bytes":size,"turns":[t for _,t in turns]}
