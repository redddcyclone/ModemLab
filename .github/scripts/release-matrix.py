"""Frozen v2 route census. Never turn a modem failure into a payload pass."""
import argparse
from collections import Counter
from importlib import import_module
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from capabilities import PAIR_MODES
from isdn_profiles import ISDN_PROFILES
from call_evidence import pass_errors
from v90_bearer import SYNC_RATES
from qualification import require
read_report=import_module("qualification-evidence").read_report
carrier=import_module("modulation-qualification").carrier

BACKENDS=("binmodem","dmodem","libv90modem","v90modem")
SYNC={f"v110-sync-{rate}" for rate in SYNC_RATES}
BILATERAL={"BILATERAL_CARRIER_MATCH","BILATERAL_HST_XID_MNP","BILATERAL_SWITCHED_CARRIER"}

def cases(originator=None):
    result=[]
    for (caller,answerer),modes in sorted(PAIR_MODES.items()):
        if originator is not None and caller!=originator:
            continue
        for mode in modes:
            sync=caller==answerer=="v90modem" and mode in SYNC
            policy="lapm" if caller==answerer=="dmodem" and mode in ISDN_PROFILES and ISDN_PROFILES[mode][-1] is None else "auto"
            size=128 if mode.startswith(("v23","v110-")) or mode in ("v21","b103","b202","v26bis","v26","v26-altb") else 1024
            if mode=="v34-aux":
                size=16384
            if mode in ("x2-31200","k56-real","k56-v2","k56-60k"):
                size=8192
            result.append({"caller":caller,"answerer":answerer,"mode":mode,
                "case":f"{caller}--{answerer}--{mode}",
                "policy":policy,"size":None if sync else size,"method":"framed-v110" if sync else "roundtrip"})
    return result

def complete_capture(data):
    return (data.get("success") is True and data.get("packets",0)>0
            and data.get("truncated_packets")==0 and data.get("tcpdump_kernel_dropped")==0)

def software(row,rc,directory):
    report=read_report(directory)
    plan=report.get("plan",{})
    require(report.get("kind")=="software" and report.get("caller")==row["caller"]
        and report.get("answerer")==row["answerer"] and report.get("mode_requested")==row["mode"]
        and report.get("requested_bytes")==row["size"] and plan.get("error_control_policy")==row["policy"]
        and rc in (0,1) and type(report.get("success")) is bool
        and report["success"]==(rc==0),"Inconsistent call report")
    require(report.get("server_ready") is True and report.get("dial_uri")
        and not report.get("interrupted") and not report.get("answerer_result_error")
        and not report.get("answerer_forced") and not report.get("server",{}).get("forced")
        and not report.get("client",{}).get("forced") and complete_capture(report.get("capture",{}))
        and report.get("caller_returncode")==0 and report.get("answerer_returncode") in (0,1),
        "Startup, cleanup, process or capture evidence failed")
    remote=report.get("answerer_result",{})
    row.update(caller_connect=report.get("connect"),answerer_connect=remote.get("connect"),
        data_success=report.get("data_success"),hangup_confirmed=report.get("hangup_confirmed"),
        error=report.get("error"),errors={k:v for k,v in report.items() if k.endswith("_error")})
    status=carrier(report,row["caller"],row["answerer"],row["mode"])
    row["carrier"]=status
    if rc==0:
        require(not pass_errors(report,plan),"Invalid positive evidence")
        # If an existing route-specific verifier does not establish both
        # carrier identities, don't infer them from a bit rate or payload.
        row["status"]="PASS" if status in BILATERAL else "PAYLOAD_PASS_CARRIER_UNCONFIRMED"
    else:
        # An observed failure is not a diagnosis of an upstream bug.
        row["status"]="QUALIFICATION_FAILED"

def sync_case(row,rc,directory):
    paths=list(directory.glob("v90-clear-*.tgz"))
    require(len(paths)==1 and not paths[0].with_suffix("").exists(),"Missing completed sync archive")
    with tarfile.open(paths[0],"r:gz") as tar:
        root=paths[0].name[:-4]
        summary=json.load(tar.extractfile(root+"/result.json"))
        profile=json.load(tar.extractfile(root+"/"+row["mode"]+"/result.json"))
        names={m.name for m in tar.getmembers() if m.isfile() and m.size>0}
    require(set(summary.get("profiles",{}))=={row["mode"]}
        and summary["profiles"][row["mode"]]==profile
        and profile.get("profile")==row["mode"] and profile.get("rate")==int(row["mode"].split("-")[-1])
        and summary.get("source_production_unchanged") is True
        and type(summary.get("success")) is bool and rc in (0,1)
        and summary["success"]==profile.get("success")==(rc==0)
        and complete_capture(profile.get("capture",{})),"Invalid synchronous fixture evidence")
    for direction in ("caller-to-answerer","answerer-to-caller"):
        for suffix in (".rx",".tx"):
            require(root+"/"+row["mode"]+"/"+direction+suffix in names,"Missing sync DTE trace")
    row.update(caller_connect=profile.get("caller_connect"),answerer_connect=profile.get("answerer_connect"),
        error=profile.get("error"),frames=len(profile.get("frames",[])))
    if rc==0:
        require(profile.get("connected") and profile.get("caller_hangup") and profile.get("answerer_natural_shutdown")
            and len(profile.get("frames",[]))==6
            and all(f.get("fcs_verified") is True and re.fullmatch(r"[0-9a-f]{64}",f.get("sha256",""))
                    for f in profile["frames"])
            and all(profile.get(role+"_native",{}).get("verified") is True for role in ("caller","answerer")),
            "Incomplete sync positive proof")
        row.update(status="PASS",carrier="BILATERAL_CARRIER_MATCH")
    else:
        row["status"]="QUALIFICATION_FAILED"

def run(originator):
    out=ROOT/"artifacts"/("release-matrix-"+originator)
    out.mkdir(parents=True,exist_ok=False)
    results=[]
    selected=cases(originator)
    revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    for row in selected:
        directory=out/row["case"]
        directory.mkdir()
        if row["method"]=="framed-v110":
            args=["v90-clear",row["mode"]]
        else:
            args=["run",row["caller"],row["answerer"],"--mode",row["mode"],"--error-control",row["policy"],
                  "--size",str(row["size"]),"--handshake-timeout","90","--timeout","180"]
        row["command"]=["./lab",*args]
        try:
            with (directory/"console.log").open("wb") as log:
                rc=subprocess.run([str(ROOT/"lab"),*args],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                    env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
            row["cli_rc"]=rc
            (sync_case if row["method"]=="framed-v110" else software)(row,rc,directory)
        except (RuntimeError,OSError,ValueError,KeyError,TypeError,tarfile.TarError) as exc:
            row.update(status="INTEGRATION_OR_EVIDENCE_FAILURE",diagnostic=str(exc))
        results.append(row)
        counts=dict(Counter(x["status"] for x in results))
        (out/"results.json").write_text(json.dumps({"revision":revision,"caller":originator,
            "expected":len(selected),"observed":len(results),"counts":counts,"cases":results},indent=2)+"\n")
        print(json.dumps(row),flush=True)
    print(json.dumps({"caller":originator,"expected":len(selected),"observed":len(results),"counts":counts}),flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
            f.write(f"### {originator}: {len(results)}/{len(selected)} attempted\n\n")
            f.write("| Status | Count |\n| --- | ---: |\n")
            for key,count in sorted(counts.items()):
                f.write(f"| {key} | {count} |\n")
            f.write("\nQualification failures are not passes; only integration/evidence failures fail this execution gate.\n")
    return int(len(results)!=len(selected) or "INTEGRATION_OR_EVIDENCE_FAILURE" in counts)

def selftest():
    rows=cases()
    require(len(rows)==len({r["case"] for r in rows})==327,"Unexpected route inventory")
    require(sum(len(cases(c)) for c in BACKENDS)==327,"Incomplete shard inventory")
    require(sum(r["method"]=="framed-v110" for r in rows)==12,"Sync coverage mismatch")
    require(all(r["policy"]=="lapm" for r in rows if r["caller"]==r["answerer"]=="dmodem"
          and r["mode"] in ISDN_PROFILES and ISDN_PROFILES[r["mode"]][-1] is None),"Bearer policy mismatch")
    require(not complete_capture({"success":True,"packets":1,"truncated_packets":1,"tcpdump_kernel_dropped":0}),"Bad capture accepted")
    require(complete_capture({"success":True,"packets":1,"truncated_packets":0,"tcpdump_kernel_dropped":0}),"Good capture rejected")
    print("Release matrix inventory: 327 unique routes, four shards, 12 synchronous fixtures")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--caller",choices=BACKENDS)
    p.add_argument("--selftest",action="store_true")
    args=p.parse_args()
    if args.selftest:
        selftest()
    elif args.caller:
        raise SystemExit(run(args.caller))
    else:
        p.error("Select --caller or --selftest")
