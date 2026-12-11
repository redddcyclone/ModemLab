"""Frozen v2 route census. Never turn a modem failure into a payload pass."""
import argparse
from collections import Counter
from importlib import import_module
import json
import io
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

LIBRARY_PIN = "1078843fb7cf902b5b8ff89a15389e81de60d905"
LEGACY_PEER_PINS = {
    "binmodem": "147ca40cab6ace0f09f6ce5868423a54fc8b486c",
    "v90modem": "d65c2a8c086351a8aed81afa359f77eee1eb762b",
}

def negative_library_exit(row, report, log):
    """Recognize only documented, archived modem-negative exit 1 outcomes.

    A nonzero process exit is never a positive result. Unrecognized exits,
    missing capture, interrupted calls and forced cleanup still fail CI.
    """
    if not (row["caller"] == "libv90modem" and report.get("success") is False
            and report.get("caller_returncode") == 1
            and report.get("answerer_returncode") == 1
            and report.get("data_success") is False
            and report.get("hangup_confirmed") is False
            and report.get("caller_sip_bye_confirmed") is True
            and report.get("caller_natural_shutdown") is False):
        return None
    sip = report.get("caller_sip", {})
    remote = report.get("answerer_result", {})
    if not (all(sip.get(k) is True for k in ("invite_ok", "ack_sent", "bye_sent", "bye_confirmed"))
            and sip.get("rtp_received", 0) > 0 and sip.get("rtp_sent", 0) > 0
            and remote.get("success") is False
            and report.get("server", {}).get("returncode") == 1
            and report.get("client", {}).get("returncode") == 1
            and not report.get("caller_stop_error")
            and not report.get("answerer_stop_error")):
        return None
    if row["mode"] == "v32" and row["answerer"] in LEGACY_PEER_PINS:
        if (remote.get("revision") == LEGACY_PEER_PINS[row["answerer"]]
                and report.get("connected") is False and remote.get("connected") is False
                and report.get("library_legacy_verified") is False
                and report.get("library_legacy_error") == "Missing exact native library carrier or requested rate"
                and report.get("error") in ("DSP ended", "Originating DSP stopped prematurely: 1")
                and report.get("caller_session_error") == report.get("error")
                and report.get("caller_dsp_stats") == {"rx_bytes": 0, "tx_bytes": 0}
                and "MODEMLAB_LEGACY_UNEXPECTED_CARRIER V.32bis 9600/9600" in log.splitlines()
                and "STATS rx=0 tx=0" in log.splitlines()):
            return "EXACT_V32_REJECTED_V32BIS"
    if row["answerer"] == "libv90modem" and row["mode"] in ("v23-half", "v23-half-600"):
        rate = 600 if row["mode"].endswith("600") else 1200
        burst = row["size"]
        rt = report.get("roundtrip", {})
        if (remote.get("revision") == LIBRARY_PIN
                and report.get("connected") is True and remote.get("connected") is True
                and report.get("v23_half_verified") is False
                and report.get("v23_half_error") == "Missing bilateral switched-carrier evidence"
                and report.get("caller_v23_half", {}).get("verified") is False
                and remote.get("v23_half", {}).get("verified") is False
                and report.get("pretransfer_buffered_bytes", 0) > 0
                and rt.get("status") == "data_mismatch" and rt.get("success") is False
                and rt.get("hash_match") is False and rt.get("mismatch_offset") == 0
                and rt.get("verified_bytes") == 0 and rt.get("sent_bytes") == burst
                and report.get("caller_sip_hangup_requested") is True
                and report.get("answerer_disconnected") is True
                and f"MODEMLAB_V23_HALF_FINAL rate={rate} bytes={burst} ok=0" in log.splitlines()):
            return "V23_SWITCHED_PRETRANSFER_DATA_MISMATCH"
    return None

BIN_NEGATIVE_ROUTES = {
    ("dmodem", "hst"), ("dmodem", "x2"), ("dmodem", "v26bis"),
    ("libv90modem", "b212"), ("libv90modem", "hst"), ("libv90modem", "v32"),
    ("v90modem", "v23c"), ("v90modem", "x2"), ("v90modem", "k56"),
}
BIN_PEER_PINS = {
    "dmodem": "eca65efb557680bd723bb46d3124465fc7dd9d9b",
    "libv90modem": "1078843fb7cf902b5b8ff89a15389e81de60d905",
    "v90modem": "d65c2a8c086351a8aed81afa359f77eee1eb762b",
}

def negative_bin_exit(row, report, log, peer_log):
    peer, mode = row["answerer"], row["mode"]
    if not (row["caller"] == "binmodem" and (peer, mode) in BIN_NEGATIVE_ROUTES
            and report.get("success") is False and report.get("data_success") is False
            and report.get("hangup_confirmed") is False
            and report.get("caller_returncode") == report.get("answerer_returncode") == 1
            and report.get("client", {}).get("returncode") == 1
            and report.get("server", {}).get("returncode") == 1
            and not any(report.get(k) for k in ("caller_result_error", "caller_stop_error",
                "caller_shutdown_error", "answerer_stop_error", "roundtrip"))):
        return None
    native, remote = report.get("caller_native", {}), report.get("answerer_result", {})
    if not (native.get("ready") is True and native.get("success") is False
            and native.get("termination") == "call_ended"
            and native.get("rx_bytes") == native.get("tx_bytes") == 0
            and remote.get("revision") == BIN_PEER_PINS[peer] and remote.get("success") is False
            and remote.get("rx_bytes") == remote.get("tx_bytes") == 0
            and "echo: RX=0 TX=0; termination=call_ended" in log
            and "sip: the call ended:" in log and report.get("caller_native_hangup_requested") is False):
        return None
    if peer == "libv90modem":
        markers = {"b212": "MODEMLAB_B212_UNEXPECTED_CARRIER V.22 1200/1200",
                   "v32": "MODEMLAB_LEGACY_UNEXPECTED_CARRIER V.32bis 9600/9600",
                   "hst": "error=ANS_ERR_HST_LINK"}
        if not (remote.get("connected") is False and remote.get("returncode") == 1
                and remote.get("error") == "DSP exited with status 1"
                and markers[mode] in peer_log and "STATS rx=0 tx=0" in peer_log.splitlines()):
            return None
    elif not (remote.get("error") == "NO CARRIER" and remote.get("returncode") == 0):
        return None
    if (report.get("connected") is False and native.get("connected") is False
            and report.get("error") == "Native originator stopped before CONNECT"):
        return "BIN_NATIVE_CALL_ENDED_BEFORE_CONNECT"
    if (mode in ("v26bis", "v23c") and report.get("connected") is True
            and native.get("connected") is True and report.get("answerer_data_ready") is False
            and report.get("error") == "Answerer exited before DATA readiness"):
        return "BIN_PEER_ENDED_BEFORE_DATA_READY"
    return None

def answerer_log(directory):
    archive, = directory.glob("software-call-*.tgz")
    with tarfile.open(archive, "r:gz") as tar:
        nested, = [m for m in tar.getmembers() if m.isfile()
                   and m.name.startswith(archive.name[:-4]+"/server/") and m.name.endswith(".tgz")]
        with tarfile.open(fileobj=io.BytesIO(tar.extractfile(nested).read()), mode="r:gz") as peer:
            log, = [m for m in peer.getmembers() if m.isfile() and m.name.endswith("/server.log")]
            return peer.extractfile(log).read().decode("utf-8", errors="replace")

def caller_log(directory):
    archive, = directory.glob("software-call-*.tgz")
    with tarfile.open(archive, "r:gz") as tar:
        return tar.extractfile(archive.name[:-4]+"/caller.log").read().decode("utf-8", errors="replace")

def software(row,rc,directory):
    report=read_report(directory)
    plan=report.get("plan",{})
    require(report.get("kind")=="software" and report.get("caller")==row["caller"]
        and report.get("answerer")==row["answerer"] and report.get("mode_requested")==row["mode"]
        and report.get("requested_bytes")==row["size"] and plan.get("error_control_policy")==row["policy"]
        and rc in (0,1) and type(report.get("success")) is bool
        and report["success"]==(rc==0),"Inconsistent call report")
    require(report.get("server_ready") is True and report.get("dial_uri"), "Startup/dial evidence failed")
    require(not report.get("interrupted") and not report.get("answerer_result_error")
        and not report.get("answerer_forced") and not report.get("server",{}).get("forced")
        and not report.get("client",{}).get("forced"), "Cleanup or answerer evidence failed")
    require(complete_capture(report.get("capture",{})), "Capture evidence failed")
    require(report.get("answerer_returncode") in (0,1), "Unexpected answerer process exit")
    if report.get("caller_returncode") != 0:
        negative = None
        if rc == 1:
            log = caller_log(directory)
            if row["caller"] == "binmodem":
                negative = negative_bin_exit(row, report, log, answerer_log(directory))
            else:
                negative = negative_library_exit(row, report, log)
        require(negative is not None, "Unclassified caller process exit: " + str(report.get("caller_returncode")))
        row["negative_evidence"] = negative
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

def negative_exit_selftest():
    row = {"caller":"libv90modem", "answerer":"binmodem", "mode":"v32", "size":1024}
    report = {"success":False, "caller_returncode":1, "answerer_returncode":1,
        "data_success":False, "hangup_confirmed":False, "caller_sip_bye_confirmed":True,
        "caller_natural_shutdown":False, "caller_sip":{"invite_ok":True, "ack_sent":True,
            "bye_sent":True, "bye_confirmed":True, "rtp_received":10, "rtp_sent":10},
        "answerer_result":{"revision":LEGACY_PEER_PINS["binmodem"], "success":False, "connected":False},
        "server":{"returncode":1}, "client":{"returncode":1}, "connected":False,
        "library_legacy_verified":False, "library_legacy_error":"Missing exact native library carrier or requested rate",
        "error":"DSP ended", "caller_session_error":"DSP ended", "caller_dsp_stats":{"rx_bytes":0,"tx_bytes":0}}
    log = "MODEMLAB_LEGACY_UNEXPECTED_CARRIER V.32bis 9600/9600\nSTATS rx=0 tx=0\n"
    require(negative_library_exit(row,report,log) == "EXACT_V32_REJECTED_V32BIS", "V32 negative evidence")
    for change in ({"caller_returncode":-11}, {"success":True}, {"caller_sip_bye_confirmed":False},
                   {"caller_stop_error":"forced"}, {"answerer_result":{"revision":"unknown"}},
                   {"caller_sip":{}}, {"library_legacy_verified":True}):
        require(negative_library_exit(row,dict(report,**change),log) is None, "Accepted invalid negative evidence")
    require(negative_library_exit(row,report,"") is None, "Accepted missing native marker")
    row.update(answerer="libv90modem",mode="v23-half",size=128)
    report.update(connected=True, answerer_result={"revision":LIBRARY_PIN,"success":False,
        "connected":True,"v23_half":{"verified":False}}, v23_half_verified=False,
        v23_half_error="Missing bilateral switched-carrier evidence", caller_v23_half={"verified":False},
        pretransfer_buffered_bytes=1, roundtrip={"status":"data_mismatch","success":False,
        "hash_match":False,"mismatch_offset":0,"verified_bytes":0,"sent_bytes":128},
        caller_sip_hangup_requested=True,answerer_disconnected=True)
    log = "MODEMLAB_V23_HALF_FINAL rate=1200 bytes=128 ok=0\n"
    require(negative_library_exit(row,report,log) == "V23_SWITCHED_PRETRANSFER_DATA_MISMATCH", "V23 negative evidence")
    for change in ({"pretransfer_buffered_bytes":0}, {"roundtrip":{}}, {"v23_half_verified":True},
                   {"answerer_disconnected":False}, {"caller_returncode":-9}):
        require(negative_library_exit(row,dict(report,**change),log) is None, "Accepted invalid V23 evidence")
    require(negative_library_exit(row,report,log.replace("ok=0","ok=1")) is None, "Accepted wrong V23 marker")

def bin_negative_selftest():
    row = {"caller":"binmodem","answerer":"dmodem","mode":"hst"}
    native = {"ready":True,"connected":False,"success":False,
              "termination":"call_ended","rx_bytes":0,"tx_bytes":0}
    remote = {"revision":BIN_PEER_PINS["dmodem"],"success":False,
              "error":"NO CARRIER","returncode":0,"rx_bytes":0,"tx_bytes":0}
    report = {"success":False,"data_success":False,"hangup_confirmed":False,
              "caller_returncode":1,"answerer_returncode":1,"client":{"returncode":1},
              "server":{"returncode":1},"caller_native":native,"answerer_result":remote,
              "caller_native_hangup_requested":False,"connected":False,
              "error":"Native originator stopped before CONNECT"}
    log = "sip: the call ended: hung up\necho: RX=0 TX=0; termination=call_ended\n"
    require(negative_bin_exit(row,report,log,"") == "BIN_NATIVE_CALL_ENDED_BEFORE_CONNECT",
            "BinModem negative evidence")
    for change in ({"caller_returncode":-15},{"success":True},{"caller_result_error":"missing"},
                   {"roundtrip":{"sent_bytes":1}},{"caller_native":{}},{"answerer_result":{}}):
        require(negative_bin_exit(row,dict(report,**change),log,"") is None,
                "Accepted invalid BinModem negative evidence")
    require(negative_bin_exit(row,report,"","") is None,"Accepted missing BinModem log")
    row.update(answerer="libv90modem",mode="v32")
    report["answerer_result"] = dict(remote,revision=BIN_PEER_PINS["libv90modem"],
        connected=False,returncode=1,error="DSP exited with status 1")
    peer_log = "MODEMLAB_LEGACY_UNEXPECTED_CARRIER V.32bis 9600/9600\nSTATS rx=0 tx=0\n"
    require(negative_bin_exit(row,report,log,peer_log) == "BIN_NATIVE_CALL_ENDED_BEFORE_CONNECT",
            "BinModem library exact-mode rejection")
    require(negative_bin_exit(row,report,log,"") is None,"Accepted missing peer rejection marker")
    row.update(answerer="v90modem",mode="v23c")
    report.update(connected=True,caller_native=dict(native,connected=True),answerer_data_ready=False,
        answerer_result=dict(remote,revision=BIN_PEER_PINS["v90modem"]),
        error="Answerer exited before DATA readiness")
    require(negative_bin_exit(row,report,log,"") == "BIN_PEER_ENDED_BEFORE_DATA_READY",
            "BinModem peer ended before DATA")
    require(negative_bin_exit(row,dict(report,caller_returncode=-15),log,"") is None,
            "Accepted signal-terminated caller")

def selftest():
    negative_exit_selftest()
    bin_negative_selftest()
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
