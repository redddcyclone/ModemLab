"""Mixed fax qualification with exact independently archived raster comparison."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from importlib import import_module
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from fax_interop import DIRECTIONS,D_PIN,BIN_PIN
from fax_document import canonical
from fax_runner import capture_ok
from qualification import require
fixture=import_module("fax-document-qualification").fixture

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--profile",choices=("audio","t38"),default="audio")
    args=parser.parse_args()
    root=ROOT/"artifacts"/("fax-interop-qualification-"+args.profile)
    root.mkdir(parents=True,exist_ok=False)
    inputs=[]
    for n in range(2):
        path=root/f"input-{n+1}.pbm"
        path.write_bytes(fixture(160+n*40,n+1))
        inputs.append(path)
    expected=[canonical(p.read_bytes())[0] for p in inputs]
    with (root/"console.log").open("wb") as log:
        rc=subprocess.run([str(ROOT/"lab"),"fax","interop",*map(str,inputs),"--allow-fetch","--profile",args.profile],cwd=ROOT,
            stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(root))).returncode
    archives=list(root.glob("fax-interop-*.tgz"))
    require(len(archives)==1,"Missing mixed fax archive")
    rows=[]
    with tarfile.open(archives[0],"r:gz") as archive:
        prefix=archives[0].name[:-4]
        report=json.load(archive.extractfile(prefix+"/result.json"))
        require(report.get("profile")==args.profile and not report.get("error") and report.get("before")==report.get("after")
            and report["before"]["dmodem"]==D_PIN and report["before"]["binmodem"]["revision"]==BIN_PIN
            and set(report["tests"])==set(DIRECTIONS) and rc in (0,1)
            and report["success"]==(rc==0),"Campaign infrastructure failure")
        for direction in DIRECTIONS:
            try:
                e=report["tests"][direction]
                require(e.get("profile")==args.profile and not e.get("error") and not e["forced"] and e["server_ready"] and capture_ok(e["capture"])
                    and set(e["endpoints"])=={"caller","server"} and all(v["complete"] for v in e["endpoints"].values()),
                    "Incomplete mixed call evidence")
                require(e["endpoints"]["caller"]["backend"]==direction.split("-to-")[0]
                    and e["endpoints"]["server"]["backend"]==direction.split("-to-")[1],"Incorrect backend routing")
                for i,data in enumerate(expected,1):
                    require(archive.extractfile(prefix+f"/{direction}/sent-{i:03}.pbm").read()==data,"Input mismatch")
                    if e["success"]:
                        require(archive.extractfile(prefix+f"/{direction}/received-{i:03}.pbm").read()==data,"Raster mismatch")
                if e["success"]:
                    if args.profile=="t38":
                        require(all(v.get("t38") is True for v in e["endpoints"].values()),"Missing bilateral T.38 evidence")
                        native=next(v for v in e["endpoints"].values() if v["backend"]=="dmodem")
                        require(native["ifp_tx"]>0 and native["ifp_rx"]>0,"Missing IFP counters")
                    require(e["pages_match"] and all(v["verified"] and v["returncode"]==0 for v in e["endpoints"].values()),"Incomplete success proof")
                row={"status":"PASS" if e["success"] else "QUALIFICATION_FAILED","endpoints":e["endpoints"],"pages_match":e["pages_match"]}
            except Exception as exc:
                row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc)}
            row["direction"]=direction
            row["profile"]=args.profile
            rows.append(row)
            print(json.dumps(row),flush=True)
    (root/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    return int(any(r["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for r in rows))

if __name__=="__main__":
    raise SystemExit(main())
