# SPDX-License-Identifier: MIT
"""Run the frozen v90modem native test lists in an isolated worktree."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

from analyze_runner import snapshot
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from line_runner import clean, revision
from qualification import install_cancel_handler, require, run_logged

PIN = "d65c2a8c086351a8aed81afa359f77eee1eb762b"
TOTALS = {"fast": 889, "slow": 34}
EXCLUDED = {"fast": (118, 120), "slow": (55, 59, 90, 94, 100, 103, 106, 110)}
EXTERNAL = r"tools/k56flex_hsf_pair\.py|tools/test_k56flex_hsf_impairments\.py|--peer native-hsf|\.\./courier-emu"
MISSING_RECORDING = r"reference-data/artifacts/rf-bbs-2/live-rx\.g711"
FILTER = r"^(?!.*(?:" + EXTERNAL + "|" + MISSING_RECORDING + r"))"
STARTUP_ERROR = re.compile(
    r"command not found|No such file or directory|ModuleNotFoundError:|ImportError:|"
    r"Permission denied|cannot open shared object file|Exec format error|"
    r"Segmentation fault|core dumped|Trace/breakpoint trap", re.I)


def inventory(text, tier):
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        command = line.strip()
        if not command or command.startswith(("#", "@group")):
            continue
        excluded = ("external_peer" if re.search(EXTERNAL, command) else
                    "untracked_reference_recording" if re.search(MISSING_RECORDING, command) else None)
        rows.append({"id": f"{tier}.list:{number}", "command": command,
                     "excluded": excluded})
    require(len(rows) == TOTALS[tier], "Native list inventory changed")
    require(tuple(int(row["id"].split(":")[1]) for row in rows if row["excluded"] == "external_peer")
            == EXCLUDED[tier], "Native external dependency inventory changed")
    require(tuple(int(row["id"].split(":")[1]) for row in rows
                  if row["excluded"] == "untracked_reference_recording")
            == ((242,) if tier == "fast" else ()), "Native recording dependency inventory changed")
    return rows


def inspect(rows, logdir, console, rc):
    """Independently check every native timing row and corresponding log."""
    expected = [row for row in rows if not row["excluded"]]
    outcomes = []
    timings = logdir / "timings.tsv"
    if not timings.is_file():
        return {"complete": False, "success": False, "error": "Missing timings"}
    lines = timings.read_text(errors="replace").splitlines()
    if len(lines) != len(expected):
        return {"complete": False, "success": False, "error": "Timing inventory mismatch"}
    # The frozen run_tests.py prints TWO spaces before the original command.
    # Preserve its text exactly; do not strip command contents or relax identity.
    failed_lines = re.findall(r"^  (FAIL|TIMEOUT) \((exit -?\d+|killed)\) (\S+)  (.*)$", console, re.M)
    failures = {case: (status, code, command) for status, code, case, command in failed_lines}
    if len(failures) != len(failed_lines):
        return {"complete": False, "success": False, "error": "Duplicate native failures"}
    complete = True
    for index, (line, wanted) in enumerate(zip(lines, expected)):
        parts = line.split("\t", 3)
        if len(parts) != 4:
            return {"complete": False, "success": False, "error": "Malformed native timing row"}
        elapsed, status, case, command = parts
        try:
            seconds = float(elapsed)
        except ValueError:
            seconds = -1
        if (not math.isfinite(seconds) or seconds < 0 or case != wanted["id"]
                or command != wanted["command"] or status not in ("PASS", "FAIL", "TIMEOUT")):
            return {"complete": False, "success": False, "error": "Timing row does not match pin"}
        log = logdir / f"{index:04d}.log"
        rotated = log.with_suffix(".log.1")
        present = log.is_file() and log.stat().st_size > 0
        if present and not rotated.exists():
            with log.open(errors="replace") as stream:
                present = (stream.readline().rstrip("\n") == "# " + case
                           and stream.readline().rstrip("\n") == "# " + command)
        native_failure = False
        if status == "PASS":
            ok = present and case not in failures
        else:
            evidence = failures.pop(case, None)
            ok = present and evidence is not None and evidence[0] == status and evidence[2] == command
            if ok and status == "FAIL" and evidence[1] == "exit 1":
                content = log.read_text(errors="replace")
                if rotated.is_file():
                    content = rotated.read_text(errors="replace") + content
                # A command header by itself is not proof of execution.
                # Do not treat tokens in the echoed command as startup errors.
                body = content.split("\n", 2)[-1] if content.startswith("# " + case + "\n") else content
                native_failure = bool(body.strip() and not STARTUP_ERROR.search(body))
            ok = ok and native_failure
        complete = complete and ok
        outcomes.append({"id": case, "command": command, "seconds": seconds,
                         "native_status": status, "log_present": bool(present),
                         "exit_evidence": evidence[1] if status != "PASS" and evidence else None,
                         "classification": "PASS" if status == "PASS" and ok else
                             "NATIVE_FAILURE_UNATTRIBUTED" if native_failure else "INTEGRATION_OR_EVIDENCE_FAILURE"})
    passed = sum(row["native_status"] == "PASS" for row in outcomes)
    failed = len(outcomes) - passed
    totals = re.findall(r"^(\d+) passed, (\d+) failed, \d+s wall, -j \d+$", console, re.M)
    complete = bool(complete and not failures and totals == [(str(passed), str(failed))]
                    and rc == (1 if failed else 0))
    return {"complete": complete, "success": bool(complete and not failed),
            "expected": len(expected), "passed": passed, "failed": failed, "cases": outcomes}


def run_suite(command, logfile, cwd, env, timeout):
    """Bound the native runner, including its independently-sessioned children."""
    with logfile.open("wb") as log:
        child = subprocess.Popen(list(map(str, command)), cwd=cwd, env=env,
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        try:
            deadline = time.monotonic() + timeout
            while child.poll() is None:
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(command, timeout)
                time.sleep(.2)
            return child.returncode
        except BaseException:
            # The upstream runner gives each test its own session. Capture
            # descendants before terminating its process group.
            try:
                os.kill(child.pid, signal.SIGSTOP)
            except ProcessLookupError:
                pass
            try:
                rows = subprocess.check_output(["ps", "-eo", "pid=,ppid="],
                                               text=True, timeout=5).splitlines()
                pairs = [tuple(map(int, row.split())) for row in rows]
                pids = {child.pid}
                while True:
                    more = pids | {pid for pid, parent in pairs if parent in pids}
                    if more == pids:
                        break
                    pids = more
                for pid in pids - {child.pid}:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            finally:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()
            raise


def selftest():
    rows = [{"id": "fast.list:9", "command": "./a", "excluded": None},
            {"id": "fast.list:11", "command": "./b", "excluded": None},
            {"id": "fast.list:12", "command": "external", "excluded": "external_peer"}]
    with tempfile.TemporaryDirectory() as tmp:
        logdir = Path(tmp)
        (logdir/"0000.log").write_text("# fast.list:9\n# ./a\npass\n")
        (logdir/"0001.log").write_text("# fast.list:11\n# ./b\npass\n")
        timing = logdir/"timings.tsv"
        good = "0.12\tPASS\tfast.list:9\t./a\n0.2\tPASS\tfast.list:11\t./b\n"
        timing.write_text(good)
        summary = "2 passed, 0 failed, 1s wall, -j 4\n"
        tests = [inspect(rows,logdir,summary,0)["success"],
                 not inspect(rows,logdir,summary,1)["complete"],
                 not inspect(rows,logdir,"",0)["complete"]]
        timing.write_text(good.replace("fast.list:11","fast.list:10"))
        tests.append(not inspect(rows,logdir,summary,0)["complete"])
        timing.write_text(good.replace("PASS\tfast.list:11","FAIL\tfast.list:11"))
        fail = "1 passed, 1 failed, 1s wall, -j 4\n  FAIL (exit 1) fast.list:11  ./b\n"
        result = inspect(rows,logdir,fail,1)
        tests.extend((result["complete"], not result["success"],
                      not inspect(rows,logdir,fail.replace("exit 1","exit 127"),1)["complete"]))
        tests.append(not inspect(rows,logdir,fail.replace("11  ./b","11 ./b"),1)["complete"])
        tests.append(not inspect(rows,logdir,fail.replace("11  ./b","11  ./different"),1)["complete"])
        (logdir/"0001.log").write_text("# fast.list:11\n# ./b\n")
        tests.append(not inspect(rows,logdir,fail,1)["complete"])
        (logdir/"0001.log").write_text("# fast.list:11\n# ./b\nModuleNotFoundError: missing\n")
        tests.append(not inspect(rows,logdir,fail,1)["complete"])
        (logdir/"0001.log").unlink()
        tests.append(not inspect(rows,logdir,fail,1)["complete"])
        timing.write_text(good.splitlines()[0])
        tests.append(not inspect(rows,logdir,summary,0)["complete"])
    print(f"v90modem native evidence: {sum(tests)}/{len(tests)}")
    return all(tests)


def run(config, args):
    repo = project_path(config["servers"]["v90modem"]["repository"]).resolve()
    directory = new_bundle(config, "v90-native").resolve()
    tiers = ("fast", "slow") if args.profile in ("all", "inventory") else (args.profile,)
    report = {"kind": "v90modem-native", "profile": args.profile, "revision": PIN,
              "inventory": {}, "tiers": {}, "success": False, "complete": False}
    before = None
    env = {key:value for key,value in os.environ.items()
           if not key.startswith(("ME_", "VPCM_", "V90_", "V92_", "SIP_", "V34_", "V32", "V21_", "K56", "X2_", "V91_"))
           and key not in ("MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "CFLAGS", "CPPFLAGS", "LDFLAGS", "PYTHONPATH")}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    try:
        before = snapshot(repo, "v90modem")
        for tier in tiers:
            report["inventory"][tier] = inventory((repo/"tests"/(tier+".list")).read_text(),tier)
        if args.profile == "inventory":
            report["complete"] = report["success"] = True
        else:
            # Require the Python tools before the large native build.
            require(run_logged([sys.executable,"-c","import numpy, scipy, unicorn"],
                               directory/"python-preflight.log",repo,env,30)==0,
                    "Install upstream requirements-tools.txt in the lab environment")
            with tempfile.TemporaryDirectory(prefix="modemlab-v90-native-") as tmp:
                work = Path(tmp)/"native"
                try:
                    require(run_logged(["git","-C",repo,"worktree","add","--detach",work,PIN],
                                       directory/"checkout.log",repo,env,300)==0,"Native worktree creation failed")
                    require(revision(work)==PIN and clean(work),"Native checkout mismatch")
                    report["build_rc"] = run_logged(["make","-j"+str(args.jobs),"test-build"],
                                                    directory/"build.log",work,env,args.build_timeout)
                    require(report["build_rc"]==0,"Native test build failed")
                    for tier in tiers:
                        out = directory/tier
                        out.mkdir()
                        scratch = out/"scratch"
                        scratch.mkdir()
                        test_env = dict(env, TMPDIR=str(scratch))
                        console = out/"console.log"
                        logs = out/"logs"
                        rc = run_suite([sys.executable,work/"tools/run_tests.py",
                            "-j",str(args.jobs),"--timeout",str(args.case_timeout),
                            "--log-segment-mib","1","--filter",FILTER,
                            "--logdir",logs,work/"tests"/(tier+".list")],
                            console,work,test_env,args.suite_timeout)
                        report["tiers"][tier] = dict(inspect(report["inventory"][tier],logs,
                            console.read_text(errors="replace"),rc),returncode=rc)
                        row = report["tiers"][tier]
                        print(f"{tier}: {row.get('passed',0)}/{row.get('expected',0)}, complete={row['complete']}",flush=True)
                        for case in row.get("cases", []):
                            if case["classification"] != "PASS":
                                print(json.dumps(case, ensure_ascii=True), flush=True)
                        for case in report["inventory"][tier]:
                            if case["excluded"]:
                                print(json.dumps({"blocked": case["id"], "reason": case["excluded"]}), flush=True)
                    report["test_tree_unchanged"] = revision(work)==PIN and clean(work)
                finally:
                    if work.exists():
                        report["worktree_remove_rc"] = run_logged(["git","-C",repo,"worktree","remove","--force",work],
                            directory/"cleanup.log",repo,env,300)
            report["complete"] = bool(report.get("test_tree_unchanged") and report.get("worktree_remove_rc")==0
                and set(report["tiers"])==set(tiers) and all(row["complete"] for row in report["tiers"].values()))
            report["success"] = bool(report["complete"] and all(row["success"] for row in report["tiers"].values()))
    except KeyboardInterrupt:
        report["interrupted"] = True
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        try:
            report["source_production_unchanged"] = before is not None and snapshot(repo,"v90modem")==before
        except Exception as exc:
            report["snapshot_error"] = str(exc)
            report["source_production_unchanged"] = False
        report["complete"] = bool(report["complete"] and report["source_production_unchanged"]
                                  and not report.get("error") and not report.get("interrupted"))
        report["success"] = bool(report["success"] and report["complete"])
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"profile":args.profile,"complete":report["complete"],"success":report["success"],
                      "inventory":{tier:{"total":len(rows),"selected":sum(not row["excluded"] for row in rows)}
                                   for tier,rows in report["inventory"].items()},
                      "error":report.get("error")},indent=2))
    return 0 if archive_bundle(directory)==0 and (report["complete"] if args.ci else report["success"]) else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=("inventory","fast","slow","all","selftest"))
    parser.add_argument("--jobs",type=int,default=int(os.environ.get("MODEMLAB_JOBS","4")))
    parser.add_argument("--case-timeout",type=int,default=900)
    parser.add_argument("--build-timeout",type=int,default=3600)
    parser.add_argument("--suite-timeout",type=int,default=7200)
    parser.add_argument("--ci",action="store_true",help="Accept complete native failure findings, not integration failures")
    args=parser.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    if min(args.jobs,args.case_timeout,args.build_timeout,args.suite_timeout)<1:
        parser.error("jobs and timeouts must be positive")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
