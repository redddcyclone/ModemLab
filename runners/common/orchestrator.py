"""Supervise automated and manual modem calls."""

import argparse
import importlib
import json
import math
import os
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from configuration import ROOT, load_config, modem_config, dial_number, originator_kind
from lab_cli import new_bundle, archive_bundle, route_prefix
from live_log import LiveLog
from modem_profiles import resolve_modem
from roundtrip import parse_rate, parse_size
from call_series import repeat_calls
from call_summary import details, format_call, format_series, v92_evidence
from isdn_profiles import ISDN_PROFILES, add_option as add_isdn_option
from compression import add_compression_option
from bin_link import add_option as add_bin_link_option
import library_recovery
import library_options
import v92_profiles as v92p
import srtp_policy
from mnp10 import add_mnp10_option
from etc_profiles import add_etc_option
from error_control import (
    add_option, add_peer_option,
    select_policy, validate_server_policy,
    validate_peer, verify_call_policy,
)

READY = {
    "v90modem": "[OK] SIP and both PTYs ready",
    "binmodem": "[OK] SIP socket active",
    "dmodem": "[OK] PTY and SIP ready",
    "libv90modem": "Waiting on extension ",
}


# Allow natural hangup, diagnostics and bundle finalization
# before interrupting the surviving peer of a failed call.
FAILURE_CLEANUP_GRACE = 30


class Child:
    def __init__(self, directory, role, command, show, env_overrides=None):
        self.directory = directory / role
        self.directory.mkdir()
        self.log = directory / (role + "-console.log")
        self.stop_reason = None
        self.forced = False

        env = dict(
            os.environ,
            PYTHONUNBUFFERED="1",
            MODEMLAB_ARTIFACT_DIR=str(self.directory),
        )

        if env_overrides:
            env.update(env_overrides)

        with self.log.open("wb") as stream:
            self.process = subprocess.Popen(
                command,
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

        self.live = LiveLog(
            self.log, enabled=show
        )
        self.live.start()

    def ready(self, marker, timeout):
        deadline = time.monotonic() + timeout
        needle = marker.encode()
        tail = b""

        with self.log.open("rb") as stream:
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError(
                        "Server exited before readiness"
                    )

                chunk = stream.read(65536)

                if chunk:
                    data = tail + chunk

                    if needle in data:
                        return

                    tail = data[-len(needle):]

                else:
                    time.sleep(0.05)

        raise RuntimeError("Server startup timeout")

    def wait(self, timeout):
        try:
            self.process.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def stop(self, reason, grace=45):
        if self.process.poll() is not None:
            return

        self.stop_reason = reason

        try:
            self.process.send_signal(signal.SIGINT)
        except ProcessLookupError:
            return

        if self.wait(grace):
            return

        self.forced = True

        # Native modem/tcpdump processes may use
        # their own sessions. Collect descendants
        # before terminating their wrapper.
        try:
            rows = subprocess.check_output(
                ["ps", "-eo", "pid=,ppid="],
                text=True,
                timeout=5,
            ).splitlines()

            pairs = [
                tuple(map(int, row.split()))
                for row in rows
            ]

            parents = {self.process.pid}

            while True:
                expanded = parents | {
                    pid
                    for pid, ppid in pairs
                    if ppid in parents
                }

                if expanded == parents:
                    break

                parents = expanded

            for pid in parents - {self.process.pid}:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

        finally:
            try:
                os.killpg(
                    self.process.pid,
                    signal.SIGKILL,
                )
            except ProcessLookupError:
                pass

            self.process.wait(timeout=10)

    def report(self):
        self.live.stop()

        result = {
            "returncode": self.process.poll(),
            "stop_reason": self.stop_reason,
            "forced": self.forced,
        }

        if self.live.error:
            result["console_error"] = self.live.error

        try:
            entries = list(self.directory.iterdir())

            if (
                len(entries) != 1
                or entries[0].suffix != ".tgz"
            ):
                raise RuntimeError(
                    "Expected one archived child bundle"
                )

            archive = entries[0]

            with tarfile.open(archive, "r:gz") as stream:
                matches = [
                    member
                    for member in stream.getmembers()
                    if member.isfile()
                    and Path(member.name).name
                    == "result.json"
                ]

                if len(matches) != 1:
                    raise RuntimeError(
                        "Missing or ambiguous child result"
                    )

                with stream.extractfile(matches[0]) as source:
                    payload = json.load(source)
                if isinstance(payload, dict) and payload.get("server") in ("dmodem", "v90modem", "binmodem", "libv90modem"):
                    logs = [m for m in stream.getmembers() if m.isfile() and Path(m.name).name == "server.log"]
                    if len(logs) == 1:
                        with stream.extractfile(logs[0]) as source:
                            payload["v92_observed"] = v92_evidence(source, payload["server"])

            if not isinstance(payload, dict):
                raise ValueError("Invalid child result")

            result["bundle"] = str(
                archive.relative_to(self.directory.parent)
            )

            result["result"] = payload

        except Exception as exc:
            result["bundle_error"] = str(exc)

        return result


def evaluate(report, server_name, size):
    client = report.get("client", {})
    server = report.get("server", {})

    c = client.get("result", {})
    s = server.get("result", {})

    rt = c.get("roundtrip", {})

    report["client_success"] = bool(
        client.get("returncode") == 0
        and c.get("success")
        and c.get("hangup_confirmed")
        and rt.get("success")
        and rt.get("hash_match")
        and rt.get("verified_bytes") == size
    )

    report["server_byte_match"] = (
        s.get("rx_bytes") == s.get("tx_bytes") == size
    )

    controlled = (
        server_name == "dmodem"
        and s.get("expected_bytes") is None
        and server.get("stop_reason") == "client_completed"
        and server.get("returncode") == 1
        and s.get("interrupted")
        and not s.get("success")
        and report["client_success"]
    )

    report["controlled_server_stop"] = bool(controlled)

    report["server_success"] = bool(
        s.get("connected")
        and report["server_byte_match"]
        and (
            controlled
            or (
                server.get("returncode") == 0
                and s.get("success")
            )
        )
        and not any(
            key in s
            for key in (
                "error",
                "close_error",
                "runtime_cleanup_error",
            )
        )
    )

    if (
        server_name == "dmodem"
        and s.get("expected_bytes") is not None
    ):
        report["server_success"] = bool(
            report["server_success"]
            and s["expected_bytes"] == size
            and s.get("hangup_observed") is True
            and s.get("returncode") == 0
        )

    report["capture"] = s.get(
        "capture",
        {"status": "unavailable"},
    )

    report["success"] = bool(
        report["client_success"]
        and report["server_success"]
        and not report.get("interrupted")
        and not report.get("error")
        and not any(
            child.get("forced")
            or child.get("bundle_error")
            for child in (client, server)
        )
    )

    return report


def supervise(
    directory,
    server_name,
    size,
    server_cmd,
    client_cmd,
    startup,
    client_timeout,
    show=True,
):
    report = {
        "success": False,
        "server_ready": False,
    }

    server = None
    client = None

    started = time.monotonic()

    try:
        server = Child(
            directory, "server", server_cmd, show
        )

        server.ready(
            READY[server_name], startup
        )

        report["server_ready"] = True

        client = Child(
            directory, "client", client_cmd, show
        )

        deadline = (
            time.monotonic() + client_timeout
        )

        while client.process.poll() is None:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Client supervision timeout"
                )

            if server.process.poll() not in (None, 0):
                remaining = max(
                    0.0, deadline - time.monotonic()
                )

                completed = client.wait(min(2, remaining))

                if not completed:
                    print(
                        "[INFO] Server failed; requesting physical DTR hangup",
                        flush=True,
                    )

                    try:
                        client.process.send_signal(signal.SIGUSR1)
                        report["client_abort_requested"] = True
                    except ProcessLookupError:
                        pass

                    remaining = max(0.0, deadline - time.monotonic())
                    completed = client.wait(min(45, remaining))

                report["client_failure_grace_completed"] = completed

                raise RuntimeError(
                    "Server failed during client session"
                )

            time.sleep(0.05)

        if client.process.returncode != 0:
            grace = (
                1 if server_name == "dmodem"
                else FAILURE_CLEANUP_GRACE
            )

            print(
                "[INFO] Client failed; allowing server "
                "shutdown and archive finalization",
                flush=True,
            )

            report["server_failure_grace_completed"] = (
                server.wait(grace)
            )

            if not report["server_failure_grace_completed"]:
                server.stop("client_failed")

        elif server_name == "dmodem":
            grace = (
                FAILURE_CLEANUP_GRACE
                if "--expected-bytes" in server_cmd
                else 1
            )

            if not server.wait(grace):
                server.stop("client_completed")

        elif not server.wait(60):
            raise RuntimeError(
                "Server did not finish after hangup"
            )

    except KeyboardInterrupt:
        report["interrupted"] = True

    except Exception as exc:
        report["error"] = str(exc)

    finally:
        for role, child in (
            ("client", client),
            ("server", server),
        ):
            if child is None:
                continue

            try:
                child.stop("supervisor_cleanup")
            except Exception as exc:
                report["error"] = "Cleanup: " + str(exc)

            report[role] = child.report()

        report["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

    return evaluate(
        report, server_name, size
    )


def positive(value):
    value = float(value)

    if not math.isfinite(value) or value <= 0:
        raise ValueError(
            "Timeout must be finite and positive"
        )

    return value


def build_plan(config, args):
    if getattr(args, "library_option", []):
        raise ValueError("Native library options require a direct library software call")
    if getattr(args, "library_cleardown", False):
        raise ValueError("Native cleardown requires a direct library software call")
    if getattr(args, "library_recovery", "off") != "off":
        raise ValueError("Library recovery requires a direct software call")
    if getattr(args, "isdn_auto_rate", False):
        raise ValueError("Automatic V.110 rate detection requires direct software calls")
    if (getattr(args, "sip_red", 0) or getattr(args, "sip_jitter", None) is not None
            or getattr(args, "sip_l16", False)
            or getattr(args, "sip_law", None) is not None
            or getattr(args, "sip_ptime", None) is not None):
        raise ValueError("Explicit SIP media options require software calls")

    if getattr(args, "srtp", False):
        raise ValueError("SRTP requires direct software calls")

    if getattr(args, "v92_training", "auto") != "auto":
        raise ValueError("V.92 training requires direct software calls")

    if getattr(args, "etc", "off") != "off":
        raise ValueError("ETC requires direct software calls")

    if getattr(args, "mnp10", "off") != "off":
        raise ValueError("MNP10 requires direct software calls")

    if select_policy(config, getattr(args, "error_control", None)) == "mnp":
        raise ValueError(
            "Explicit MNP currently requires direct software calls"
        )

    if getattr(args, "bin_mnp_class", None) is not None:
        raise ValueError("--bin-mnp-class requires a software BinModem self-pair")

    if getattr(args, "compression", "auto") != "auto":
        raise ValueError(
            "Explicit compression currently requires "
            "a direct D-Modem software self-pair"
        )

    if args.mode in ISDN_PROFILES:
        raise ValueError(
            "CLEARMODE currently requires a D-Modem "
            "direct software self-pair"
        )

    policy = validate_server_policy(
        args.server,
        select_policy(
            config, getattr(args, "error_control", None)
        ),
        args.mode,
    )

    if getattr(args, "peer_raw", False):
        raise ValueError(
            "--peer-raw is only required for manual calls; "
            "automated calls configure the physical client"
        )

    if args.server not in READY:
        raise ValueError("Unknown echo server")

    sys.path.insert(
        0, str(ROOT / "runners/clients")
    )
    sys.path.insert(
        0, str(ROOT / "runners/servers")
    )

    from serial_modem import (
        build_initialization,
        validate_dial,
    )

    server = config["servers"][args.server]

    modes = importlib.import_module(
        args.server
    ).MODES

    if args.mode not in modes:
        raise ValueError(
            f"Unsupported {args.server} server mode: "
            f"{args.mode}"
        )

    raw_modem = dict(
        modem_config(config, args.modem)
    )

    if getattr(args, "online_diagnostics", False):
        raw_modem["online_diagnostics"] = True

    modem = resolve_modem(raw_modem)
    modem["error_control_policy"] = policy

    if not modem.get("serial"):
        raise ValueError(
            f"No serial device configured for {args.modem}"
        )

    client_qc = getattr(args, "client_v92_qc", "auto")
    if client_qc != "auto" and (args.mode != "v92" or args.client_mode not in ("auto", "v92")):
        raise ValueError("Physical Quick Connect controls require a V.92 call")
    modem["client_v92_qc"] = client_qc
    modem["no_factory_reset"] = getattr(args, "no_factory_reset", False)
    build_initialization(modem, args.client_mode)

    dial = validate_dial(
        dial_number(config, args.server, args.dial)
    )

    settings = config.get("testing", {})

    def setting(name, key, default):
        value = getattr(args, name)

        return (
            value
            if value is not None
            else settings.get(key, default)
        )

    size = parse_size(
        setting("size", "roundtrip_bytes", 65536)
    )

    rate = parse_rate(
        setting("rate", "roundtrip_rate_bps", 0)
    )

    handshake = positive(
        setting(
            "handshake_timeout",
            "handshake_timeout",
            90,
        )
    )

    timeout = positive(
        setting("timeout", "data_timeout", 3600)
    )

    startup = positive(args.startup_timeout)
    idle = positive(args.idle_timeout)

    if args.window <= 0:
        raise ValueError("Invalid transfer window")

    server_cmd = [
        sys.executable,
        str(
            ROOT / "runners/servers"
            / (args.server + ".py")
        ),
        args.mode,
        "--seconds",
        str(math.ceil(
            handshake + 120
            + (
                timeout + 120
                if args.server == "binmodem"
                else 0
            )
        )),
        "--hold",
        str(math.ceil(
            timeout + (
                120
                if args.server == "binmodem"
                else 30
            )
        )),
    ]

    pcm = v92p.pcm_offer(args.server, args.mode, getattr(args, "pcm_upstream", None))
    if (args.server, args.mode) == ("v90modem", "v92"):
        server_cmd.append("--pcm-upstream" if pcm else "--no-pcm-upstream")
    answer_training = v92p.answer_training(args.server, args.mode, getattr(args, "v92_answer_training", "auto"))
    if answer_training != "auto":
        server_cmd.extend(["--v92-answer-training", answer_training])

    if args.server == "binmodem":
        from binmodem_echo import binary_for
        from configuration import project_path

        binary_for(
            project_path(server["repository"])
        )

        server_cmd.append("--echo")

    if args.server == "dmodem":
        server_cmd.extend([
            "--expected-bytes", str(size),
        ])

    client_cmd = [
        sys.executable,
        str(ROOT / "runners/clients/serial_modem.py"),
        args.modem,
        args.server,
        "--mode",
        args.client_mode,
        "--dial",
        dial,
        "--size",
        str(size),
        "--rate",
        str(rate),
        "--handshake-timeout",
        str(handshake),
        "--timeout",
        str(timeout),
        "--idle-timeout",
        str(idle),
        "--window",
        str(args.window),
        "--seed",
        str(args.seed),
    ]

    if modem["no_factory_reset"]:
        client_cmd.append("--no-factory-reset")
    if client_qc != "auto":
        client_cmd.extend(["--client-v92-qc", client_qc])
    server_cmd.extend(["--error-control", policy])
    client_cmd.extend(["--error-control", policy])

    if args.server == "binmodem" and policy == "raw":
        server_cmd.append("--peer-raw")

    if modem.get("online_diagnostics"):
        client_cmd.append("--online-diagnostics")

    return {
        "modem": args.modem,
        "online_diagnostics": modem.get(
            "online_diagnostics", False
        ),
        "server_name": args.server,
        "server_mode": args.mode,
        "pcm_upstream_requested": pcm,
        "v92_answer_training": answer_training,
        "client_v92_qc": client_qc,
        "no_factory_reset": modem["no_factory_reset"],
        "client_mode": args.client_mode,
        "size": size,
        "rate_bps": rate,
        "dial": dial,
        "error_control_policy": policy,
        "error_control_enforced": False,
        "server_command": server_cmd,
        "client_command": client_cmd,
        "startup_timeout": startup,
        "client_timeout": handshake + timeout + 180,
    }



def build_manual_plan(config, args):
    if getattr(args, "library_option", []):
        raise ValueError("Native library options require a direct library software call")
    if getattr(args, "library_cleardown", False):
        raise ValueError("Native cleardown requires a direct library software call")
    if getattr(args, "library_recovery", "off") != "off":
        raise ValueError("Library recovery requires a direct software call")
    if getattr(args, "isdn_auto_rate", False):
        raise ValueError("Automatic V.110 rate detection requires direct software calls")
    if (getattr(args, "sip_red", 0) or getattr(args, "sip_jitter", None) is not None
            or getattr(args, "sip_l16", False)
            or getattr(args, "sip_law", None) is not None
            or getattr(args, "sip_ptime", None) is not None):
        raise ValueError("Explicit SIP media options require software calls")

    if getattr(args, "srtp", False):
        raise ValueError("SRTP requires direct software calls")

    if getattr(args, "v92_training", "auto") != "auto":
        raise ValueError("V.92 training requires direct software calls")

    if getattr(args, "etc", "off") != "off":
        raise ValueError("ETC requires direct software calls")

    if getattr(args, "mnp10", "off") != "off":
        raise ValueError("MNP10 requires direct software calls")

    if select_policy(config, getattr(args, "error_control", None)) == "mnp":
        raise ValueError(
            "Explicit MNP currently requires direct software calls"
        )

    if getattr(args, "bin_mnp_class", None) is not None:
        raise ValueError("--bin-mnp-class requires a software BinModem self-pair")

    if getattr(args, "compression", "auto") != "auto":
        raise ValueError(
            "Explicit compression currently requires "
            "a direct D-Modem software self-pair"
        )

    if args.mode in ISDN_PROFILES:
        raise ValueError(
            "ISDN profiles currently require a D-Modem "
            "direct software self-pair"
        )

    policy = validate_server_policy(
        args.server,
        select_policy(
            config, getattr(args, "error_control", None)
        ),
        args.mode,
    )

    peer_raw = getattr(args, "peer_raw", False)

    validate_peer(
        args.server, policy, peer_raw
    )

    if getattr(args, "online_diagnostics", False):
        raise ValueError(
            "Online diagnostics require an automated "
            "physical Agere client"
        )

    if args.server not in READY:
        raise ValueError("Unknown server")

    if args.repeat != 1:
        raise ValueError(
            "Automatic repetition requires "
            "an automated physical client"
        )

    if any(
        getattr(args, key) is not None
        for key in (
            "dial", "size", "rate",
            "handshake_timeout",
        )
    ):
        raise ValueError(
            "Physical client options are unavailable "
            "in manual mode; use --wait and --timeout"
        )

    if args.client_mode != "auto":
        raise ValueError(
            "Manual mode does not configure "
            "a physical modem"
        )

    if (
        args.window != 4096
        or args.seed != 2026
        or args.idle_timeout != 30
    ):
        raise ValueError(
            "Roundtrip options are unavailable "
            "in manual mode"
        )

    sys.path.insert(
        0, str(ROOT / "runners/servers")
    )

    modes = importlib.import_module(
        args.server
    ).MODES

    if args.mode not in modes:
        raise ValueError(
            f"Unsupported {args.server} server mode: "
            f"{args.mode}"
        )

    server = config["servers"][args.server]

    wait_default = (
        3700 if args.server == "binmodem"
        else 120
    )

    wait = positive(
        args.wait if args.wait is not None
        else wait_default
    )

    hold = positive(
        args.timeout if args.timeout is not None
        else config.get("testing", {}).get(
            "data_timeout", 3600
        )
    )

    startup = positive(args.startup_timeout)

    command = [
        sys.executable,
        str(
            ROOT / "runners/servers"
            / (args.server + ".py")
        ),
        args.mode,
        "--seconds", str(math.ceil(wait)),
        "--hold", str(math.ceil(hold)),
    ]

    if args.server == "binmodem":
        command.append("--echo")

    pcm = v92p.pcm_offer(args.server, args.mode, getattr(args, "pcm_upstream", None))
    if (args.server, args.mode) == ("v90modem", "v92"):
        command.append("--pcm-upstream" if pcm else "--no-pcm-upstream")
    answer_training = v92p.answer_training(args.server, args.mode, getattr(args, "v92_answer_training", "auto"))
    if answer_training != "auto":
        command.extend(["--v92-answer-training", answer_training])

    command.extend(["--error-control", policy])

    if peer_raw:
        command.append("--peer-raw")

    return {
        "kind": "manual",
        "peer_raw_confirmed": peer_raw,
        "server_name": args.server,
        "server_mode": args.mode,
        "pcm_upstream_requested": pcm,
        "v92_answer_training": answer_training,
        "extension": str(server["extension"]),
        "wait_seconds": wait,
        "hold_seconds": hold,
        "startup_timeout": startup,
        "manual_timeout": (
            math.ceil(wait)
            + math.ceil(hold)
            + 90
        ),
        "server_command": command,
        "roundtrip_verified": False,
        "error_control_policy": policy,
        "error_control_enforced": False,
    }


def supervise_manual(
    directory,
    plan,
    show=True,
):
    started = time.monotonic()

    report = {
        "kind": "manual",
        "success": False,
        "server_ready": False,
        "roundtrip_verified": False,
        "physical_client_opened": False,
    }

    server = None

    try:
        server = Child(
            directory,
            "server",
            plan["server_command"],
            show,
        )

        server.ready(
            READY[plan["server_name"]],
            plan["startup_timeout"],
        )

        report["server_ready"] = True

        if show:
            print(
                "\n===== MANUAL CALL READY =====",
                flush=True,
            )

            print(
                "Dial extension "
                + plan["extension"]
                + " from an external modem.",
                flush=True,
            )

            print(
                "[INFO] No automated physical client "
                "or verified roundtrip",
                flush=True,
            )

            print(
                "[INFO] Ctrl+C stops the server",
                flush=True,
            )

            if plan["server_name"] == "dmodem":
                print(
                    "[INFO] D-Modem manual echo does "
                    "not detect carrier loss; use "
                    "the hold limit or Ctrl+C",
                    flush=True,
                )

        deadline = (
            time.monotonic()
            + plan["manual_timeout"]
        )

        while server.process.poll() is None:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Manual supervision timeout"
                )

            time.sleep(0.05)

    except KeyboardInterrupt:
        report["interrupted"] = True

    except Exception as exc:
        report["error"] = str(exc)

    finally:
        if server is not None:
            try:
                server.stop(
                    "manual_interrupted"
                    if report.get("interrupted")
                    else "supervisor_cleanup"
                )

            except Exception as exc:
                report["error"] = (
                    "Cleanup: " + str(exc)
                )

            report["server"] = server.report()

        report["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

    child = report.get("server", {})
    native = child.get("result", {})

    report["connected"] = native.get("connected")

    report["capture"] = native.get(
        "capture", {"status": "unavailable"}
    )

    report["server_success"] = bool(
        child.get("returncode") == 0
        and native.get("success")
        and not native.get("interrupted")
        and not child.get("forced")
        and not child.get("bundle_error")
        and not any(
            key in native
            for key in (
                "error",
                "close_error",
                "runtime_cleanup_error",
            )
        )
        and native.get("connected")
    )

    report["success"] = bool(
        report["server_ready"]
        and report["server_success"]
        and not report.get("error")
        and not report.get("interrupted")
    )

    return report


def execute_one(config, plan, show_json=False):
    manual = plan.get("kind") == "manual"
    software = plan.get("kind") == "software"

    prefix = route_prefix(plan.get("modem", "manual" if manual else "unknown"),
                          plan.get("server_name"), plan.get("server_mode"))
    if plan.get("selftest"):
        prefix = "sip-call-selftest-" + prefix

    directory = new_bundle(config, prefix)

    (directory / "plan.json").write_text(
        json.dumps(plan, indent=2) + "\n"
    )

    if software:
        from software_call import supervise_software
        report = supervise_software(config, plan, directory, Child)

    elif manual:
        report = supervise_manual(
            directory, plan
        )

    else:
        print(
            "[INFO] Error-control policy: "
            + plan["error_control_policy"],
            flush=True,
        )

        report = supervise(
            directory,
            plan["server_name"],
            plan["size"],
            plan["server_command"],
            plan["client_command"],
            plan["startup_timeout"],
            plan["client_timeout"],
        )

        report["kind"] = "automatic"

    verify_call_policy(report, plan)

    if software and report.get("success"):
        from call_evidence import pass_errors
        missing = pass_errors(report, plan)
        if missing:
            report["success"] = False
            report["positive_evidence_error"] = missing

    if plan.get("server_mode") == "v92":
        # Preserve available markers even if the answerer could not archive.
        if not report.get("server", {}).get("result", {}).get("v92_observed"):
            try:
                with (directory / "server-console.log").open("rb") as source:
                    report.setdefault("server", {})["v92_observed"] = v92_evidence(source, plan["server_name"])
            except OSError:
                pass
        if software:
            try:
                with (directory / "caller.log").open("rb") as source:
                    report["caller_v92_observed"] = v92_evidence(source, plan["modem"], "caller")
            except OSError:
                pass
    report["plan"] = plan
    report["display"] = details(report, plan)

    (directory / "result.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )

    if show_json:
        print("\n===== CALL RESULT =====", flush=True)
        print(json.dumps(report, indent=2), flush=True)

    if any(
        report.get(role, {}).get("forced")
        for role in ("client", "server")
    ):
        print(
            "[ERROR] Forced teardown; "
            f"sources retained: {directory}",
            flush=True,
        )

        print(format_call(report['display'], False, directory), flush=True)
        return report, False, directory

    status = archive_bundle(directory)

    archive = Path(str(directory) + ".tgz")

    archived = bool(
        status == 0 and archive.is_file()
    )

    if not archived:
        print(
            "[ERROR] Call archive unavailable",
            flush=True,
        )

    location = (
        archive if archive.is_file()
        else directory
    )

    print(format_call(report['display'], archived, location), flush=True)
    return report, archived, location


def execute_series(config, plan, count, delay, show_json=False):
    directory = new_bundle(
        config, "series-" + route_prefix(plan.get("modem", "manual"),
                                          plan.get("server_name"), plan.get("server_mode"))
    )

    series_plan = {
        "repeat": count,
        "delay_seconds": delay,
        "call": plan,
    }

    (directory / "plan.json").write_text(
        json.dumps(series_plan, indent=2) + "\n"
    )

    def execute(index):
        attempt_plan = dict(
            plan,
            series_id=directory.name,
            series_attempt=index,
            series_total=count,
        )

        if index > 1 and plan.get("preserve_training"):
            attempt_plan["client_command"] = list(plan["client_command"]) + ["--no-factory-reset"]
            attempt_plan["no_factory_reset"] = True
        return execute_one(
            config, attempt_plan, show_json=show_json
        )

    summary = repeat_calls(
        count,
        delay,
        execute,
        notify=lambda message: print(
            message, flush=True
        ),
    )

    summary["plan"] = series_plan

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )

    if show_json:
        print("\n===== CALL SERIES RESULT =====", flush=True)
        print(json.dumps(summary, indent=2), flush=True)

    status = archive_bundle(directory)

    archive = Path(str(directory) + ".tgz")
    archived = status == 0 and archive.is_file()
    print(format_series(summary, archived, archive if archive.is_file() else directory), flush=True)

    return (
        0
        if (
            summary["success"]
            and status == 0
            and archive.is_file()
        )
        else 1
    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "modem",
        help="Physical modem, software backend or manual",
    )

    parser.add_argument("server")

    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Number of independent automated calls",
    )

    parser.add_argument(
        "--delay",
        type=float,
        default=5,
        help="Delay between automated calls in seconds",
    )

    parser.add_argument(
        "--wait",
        type=float,
        help="Manual server wait/runtime in seconds",
    )

    parser.add_argument(
        "--mode",
        default="v90",
        help="Server modulation",
    )

    parser.add_argument(
        "--client-mode",
        default="auto",
        help="Physical AT profile mode",
    )

    parser.add_argument(
        "--online-diagnostics",
        action="store_true",
        help="Collect physical Agere ATI11 before hangup",
    )

    parser.add_argument("--dial")
    parser.add_argument("--size", type=parse_size)
    parser.add_argument("--rate", type=parse_rate)
    parser.add_argument("--timeout", type=float)

    parser.add_argument(
        "--handshake-timeout",
        type=float,
    )

    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=60,
    )

    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=30,
    )

    parser.add_argument(
        "--window",
        type=int,
        default=4096,
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=2026,
    )

    add_option(parser)
    add_compression_option(parser)
    add_bin_link_option(parser)
    library_options.add_option(parser)
    library_recovery.add_option(parser)
    library_recovery.add_cleardown_option(parser)
    add_mnp10_option(parser)
    add_etc_option(parser)
    v92p.add_option(parser)
    srtp_policy.add_option(parser)
    add_isdn_option(parser)
    add_peer_option(parser)

    v92p.add_pcm_option(parser)
    v92p.add_answer_option(parser)
    v92p.add_client_options(parser)
    parser.add_argument("--preserve-training", action="store_true",
                        help="Factory reset the first physical call only; preserve settings for subsequent attempts")
    parser.add_argument("--json", action="store_true", help="Also print the full JSON report")
    args = parser.parse_args()

    try:
        if args.repeat < 1:
            raise ValueError(
                "Repeat count must be positive"
            )

        if (
            not math.isfinite(args.delay)
            or args.delay < 0
        ):
            raise ValueError(
                "Delay must be finite and non-negative"
            )

        config = load_config()

        kind = originator_kind(config, args.modem)
        v92p.pcm_offer(args.server, args.mode, args.pcm_upstream)
        v92p.answer_training(args.server, args.mode, args.v92_answer_training)
        if kind in ("manual", "software") and (args.no_factory_reset or args.preserve_training or args.client_v92_qc != "auto"):
            raise ValueError("Physical client controls require a physical caller")
        if args.preserve_training and (args.repeat < 2 or args.no_factory_reset):
            raise ValueError("--preserve-training requires --repeat >= 2 and cannot be combined with --no-factory-reset")
        if kind == "software" and args.v92_answer_training != "auto":
            raise ValueError("Use --v92-training for D-Modem software self-pairs")

        if kind == "manual":
            plan = build_manual_plan(config, args)

        elif kind == "software":
            from software_call import build_software_plan
            plan = build_software_plan(config, args)

        else:
            if args.wait is not None:
                raise ValueError(
                    "--wait is a manual-mode option"
                )

            plan = build_plan(config, args)

        plan["preserve_training"] = args.preserve_training
        if args.repeat > 1:
            return execute_series(
                config,
                plan,
                args.repeat,
                args.delay,
                show_json=args.json,
            )

        report, archived, location = execute_one(
            config, plan, show_json=args.json
        )

        return (
            0
            if report["success"] and archived
            else 1
        )

    except KeyboardInterrupt:
        print(
            "\n[INFO] Interrupted",
            flush=True,
        )

        return 1

    except Exception as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
