"""Human-readable call results; never infer a negotiated rate from throughput."""
import re
import math


def mapping(value):
    return value if isinstance(value, dict) else {}


def rate(value):
    return value if type(value) is int and value > 0 else None


def report_lines(lines):
    return [line.strip() for line in lines if isinstance(line, str)
            and re.match(r"^(?:\+(?:MCR|MRR|ER|DR):|Modulation:|TxRate:)", line.strip(), re.I)]


def enable_reporting(command):
    # These V.250 switches only enable unsolicited result codes.
    # Older upstream revisions may reject them; reporting is optional.
    for name in ("MR", "ER", "DR"):
        try:
            command("AT+" + name + "=1")
        except RuntimeError as exc:
            print(f"[WARNING] Optional +{name} reporting unavailable: {exc}", flush=True)


def endpoint(native, backend):
    native = mapping(native)
    banner = str(native.get("connect") or "").strip()
    lines = report_lines(native.get("connect_reports") or [])
    tx = rx = None
    carrier = None
    ec = native.get("error_control_observed")
    if ec in (None, "", "unknown"):
        ec = None
    compression = native.get("compression_observed")
    for line in lines:
        m = re.fullmatch(r"\+MRR:\s*(\d+)(?:\s*,\s*(\d+))?", line, re.I)
        if m:
            tx = rate(int(m[1]))
            if m[2] is not None:
                rx = rate(int(m[2]))
        m = re.fullmatch(r"TxRate:\s*(\d+)", line, re.I)
        if m:
            tx = rate(int(m[1]))
        m = re.fullmatch(r"(?:\+MCR|Modulation):\s*(.+)", line, re.I)
        if m:
            carrier = m[1]
        m = re.fullmatch(r"\+ER:\s*(.+)", line, re.I)
        if m and not ec:
            ec = {"NONE": "raw", "ALT": "mnp"}.get(m[1].upper(), m[1])
        m = re.fullmatch(r"\+DR:\s*(.+)", line, re.I)
        if m:
            compression = m[1]

    # These two adapters explicitly emit opposite directional orders.
    # The libv90modem server stores the banner without its CONNECT prefix.
    pair = re.fullmatch(r"(?:CONNECT\s+)?(\d+)/(\d+)\s+(.+)", banner, re.I)
    if pair and backend in ("binmodem", "libv90modem"):
        first, second = rate(int(pair[1])), rate(int(pair[2]))
        if backend == "binmodem":
            rx, tx = first, second
        else:
            tx, rx = first, second
        carrier = pair[3]
    # D-Modem's CONNECT explicitly reports the receive rate.
    if backend == "dmodem" and rx is None:
        m = re.match(r"^CONNECT\s+(\d+)(?=$|[\s/])", banner, re.I)
        if m:
            rx = rate(int(m[1]))

    # Recognize explicit protocol/modulation tokens, never guess from speed.
    for token in re.split(r"[/\s]+", banner.upper()):
        if not carrier and re.fullmatch(r"(?:V\.?(?:21|22(?:BIS|B)?|23C?|26(?:BIS|TER)?|32(?:BIS|B|TERBO)?|34|90|91|92|FC)|X2|K56(?:FLEX)?|HST|B103|B212|PEP)", token):
            carrier = token
        if not ec and token in ("LAPM", "MNP", "HST", "NONE"):
            ec = "raw" if token == "NONE" else token
        if not compression and token in ("V42BIS", "V.42BIS", "V44", "V.44", "MNP5", "MNP7"):
            compression = token
    return {"connect": banner or None, "tx_bps": tx, "rx_bps": rx,
            "carrier": carrier, "error_control": ec, "compression": compression}


def v92_evidence(lines, backend, role="answerer"):
    """Native markers, not requested settings or an inference from a CONNECT banner."""
    found = {}
    def record(key, line):
        found.setdefault(key, line[:300])
    for raw in lines:
        line = raw.decode("utf-8", errors="replace").strip() if isinstance(raw, bytes) else str(raw).strip()
        if backend == "dmodem":
            for key, marker in (
                ("short2", "v34: V.92 short phase 2"),
                ("toneq_heard", "v34: TONEq heard"),
                ("toneq_ended", "v34: TONEq ended"),
                ("qca", "v34: V.92 QCA1d: quick connect"),
                ("anspcm", "v34: V.92 ANSpcm: TONEq"),
                ("pcm_attempt", "v92: PCM upstream:"),
                ("pcm_failed", "V.92 PCM upstream failed"),
                ("pcm_connected", "v34: V.92 connect "),
            ):
                if marker in line:
                    record(key, line)
        elif backend == "binmodem":
            if "V.92 quick connect: QC1a" in line and "short Phase 1" in line:
                record("bin_qc", line)
            if "V.92 quick connect:" in line and ("no TONEq" in line or "full start-up" in line):
                record("qc_fallback", line)
            match = re.search(r"MODEMLAB_V92_TRAINING quick=([01]) short2=([01])", line)
            if match:
                record("bin_native", line)
                if match[1] == "1":
                    record("bin_qc", line)
                record("short2" if match[2] == "1" else "long2", line)
        elif backend == "libv90modem":
            match = re.search(r"MODEMLAB_V92_QC heard=([01]) accepted=([01]) toneq_ms=(\d+) fallback=([01]) short2=([012])", line)
            if match:
                record("library_qc", line)
                if match[2] == "1" and int(match[3]) > 0:
                    record("lib_qc_completed", line)
                if match[4] == "1":
                    record("qc_fallback", line)
                if match[5] == "1":
                    record("short2", line)
                elif match[5] == "2":
                    record("short2_fallback", line)
        elif backend == "v90modem":
            for key, marker in (
                ("mutual_info0", "V.92 INFO0 confirmed mutually"),
                ("long2", "selecting long Phase 2/3"),
                ("demoted", "demoting to V.90"),
            ):
                if marker in line:
                    record(key, line)
    quick = (("toneq_heard" in found and "toneq_ended" in found) if role == "answerer"
             else ("qca" in found and "anspcm" in found))
    quick = quick or "bin_qc" in found or "lib_qc_completed" in found
    return {
        "quick_connect": ("fallback observed" if "qc_fallback" in found else "observed" if quick else "not reported"),
        "short_phase2": ("fallback to full" if "short2_fallback" in found else "observed" if "short2" in found else
                         "long selected" if "long2" in found else "not reported"),
        "pcm_upstream": ("connected" if "pcm_connected" in found else
                         "fallback to V.90" if "demoted" in found else
                         "training failed" if "pcm_failed" in found else
                         "training observed" if "pcm_attempt" in found else "not reported"),
        "evidence": found,
    }


def canonical_carrier(carrier):
    if not carrier:
        return None
    return re.sub(r"[^A-Z0-9]", "", str(carrier).upper())


def duration_seconds(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0 else None


def details(report, plan):
    c = mapping(mapping(report.get("client")).get("result"))
    s = mapping(mapping(report.get("server")).get("result"))
    software = report.get("kind") == "software"
    manual = report.get("kind") == "manual"
    caller = plan.get("modem", "manual" if manual else "unknown")
    answerer = plan.get("server_name", "unknown")
    if software:
        c = dict(c, **{k: report[k] for k in ("connect", "connect_reports", "connected", "roundtrip", "hangup_confirmed") if k in report})
    own = endpoint(c, caller if software else None)
    peer = endpoint(s, answerer)
    own_carrier, peer_carrier = canonical_carrier(own["carrier"]), canonical_carrier(peer["carrier"])
    mismatch = bool(own_carrier and peer_carrier and own_carrier != peer_carrier)
    v92 = mapping(s.get("v92_observed"))
    if not v92:
        v92 = mapping(mapping(report.get("server")).get("v92_observed"))
    caller_v92 = mapping(report.get("caller_v92_observed"))
    handshake = duration_seconds(report.get("caller_connect_seconds") if software else c.get("caller_connect_seconds"))
    failed_dial = duration_seconds(c.get("dial_failure_seconds"))

    def direction(a, b):
        if a is not None and b is not None and a != b:
            return {"bps": None, "caller_bps": a, "answerer_bps": b}
        return {"bps": a if a is not None else b,
                "caller_bps": a, "answerer_bps": b}

    rt = mapping(c.get("roundtrip"))
    errors = []
    for obj in (report, c, s, mapping(report.get("client")), mapping(report.get("server")), rt):
        for key, value in obj.items():
            if (key == "error" or key.endswith("_error")) and value:
                msg = str(value)
                if msg not in errors:
                    errors.append(msg)
    if rt.get("status") not in (None, "ok", "running"):
        errors.append("Transfer: " + str(rt["status"]))
    return {
        "caller": caller, "answerer": answerer, "manual": manual,
        "requested_mode": plan.get("server_mode"), "caller_mode": plan.get("client_mode"),
        "caller_link": own, "answerer_link": peer,
        "carrier_mismatch": mismatch,
        "handshake_seconds": handshake,
        "dial_failure_seconds": failed_dial,
        "pcm_offer": plan.get("pcm_upstream_requested") if answerer == "v90modem" else None,
        "v92_observed": v92,
        "caller_v92_observed": caller_v92,
        "downstream": direction(own["rx_bps"], peer["tx_bps"]),
        "upstream": direction(own["tx_bps"], peer["rx_bps"]),
        "connected": s.get("connected") if manual else c.get("connected"),
        "success": bool(report.get("success")), "interrupted": bool(report.get("interrupted") or c.get("interrupted")),
        "elapsed_seconds": report.get("elapsed_seconds"),
        "requested_bytes": rt.get("requested_bytes", plan.get("size")),
        "verified_bytes": rt.get("verified_bytes"), "hash_match": rt.get("hash_match"),
        "upload_bps": rt.get("upload_bps"), "download_bps": rt.get("download_bps"),
        "server_rx_bytes": s.get("rx_bytes"), "server_tx_bytes": s.get("tx_bytes"),
        "hangup_confirmed": c.get("hangup_confirmed"),
        "error_control_requested": plan.get("error_control_policy", "auto"),
        "capture": mapping(report.get("capture")).get("status"),
        "errors": errors,
    }


def number(value, suffix=""):
    return f"{value:,.0f}{suffix}" if isinstance(value, (int, float)) and not isinstance(value, bool) else "not reported"


def speed(direction):
    if direction["bps"] is not None:
        source = ("both endpoints" if direction["caller_bps"] is not None and direction["answerer_bps"] is not None
                  else "caller" if direction["caller_bps"] is not None else "answerer")
        return number(direction["bps"], " bps") + f" ({source})"
    if direction["caller_bps"] is not None and direction["answerer_bps"] is not None:
        return (f"conflicting reports: caller {number(direction['caller_bps'], ' bps')}, "
                f"answerer {number(direction['answerer_bps'], ' bps')}")
    return "not reported"


def status(d, archived):
    if d["interrupted"]:
        return "INTERRUPTED"
    if not d["success"]:
        return "FAILED"
    if not archived:
        return "CALL OK / ARCHIVE FAILED"
    return "CONNECTED (manual, no verified roundtrip)" if d["manual"] else "PASS"


def yes(value):
    return "yes" if value is True else "no" if value is False else "not reported"


def summary_field(label, value):
    """Align summary values, with a separator even for long labels."""
    return f"{label + ':':<18} {value}"


def format_call(d, archived, location):
    lines = ["", "===== CALL SUMMARY =====",
             summary_field("Result", status(d, archived)),
             summary_field("Route", f"{d['caller']} -> {d['answerer']}"),
             summary_field("Requested", f"{d['requested_mode'] or 'unknown'} (caller: {d['caller_mode'] or 'auto'})"),
             summary_field("Connected", yes(d["connected"]))]
    for name, key in (("Caller", "caller_link"), ("Answerer", "answerer_link")):
        link = d[key]
        if link["connect"]:
            lines.append(summary_field(name + " CONNECT", link["connect"]))
        if link["carrier"]:
            lines.append(summary_field(name + " carrier", link["carrier"]))
    lines.extend([summary_field("Downstream", speed(d["downstream"])),
                  summary_field("Upstream", speed(d["upstream"]))])
    if d.get("carrier_mismatch"):
        lines.append(summary_field("Carrier agreement", "conflicting reports (caller vs answerer)"))
    if d.get("handshake_seconds") is not None:
        lines.append(summary_field("Handshake", f"{d['handshake_seconds']:.2f} s (dial to CONNECT)"))
    elif d.get("dial_failure_seconds") is not None:
        lines.append(summary_field("Dial failed after", f"{d['dial_failure_seconds']:.2f} s"))
    if str(d.get("requested_mode", "")).lower() == "v92" or any(
        canonical_carrier(d[key].get("carrier")) == "V92" for key in ("caller_link", "answerer_link")
    ):
        if d.get("pcm_offer") is not None:
            lines.append(summary_field("PCM offer", yes(d["pcm_offer"])))
        for label, key in (("Quick Connect", "quick_connect"), ("Short Phase 2", "short_phase2"),
                           ("PCM upstream", "pcm_upstream")):
            answer = d.get("v92_observed", {}).get(key, "not reported")
            caller = d.get("caller_v92_observed", {}).get(key, "not reported")
            value = answer + " (answerer)" if answer != "not reported" else answer
            if caller != "not reported":
                value = f"caller {caller}; answerer {answer}"
            if key == "pcm_upstream" and answer == caller == "not reported":
                bps = d["upstream"]["bps"]
                if bps is not None and bps > 33600 and canonical_carrier(d["answerer_link"]["carrier"]) == "V92":
                    value = "confirmed by negotiated upstream rate"
            lines.append(summary_field(label, value))
    for label, key in (("Error control", "error_control"), ("Compression", "compression")):
        c, s = d["caller_link"][key], d["answerer_link"][key]
        if key == "error_control" or c or s:
            lines.append(summary_field(label, f"caller {c or 'unknown'}; answerer {s or 'unknown'}"))
    if not d["manual"]:
        lines.extend([summary_field("Data verified", f"{number(d['verified_bytes'])} / {number(d['requested_bytes'])} bytes"),
                      summary_field("SHA-256 match", yes(d["hash_match"])),
                      summary_field("Payload rate", f"down {number(d['download_bps'], ' bps')}; up {number(d['upload_bps'], ' bps')}"),
                      summary_field("Hangup", f"{yes(d['hangup_confirmed'])} (confirmed)")])
    else:
        lines.append(summary_field("Data", "manual session; no verified roundtrip"))
    if d["elapsed_seconds"] is not None:
        lines.append(summary_field("Duration", f"{d['elapsed_seconds']:.2f} s"))
    lines.append(summary_field("PCAP", d["capture"] or "not reported"))
    for error in d["errors"]:
        lines.append(summary_field("Reason", error))
    lines.append(summary_field("Bundle", f"{location} ({'verified' if archived else 'not verified'})"))
    return "\n".join(lines)


def format_series(summary, archived, location):
    lines = ["", "===== CALL SERIES SUMMARY =====",
             f"Completed: {summary['completed_attempts']}/{summary['requested_attempts']} | "
             f"Passed: {summary['passed']} | Failed: {summary['failed']} | Not run: {summary['not_executed']}"]
    for entry in summary["attempts"]:
        d = entry["display"]
        lines.append(f"#{entry['attempt']} {status(d, entry['archive_verified'])} | "
                     f"down {speed(d['downstream'])} | up {speed(d['upstream'])} | "
                     f"verified {number(d['verified_bytes'])} bytes")
        if d.get("handshake_seconds") is not None:
            lines.append("   " + f"handshake {d['handshake_seconds']:.2f} s")
        if d.get("carrier_mismatch"):
            lines.append("   carrier disagreement")
        if d["errors"]:
            lines.append("   " + "; ".join(d["errors"]))
    if summary.get("stop_reason"):
        lines.append(summary_field("Stopped", summary["stop_reason"]))
    if summary.get("error"):
        lines.append(summary_field("Reason", summary["error"]))
    lines.append(summary_field("Bundle", f"{location} ({'verified' if archived else 'not verified'})"))
    return "\n".join(lines)
