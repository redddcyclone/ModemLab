# SPDX-License-Identifier: MIT
"""Transfer user PBM/PGM/PPM pages over two native BinModem SIP endpoints."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

from binmodem_echo import binary_for, source_identity
from configuration import load_config, project_path
from fax_runner import PIN
from lab_cli import archive_bundle, new_bundle
from packet_capture import PacketCapture
from ppp_sip import account, occupied, ports
from qualification import install_cancel_handler

PROFILES = ("t38", "fallback", "audio", "v34")
MAX_PAGE = 2287 * 216
FINAL = re.compile(r"^MODEMLAB_FAX_FINAL ended=(true|false) done=(true|false) failed=(true|false) ecm=(true|false) t38=(true|false) v34=(true|false) rate=(\d+) pages=(\d+) passed=(true|false)$", re.M)


def canonical(data):
    # Consume exactly one separator after height: the first raster byte
    # may itself be a whitespace or '#' byte. Accept CRLF as one separator.
    i = 0
    tokens = []
    while len(tokens) < 3:
        while i < len(data):
            if data[i] in b" \t\r\n\v\f":
                i += 1
            elif data[i] == 35:
                j = data.find(b"\n", i)
                if j < 0:
                    raise ValueError("Unterminated PBM comment")
                i = j + 1
            else:
                break
        j = i
        while i < len(data) and data[i] not in b" \t\r\n\v\f#":
            i += 1
        tokens.append(data[j:i])
    if tokens[0] != b"P4" or tokens[1] != b"1728" or not re.fullmatch(rb"[0-9]{1,4}", tokens[2]):
        raise ValueError("Expected P4 PBM, 1728 pixels wide")
    height = int(tokens[2])
    if not 1 <= height <= 2287 or i >= len(data) or data[i] not in b" \t\r\n\v\f":
        raise ValueError("Invalid PBM height or separator")
    i += 2 if data[i:i+2] == b"\r\n" else 1
    raster = data[i:]
    if len(raster) != height * 216:
        raise ValueError("PBM raster length mismatch")
    return b"P4\n1728 " + str(height).encode() + b"\n" + raster, height


def read_page(path):
    with path.open("rb") as stream:
        return canonical(stream.read(MAX_PAGE + 65536 + 1))


def canonical_tone(data, tone):
    # Same exact separator rule as PBM, with an extra maxval token.
    magic, components = {"grey": (b"P5", 1), "colour": (b"P6", 3)}[tone]
    i = 0
    tokens = []
    for _ in range(4):
        while i < len(data):
            if data[i] in b" \t\r\n\v\f":
                i += 1
            elif data[i] == 35:
                end = data.find(b"\n", i)
                if end < 0:
                    raise ValueError("Unterminated raster comment")
                i = end+1
            else:
                break
        start = i
        while i < len(data) and data[i] not in b" \t\r\n\v\f#":
            i += 1
        tokens.append(data[start:i])
    if tokens[0] != magic or tokens[1] != b"1728" or tokens[3] != b"255" or not re.fullmatch(rb"[0-9]{1,4}", tokens[2]):
        raise ValueError("Expected 1728-wide 8-bit P5/P6 raster")
    height = int(tokens[2])
    if not 1 <= height <= 2287 or i >= len(data) or data[i] not in b" \t\r\n\v\f":
        raise ValueError("Invalid tone dimensions")
    i += 2 if data[i:i+2] == b"\r\n" else 1
    raster = data[i:]
    if len(raster) != 1728*height*components:
        raise ValueError("Tone raster length mismatch")
    return magic+b"\n1728 "+str(height).encode()+b"\n255\n"+raster, height


def read_tone(path, tone):
    with path.open("rb") as stream:
        return canonical_tone(stream.read(1728*2287*3+65536+1), tone)


def tone_evidence(log, caller, heights, tone):
    components = 3 if tone == "colour" else 1
    rows = re.findall(r"^MODEMLAB_FAX_TONE jpeg=(true|false) components=(\d+) pictures=(\d+)$", log, re.M)
    pictures = re.findall(r"^MODEMLAB_FAX_PICTURE (expected-tone|received-tone) (\d+) (\d+) (\d+) (\d+) (\d+)$", log, re.M)
    want = [("expected-tone" if caller else "received-tone", str(i+1), "1728", str(h), str(components), "200") for i,h in enumerate(heights)]
    return rows == [("true",str(components),str(0 if caller else len(heights)))] and pictures == want


def tone_match(directory, heights, tone):
    components = 3 if tone == "colour" else 1
    result = []
    for i,h in enumerate(heights,1):
        sent = directory/f"expected-tone-{i:03}"
        recv = directory/f"received-tone-{i:03}"
        row = {"height":h, "components":components}
        for suffix in ("jpeg","lab","ppm"):
            left,right = sent.with_suffix("."+suffix),recv.with_suffix("."+suffix)
            if not left.is_file() or not right.is_file():
                row[suffix+"_match"] = False
                continue
            a,b = left.read_bytes(),right.read_bytes()
            valid = (len(a) == 1728*h*components if suffix == "lab" else
                     a.startswith(b"\xff\xd8") and a.endswith(b"\xff\xd9") if suffix == "jpeg" else
                     a.startswith(f"P6\n1728 {h}\n255\n".encode()) and len(a) == len(f"P6\n1728 {h}\n255\n".encode())+1728*h*3)
            row[suffix+"_match"] = valid and a == b
            row[suffix+"_sha256"] = sha(a)
        row["match"] = all(row[s+"_match"] for s in ("jpeg","lab","ppm"))
        result.append(row)
    exact = all(sorted(p.name for p in directory.glob(f"{prefix}-*.{suffix}")) ==
                [f"{prefix}-{i:03}.{suffix}" for i in range(1,len(heights)+1)]
                for prefix in ("expected-tone","received-tone") for suffix in ("jpeg","lab","ppm"))
    return result, bool(exact and result and all(row["match"] for row in result))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def evidence(log, profile, caller, count, resolution, heights):
    rows = FINAL.findall(log)
    if len(rows) != 1:
        return {"complete": False, "verified": False}
    ended, done, failed, ecm, t38, v34, rate, pages, passed = rows[0]
    received = re.findall(r"^MODEMLAB_FAX_PAGE (\d+) (Standard|Fine) (\d+)$", log, re.M)
    expected = [] if caller else [(str(i+1), resolution.capitalize(), str(h)) for i, h in enumerate(heights)]
    transport = t38 == ("true" if profile == "t38" else "false")
    fallback = profile != "fallback" or not caller or ("no T.38" in log and "goes on as audio" in log)
    return {"complete": True, "ended": ended == "true", "done": done == "true",
            "ecm": ecm == "true", "t38": t38 == "true", "v34": v34 == "true",
            "rate": int(rate), "pages": int(pages), "native_passed": passed == "true",
            "verified": ended == ecm == passed == "true" and failed == "false"
                        and int(rate) > 0 and transport and fallback
                        and (profile != "v34" or v34 == "true")
                        and (not caller or done == "true") and int(pages) == (0 if caller else count)
                        and received == expected}


def selftest():
    raster = b"\x0a\x23" + bytes(214)
    data = b"P4\n# comment\n1728 1\r\n" + raster
    good, height = canonical(data)
    checks = [height == 1, good.endswith(raster), canonical(good)[0] == good]
    for bad in (data[:-1], data+b"\0", data.replace(b"1728", b"1727"), data.replace(b"P4", b"P1")):
        try:
            canonical(bad)
            checks.append(False)
        except ValueError:
            checks.append(True)
    log = ("MODEMLAB_FAX_PAGE 1 Standard 1\n"
           "MODEMLAB_FAX_FINAL ended=true done=true failed=false ecm=true t38=true v34=false rate=14400 pages=1 passed=true\n")
    checks += [evidence(log, "t38", False, 1, "standard", [1])["verified"],
               not evidence(log, "audio", False, 1, "standard", [1])["verified"],
               not evidence(log, "t38", False, 1, "fine", [1])["verified"],
               not evidence(log, "t38", False, 2, "standard", [1,1])["verified"]]
    for tone,magic,c in (("grey",b"P5",1),("colour",b"P6",3)):
        raw=b"\x0a\x23"+bytes(1728*c-2)
        raster=magic+b"\n# comment\n1728 1\n255\r\n"+raw
        canonical_image,height=canonical_tone(raster,tone)
        checks.extend([height==1,canonical_image.endswith(raw),canonical_tone(canonical_image,tone)[0]==canonical_image])
        for bad in (raster[:-1],raster+b"\0",raster.replace(b"255",b"127",1)):
            try:
                canonical_tone(bad,tone)
                checks.append(False)
            except ValueError:
                checks.append(True)
        log=f"MODEMLAB_FAX_TONE jpeg=true components={c} pictures=1\nMODEMLAB_FAX_PICTURE received-tone 1 1728 1 {c} 200\n"
        checks.extend([tone_evidence(log,False,[1],tone),not tone_evidence(log.replace("jpeg=true","jpeg=false"),False,[1],tone)])
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            for prefix in ("expected-tone","received-tone"):
                (directory/f"{prefix}-001.jpeg").write_bytes(b"\xff\xd8test\xff\xd9")
                (directory/f"{prefix}-001.lab").write_bytes(raw)
                (directory/f"{prefix}-001.ppm").write_bytes(b"P6\n1728 1\n255\n"+bytes(1728*3))
            checks.append(tone_match(directory,[1],tone)[1])
            (directory/"received-tone-001.lab").write_bytes(bytes(len(raw)))
            checks.append(not tone_match(directory,[1],tone)[1])
    print(f"Fax document evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def run(config, paths, profile, resolution, timeout, tone=None):
    directory = new_bundle(config, "fax-document").resolve()
    capture = PacketCapture(config, directory, loopback=True)
    report = {"kind": "fax-document", "profile": profile, "resolution": resolution, "tone": tone, "success": False}
    procs = {}
    forced = []
    try:
        repo = project_path(config["servers"]["binmodem"]["repository"])
        binary = binary_for(repo)
        report["before"] = source_identity(repo)
        if report["before"]["revision"] != PIN:
            raise RuntimeError("Unexpected BinModem revision")
        report["sent"] = []
        inputs = []
        for i, path in enumerate(paths, 1):
            data, h = read_tone(path,tone) if tone else read_page(path)
            suffix = {"grey":"pgm","colour":"ppm"}.get(tone,"pbm")
            local = directory / f"sent-{i:03}.{suffix}"
            local.write_bytes(data)
            inputs.append(str(local))
            report["sent"].append({"height": h, "sha256": sha(data)})
        caller_port, server_port = ports()
        capture.start()
        for role, own, peer in (("server", server_port, caller_port), ("caller", caller_port, server_port)):
            cfg = directory / (role + "-sip.txt")
            account(cfg, own, peer)
            enabled = profile == "t38" or (profile == "fallback" and role == "caller")
            if enabled:
                cfg.write_text(cfg.read_text().replace("t38 = no", "t38 = yes"))
            cmd = [str(binary), "--fax-document", str(cfg), role, f"sip:modemlab@127.0.0.1:{peer}",
                   profile, tone or resolution, str(timeout)]
            if role == "caller":
                cmd += inputs
            with (directory / (role + ".log")).open("wb") as log:
                procs[role] = subprocess.Popen(cmd, cwd=directory, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            if role == "server":
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if procs[role].poll() is not None:
                        raise RuntimeError("Fax answerer startup failed")
                    if "MODEMLAB_FAX_READY" in (directory / "server.log").read_text(errors="replace") and occupied(own):
                        report["server_ready"] = True
                        break
                    time.sleep(.05)
                else:
                    raise RuntimeError("Fax answerer startup timeout")
        deadline = time.monotonic() + timeout + 10
        while any(p.poll() is None for p in procs.values()):
            if time.monotonic() >= deadline:
                raise RuntimeError("Fax process supervision timeout")
            time.sleep(.1)
        heights = [x["height"] for x in report["sent"]]
        report["endpoints"] = {}
        for role, proc in procs.items():
            log = (directory / (role + ".log")).read_text(errors="replace")
            ev = evidence(log, profile, role == "caller", len(paths), resolution, heights)
            if tone:
                ev["tone_verified"] = tone_evidence(log,role=="caller",heights,tone)
                ev["verified"] = ev["verified"] and ev["tone_verified"]
            report["endpoints"][role] = dict(ev, returncode=proc.returncode)
            if not ev["complete"] or proc.returncode not in (0,1) or ev["native_passed"] != (proc.returncode == 0):
                raise RuntimeError("Incomplete native fax evidence: " + role)
        received = sorted(directory.glob("received-*.pbm"))
        report["received"] = []
        for path in received:
            data, h = read_page(path)
            report["received"].append({"height": h, "sha256": sha(data)})
        report["pages_match"] = (report["received"] == report["sent"]
                                 and [p.name for p in received] == [f"received-{i:03}.pbm" for i in range(1,len(paths)+1)])
        if tone:
            report["tone_pages"], report["tone_match"] = tone_match(directory,heights,tone)
            report["pages_match"] = report["tone_match"] and len(received)==len(paths) and [row["height"] for row in report["received"]]==heights
        report["after"] = source_identity(repo)
        if report["before"] != report["after"]:
            raise RuntimeError("Source changed during fax call")
        report["success"] = report["pages_match"] and all(e["verified"] and e["returncode"] == 0 for e in report["endpoints"].values())
    except (Exception, KeyboardInterrupt) as exc:
        report["error"] = str(exc) or type(exc).__name__
    finally:
        for role, proc in procs.items():
            if proc.poll() is None:
                forced.append(role)
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        report["forced"] = forced
        report["capture"] = capture.stop()
        if forced or report.get("error"):
            report["success"] = False
        (directory / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if archive_bundle(directory) == 0 and report["success"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pages", nargs="*", type=Path)
    parser.add_argument("--profile", choices=PROFILES, default="t38")
    parser.add_argument("--resolution", choices=("standard","fine"), default=None)
    parser.add_argument("--tone", choices=("grey","colour"), default=None)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        return 0 if selftest() else 1
    if not 1 <= len(args.pages) <= 10 or not 30 <= args.timeout <= 900:
        parser.error("provide 1-10 PBM pages; timeout must be 30-900 seconds")
    install_cancel_handler()
    if args.tone and args.resolution not in (None,"fine"):
        parser.error("Tone fax requires fine resolution")
    return run(load_config(), args.pages, args.profile, args.resolution or ("fine" if args.tone else "standard"), args.timeout, args.tone)


if __name__ == "__main__":
    raise SystemExit(main())
