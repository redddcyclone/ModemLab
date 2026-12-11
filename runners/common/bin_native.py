# SPDX-License-Identifier: MIT
"""Pinned BinModem native terminal, file-transfer and modem qualification."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from analyze_runner import snapshot
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from network_runner import inspect
from qualification import install_cancel_handler, require, run_logged

PIN = "147ca40cab6ace0f09f6ce5868423a54fc8b486c"
COUNTS = {"terminal":65,"telnet":24,"transfer-lib":45,"transfer-loopback":14,"transfer-lrzsz":4,"file_transfer":2,"v92_hold":5,"v23_v26_call":11,"v32_cable_faults":1,"v34_two_wire":10,"x2_v91_call":5,"sip_pair":1,"sip_jitter":1,"mnp_call":6,"v92_call":14,"v90_call":5,"soundcard_loop":7,"bell_call":5,"call":70,"hst_call":7,"varc_call":31,"v33_call":5,"v29_call":3,"recording":2,"dtmf_dial":6}
GROUPS = {
    "terminal": ("terminal", "telnet"),
    "transfer": ("transfer-lib", "transfer-loopback", "transfer-lrzsz", "file_transfer"),
    "modem": tuple(name for name in COUNTS if name not in
                   ("terminal", "telnet", "transfer-lib", "transfer-loopback",
                    "transfer-lrzsz", "file_transfer")),
}
IGNORED = {"v92_call": {"replay_what_an_answerer_heard"},
           "soundcard_loop": {"trace", "sweep_the_crossing"},
           "call": {"report_levels", "report_loss_tolerance"}}
SZ_CASES = {"one_file_from_sz", "a_batch_from_sz_keeps_every_file",
            "sz_that_starts_with_a_zsinit_is_answered", "sz_with_sixteen_bit_checks"}
HARNESS = re.compile(r"no sz on the PATH|could not execute process|"
                     r"error: could not compile|signal: [0-9]+|"
                     r"command not found|No such file or directory|"
                     r"Permission denied|failed to spawn|failed to execute",
                     re.I)


def command(name):
    if name in ("terminal", "telnet"):
        return ["-p", name, "--lib"]
    if name.startswith("transfer-"):
        target = name[len("transfer-"):]
        return ["-p", "transfer", "--lib"] if target == "lib" else [
            "-p", "transfer", "--test", "lrzsz" if target == "lrzsz" else target]
    return ["-p", "modem", "--test", name]


def observe(name, log, rc):
    result = inspect(log, COUNTS[name])
    completed = set(result["passed_names"]) | set(result["failed_names"])
    expected_ignored = IGNORED.get(name, set())
    complete = bool(result["complete"]
        and set(result["ignored_names"]) == expected_ignored
        and rc == (101 if result["failed"] else 0)
        and not HARNESS.search(log)
        and (name != "transfer-lrzsz" or completed == SZ_CASES))
    return dict(result, complete=complete, success=bool(complete and not result["failed"]),
                expected=COUNTS[name], expected_ignored=sorted(expected_ignored),
                returncode=rc)


def selftest():
    good = "\n".join(f"test {n} ... ok" for n in sorted(SZ_CASES))
    good += "\ntest result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;\n"
    held = "test replay_what_an_answerer_heard ... ignored, needs a recording\n"
    held += "\n".join(f"test n{i} ... ok" for i in range(13))
    held += "\ntest result: ok. 13 passed; 0 failed; 1 ignored;\n"
    fail = good.replace("... ok","... FAILED",1).replace(
        "ok. 4 passed; 0 failed","FAILED. 3 passed; 1 failed")
    checks = [
        len(COUNTS)==25, sum(COUNTS.values())==349,
        sum(len(v) for v in IGNORED.values())==5,
        set(n for group in GROUPS.values() for n in group)==set(COUNTS),
        observe("transfer-lrzsz",good,0)["success"],
        not observe("transfer-lrzsz",good+"no sz on the PATH; nothing to test against",0)["complete"],
        not observe("transfer-lrzsz",good.replace("one_file_from_sz","other"),0)["complete"],
        observe("transfer-lrzsz",fail,101)["complete"],
        not observe("transfer-lrzsz",fail,101)["success"],
        not observe("transfer-lrzsz",fail,0)["complete"],
        observe("v92_call",held,0)["success"],
        not observe("v92_call",held.replace("replay_what_an_answerer_heard","other"),0)["complete"],
        not observe("v92_call",held,101)["complete"],
    ]
    print(f"BinModem native evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def run(config,args):
    repo = project_path(config["servers"]["binmodem"]["repository"]).resolve()
    directory = new_bundle(config,"bin-native").resolve()
    selected = tuple(COUNTS) if args.profile=="all" else GROUPS[args.profile]
    report = {"kind":"binmodem-native","profile":args.profile,"revision":PIN,
              "targets":{},"complete":False,"success":False}
    before = None
    try:
        before = snapshot(repo,"binmodem")
        require(before["revision"]==PIN,"Unexpected BinModem revision")
        cargo = shutil.which("cargo")
        require(cargo,"Cargo missing; no installation attempted")
        if "transfer-lrzsz" in selected:
            sz = shutil.which("sz")
            require(sz,"Independent lrzsz sz binary required")
            require(run_logged([sz,"--version"],directory/"sz-version.log",repo,os.environ,30)==0,
                    "sz version check failed")
        with tempfile.TemporaryDirectory(prefix="modemlab-bin-native-") as tmp:
            env = {k:v for k,v in os.environ.items() if k not in
                   ("RUSTFLAGS","CARGO_ENCODED_RUSTFLAGS","CARGO_TARGET_DIR")}
            env.update(CARGO_TARGET_DIR=tmp,CARGO_TERM_COLOR="never")
            for name in selected:
                log = directory/(name+".log")
                rc = run_logged([cargo,"test","--release","--locked","--offline","--no-fail-fast",
                     *command(name),"--","--test-threads=1","--show-output"],
                    log,repo,env,args.timeout)
                entry = observe(name,log.read_text(errors="replace"),rc)
                report["targets"][name] = entry
                print(json.dumps({"target":name,"passed":entry["passed"],
                     "failed":entry["failed"],"ignored":entry["ignored"],"complete":entry["complete"]}),flush=True)
        report["complete"] = (set(report["targets"])==set(selected)
                              and all(row["complete"] for row in report["targets"].values()))
        report["success"] = bool(report["complete"] and all(row["success"] for row in report["targets"].values()))
    except KeyboardInterrupt:
        report["interrupted"] = True
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        try:
            report["source_production_unchanged"] = before is not None and snapshot(repo,"binmodem")==before
        except Exception as exc:
            report["snapshot_error"] = str(exc)
            report["source_production_unchanged"] = False
        report["complete"] = bool(report["complete"] and report["source_production_unchanged"]
                                  and not report.get("error") and not report.get("interrupted"))
        report["success"] = bool(report["success"] and report["complete"])
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"profile":args.profile,"complete":report["complete"],
          "success":report["success"],"error":report.get("error")}),flush=True)
    return 0 if archive_bundle(directory)==0 and (report["complete"] if args.ci else report["success"]) else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=(*GROUPS,"all","selftest"))
    parser.add_argument("--timeout",type=int,default=1800)
    parser.add_argument("--ci",action="store_true",help="Accept complete native failure findings")
    args=parser.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    if args.timeout<1:
        parser.error("timeout must be positive")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
