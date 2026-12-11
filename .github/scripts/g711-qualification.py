"""Qualify native G.711 and RTP ptime without converting modem failure to CI failure."""
import json
import os
from pathlib import Path
import subprocess
from importlib import import_module

ROOT = Path(__file__).resolve().parents[2]
read_result = import_module("modulation-qualification").read_result
read_report = import_module("qualification-evidence").read_report
PIN = {"binmodem": "147ca40cab6ace0f09f6ce5868423a54fc8b486c",
       "dmodem": "eca65efb557680bd723bb46d3124465fc7dd9d9b",
       "libv90modem": "1078843fb7cf902b5b8ff89a15389e81de60d905"}
CASES = [
    ("binmodem", "binmodem", law, ptime)
    for law in ("ulaw", "alaw") for ptime in (10, 20, 30, 40)
] + [
    (caller, answerer, law, None)
    for caller, answerer in (("binmodem", "dmodem"), ("dmodem", "binmodem"))
    for law in ("ulaw", "alaw")
]
CASES = [(*row, "v34") for row in CASES] + [
    ("libv90modem", "libv90modem", law, None, mode)
    for law in ("ulaw","alaw") for mode in ("v34","v90","v92","x2","k56")
]


def require(value, message):
    if not value:
        raise RuntimeError(message)


def run(directory, caller, answerer, law, ptime, mode):
    directory.mkdir()
    options = ["--sip-law", law]
    requested = {"law": law}
    if ptime is not None:
        options += ["--sip-ptime", str(ptime)]
        requested["ptime_ms"] = ptime
    command = [str(ROOT / "lab"), "run", caller, answerer, "--mode", mode,
               "--size", "4096", "--handshake-timeout", "60", "--timeout", "120", *options]
    with (directory / "console.log").open("wb") as log:
        rc = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                            env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
    report, plan, storage = read_result(directory)
    require(storage == "archived", "Unarchived call")
    require(read_report(directory) == report, "Missing archive evidence")
    peer = report.get("answerer_result", {})
    capture = report.get("capture", {})
    require(report.get("plan") == plan and plan.get("sip_audio") == requested
            and report.get("sip_audio_requested") == requested
            and report.get("caller") == caller and report.get("answerer") == answerer
            and report.get("mode_requested") == mode and report.get("requested_bytes") == 4096
            and peer.get("revision") == PIN[answerer]
            and type(report.get("success")) is bool and rc in (0, 1)
            and report["success"] == (rc == 0), "Inconsistent call report")
    require(report.get("server_ready") and report.get("dial_uri")
            and not report.get("interrupted") and not report.get("answerer_result_error")
            and capture.get("success") and capture.get("packets", 0) > 0
            and capture.get("truncated_packets") == 0
            and capture.get("tcpdump_kernel_dropped") == 0, "Invalid call evidence")
    require(not report.get("server", {}).get("forced")
            and not report.get("client", {}).get("forced")
            and report.get("caller_returncode") in (0, 1)
            and report.get("answerer_returncode") in (0, 1), "Process failure")
    if rc == 0:
        require(report.get("sip_audio_verified") is True
                and report.get("data_success") and report.get("hangup_confirmed")
                and report.get("answerer_byte_match"), "Incomplete strict success")
    return {"status": "PASS" if rc == 0 else "QUALIFICATION_FAILED", "cli_rc": rc,
            "caller_media": report.get("caller_sip_audio"), "answerer_media": peer.get("sip_audio"),
            "media_verified": report.get("sip_audio_verified"),
            "caller_connect": report.get("connect"), "answerer_connect": peer.get("connect"),
            "error": report.get("error"), "errors": {k: v for k, v in report.items() if k.endswith("_error")}}


def main():
    output = ROOT / "artifacts/g711-qualification"
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for caller, answerer, law, ptime, mode in CASES:
        case = f"{caller}--{answerer}--{mode}--{law}--{ptime or 'default'}"
        try:
            row = run(output / case, caller, answerer, law, ptime, mode)
        except Exception as exc:
            row = {"status": "INTEGRATION_OR_EVIDENCE_FAILURE", "error": str(exc)}
        row["case"] = case
        rows.append(row)
        print(json.dumps(row), flush=True)
        (output / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write("\n### G.711 and packetization\n\n| Case | Result |\n| --- | --- |\n")
            for row in rows:
                stream.write(f"| {row['case']} | {row['status']} |\n")
    return int(any(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
