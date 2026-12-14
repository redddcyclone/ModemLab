# SPDX-License-Identifier: MIT
"""Native G.711 and RTP packetization settings (BinModem account API)."""
import re

LAWS = {"ulaw": "PCMU", "alaw": "PCMA"}
PTIMES = (10, 20, 30, 40)


def add_option(parser):
    parser.add_argument("--sip-law", choices=tuple(LAWS), default=None,
                        help="Select G.711 law on a supported SIP endpoint")
    parser.add_argument("--sip-ptime", type=int, choices=PTIMES, default=None,
                        help="Select native RTP packetization (BinModem 10/20/30/40; v90modem 10/20)")


def settings(args, caller, answerer):
    law = getattr(args, "sip_law", None)
    ptime = getattr(args, "sip_ptime", None)
    library_pair = caller == answerer == "libv90modem"
    v90_pair = caller == answerer == "v90modem"
    bin_pair = "binmodem" in (caller, answerer) and {caller, answerer} <= {"binmodem", "dmodem"}
    if law is not None and (law not in LAWS or not (library_pair or bin_pair or v90_pair)):
        raise ValueError("Explicit G.711 law requires a supported pair (BinModem/D-Modem, library or v90modem self-pair)")
    if ptime is not None and not (
        (caller, answerer) == ("binmodem", "binmodem") and ptime in PTIMES
        or v90_pair and ptime in (10, 20)
    ):
        raise ValueError("Unsupported RTP packetization (BinModem 10/20/30/40; v90modem 10/20)")
    return {k: v for k, v in (("law", law), ("ptime_ms", ptime)) if v is not None}


def v90_options(options, mode, env):
    if options and (mode == "v91" or mode.startswith(("v110-", "v120", "clear"))):
        raise ValueError("G.711 media options cannot be combined with digital bearer profiles")
    law = options.get("law")
    if law is not None:
        env.pop("SIP_FORCE_PCMU", None)
        env.pop("SIP_FORCE_PCMA", None)
        env["SIP_FORCE_" + LAWS[law]] = "1"
    return ["--rtp-ptime", str(options["ptime_ms"])] if "ptime_ms" in options else []


def observe_v90(log, options):
    codecs = re.findall(r"\bCodec:\s+(PCMA|PCMU|CLEARMODE)\b", log)
    return {"requested": options, "negotiated": [{"codec": c} for c in codecs],
            "law_verified": bool(codecs and all(c == LAWS[options["law"]] for c in codecs))
                            if "law" in options else None,
            "ptime_verified": None}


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


def observe_library(log, state, mode, smoke=False):
    from library_pcm import PROFILES
    mode = PROFILES.get(mode, mode)
    law = state.get("negotiated_law")
    markers = re.findall(r"^MODEMLAB_G711_LAW (ulaw|alaw)$", log, re.M)
    good = (law in LAWS and markers == [law] and
            state.get("rtp_received", 0) > 0 and state.get("rtp_sent", 0) > 0)
    if good and not smoke and mode == "x2":
        rows = re.findall(r"^MODEMLAB_X2_FINAL law=(\d+) marker=(-?\d+) asked=(\d+) up=(\d+)$", log, re.M)
        good = (len(rows) == 1 and int(rows[0][0]) == int(law == "alaw")
                and int(rows[0][1]) >= 0 and int(rows[0][2]) > 0 and int(rows[0][3]) > 0
                and bool(re.search(r"^CONNECT \d+/\d+ x2$", log, re.M | re.I)))
    if good and not smoke and mode == "k56":
        rows = re.findall(r"^MODEMLAB_K56_FINAL law=(\d+) agreed=(\d+) chosen=(\d+)$", log, re.M)
        good = (len(rows) == 1 and rows[0] == (str(int(law == "alaw")), "1", "2")
                and bool(re.search(r"^CONNECT \d+/\d+ k56(?:flex)?$", log, re.M | re.I)))
    return {"negotiated": [{"codec": LAWS[law], "ptime_ms": 20}] if good else [],
            "native_law_markers": markers, "native_verified": bool(good)}


def verified(options, evidence):
    rows = evidence.get("negotiated", [])
    if not rows:
        return False
    law = options.get("law")
    ptime = options.get("ptime_ms")
    return all((row.get("codec") == LAWS[law] if law else row.get("codec") in LAWS.values())
               and (ptime is None or row.get("ptime_ms") == ptime)
               for row in rows)
