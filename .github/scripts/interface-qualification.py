"""Verify complete native interfaces independently of upstream assertion outcomes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from interface_runner import PIN,GTEST,PROFILES,evidence,capture_ok
from line_runner import inventory,inspect_xml
from qualification import require


def main():
    directory=ROOT/"artifacts/interface-qualification"
    directory.mkdir(parents=True,exist_ok=False)
    with (directory/"console.log").open("wb") as log:
        rc=subprocess.run([str(ROOT/"lab"),"interface","all","--allow-fetch"],cwd=ROOT,
            stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
    archives=list(directory.glob("interface-*.tgz"))
    require(len(archives)==1 and not archives[0].with_suffix("").exists(),"Missing verified archive")
    rows=[]
    with tarfile.open(archives[0],"r:gz") as archive:
        prefix=archives[0].name[:-4]
        report=json.load(archive.extractfile(prefix+"/result.json"))
        require(report.get("kind")=="native-dmodem-interface" and report.get("profile")=="all"
            and report.get("revision")==PIN and report.get("source_unchanged") and report.get("production_unchanged")
            and report.get("configure_rc")==0 and not report.get("error") and not report.get("interrupted")
            and rc in (0,1) and report["success"]==(rc==0)
            and set(report["tests"])==set(PROFILES),"Campaign infrastructure failure")
        for profile in PROFILES:
            try:
                entry=report["tests"][profile]
                base=prefix+"/"+profile+"/"
                require(not entry.get("error") and entry.get("build_rc")==0 and entry.get("returncode") in (0,1),
                        "Incomplete native execution")
                log=archive.extractfile(base+"native.log").read().decode(errors="replace")
                if profile in GTEST:
                    expected=inventory(archive.extractfile(base+"inventory.log").read().decode())
                    result=inspect_xml(ET.fromstring(archive.extractfile(base+"result.xml").read()),expected)
                    require(len(expected)==GTEST[profile][2] and not result["missing"] and not result["unexpected"]
                        and set(result["cases"].values())<={"passed","failed"}
                        and all(entry.get(k)==v for k,v in result.items())
                        and (entry["returncode"]==0)==result["success"],"Invalid native test evidence")
                    row={"passed":result["passed"],"expected":len(expected),
                         "failed":[k for k,v in result["cases"].items() if v=="failed"]}
                else:
                    result=evidence(profile,log)
                    require(result["complete"] and all(entry.get(k)==v for k,v in result.items())
                        and (entry["returncode"]==0)==result["verified"] and entry["success"]==result["verified"],
                        "Incomplete native reference evidence")
                    if profile=="misdn":
                        require(archive.getmember(base+"misdn.log").size>0,"Missing fake card diagnostic log")
                    else:
                        require(capture_ok(entry.get("capture",{})),"Missing SIP capture")
                    row={"checks":result["checks"],"failure_lines":result["failure_lines"]}
                row["status"]="PASS" if entry["success"] else "QUALIFICATION_FAILED"
            except Exception as exc:
                row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc)}
            row["profile"]=profile
            rows.append(row)
            print(json.dumps(row),flush=True)
    (directory/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as stream:
            stream.write("\n### Native external interfaces\n\n| Interface | Result |\n| --- | --- |\n")
            for row in rows:
                stream.write(f"| {row['profile']} | {row['status']} |\n")
    return int(any(row["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__=="__main__":
    raise SystemExit(main())
