"""Independent evidence gate for the pinned library API and ABI checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from library_api import PIN,TESTS,CHECKS,observe,observe_check,digest
from qualification import require


def main():
    root=ROOT/"artifacts/library-api-qualification"
    root.mkdir(parents=True,exist_ok=False)
    with (root/"console.log").open("wb") as log:
        rc=subprocess.run([str(ROOT/"lab"),"library-api","all"],cwd=ROOT,
            stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(root))).returncode
    archives=list(root.glob("library-api-*.tgz"))
    require(len(archives)==1 and not archives[0].with_suffix("").exists(),"Missing verified archive")
    rows=[]
    with tarfile.open(archives[0],"r:gz") as archive:
        prefix=archives[0].name[:-4]
        report=json.load(archive.extractfile(prefix+"/result.json"))
        require(report.get("kind")=="native-library-api" and report.get("profile")=="all"
            and report.get("revision")==PIN and report.get("source_unchanged") and report.get("production_unchanged")
            and report.get("build_rc")==0 and not report.get("error") and not report.get("interrupted")
            and rc in (0,1) and report["success"]==(rc==0)
            and set(report["tests"])==set(TESTS) and set(report["checks"])==set(CHECKS),"Campaign infrastructure failure")
        for name in (*TESTS,*CHECKS):
            try:
                log=archive.extractfile(prefix+"/"+name+".log").read().decode(errors="replace")
                if name in TESTS:
                    entry=report["tests"][name]
                    ref=ROOT/"libv90modem/test/golden/out/api"/(name+".txt")
                    require(entry["reference_sha256"]==digest(ref),"Reference changed")
                    result=observe(log,ref.read_text(errors="replace"),entry["returncode"])
                    require(result["complete"] and all(entry.get(k)==v for k,v in result.items()),
                            "Incomplete native API evidence")
                    row={"status":"PASS" if result["success"] else "QUALIFICATION_FAILED",**result}
                else:
                    entry=report["checks"][name]
                    result=observe_check(name,log,entry["returncode"])
                    require(all(entry.get(k)==v for k,v in result.items()),"Inconsistent build-check evidence")
                    # ABI/build-contract checks gate integration; an
                    # unsuccessful make target is not silently waived.
                    row={"status":"PASS" if result["success"] else "INTEGRATION_OR_EVIDENCE_FAILURE",**result}
            except Exception as exc:
                row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc)}
            row["case"]=name
            rows.append(row)
            print(json.dumps(row),flush=True)
    (root/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as stream:
            stream.write(f"\n### Library API\n\nPassed: {sum(r['status']=='PASS' for r in rows)}/{len(rows)} programs and checks.\n")
    return int(any(r["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for r in rows))


if __name__=="__main__":
    raise SystemExit(main())
