"""Verify native analyzer evidence from each pinned backend independently."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from analyze_runner import PINS,CASES,observe
from qualification import require

def main():
    p=argparse.ArgumentParser()
    p.add_argument("backend",choices=tuple(PINS))
    args=p.parse_args()
    root=ROOT/"artifacts"/("analyzer-"+args.backend)
    root.mkdir(parents=True,exist_ok=False)
    with (root/"console.log").open("wb") as log:
        rc=subprocess.run([str(ROOT/"lab"),"analyze","fixtures","--backend",args.backend],cwd=ROOT,
            stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(root))).returncode
    archives=list(root.glob("analyze-*.tgz"))
    require(len(archives)==1 and not archives[0].with_suffix("").exists(),"Missing verified analyzer archive")
    rows=[]
    with tarfile.open(archives[0],"r:gz") as archive:
        prefix=archives[0].name[:-4]
        report=json.load(archive.extractfile(prefix+"/result.json"))
        require(report.get("kind")=="native-analyzer" and report.get("backend")==args.backend
            and report.get("profile")=="fixtures" and report.get("before")==report.get("after")
            and report["before"]["revision"]==PINS[args.backend] and not report.get("error")
            and rc in (0,1) and report["success"]==(rc==0)
            and set(report["tests"])==set(CASES[args.backend]),"Campaign infrastructure failure")
        for name,entry in report["tests"].items():
            try:
                log=archive.extractfile(prefix+"/"+name+".log").read().decode(errors="replace")
                ev=observe(args.backend,name,log,entry["returncode"])
                require(ev["complete"] and all(entry.get(k)==v for k,v in ev.items()),"Incomplete native evidence")
                row={"status":"PASS" if ev["success"] else "QUALIFICATION_FAILED",**ev}
            except Exception as exc:
                row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc),
                     "returncode":entry.get("returncode"),"native_tail":log[-4000:] if "log" in locals() else ""}
            row["case"]=name
            rows.append(row)
            print(json.dumps(row),flush=True)
    (root/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    return int(any(r["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for r in rows))

if __name__=="__main__":
    raise SystemExit(main())
