# SPDX-License-Identifier: MIT
"""Run original operational modem analyzers, following the checked-out revision."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from configuration import ROOT, load_config, project_path

# Explicit operational tools, not a catalogue of upstream tests or generators.
MAKE = ("v90m-replay", "v90m-fields", "call-replay", "hst-call-replay",
        "hst-scan", "v32-scan", "qc-scan", "v8bis-scan", "tonea-scan", "k56-crd-scan")
PYTHON = {
    "libv90modem": ("capinfo", "spec", "hdlc", "rtp2rec", "g711_path", "g711pair2rec"),
    "binmodem": ("analyze_capture", "decode_bell103", "read_rate_signals",
                 "read_constellation", "plot_constellation", "spectrogram"),
    "v90modem": ("summarize_modem_trace", "rtp_path_check", "v42_stats_summary",
                 "mnp_frames", "measure_timing_slips", "g711_path_exactness",
                 "rtp_gap_audit", "rtp_jitter_scan", "media_perf_report",
                 "v8_timeline_audit", "v34_phase2_timeline", "v34_mp_timeline",
                 "v90_phase2_timeline", "v90_phase3_segment", "v90_dil_from_audio",
                 "v90_jd_decode", "v90_cp_frame", "v91_spec_decode",
                 "analyze_x2_courier_output", "plot_iq_constellation",
                 "hdlc_bit_check", "echo_lag_track"),
    "dmodem": (),
}
BACKENDS = tuple(PYTHON)
TOOLS = {(backend, name): ("python", "tools/" + name + ".py")
         for backend, names in PYTHON.items() for name in names}
TOOLS.update({("libv90modem", name): ("make", name) for name in MAKE})
TOOLS[("binmodem", "modem-review")] = ("cargo", "review")
TOOLS[("dmodem", "dmodem-diag")] = ("go", "tools/dmodem-diag")


def revision(repo):
    value = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                    text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("Invalid upstream revision")
    return value


def tracked_changes(repo):
    return subprocess.check_output(["git", "-C", str(repo), "status",
                                    "--porcelain", "--untracked-files=no"], text=True)


def prepare(backend, program, repo, head, jobs, allow_fetch):
    kind, target = TOOLS[backend, program]
    if kind == "python":
        script = repo / target
        if not script.is_file():
            raise ValueError("Native script missing in the checked-out revision: " + str(script))
        return [sys.executable, "-B", str(script)]
    build = ROOT / "build" / "native-tools" / backend / head
    build.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for key in ("MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "BUILD",
                "CARGO_TARGET_DIR", "CARGO_BUILD_TARGET", "GOWORK", "GOFLAGS"):
        env.pop(key, None)
    if kind == "make":
        exe = build / target
        cmd = ["make", "-C", str(repo), "BUILD=" + str(build), "-j" + str(jobs), str(exe)]
        cwd = repo
    elif kind == "cargo":
        exe = build / "release" / program
        cmd = ["cargo", "build", "--release", "--locked", "--jobs", str(jobs),
               "--package", target, "--bin", program, "--target-dir", str(build)]
        if not allow_fetch:
            cmd.append("--offline")
        cwd = repo
    else:
        exe = build / program
        cwd = repo / target
        env.update(GOWORK="off", GOTOOLCHAIN="local")
        if not allow_fetch:
            env["GOPROXY"] = "off"
        cmd = ["go", "build", "-p", str(jobs), "-mod=readonly", "-o", str(exe), "."]
    if not shutil.which(cmd[0]):
        raise ValueError("Missing " + cmd[0] + "; no dependency installation attempted")
    # Build output must not contaminate an analyzer's stdout (CSV/JSON).
    subprocess.run(cmd, cwd=cwd, env=env, stdout=sys.stderr, check=True)
    if not exe.is_file() or not os.access(exe, os.X_OK):
        raise ValueError("Native executable missing: " + str(exe))
    return [str(exe)]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" in argv:
        i = argv.index("--")
        own, native = argv[:i], argv[i+1:]
    else:
        own, native = argv, []
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--backend", choices=BACKENDS)
    for action in ("build", "run"):
        p = sub.add_parser(action)
        p.add_argument("backend", choices=BACKENDS)
        p.add_argument("program")
        p.add_argument("--jobs", type=int, default=4)
        p.add_argument("--allow-fetch", action="store_true",
                       help="Allow native Cargo/Go dependency retrieval; no system installation")
    args = parser.parse_args(own)
    if args.action == "list":
        if native:
            parser.error("list takes no native arguments")
        for (backend, program), (kind, _) in sorted(TOOLS.items()):
            if args.backend in (None, backend):
                print(f"{backend}\t{program}\t{kind}")
        return 0
    if native and args.action != "run":
        parser.error("Native arguments require run --")
    if (args.backend, args.program) not in TOOLS or not 1 <= args.jobs <= 64:
        parser.error("Unknown backend/tool or invalid jobs; use native-tool list")
    try:
        repo = project_path(load_config()["servers"][args.backend]["repository"])
        head = revision(repo)
        if tracked_changes(repo):
            raise ValueError("Native tool source has tracked local changes")
        command = prepare(args.backend, args.program, repo, head, args.jobs, args.allow_fetch)
        if revision(repo) != head or tracked_changes(repo):
            raise ValueError("Native source changed while preparing the tool")
        if args.action == "build":
            print(command[-1])
            return 0
        print(f"Native {args.backend}/{args.program} ({head})", file=sys.stderr, flush=True)
        # Preserve the caller's working directory, stdin/stdout/stderr and
        # native exit code. Native output paths/options belong to the operator.
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([*command, *native], env=env).returncode
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("[ERROR]", exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
