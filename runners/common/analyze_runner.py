# SPDX-License-Identifier: MIT
"""Native offline analyzers and diagnostic regression tests from pinned backends."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from line_runner import clean, revision
from network_runner import inspect
from qualification import require, run_logged, install_cancel_handler

PINS={"dmodem":"eca65efb557680bd723bb46d3124465fc7dd9d9b",
      "binmodem":"147ca40cab6ace0f09f6ce5868423a54fc8b486c",
      "v90modem":"d65c2a8c086351a8aed81afa359f77eee1eb762b"}
GO_NAMES=("TestParseStats","TestSummaryLine","TestPickMode","TestCallerKey",
          "TestSlowSession","TestFullScreen","TestReport","TestResample","TestTerminalDiff")
X2_GO_NAMES=("TestParseReport","TestWaitReport","TestWaitReportEnd","TestScreen",
             "TestFeatureNames","TestLogLine","TestWaitReportLastLine",
             "TestSessionSwitchAndApply","TestSessionNoChange","TestSessionControlError",
             "TestSessionNoControl","TestChanges")
X2_PY_NAMES=("test_switch_and_apply","test_quit","test_apply_with_no_change",
             "test_idle","test_control_error","test_refused","test_no_control",
             "test_no_reply","test_timeout","test_partial_line","test_changes",
             "test_feature_names")
CASES={"dmodem":{"diag":9,"x2-host-python":12,"x2-host-go":12},"binmodem":{"review-lib":4,"v34_call":1,"v90_call":1},
       "v90modem":{"trace":3,"rtp":3}}
TOOLS={"review":"binmodem","trace":"v90modem","rtp-path":"v90modem",
       "v42":"v90modem","mnp":"v90modem","slips":"v90modem"}


def digest(path):
    with path.open("rb") as stream:
        h=hashlib.sha256()
        for data in iter(lambda:stream.read(1024*1024),b""):
            h.update(data)
        return h.hexdigest()


def snapshot(repo,backend,*,frozen=True):
    head=revision(repo)
    require(clean(repo) and (not frozen or head==PINS[backend]),"Unexpected or modified native source")
    products={"dmodem":("build/dmodemd/dmodemd",),"binmodem":("target/release/modem-sip","target/release/modem-pty"),
              "v90modem":("sip_v90_modem",)}[backend]
    return {"revision":head,"production":{p:digest(repo/p) if (repo/p).is_file() else None for p in products},
            "lock":digest(repo/"Cargo.lock") if backend=="binmodem" else None}


def observe(backend,name,log,rc):
    expected=CASES[backend][name]
    if backend=="binmodem":
        ev=inspect(log,expected)
        ev["complete"]=bool(ev["complete"] and ev["ignored"]==0 and rc==(101 if ev["failed"] else 0))
        ev["success"]=bool(ev["complete"] and ev["success"])
        return ev
    if backend=="dmodem" and name in ("diag","x2-host-go"):
        names=GO_NAMES if name=="diag" else X2_GO_NAMES
        rows=re.findall(r"^--- (PASS|FAIL|SKIP): (Test\w+) \([0-9.]+s\)$",log,re.M)
        complete=(len(rows)==expected and {n for _,n in rows}==set(names)
                  and all(s!="SKIP" for s,_ in rows)
                  and rc==(1 if any(s=="FAIL" for s,_ in rows) else 0)
                  and len(re.findall(r"^(?:PASS|FAIL)$",log,re.M))==1
                  and (("PASS" if rc==0 else "FAIL") in log.splitlines()))
        passed=sum(s=="PASS" for s,_ in rows)
        return {"complete":bool(complete),"success":bool(complete and rc==0),"passed":passed,
                "expected":expected,"cases":{n:s for s,n in rows}}
    # unittest -v emits one result per test plus a total. Tracebacks,
    # import errors, skipped cases and incomplete suites are not passes.
    rows=re.findall(r"^(test_\w+) \([^\n]+\) \.\.\. (ok|FAIL|ERROR)$",log,re.M)
    totals=re.findall(r"^Ran (\d+) tests? in [0-9.]+s$",log,re.M)
    passed=sum(s=="ok" for _,s in rows)
    failed=sum(s=="FAIL" for _,s in rows)
    endings=re.findall(r"^(OK|FAILED \(failures=(\d+)\))$",log,re.M)
    complete=bool(len(rows)==expected and len({n for n,_ in rows})==expected
        and (name!="x2-host-python" or {n for n,_ in rows}==set(X2_PY_NAMES))
        and totals==[str(expected)] and len(endings)==1
        and passed+failed==expected and rc==(1 if failed else 0)
        and endings[0][0]==("OK" if not failed else f"FAILED (failures={failed})"))
    return {"complete":complete,"success":bool(complete and rc==0),"passed":passed,
            "expected":expected,"cases":dict(rows)}


def selftest():
    go="\n".join("--- PASS: "+n+" (0.00s)" for n in GO_NAMES)+"\nPASS\n"
    rust="test check ... ok\ntest result: ok. 1 passed; 0 failed; 0 ignored;\n"
    py="\n".join(f"test_{n} (tests.C.test_{n}) ... ok" for n in ("a","b","c"))+"\nRan 3 tests in 0.001s\nOK\n"
    x2go="\n".join("--- PASS: "+n+" (0.00s)" for n in X2_GO_NAMES)+"\nPASS\n"
    x2py="\n".join(f"{n} (__main__.Session.{n}) ... ok" for n in X2_PY_NAMES)+"\nRan 12 tests in 0.001s\nOK\n"
    tests=[observe("dmodem","x2-host-go",x2go,0)["success"],
           not observe("dmodem","x2-host-go",x2go.replace("TestChanges","TestOther"),0)["complete"],
           observe("dmodem","x2-host-python",x2py,0)["success"],
           not observe("dmodem","x2-host-python",x2py.replace("test_quit","test_unknown"),0)["complete"],
           not observe("dmodem","x2-host-python",x2py.replace("... ok","... ERROR",1),1)["complete"],
           observe("dmodem","x2-host-python",x2py.replace("... ok","... FAIL",1).replace("\nOK\n","\nFAILED (failures=1)\n"),1)["complete"],
           observe("dmodem","diag",go,0)["success"],
           not observe("dmodem","diag",go.replace("TestParseStats","TestUnknown"),0)["complete"],
           not observe("dmodem","diag",go.replace("--- PASS:","--- SKIP:",1),0)["complete"],
           observe("binmodem","v34_call",rust,0)["success"],
           not observe("binmodem","v34_call",rust,101)["complete"],
           observe("v90modem","trace",py,0)["success"],
           not observe("v90modem","trace",py.replace("... ok","... ERROR",1),1)["complete"],
           not observe("v90modem","trace",py.replace("Ran 3","Ran 2"),0)["complete"],
           observe("v90modem","trace",py.replace("... ok","... FAIL",1).replace("\nOK\n","\nFAILED (failures=1)\n"),1)["complete"]]
    print(f"Native analyzer evidence: {sum(tests)}/{len(tests)}")
    return all(tests)


def fixtures(repo,backend,build,directory,env,args,report):
    report["tests"]={}
    commands={}
    if backend=="dmodem":
        cwd=repo/"tools/dmodem-diag"
        env.update(GOCACHE=str(build/"go-cache"),GOWORK="off",GOFLAGS="",GOTOOLCHAIN="local",GOPROXY="off")
        commands["diag"]=["go","test","-v","-count=1","."]
        commands["x2-host-go"]=["go","test","-v","-count=1","."]
        commands["x2-host-python"]=[sys.executable,"-B",str(repo/"tools/test_x2upgrade_host.py"),"-v"]
    elif backend=="binmodem":
        cwd=repo
        env.update(CARGO_TARGET_DIR=str(build/"cargo"),CARGO_TERM_COLOR="never")
        base=["cargo","test","--release","--locked","--offline","-p","review"]
        for name in CASES[backend]:
            commands[name]=base+(["--lib"] if name=="review-lib" else ["--test",name])
    else:
        cwd=repo
        commands={"trace":[sys.executable,"-m","unittest","-v","tools.test_summarize_modem_trace"],
                  "rtp":[sys.executable,"-m","unittest","discover","-v","-s","tools","-p","test_rtp_path_check.py"]}
    for name,command in commands.items():
        log=directory/(name+".log")
        case_cwd=(repo/"tools/x2upgrade-host" if name=="x2-host-go" else
                  repo/"tools" if name=="x2-host-python" else cwd)
        rc=run_logged(command,log,case_cwd,env,args.timeout)
        ev=observe(backend,name,log.read_text(errors="replace"),rc)
        report["tests"][name]=dict(ev,returncode=rc)
        print(json.dumps({"case":name,**report["tests"][name]}),flush=True)
    return all(v["success"] for v in report["tests"].values())


def copy_input(source,destination):
    source=source.resolve()
    require(source.is_file() and 0<source.stat().st_size<=256*1024*1024,"Missing or oversized input")
    shutil.copyfile(source,destination)
    return digest(destination)


def analyze(repo,build,directory,env,args,report):
    local=directory/("input.wav" if args.profile=="review" else "input.pcap" if args.profile=="rtp-path" else "input.tap" if args.profile=="slips" else "input.txt")
    report["input_sha256"]=copy_input(args.file,local)
    if args.profile=="review":
        env.update(CARGO_TARGET_DIR=str(build/"cargo"),CARGO_TERM_COLOR="never")
        rc=run_logged(["cargo","build","--release","--locked","--offline","-p","review","--bin","modem-review"],
                      directory/"build.log",repo,env,args.timeout)
        require(rc==0,"Native modem-review build failed")
        exe=build/"cargo/release/modem-review"
        report["binary_sha256"]=digest(exe)
        cmd=[exe,*(["--fields"] if args.fields else []),local]
    else:
        scripts={"trace":"summarize_modem_trace.py","rtp-path":"rtp_path_check.py",
                 "v42":"v42_stats_summary.py","mnp":"mnp_frames.py","slips":"measure_timing_slips.py"}
        cmd=[sys.executable,repo/"tools"/scripts[args.profile],local]
        if args.profile=="trace":
            cmd+=["--json"]
        elif args.profile=="rtp-path":
            cmd+=["--source",args.source,"--relay",args.relay,"--peer",args.peer]
            if args.tx_tap:
                tap=directory/"tx.tap"
                report["tap_sha256"]=copy_input(args.tx_tap,tap)
                cmd+=["--tx-tap",tap]
        elif args.profile=="mnp":
            cmd+=[str(args.rate)]
        elif args.profile=="slips":
            cmd+=["--baud",str(args.rate)]
            if args.alaw: cmd+=["--alaw"]
    log=directory/"native.log"
    report["returncode"]=run_logged(cmd,log,directory,env,args.timeout)
    text=log.read_text(errors="replace")
    print(text[-16000:])
    if args.profile=="trace" and report["returncode"]==0:
        parsed=json.loads(text)
        report["summary"]=parsed["summary"]
        (directory/"trace.json").write_text(json.dumps(parsed,indent=2)+"\n")
    require(digest(local)==report["input_sha256"] and digest(args.file)==report["input_sha256"],"Input changed")
    if args.tx_tap:
        require(digest(args.tx_tap)==report["tap_sha256"] and digest(directory/"tx.tap")==report["tap_sha256"],"Tap changed")
    # Success here is tool execution; it does not certify carrier, BER,
    # successful negotiation or the presence of frames in the input.
    return report["returncode"]==0


def run(config,args):
    backend=args.backend if args.profile=="fixtures" else TOOLS[args.profile]
    repo=project_path(config["servers"][backend]["repository"])
    directory=new_bundle(config,"analyze").resolve()
    directory.chmod(0o700)
    report={"kind":"native-analyzer","backend":backend,"profile":args.profile,"success":False}
    try:
        report["before"]=snapshot(repo,backend,frozen=args.profile=="fixtures")
        env={k:v for k,v in os.environ.items() if k not in ("PYTHONPATH","PYTHONHOME","RUSTFLAGS","CARGO_ENCODED_RUSTFLAGS","RUST_TEST_THREADS","RUST_TEST_NOCAPTURE")}
        env.update(PYTHONDONTWRITEBYTECODE="1",LC_ALL="C")
        with tempfile.TemporaryDirectory(prefix="modemlab-analyze-",dir="/tmp") as tmp:
            build=Path(tmp)
            ok=fixtures(repo,backend,build,directory,env,args,report) if args.profile=="fixtures" else analyze(repo,build,directory,env,args,report)
        report["after"]=snapshot(repo,backend,frozen=args.profile=="fixtures")
        require(report["before"]==report["after"],"Native source or production output changed")
        report["success"]=bool(ok)
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile",choices=("fixtures","selftest",*TOOLS))
    p.add_argument("file",nargs="?",type=Path)
    p.add_argument("--backend",choices=tuple(PINS))
    p.add_argument("--fields",action="store_true")
    p.add_argument("--source")
    p.add_argument("--relay")
    p.add_argument("--peer")
    p.add_argument("--tx-tap",type=Path)
    p.add_argument("--rate",type=float)
    p.add_argument("--alaw",action="store_true")
    p.add_argument("--timeout",type=int,default=1200)
    args=p.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    if args.timeout<1 or (args.profile=="fixtures")!=(args.file is None) or (args.profile=="fixtures")!=(args.backend is not None):
        p.error("fixtures requires --backend, other profiles require one input file")
    if args.fields and args.profile!="review":
        p.error("--fields belongs to review")
    if args.profile=="rtp-path":
        if not all((args.source,args.relay,args.peer)):
            p.error("rtp-path requires --source, --relay and --peer")
    elif any((args.source,args.relay,args.peer,args.tx_tap)):
        p.error("RTP endpoint options belong to rtp-path")
    if args.alaw and args.profile!="slips":
        p.error("--alaw belongs to slips")
    if args.rate is not None and (args.profile not in ("mnp","slips") or not math.isfinite(args.rate) or args.rate<=0):
        p.error("--rate requires a positive MNP bit rate or symbol rate")
    if args.rate is None:
        args.rate=3200 if args.profile=="slips" else 2400
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
