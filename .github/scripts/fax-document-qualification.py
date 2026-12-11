"""Exercise external document input, native fax transfer and exact received pages."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "runners/common"))
from fax_runner import PIN, capture_ok
from fax_document import canonical, canonical_tone
from qualification import require


def fixture(height, seed):
    body = bytearray()
    for y in range(height):
        for x in range(216):
            body.append(0xff if (x//(4+seed)+y//(8+seed))%5 == 0 else 0)
    return b"P4\n# separate external fixture\n1728 " + str(height).encode() + b"\n" + body


def tone_fixture(height, tone, seed):
    components=3 if tone=="colour" else 1
    raster=bytearray()
    for y in range(height):
        for x in range(1728):
            value=(x//32*11+y//8*7+seed*17)%256
            raster.extend((value,(value+64)%256,255-value) if components==3 else (value,))
    return (b"P6" if components==3 else b"P5")+f"\n1728 {height}\n255\n".encode()+raster


def main():
    root = ROOT / "artifacts/fax-document-qualification"
    root.mkdir(parents=True, exist_ok=False)
    rows = []
    for profile, resolution, count, tone in (("t38","standard",3,None), ("fallback","standard",1,None),
                                        ("audio","fine",1,None), ("v34","standard",2,None),
                                        ("audio","fine",1,"grey"), ("t38","fine",2,"colour"), ("v34","fine",1,"colour")):
        directory = root / (profile+("-"+tone if tone else ""))
        directory.mkdir()
        inputs = []
        for i in range(count):
            suffix={"grey":"pgm","colour":"ppm"}.get(tone,"pbm")
            p = directory / f"input-{i+1}.{suffix}"
            p.write_bytes(tone_fixture(48+i*16,tone,i+1) if tone else fixture(160+i*40, i+1))
            inputs.append(p)
        try:
            with (directory / "console.log").open("wb") as log:
                rc = subprocess.run([str(ROOT/"lab"), "fax", "document", *map(str,inputs),
                                     "--profile", profile, "--resolution", resolution, "--timeout", "180"]+ (["--tone",tone] if tone else []),
                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                    env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
            archives = list(directory.glob("fax-document-*.tgz"))
            require(len(archives)==1, "Missing archive")
            with tarfile.open(archives[0], "r:gz") as archive:
                prefix = archives[0].name[:-4]
                report = json.load(archive.extractfile(prefix+"/result.json"))
                require(report.get("profile")==profile and report.get("resolution")==resolution and report.get("tone")==tone
                        and report.get("before")==report.get("after") and report["before"]["revision"]==PIN
                        and report.get("server_ready") and not report.get("error") and not report.get("forced")
                        and set(report["endpoints"])=={"caller","server"}
                        and capture_ok(report["capture"]) and rc in (0,1)
                        and report["success"]==(rc==0), "Incomplete document call evidence")
                for i,p in enumerate(inputs,1):
                    expected = (canonical_tone(p.read_bytes(),tone) if tone else canonical(p.read_bytes()))[0]
                    sent = archive.extractfile(prefix+f"/sent-{i:03}.{suffix}").read()
                    require(sent==expected, "Input snapshot mismatch")
                    if rc==0 and tone:
                        for kind in ("jpeg","lab","ppm"):
                            left=archive.extractfile(prefix+f"/expected-tone-{i:03}.{kind}").read()
                            right=archive.extractfile(prefix+f"/received-tone-{i:03}.{kind}").read()
                            require(left and left==right, "Tone picture mismatch")
                        require(report["tone_match"],"Missing exact native tone evidence")
                    elif rc==0:
                        got = archive.extractfile(prefix+f"/received-{i:03}.pbm").read()
                        require(got==expected, "Page raster mismatch")
                if rc==0:
                    require(report["pages_match"] and all(v["verified"] for v in report["endpoints"].values()),
                            "Missing strict fax evidence")
            row = {"status":"PASS" if rc==0 else "QUALIFICATION_FAILED", "endpoints":report["endpoints"],
                   "pages_match":report["pages_match"], "pages":count}
        except Exception as exc:
            row = {"status":"INTEGRATION_OR_EVIDENCE_FAILURE", "error":str(exc)}
        row["profile"]=profile
        row["tone"]=tone
        rows.append(row)
        print(json.dumps(row),flush=True)
        (root/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    return int(any(row["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__=="__main__":
    raise SystemExit(main())
