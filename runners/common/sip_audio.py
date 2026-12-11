# SPDX-License-Identifier: MIT
"""Native G.711 and RTP packetization settings (BinModem account API)."""
import re

LAWS = {"ulaw": "PCMU", "alaw": "PCMA"}
PTIMES = (10, 20, 30, 40)


def add_option(parser):
    parser.add_argument("--sip-law", choices=tuple(LAWS), default=None,
                        help="Require G.711 law on a direct call with BinModem")
    parser.add_argument("--sip-ptime", type=int, choices=PTIMES, default=None,
                        help="Require negotiated RTP packetization on a BinModem self-pair")


def settings(args, caller, answerer):
    law = getattr(args, "sip_law", None)
    ptime = getattr(args, "sip_ptime", None)
    if law is not None and (law not in LAWS or
            "binmodem" not in (caller, answerer) or
            not {caller, answerer} <= {"binmodem", "dmodem"}):
        raise ValueError("Explicit G.711 law requires BinModem with BinModem or D-Modem")
    if ptime is not None and (ptime not in PTIMES or
                             (caller, answerer) != ("binmodem", "binmodem")):
        raise ValueError("Explicit RTP packetization requires a BinModem self-pair (10/20/30/40 ms)")
    return {k: v for k, v in (("law", law), ("ptime_ms", ptime)) if v is not None}


def account_lines(options):
    law = options.get("law", "ulaw")
    ptime = options.get("ptime_ms", 20)
    if law not in LAWS or ptime not in PTIMES:
        raise ValueError("Invalid BinModem account audio settings")
    return ["laws = " + ("a" if law == "alaw" else "mu"),
            "linear = no", f"ptime_ms = {ptime}"]


def observe_binmodem(log):
    # SipLine::poll Event::Answered, including any renegotiation.
    rows = re.findall(r"\bsip: answered; (PCMU|PCMA|L16[^,]*) with [^\r\n]+?, (\d+) ms packets", log)
    return {"negotiated": [{"codec": codec, "ptime_ms": int(ptime)} for codec, ptime in rows]}


def observe_dmodem(log):
    rows = re.findall(r"\bmedia up(?: \(early media\))?, (PCMU|PCMA|L16|CLEARMODE)\b", log)
    return {"negotiated": [{"codec": codec} for codec in rows]}


def verified(options, evidence):
    rows = evidence.get("negotiated", [])
    if not rows:
        return False
    law = options.get("law")
    ptime = options.get("ptime_ms")
    return all((row.get("codec") == LAWS[law] if law else row.get("codec") in LAWS.values())
               and (ptime is None or row.get("ptime_ms") == ptime)
               for row in rows)
