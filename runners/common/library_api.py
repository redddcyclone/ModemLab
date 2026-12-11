# SPDX-License-Identifier: MIT
"""Native libv90modem API, diagnostic names and host ABI qualification."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from line_runner import clean, revision
from qualification import require, run_logged, install_cancel_handler

PIN = "1078843fb7cf902b5b8ff89a15389e81de60d905"
TESTS = tuple(("test_api test_spec test_orig_hst test_ec_fields test_getters_compat "
    "test_sup test_sup_shadow test_decision test_reneg test_v32terbo test_v32_slip "
    "test_v90_slip test_v90_upslip test_v92_upslip test_v34_upslip test_restarts "
    "test_data_end test_v34align test_slips test_line_events test_rideout test_bearer "
    "test_diag test_neg test_qc test_mnp_call test_ec_hstlink test_x2 test_v23_api "
    "test_v23_early test_call_pcm test_phase2 test_vfc_api test_v92_norate").split()) + tuple(
    f"test_answer_hst_{i}" for i in range(1,7)) + tuple(f"test_answer_hst_xid_{i}" for i in range(1,4))
CHECKS = {
    "check-symbols": r"^symbols: .+ defines only v90m_\* \(\d+ internal\)$",
    "check-soname": r"^soname: libv90modem\.so\.\d+(?:\.\d+)?$",
    "check-version": r"^version: .+$",
    "check-headers": r"^headers: [1-9]\d* compile alone$",
    "check-diag-names": r"^diag names: [1-9]\d*, each engine error named$",
}
SUMMARY = re.compile(r"^(.+): (\d+) checks, (\d+) failures$", re.M)


def observe(log, reference, rc):
    rows = SUMMARY.findall(log)
    expected = SUMMARY.findall(reference)
    complete = bool(len(rows)==len(expected)==1 and rows[0][0]==expected[0][0]
                    and int(expected[0][1])>0 and int(expected[0][2])==0
                    and int(rows[0][1])>0 and int(rows[0][2])<=int(rows[0][1])
                    and rc==(1 if int(rows[0][2]) else 0))
    if not complete:
        return {"complete":False,"success":False}
    label,checks,failures=rows[0]
    # A failed assertion can legitimately shorten a native test's path.
    # Keep the reference count visible without assuming timing-dependent
    # native assertions always produce the same count.
    return {"complete":True,"success":rc==0,"label":label,"checks":int(checks),
            "failures":int(failures),"reference_checks":int(expected[0][1]),
            "count_matches_reference":checks==expected[0][1]}


def observe_check(name, log, rc):
    lines=re.findall(CHECKS[name],log,re.M)
    if name=="check-version":
        lines=[s for s in lines if not any(w in s for w in ("want","no V90M_","Makefile"))]
    return {"complete":bool(rc==0 and len(lines)==1),
            "success":bool(rc==0 and len(lines)==1),"marker":lines[0] if len(lines)==1 else None}


def selftest():
    ref="diag: 10 checks, 0 failures\n"
    tests=[len(TESTS)==43, len(set(TESTS))==len(TESTS),
           observe(ref,ref,0)["success"],
           observe("diag: 5 checks, 1 failures\n",ref,1)["complete"],
           not observe("diag: 5 checks, 1 failures\n",ref,1)["success"],
           not observe(ref,ref,1)["complete"],
           not observe(ref+ref,ref,0)["complete"],
           not observe("diag: 0 checks, 0 failures\n",ref,0)["complete"],
           not observe("other: 10 checks, 0 failures\n",ref,0)["complete"],
           observe_check("check-diag-names","diag names: 150, each engine error named\n",0)["success"],
           not observe_check("check-diag-names","diag names: 150, each engine error named\n",2)["complete"],
           not observe_check("check-headers","headers: 0 compile alone\n",0)["complete"]]
    print(f"Library API evidence: {sum(tests)}/{len(tests)}")
    return all(tests)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(config,args):
    repo=project_path(config["servers"]["libv90modem"]["repository"])
    directory=new_bundle(config,"library-api").resolve()
    library=repo/"build/libv90modem.a"
    report={"kind":"native-library-api","profile":args.profile,"tests":{},"checks":{},"success":False}
    try:
        require(revision(repo)==PIN and clean(repo),"Unexpected native source")
        report["revision"]=PIN
        report["production_before"]=digest(library)
        env={k:v for k,v in os.environ.items() if k not in ("MAKEFLAGS","MFLAGS","GNUMAKEFLAGS","EXTRA_CPPFLAGS","CFLAGS","CPPFLAGS","LDFLAGS","BUILD")}
        with tempfile.TemporaryDirectory(prefix="modemlab-api-",dir="/tmp") as tmp:
            build=Path(tmp)
            make=["make","-C",repo,"BUILD="+str(build),"--no-print-directory"]
            inventory=directory/"inventory.log"
            require(run_logged([*make,"-s","print-golden"],inventory,repo,env,120)==0,"Native inventory failed")
            actual=[line.split() for line in inventory.read_text().splitlines() if line.startswith("api/")]
            require(actual==[[f"api/{name}",str(build/("api_"+name))] for name in TESTS],"Pinned API inventory mismatch")
            tests=TESTS if args.profile in ("api","all") else ()
            checks=tuple(CHECKS) if args.profile in ("diagnostics","all") else ()
            targets=list(dict.fromkeys([str(build/("api_"+name)) for name in tests]+
                                       ([str(build/"api_test_diag")] if checks else [])))
            report["build_rc"]=run_logged([*make,"-j"+str(args.jobs),*targets],directory/"build.log",repo,env,args.timeout)
            require(report["build_rc"]==0,"Native API build failed")
            for name in tests:
                exe=build/("api_"+name)
                require(exe.is_file() and os.access(exe,os.X_OK),"Missing "+name)
                log=directory/(name+".log")
                ref=repo/"test/golden/out/api"/(name+".txt")
                reference=ref.read_text(errors="replace")
                rc=run_logged([exe],log,repo,env,args.timeout)
                entry=dict(observe(log.read_text(errors="replace"),reference,rc),returncode=rc,
                           executable_sha256=digest(exe),reference_sha256=digest(ref))
                report["tests"][name]=entry
                print(json.dumps({"test":name,**entry}),flush=True)
            for name in checks:
                log=directory/(name+".log")
                rc=run_logged([*make,name],log,repo,env,args.timeout)
                entry=dict(observe_check(name,log.read_text(errors="replace"),rc),returncode=rc)
                report["checks"][name]=entry
                print(json.dumps({"check":name,**entry}),flush=True)
        report["source_unchanged"]=revision(repo)==PIN and clean(repo)
        report["production_unchanged"]=digest(library)==report["production_before"]
        report["success"]=bool(report["source_unchanged"] and report["production_unchanged"]
            and set(report["tests"])==set(tests) and set(report["checks"])==set(checks)
            and all(e["success"] for e in (*report["tests"].values(),*report["checks"].values())))
    except KeyboardInterrupt:
        report["interrupted"]=True
    except Exception as exc:
        report["error"]=str(exc)
    finally:
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile",choices=("api","diagnostics","all","selftest"))
    p.add_argument("--jobs",type=int,default=int(os.environ.get("MODEMLAB_JOBS","4")))
    p.add_argument("--timeout",type=int,default=1200)
    args=p.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    if args.jobs<1 or args.timeout<1:
        p.error("jobs and timeout must be positive")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
