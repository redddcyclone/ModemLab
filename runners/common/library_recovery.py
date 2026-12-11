"""One-shot host recovery during a bounded library LAPM payload call."""
import re

CHOICES = ("off", "retrain", "renegotiate")
TRIGGER_BYTES = 1024
MIN_SIZE = 8192
MODES = ("v34", "v90", "v92")


def add_option(parser):
    parser.add_argument("--library-recovery", choices=CHOICES, default="off",
                        help="Request one native recovery operation on the library answerer during DATA")


def validate(value, caller, answerer, mode, policy, size=None):
    if value not in CHOICES:
        raise ValueError("Unknown library recovery operation")
    if value != "off" and ((caller, answerer) != ("libv90modem", "libv90modem")
                           or mode not in MODES or policy != "lapm"
                           or (size is not None and size < MIN_SIZE)):
        raise ValueError("Library recovery requires a V.34/V.90/V.92 LAPM self-pair and at least 8192 bytes")
    return value


def observe(value, log, *, answerer):
    lines = log.splitlines()
    requests = [(op, int(n)) for op, n in re.findall(
        r"^MODEMLAB_RECOVERY_REQUEST (retrain|renegotiate) rx=(\d+)$", log, re.M)]
    accepted = re.findall(r"^MODEMLAB_RECOVERY_RETURN (-?\d+)$", log, re.M)
    markers = [(i, line) for i, line in enumerate(lines)
               if line in ("DATA STOPPED", "DATA MOVING")]
    pairs = [(i, j) for i, line in markers if line == "DATA STOPPED"
             for j, following in markers if following == "DATA MOVING" and j > i]
    totals = re.findall(r"^STATS rx=(\d+) tx=(\d+)$", log, re.M)
    resumes = [(i, int(m.group(1))) for i, line in enumerate(lines)
               if (m := re.fullmatch(r"MODEMLAB_RECOVERY_RESUMED rx=(\d+)", line))]
    verified = bool(pairs and totals)
    if answerer:
        req_idx = next((i for i, line in enumerate(lines)
                        if line.startswith("MODEMLAB_RECOVERY_REQUEST ")), -1)
        verified = bool(verified and len(requests) == len(accepted) == len(resumes) == 1
                        and requests[0][0] == value and requests[0][1] >= TRIGGER_BYTES
                        and accepted == ["0"]
                        and any(req_idx < stop < move < resumes[0][0] for stop, move in pairs)
                        and int(totals[-1][0]) >= resumes[0][1] + TRIGGER_BYTES)
    return {"requested": value, "request": requests, "return_codes": accepted,
            "event_pairs": len(pairs), "resumed_rx": resumes[-1][1] if resumes else None,
            "final_rx": int(totals[-1][0]) if totals else None, "verified": verified}


def add_cleardown_option(parser):
    parser.add_argument("--library-cleardown", action="store_true",
                        help="Release LAPM and request native caller cleardown after a successful roundtrip")


def validate_cleardown(enabled, caller, answerer, mode, policy):
    if enabled and ((caller, answerer) != ("libv90modem", "libv90modem")
                    or mode not in MODES or policy != "lapm"):
        raise ValueError("Native cleardown requires a V.34/V.90/V.92 library LAPM self-pair")
    return bool(enabled)


def observe_cleardown(log):
    lines = log.splitlines()
    wanted = ("MODEMLAB_CLEARDOWN_REQUEST", "MODEMLAB_CLEARDOWN_LAPM_RELEASE",
              "MODEMLAB_CLEARDOWN_LAPM_DRAINED", "MODEMLAB_CLEARDOWN_RETURN 0",
              "MODEMLAB_CLEARDOWN_OURS")
    counts = [lines.count(marker) for marker in wanted]
    verified = all(count == 1 for count in counts)
    if verified:
        indices = [lines.index(marker) for marker in wanted]
        verified = indices == sorted(indices)
    return {"verified": verified, "markers": [marker for marker in wanted if marker in lines]}
