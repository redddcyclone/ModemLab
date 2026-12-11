"""CI gate for public replay fixtures and native conversion regression tests."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from replay_runner import PIN,SCRIPTS,FIXTURES,fixture_inventory,observe_fixtures,observe_script,digest
from qualification import require

def main():
    root=ROOT/"artifacts/replay-qualification"
    root.mkdir(parents=True,exist_ok=False)
    with (root/"console.log").open("wb") as log:
        rc=subprocess.run([str(ROOT/"lab"),"replay","fixtures"],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
            env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(root))).returncode
    archives=list(root.glob("replay-*.tgz"))
    require(len(archives)==1 and not archives[0].with_suffix("").exists(),"Missing completed archive")
    fixtures=ROOT/"libv90modem/test/fixtures"
    expected=fixture_inventory((fixtures/"fixtures.txt").read_text())
    rows=[]
    with tarfile.open(archives[0],"r:gz") as archive:
        prefix=archives[0].name[:-4]
        report=json.load(archive.extractfile(prefix+"/result.json"))
        require(report.get("profile")=="fixtures" and report.get("revision")==PIN and report.get("source_unchanged")
            and report.get("production_unchanged") and not report.get("error") and not report.get("interrupted")
            and rc in (0,1) and report["success"]==(rc==0) and set(report["tests"])=={"recordings","rtp",*SCRIPTS},
            "Campaign infrastructure failure")
        required={n+".raw.xz" for n in FIXTURES}|{"golden/"+n+".txt" for n in FIXTURES}|{"courier-hst-rev.raw.xz","courier-hst-ans.raw.xz"}
        require(set(report["fixture_sha256"])==required and all(digest(fixtures/p)==v for p,v in report["fixture_sha256"].items()),
                "Fixture evidence mismatch")
        for name,entry in report["tests"].items():
            try:
                log=archive.extractfile(prefix+"/"+name+".log").read().decode(errors="replace")
                result=observe_fixtures(log,expected,entry["returncode"]) if name=="recordings" else observe_script(name,log,entry["returncode"])
                require(result["complete"] and all(entry.get(k)==v for k,v in result.items()),"Incomplete native replay evidence")
                row={"status":"PASS" if result["success"] else "QUALIFICATION_FAILED",**result}
            except Exception as exc:
                row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc)}
            row["case"]=name
            rows.append(row)
            print(json.dumps(row),flush=True)
    (root/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    return int(any(r["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for r in rows))

if __name__=="__main__":
    raise SystemExit(main())
