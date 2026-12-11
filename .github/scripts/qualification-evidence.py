"""CI evidence gate: separate test execution from modem qualification.

Never change the result.json success flag or the CLI's strict exit status.
Only documented, revision-specific outcomes are non-blocking.
"""
import argparse
import json
import tarfile
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runners/common'))
from call_evidence import pass_errors

DMODEM_PIN = "eca65efb557680bd723bb46d3124465fc7dd9d9b"
KNOWN_PROFILES = {
    "dmodem-v34": ("v34", "lapm"),
    "dmodem-clear": ("clear", "lapm"),
    "dmodem-clear-raw": ("clear", "raw"),
    "dmodem-v92": ("v92", "auto"),
}


def require(value, message):
    if not value:
        raise RuntimeError(message)


def classify(report, rc, name, caller, answerer, mode, size):
    require(type(report.get("success")) is bool, "Missing boolean success")
    require(report.get("kind") == "software", "Wrong report kind")
    require(report.get("caller") == caller and report.get("answerer") == answerer,
            "Wrong backend pair")
    require(report.get("mode_requested") == mode, "Wrong requested mode")
    require(report.get("requested_bytes") == size, "Wrong payload size")
    require(rc in (0, 1), "Unexpected process status")
    require(report["success"] == (rc == 0), "CLI/report status mismatch")
    require(report.get("server_ready") is True and report.get("dial_uri"),
            "Call did not reach dialing")
    require(not report.get("interrupted"), "Interrupted call")
    require(report.get("caller_returncode") == 0, "Caller process failed")
    require(report.get("answerer_returncode") in (0, 1), "Answerer process failed")
    require(not report.get("answerer_forced") and
            not report.get("server", {}).get("forced") and
            not report.get("client", {}).get("forced"), "Forced teardown")
    remote = report.get("answerer_result")
    require(isinstance(remote, dict), "Missing answerer report")
    require(not report.get("answerer_result_error"), "Invalid answerer report")
    capture = report.get("capture", {})
    require(capture.get("success") is True and capture.get("packets", 0) > 0
            and capture.get("truncated_packets") == 0
            and capture.get("tcpdump_kernel_dropped") == 0,
            "Missing or incomplete capture")
    if report["success"]:
        require(report.get("data_success") is True and
                report.get("hangup_confirmed") is True and
                report.get("answerer_byte_match") is True, "Incomplete pass evidence")
        require(not pass_errors(report, report.get("plan", {})), "Missing positive payload or control evidence")
        return "PASS"

    # Only the failures reproduced by the same-host old/new comparison
    # are recognized here. Unknown failures still fail the evidence gate.
    require(caller == answerer == "dmodem" and
            remote.get("revision") == DMODEM_PIN and
            KNOWN_PROFILES.get(name) == (mode, report.get("error_control_requested")),
            "Unclassified qualification failure")
    error_keys = {k for k in report if k == "error" or k.endswith("_error")}
    if mode in ("v34", "clear"):
        require(error_keys == {"error"} and report.get("error") == "NO CARRIER"
                and report.get("connected") is False
                and remote.get("error") == "NO CARRIER",
                "Unclassified no-carrier failure")
        return "KNOWN_INCOMPATIBILITY_NO_CARRIER"
    require(error_keys == {"v92_training_error"} and
            report.get("v92_training_requested") == "quick" and
            report.get("v92_training_verified") is False and
            report.get("connect") == "CONNECT 1200" and
            remote.get("connect") == "CONNECT 1200" and
            report.get("data_success") is True and
            report.get("hangup_confirmed") is True and
            report.get("answerer_byte_match") is True and
            report.get("roundtrip", {}).get("verified_bytes") == size and
            report.get("roundtrip", {}).get("hash_match") is True,
            "Unclassified V.92 failure")
    return "KNOWN_INCOMPATIBILITY_FALLBACK"


def read_report(directory):
    archives = sorted(directory.glob("software-call-*.tgz"))
    require(len(archives) == 1, "Expected exactly one completed call archive")
    archive = archives[0]
    require(not archive.with_suffix("").exists(), "Unarchived source remains")
    with tarfile.open(archive, "r:gz") as tar:
        root = archive.name[:-4]
        members = {m.name: m for m in tar.getmembers() if m.isfile()}
        required = ["result.json", "plan.json", "caller.log"]
        for name in required:
            require(root + "/" + name in members, "Missing archived " + name)
        result = json.load(tar.extractfile(members[root + "/result.json"]))
        plan = json.load(tar.extractfile(members[root + "/plan.json"]))
        require(result.get("plan") == plan, "Plan/report mismatch")
        nested = [m for name, m in members.items()
                  if name.startswith(root + "/server/") and name.endswith(".tgz")]
        require(len(nested) == 1, "Missing answerer archive")
        import io
        with tarfile.open(fileobj=io.BytesIO(tar.extractfile(nested[0]).read()), mode="r:gz") as peer:
            peer_files = [m for m in peer.getmembers() if m.isfile()]
            logs = [m for m in peer_files if PurePosixPath(m.name).name == "server.log"]
            require(len(logs) == 1 and logs[0].size > 0, "Missing answerer log")
        require(members[root + "/caller.log"].size > 0, "Empty caller log")
    return result


def selftest():
    base = {"kind": "software", "caller": "dmodem", "answerer": "dmodem",
            "mode_requested": "v34", "requested_bytes": 16384,
            "success": False, "server_ready": True, "dial_uri": "sip:test@127.0.0.1",
            "caller_returncode": 0, "answerer_returncode": 1,
            "connected": False, "error": "NO CARRIER",
            "error_control_requested": "lapm",
            "answerer_result": {"revision": DMODEM_PIN, "error": "NO CARRIER"},
            "capture": {"success": True, "packets": 100,
                        "truncated_packets": 0, "tcpdump_kernel_dropped": 0}}
    def check(r, rc=1, name="dmodem-v34", mode="v34"):
        return classify(r, rc, name, "dmodem", "dmodem", mode, 16384)
    require(check(base) == "KNOWN_INCOMPATIBILITY_NO_CARRIER", "Known failure")
    for change in (
        {"server_ready": False}, {"error": "Adapter startup failed"},
        {"caller_returncode": -11}, {"answerer_forced": True},
        {"answerer_result_error": "Missing report"},
        {"answerer_result": {"revision": "other", "error": "NO CARRIER"}},
        {"capture": {"success": False}}, {"success": True},
        {"error_control_requested": "raw"},
    ):
        try:
            check(dict(base, **change))
        except RuntimeError:
            continue
        raise RuntimeError("Accepted invalid evidence: " + repr(change))
    qc = dict(base, mode_requested="v92", error_control_requested="auto",
              connected=True, connect="CONNECT 1200", data_success=True,
              hangup_confirmed=True, answerer_byte_match=True,
              v92_training_requested="quick", v92_training_verified=False,
              v92_training_error="Missing bilateral V.92 training evidence",
              answerer_result={"revision": DMODEM_PIN, "connect": "CONNECT 1200"},
              roundtrip={"verified_bytes": 16384, "hash_match": True})
    del qc["error"]
    require(check(qc, name="dmodem-v92", mode="v92") ==
            "KNOWN_INCOMPATIBILITY_FALLBACK", "Known fallback")
    passed = dict(base, success=True, data_success=True,
                  hangup_confirmed=True, answerer_byte_match=True, answerer_returncode=0)
    del passed["error"]
    passed.update(connected=True, error_control_verified=True,
                  plan={"size":16384,"error_control_policy":"lapm"},
                  answerer_result={"success":True,"rx_bytes":16384,"tx_bytes":16384},
                  roundtrip={"status":"ok","success":True,"hash_match":True,
                             "requested_bytes":16384,"sent_bytes":16384,"received_bytes":16384,
                             "verified_bytes":16384,"sent_sha256":"a"*64,"received_sha256":"a"*64})
    require(check(passed, rc=0) == "PASS", "Strict pass")
    for bad in (dict(passed, error_control_verified=False),
                dict(passed, roundtrip=dict(passed["roundtrip"], received_sha256="b"*64))):
        try:
            check(bad, rc=0)
        except RuntimeError:
            continue
        raise RuntimeError("Accepted invalid positive proof")
    print("Evidence gate selftests passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("case", nargs="*")
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return
    require(len(args.case) == 7, "Expected directory rc name caller answerer mode size")
    directory, rc, name, caller, answerer, mode, size = args.case
    print(classify(read_report(Path(directory)), int(rc), name, caller, answerer, mode, int(size)))


if __name__ == "__main__":
    main()
