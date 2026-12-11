# SPDX-License-Identifier: MIT
"""Native D-Modem V.34 auxiliary PRBS qualification, not a second DTE."""
import re


def observe(connect, log):
    rates = re.findall(r"v34: data rates tx (\d+) rx (\d+),[^\r\n]*, aux channel\s*$", log, re.M)
    counters = re.findall(r"v34: aux channel: (\d+) bits in, (\d+) errors\b", log)
    banner = re.match(r"^CONNECT\s+(\d+)(?:\s|/|$)", str(connect or ""))
    # More than the first 15 PRBS history bits must actually have
    # been checked. Require a single terminated pump, not stale logs.
    bits, errors = tuple(map(int, counters[0])) if len(counters) == 1 else (0, None)
    verified = bool(rates and len(counters)==1 and bits>=115 and errors==0
                    and banner and int(banner[1]) in {int(x[1]) for x in rates}
                    and all(int(tx)>0 and int(rx)>0 for tx,rx in rates))
    return {"verified":verified,"rates":rates,"bits_received":bits,
            "errors":errors,"bits_checked":max(0,bits-15)}
