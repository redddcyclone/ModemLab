"""Require complete native TIFF evidence without masking upstream assertion failures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from fax_tiff import PIN, PROFILES, evidence
from qualification import require

def main():
    directory=ROOT/"artifacts/tiff-qualification"
    directory.mkdir(parents=True,exist_ok=False)
    with (directory/"console.log").open("wb") as log:
        rc=subprocess.run([str(ROOT/"lab"),"fax","tiff","--fixture","--allow-fetch"],
            cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
            env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
    archives=list(directory.glob("fax-tiff-*.tgz"))
    require(len(archives)==1,"Missing TIFF archive")
    rows=[]
    with tarfile.open(archives[0],"r:gz") as archive:
        prefix=archives[0].name[:-4]
        report=json.load(archive.extractfile(prefix+"/result.json"))
        require(report.get("revision")==PIN and report.get("source_unchanged")
            and report.get("production_unchanged") and report.get("input_unchanged")
            and not report.get("error") and not report.get("interrupted")
            and set(report.get("tests",{}))==set(PROFILES)
            and rc in (0,1) and report["success"]==(rc==0),"Incomplete campaign")
        for profile in PROFILES:
            try:
                e=report["tests"][profile]
                ev=evidence(archive.extractfile(prefix+"/"+profile+"/native.log").read().decode(),profile)
                require(ev["complete"] and e["returncode"] in (0,1)
                    and all(e.get(k)==v for k,v in ev.items()),"Missing native evidence")
                if e["returncode"]==0:
                    require(ev["verified"],"Inconsistent successful native exit")
                if e["success"]:
                    require(e["compare_rc"]==0 and e["pages_match"]
                        and all(v["pages"]==2 for v in ev["endpoints"].values()),"Incomplete page proof")
                    require(archive.getmember(prefix+"/"+profile+"/received.tif").size>0,"Missing received TIFF")
                row={"status":"PASS" if e["success"] else "QUALIFICATION_FAILED","endpoints":ev["endpoints"],"pages_match":e.get("pages_match")}
            except Exception as exc:
                row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc)}
            row["profile"]=profile
            rows.append(row)
            print(json.dumps(row),flush=True)
    (directory/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    return int(any(r["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for r in rows))

if __name__=="__main__":
    raise SystemExit(main())
