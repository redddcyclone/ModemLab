# SPDX-License-Identifier: MIT
"""Live SIP protocol qualification using native reference peers."""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from qualification import install_cancel_handler


PROFILES = {
    "v150": ("v150_test.py", ()),
    "srtp": ("clearmode_test.py", ("--srtp",)),
    "v152-red": ("clearmode_test.py", ("--red",)),
    "v152-ptime10": ("clearmode_test.py", ("--ptime10",)),
    "l16": ("l16_test.py", ()),
    "sip-tcp": ("sip_tcp_test.py", ()),
    "t38-transport": ("t38_transport_test.py", ()),
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence(profile, output):
    lines = output.splitlines()
    outgoing = [line for line in lines if line.startswith("out: ")]
    incoming = [line for line in lines if line.startswith("in: ")]

    if profile == "t38-transport":
        descriptions = {
            "tcp-in": "our TCP offer taken",
            "rtp-in": "our RTP offer taken",
            "tcp-out": "dmodemd's TCP offer",
            "rtp-out": "dmodemd's RTP offer",
        }
        counts = {}
        for name, description in descriptions.items():
            rows = [line for line in lines if line.startswith(name + ": ")]
            if len(rows) == 1 and description in rows[0]:
                match = re.search(r"; the DTE's frame over it to us \((\d+) packets\), ours to the DTE$", rows[0])
                if match:
                    counts[name] = int(match[1])
        refused = lines.count("tcp-v0: TCP of version 0 refused (488)") == 1
        valid = (set(counts) == set(descriptions) and all(n > 0 for n in counts.values())
                 and refused and lines.count("PASS") == 1
                 and not any(line.startswith("FAIL:") for line in lines))
        return {"bidirectional_frames": counts, "version_zero_refused": refused, "verified": valid}

    if profile == "sip-tcp":
        matches = re.findall(
            r"^sip_tcp_test: an INVITE of (\d+) octets over TCP; over UDP when TCP is refused$",
            output, re.M,
        )
        valid = len(matches) == 1 and int(matches[0]) > 1300
        return {"invite_bytes": int(matches[0]) if len(matches) == 1 else None,
                "tcp_invite_and_udp_fallback_verified": valid,
                "verified": valid}

    if profile == "l16":
        packets = re.findall(r"^out: L16 offered first, (\d+) packets of 320 octets$", output, re.M)
        tones = re.findall(r"^in: answered in L16, its answer tone at (\d+) Hz$", output, re.M)
        valid = (lines.count("PASS") == 1
                 and not any(line.startswith("FAIL:") for line in lines)
                 and len(packets) == len(tones) == 1
                 and int(packets[0]) >= 20 and 1900 <= int(tones[0]) <= 2300)
        return {"outgoing_packets": int(packets[0]) if len(packets) == 1 else None,
                "incoming_tone_hz": int(tones[0]) if len(tones) == 1 else None,
                "verified": valid}

    marker = {
        "v150": "modem relay",
        "srtp": "over SRTP",
        "v152-red": "over a lossy trunk with redundancy",
        "v152-ptime10": "in packets of 10 ms",
    }[profile]

    rate = 33600 if profile == "v150" else 64000

    valid = (
        lines.count("PASS") == 1
        and not any(line.startswith("FAIL:") for line in lines)
        and len(outgoing) == len(incoming) == 1
        and all(
            marker in line
            and f"CONNECT {rate}" in line
            and "data both ways" in line
            for line in outgoing + incoming
        )
    )

    result = {
        "outgoing": outgoing,
        "incoming": incoming,
        "carrier_bps": rate,
        "reference_peer_pass": valid,
    }

    if profile == "v150":
        cleared = any("cleared down" in line for line in outgoing)
        result["remote_cleardown_verified"] = cleared
        valid = valid and cleared

    elif profile == "v152-red":
        counters = re.findall(
            r"audio: (\d+) ms lost \(played as silence\), "
            r"(\d+) packets recovered from redundancy, "
            r"(\d+) sent with it",
            "\n".join(outgoing + incoming),
        )

        result["redundancy"] = [
            {
                "lost_ms": int(lost),
                "recovered_packets": int(recovered),
                "redundant_packets_sent": int(sent),
            }
            for lost, recovered, sent in counters
        ]

        valid = valid and len(counters) == 2 and all(
            int(lost) == 0 and int(recovered) > 0 and int(sent) > 0
            for lost, recovered, sent in counters
        )

    result["verified"] = bool(valid)
    return result


def stop_group(process):
    if process is None:
        return False

    forced = process.poll() is None

    try:
        os.killpg(process.pid, signal.SIGKILL)
        forced = True
    except ProcessLookupError:
        pass

    process.wait()
    return forced


def run_profile(config, repository, binary, profile, directory):
    directory.mkdir()

    filename, options = PROFILES[profile]
    script = repository / "frontend/dmodemd/test" / filename

    command = [
        sys.executable, "-u", str(script),
        str(binary), *options,
    ]

    result = {
        "profile": profile,
        "command": command,
        "reference_peer_sha256": sha256(script),
        "success": False,
    }

    capture = PacketCapture(
        config, directory, loopback=True, include_tcp=(profile in ("sip-tcp", "t38-transport"))
    )

    process = None
    work = Path(tempfile.mkdtemp(
        prefix="modemlab-protocol-", dir="/tmp"
    ))

    try:
        # The native peer drops dmodemd to uid/gid 65534
        # when the test itself is running as root.
        if os.geteuid() == 0:
            os.chown(work, 65534, 65534)

        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("SIP_", "DSP_", "DMODEM_")) and key != "CASES"
        }

        env.update({
            "TMPDIR": str(work),
            "DMODEM_NVRAM": "none",
            "DMODEMD_DEBUG": "1",
            "PYTHONUNBUFFERED": "1",
        })

        if profile == "srtp" and capture.enabled():
            print("[WARNING] SRTP capture may contain SDES media keys; keep private.", flush=True)
        capture.start()

        with (directory / "reference-peer.log").open("wb") as log:
            process = subprocess.Popen(
                command,
                cwd=work,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
            )

            result["returncode"] = process.wait(timeout=150)

    except KeyboardInterrupt:
        result["interrupted"] = True

    except Exception as exc:
        result["error"] = str(exc)

    finally:
        result["forced_cleanup"] = stop_group(process)
        result["capture"] = capture.stop()

        try:
            for item in work.glob("*.log"):
                if item.is_file() and not item.is_symlink():
                    shutil.copy2(item, directory / item.name)

            shutil.rmtree(work)

        except Exception as exc:
            result["cleanup_error"] = str(exc)
            result["runtime_directory"] = str(work)

    log = directory / "reference-peer.log"

    output = (
        log.read_text(errors="replace")
        if log.exists() else ""
    )

    print(output, flush=True)

    result["evidence"] = evidence(profile, output)

    result["success"] = bool(
        result.get("returncode") == 0
        and result["evidence"]["verified"]
        and not result["forced_cleanup"]
        and not result.get("error")
        and not result.get("cleanup_error")
        and not result.get("interrupted")
    )

    (directory / "result.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )

    return result


def selftest():
    v150 = (
        "out: modem relay as the caller, CONNECT 33600, "
        "data both ways, cleared down\n"
        "in: modem relay as the answerer, ANSam sent, "
        "CONNECT 33600, data both ways\nPASS\n"
    )

    red = (
        "out: CONNECT 64000 in CLEARMODE over a lossy "
        "trunk with redundancy, data both ways; "
        "audio: 0 ms lost (played as silence), "
        "8 packets recovered from redundancy, 21 sent with it\n"
        "in: answered in CLEARMODE over a lossy trunk "
        "with redundancy, CONNECT 64000, data both ways; "
        "audio: 0 ms lost (played as silence), "
        "7 packets recovered from redundancy, 19 sent with it\nPASS\n"
    )

    ptime = (
        "out: CONNECT 64000 in CLEARMODE in packets of "
        "10 ms, data both ways\n"
        "in: answered in CLEARMODE in packets of "
        "10 ms, CONNECT 64000, data both ways\nPASS\n"
    )

    srtp = (
        "out: CONNECT 64000 in CLEARMODE over SRTP, data both ways\n"
        "in: answered in CLEARMODE over SRTP, CONNECT 64000, data both ways\nPASS\n"
    )
    l16 = ("out: L16 offered first, 99 packets of 320 octets\n"
           "in: answered in L16, its answer tone at 2100 Hz\nPASS\n")
    tcp = "sip_tcp_test: an INVITE of 1500 octets over TCP; over UDP when TCP is refused\n"
    fax = "\n".join(name + ": " + desc + "; the DTE's frame over it to us (3 packets), ours to the DTE"
                    for name, desc in (("tcp-in", "our TCP offer taken"), ("rtp-in", "our RTP offer taken"),
                                       ("tcp-out", "dmodemd's TCP offer"), ("rtp-out", "dmodemd's RTP offer")))
    fax += "\ntcp-v0: TCP of version 0 refused (488)\nPASS\n"
    checks = (
        evidence("t38-transport", fax)["verified"],
        not evidence("t38-transport", fax.replace("3 packets", "0 packets"))["verified"],
        not evidence("t38-transport", fax.replace("488", "200"))["verified"],
        not evidence("t38-transport", fax.replace("rtp-out:", "other:"))["verified"],
        evidence("l16", l16)["verified"],
        not evidence("l16", l16.replace("320 octets", "160 octets"))["verified"],
        not evidence("l16", l16.replace("2100 Hz", "1000 Hz"))["verified"],
        not evidence("l16", l16.replace("PASS", "FAIL"))["verified"],
        evidence("sip-tcp", tcp)["verified"],
        not evidence("sip-tcp", tcp.replace("1500", "1300"))["verified"],
        not evidence("sip-tcp", tcp.replace("over UDP", "over TCP"))["verified"],
        evidence("srtp", srtp)["verified"],
        not evidence("srtp", srtp.replace("over SRTP", "over RTP", 1))["verified"],
        not evidence("srtp", "SKIP: no SRTP in this build\n")["verified"],
        evidence("v150", v150)["verified"],
        not evidence("v150", v150.replace("cleared down", ""))["verified"],
        not evidence("v150", "PASS\n")["verified"],
        evidence("v152-red", red)["verified"],
        not evidence("v152-red", red.replace("8 packets", "0 packets"))["verified"],
        not evidence("v152-red", red.replace("0 ms lost", "20 ms lost"))["verified"],
        evidence("v152-ptime10", ptime)["verified"],
        not evidence("v152-ptime10", ptime.replace("10 ms", "20 ms"))["verified"],
    )

    for index, passed in enumerate(checks, 1):
        print("[PASS]" if passed else "[FAIL]", index)

    print(f"Passed: {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "profile", choices=(*PROFILES, "all", "selftest")
    )
    args = parser.parse_args()

    if args.profile == "selftest":
        return selftest()

    install_cancel_handler()
    config = load_config()
    repository = project_path(
        config["servers"]["dmodem"]["repository"]
    )

    binary = repository / "build/dmodemd/dmodemd"

    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError("Existing D-Modem binary required")

    directory = new_bundle(config, "protocol").resolve()

    report = {
        "kind": "reference-peer-protocol",
        "revision": subprocess.check_output(
            ["git", "-C", str(repository), "rev-parse", "HEAD"],
            text=True,
        ).strip(),
        "production_before": sha256(binary),
        "profiles": {},
        "success": False,
    }

    profiles = (
        tuple(PROFILES) if args.profile == "all"
        else (args.profile,)
    )

    for profile in profiles:
        print(f"\n===== {profile.upper()} =====", flush=True)

        try:
            result = run_profile(
                config, repository, binary,
                profile, directory / profile,
            )
        except Exception as exc:
            result = {"success": False, "error": str(exc)}

        report["profiles"][profile] = result

        if result.get("interrupted"):
            break

    report["production_unchanged"] = (
        sha256(binary) == report["production_before"]
    )

    report["success"] = bool(
        report["production_unchanged"]
        and len(report["profiles"]) == len(profiles)
        and all(x["success"] for x in report["profiles"].values())
    )

    (directory / "result.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )

    print(json.dumps(report, indent=2), flush=True)

    archived = archive_bundle(directory)

    return 0 if archived == 0 and report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
