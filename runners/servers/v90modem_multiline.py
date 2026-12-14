"""Run the upstream process-isolated v90modem line supervisor with external DTEs."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from live_log import LiveLog, live_log_enabled
from packet_capture import PacketCapture
import native_controls
import sip_audio
import v92_profiles
from v90modem import native_mode, MODES
import v90_bearer


def run(args):
    config = load_config()
    server = config["servers"]["v90modem"]
    binary = project_path(server["repository"]) / "sip_v90_modem"
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError("Run ./lab build v90modem first")
    if not 2 <= args.lines <= 128 or args.seconds < 0 or not 1 <= args.rings <= 255:
        raise ValueError("Require 2..128 lines, nonnegative runtime and 1..255 rings")
    sip = args.sip_port if args.sip_port is not None else int(server["sip_port"])
    rtp = args.rtp_port if args.rtp_port is not None else int(server.get("rtp_port") or 20000)
    sip_ports = set(range(sip, sip + args.lines))
    media_ports = {rtp + 100 * i + j for i in range(args.lines) for j in (0, 1)}
    if (min(sip_ports | media_ports) < 1 or max(sip_ports | media_ports) > 65535
            or rtp % 2 or sip_ports & media_ports):
        raise ValueError("Invalid or overlapping SIP/RTP port pools")
    audio = sip_audio.settings(args, "v90modem", "v90modem")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ME_", "VPCM_", "V90_", "V92_"))}
    pcm = v92_profiles.pcm_offer("v90modem", args.mode, args.pcm_upstream)
    if pcm:
        env.update(ME_V90_ROLE="digital", ME_V92_PCM_UPSTREAM="1")
    dsp = native_controls.dsp_environment(args.answer_dsp, "v90modem")
    env.update(dsp)
    extra = sip_audio.v90_options(audio, args.mode, env)
    directory = new_bundle(config, f"v90modem-multiline-{args.mode}")
    if config.get("capture", {}).get("audio", True):
        env["VPCM_G711_TAP_DIR"] = str(directory / "media")
    env["ME_DUMP_DIR"] = str(directory / "dsp")
    command = [
        str(binary), "--lines", str(args.lines), "--username", "v90modem",
        "--bind-addr", str(server.get("listen_address", "127.0.0.1")),
        "--local-port", str(sip), "--rtp-port", str(rtp),
        "--control-link", str(directory / "control.pty"),
        "--data-link", str(directory / "data.pty"),
        "--mode", native_mode(args.mode), "--auto-answer", str(args.rings),
        "--verbose", *extra,
    ]
    if args.recycle:
        command.append("--recycle")
    result = {
        "server": "v90modem", "mode_requested": args.mode, "lines": args.lines,
        "sip_audio_requested": audio, "native_dsp_overrides": dsp,
        "pcm_upstream_requested": pcm, "recycle": args.recycle,
        "end_reason": "error", "success": False,
    }
    (directory / "command.json").write_text(json.dumps(command, indent=2) + "\n")
    print("Native multiline service; attach external DTE applications to these ports:")
    for i in range(args.lines):
        print(f"Line {i}: SIP {sip+i}, RTP {rtp+100*i}, control {directory}/control.pty.{i}, DATA {directory}/data.pty.{i}")
    print("Route calls to these ports in your PBX. No automatic echo or PPP; Ctrl+C stops the pool.", flush=True)
    capture = PacketCapture(config, directory, server="v90modem")
    live = LiveLog(directory / "server.log", enabled=live_log_enabled())
    process = None
    started = time.monotonic()
    try:
        capture.start()
        live.start()
        with (directory / "server.log").open("wb") as log:
            process = subprocess.Popen(command, cwd=directory, env=env, stdout=log,
                                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                       start_new_session=True)
            try:
                process.wait(timeout=args.seconds or None)
                result["end_reason"] = "native_exit"
            except subprocess.TimeoutExpired:
                result["end_reason"] = "duration"
            except KeyboardInterrupt:
                result["end_reason"] = "operator_stop"
    except Exception as exc:
        result["error"] = str(exc)
    finally:
        if process is not None:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    result["forced_cleanup"] = True
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            result["returncode"] = process.returncode
            result["success"] = (not result.get("forced_cleanup") and not result.get("error")
                and process.returncode in (0, -signal.SIGTERM)
                and result["end_reason"] != "error")
        live.stop()
        result["capture"] = capture.stop()
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        for p in directory.iterdir():
            if p.name.startswith(("control.pty.", "data.pty.")) and p.is_symlink():
                p.unlink()
        (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2), flush=True)
    archived = archive_bundle(directory)
    return 0 if result["success"] and archived == 0 else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lines", type=int, default=2)
    parser.add_argument("--mode", choices=tuple(m for m in MODES if m not in v90_bearer.PROFILES), default="v90")
    parser.add_argument("--sip-port", type=int)
    parser.add_argument("--rtp-port", type=int)
    parser.add_argument("--rings", type=int, default=1)
    parser.add_argument("--seconds", type=int, default=0, help="0: until stopped")
    parser.add_argument("--recycle", action="store_true", help="Native worker recycling; reopen each DTE after call")
    sip_audio.add_option(parser)
    native_controls.add_answer_dsp(parser)
    v92_profiles.add_pcm_option(parser)
    try:
        return run(parser.parse_args())
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
