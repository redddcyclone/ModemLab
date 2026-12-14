"""Headless BinModem SIP runner."""

import argparse
import errno
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "common"),
)

import sip_audio
import bin_link
from compression import add_compression_option
from configuration import ROOT, load_config, project_path
from lab_cli import new_bundle, archive_bundle
import ppp_server
import dte_service
import v92_profiles as v92p
import native_controls
from packet_capture import PacketCapture
from live_log import live_log_enabled
from binmodem_echo import binary_for, read_native
from error_control import (
    add_option, add_peer_option, select_policy,
    policy_fields, observe, binmodem_protocol,
    validate_server_policy, validate_peer,
)


MODES = {
    "v90": "V90",
    "v91": "V91",
    "v92": "V92",
    "x2": "X2",
    "k56": "K56",
    "v34": "V34",
    "v32": "V32",
    "v32bis": "V32B",
    "v32terbo": "V32T",
    "v22bis": "V22B",
    "v22-1200": "V22B,0,1200,1200",
    "v21": "V21",
    "b103": "B103",
    "b212": "B212",
    "v23c": "V23C",
    "v23-600": "V23C,0,0,600",
    "v23-reverse": "V23C,0,0,1200,0,1200",
    "v23-reverse-600": "V23C,0,0,600,0,600",
    "hst": "HST",
    "hst96": "HST96",
    "varc": "VARC",
    "varc-qam": "VARCQ",
    "varc-pcm": "VARCP",
    "v26ter": "V26T",
    "v26bis": "V26B",
    "b202": "B202",
    "v23s": "V23S",
    "v26": "V26",
    "v26-altb": "V26ALTB",
    "v33": "V33",
}


def udp_available(port):
    with socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as sock:
        try:
            sock.bind(("0.0.0.0", port))
            return True
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                return False
            raise


def free_udp_port():
    with socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def account_text(config, server, port, audio=None):
    pbx = config["asterisk"]
    host = str(pbx["host"])

    if any(c in host for c in "\r\n#"):
        raise ValueError("Invalid SIP host")

    if ":" in host and not host.startswith("["):
        host = f"[{host}]"

    registrar = f"{host}:{int(pbx['port'])}"

    return "\n".join([
        "[modemlab]",
        f"registrar = {registrar}",
        "username = binmodem",
        "password = unused",
        "register = no",
        *sip_audio.account_lines(audio or {}),
        f"local_port = {port}",
        "rtp_port = 0",
        "transport = udp",
        "t38 = no",
        "",
    ])


def revision(repository):
    return subprocess.check_output(
        ["git", "-C", str(repository), "rev-parse", "HEAD"],
        text=True,
    ).strip()


def run(args):
    config = load_config()
    training = v92p.answer_training("binmodem", args.mode, getattr(args, "v92_answer_training", "auto"))
    if training != "auto" and args.smoke:
        raise ValueError("Answerer training requires a data call")
    training_env = {} if training == "auto" else {"BINMODEM_V92_QC": "0" if training == "full" else "always"}
    pcm = getattr(args, "bin_answer_pcm_upstream", "auto")
    training_env.update(native_controls.bin_environment("binmodem", args.mode, pcm))
    extra_at = native_controls.at_commands(getattr(args, "answer_at", []))
    extra_dsp = native_controls.dsp_environment(getattr(args, "answer_dsp", []), "binmodem")
    training_env.update(extra_dsp)
    bbs_dir = getattr(args, "bbs_dir", None)
    if bbs_dir:
        bbs_dir = Path(bbs_dir).expanduser().resolve()
        if not bbs_dir.is_dir():
            raise ValueError("BBS directory must already exist")
        if (args.echo or args.smoke or dte_service.enabled(args)
                or getattr(args, "compression", "auto") != "auto"
                or getattr(args, "bin_mnp_class", None) is not None
                or select_policy(config, args.error_control) != "auto"
                or args.peer_raw):
            raise ValueError("Native BBS replaces echo/PPP/DTE and uses native automatic link policy")
    elif (dte_service.enabled(args) or training != "auto" or pcm != "auto" or extra_at or extra_dsp or getattr(args, "compression", "auto") != "auto"
            or getattr(args, "bin_mnp_class", None) is not None or getattr(args, "sip_law", None)
            or getattr(args, "sip_ptime", None) or args.error_control not in (None, "auto")):
        args.echo = True  # operational native controls require the external adapter

    args.error_control = validate_server_policy(
        "binmodem",
        select_policy(config, args.error_control),
        args.mode,
    )

    compression = getattr(args, "compression", "auto")
    requested_class = getattr(args, "bin_mnp_class", None)
    if args.error_control == "mnp" or compression != "auto" or requested_class is not None:
        args.bin_mnp_class = bin_link.validate(compression,args.error_control,args.mode,requested_class)
    else:
        args.bin_mnp_class = None
    if (compression != "auto" or requested_class is not None) and not args.echo:
        raise ValueError("Explicit link controls require --echo")

    if args.error_control != "auto" and not args.echo:
        raise ValueError(
            "Explicit error-control policy requires --echo"
        )

    validate_peer(
        "binmodem",
        args.error_control,
        args.peer_raw,
        smoke=args.smoke,
    )

    if args.error_control == "raw" and not args.smoke:
        print(
            "[WARNING] RAW requires a RAW originator. "
            "AUTO callers may produce unsolicited DATA.",
            flush=True,
        )

    server = config["servers"]["binmodem"]
    audio_options = sip_audio.settings(args, "binmodem", "binmodem")
    if audio_options and (not (args.echo or bbs_dir) or args.smoke):
        raise ValueError("Explicit SIP audio requires a non-smoke native echo call")

    repository = project_path(server["repository"])
    binary = (
        binary_for(repository)
        if args.echo
        else repository / "target/release/modem-sip"
    )

    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError(
            "BinModem binary unavailable; "
            "run ./lab build binmodem"
        )

    port = (
        free_udp_port()
        if args.smoke
        else int(server["sip_port"])
    )

    if not udp_available(port):
        raise RuntimeError(f"UDP port already occupied: {port}")

    duration = 5 if args.smoke else args.seconds
    directory = new_bundle(
        config, f"binmodem-bbs-{args.mode}" if bbs_dir else f"binmodem-{args.mode}"
    )

    packet_capture = PacketCapture(
        config,
        directory,
        server="binmodem",
        smoke=args.smoke,
        loopback=args.smoke,
    )

    result = {
        "server": "binmodem",
        **policy_fields(args.error_control),
        "peer_raw_confirmed": args.peer_raw,
        "revision": revision(repository),
        "mode_requested": args.mode,
        "v92_answer_training_requested": training,
        "v92_environment": training_env,
        "answer_at": extra_at,
        "native_dsp_overrides": extra_dsp,
        "pcm_upstream_policy": pcm,
        "sip_port": port,
        "extension": server["extension"],
        "smoke_test": args.smoke,
        "echo_enabled": args.echo and not dte_service.enabled(args),
        "native_bbs": str(bbs_dir) if bbs_dir else None,
        "ppp_enabled": args.ppp,
        "sip_audio_requested": audio_options,
        "echo_ready_seen": False,
        "sip_socket_observed": False,
        "returncode": None,
        "success": False,
    }

    process = None
    ppp = dte_service.session(args, directory) if dte_service.enabled(args) else None
    ppp_listener = None
    ppp_reason = "carrier_lost"
    interrupted = False
    show_native_log = live_log_enabled(default=True)

    try:
        packet_capture.start()

        with tempfile.TemporaryDirectory(
            prefix="modemlab-sip-"
        ) as temp:

            accounts = Path(temp) / "sip.txt"

            accounts.write_text(
                account_text(config, server, port, audio_options),
                encoding="utf-8",
            )
            accounts.chmod(0o600)

            command = [
                str(binary),
                "--accounts", str(accounts),
                "--account", "modemlab",
                "--type", f"AT+MS={MODES[args.mode]}",
                "--answer",
                "--seconds", str(duration),
                "--hold", str(args.hold),
            ]

            if bbs_dir:
                command.extend(["--bbs", str(bbs_dir)])
                for text in extra_at:
                    command.extend(["--type", text])
                print("[WARNING] Native demo BBS login is not authentication. Use a trusted isolated lab.", flush=True)

            audio = config.get(
                "capture", {}
            ).get("audio", True)

            if args.echo:
                command = [
                    str(binary),
                    str(accounts),
                    MODES[args.mode],
                    str(duration),
                    str(args.hold),
                    str(directory / "native-echo.json"),
                ]

                if audio:
                    command.append(
                        str(directory / "call.wav")
                    )

            elif audio:
                command.extend([
                    "--record",
                    str(directory / "call.wav"),
                ])

            print(f"BinModem: {args.mode}")
            print(f"SIP UDP: {port}")
            print(f"Revision: {result['revision'][:12]}")

            if args.smoke:
                print("Running local SIP startup test")
            else:
                print(
                    f"Waiting for a call on extension "
                    f"{server['extension']}"
                )

            print(f"Maximum runtime: {duration}s")
            print("Ctrl+C to stop\n", flush=True)

            log_path = directory / "server.log"
            started = time.monotonic()

            ppp_socket = ""
            if ppp:
                ppp_socket = str(Path(temp) / "ppp.sock")
                ppp_listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                ppp_listener.bind(ppp_socket)
                ppp_listener.listen(1)
                ppp_listener.settimeout(2)

            with log_path.open("wb") as writer:
                process = subprocess.Popen(
                    command,
                    cwd=str(directory),
                    env=dict(
                        os.environ,
                        MODEMLAB_BINMODEM_EC=args.error_control,
                        MODEMLAB_BIN_LINK_COMPRESSION=compression,
                        MODEMLAB_BIN_LINK_CLASS=str(args.bin_mnp_class or 0),
                        MODEMLAB_PPP_DATA_SOCKET=ppp_socket,
                        MODEMLAB_BIN_EXTRA_AT="\n".join(extra_at),
                        **training_env,
                    ),
                    stdout=writer,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )

                ready_marker = b"MODEMLAB_ECHO_READY"
                ready_tail = b""
                ppp_tail = b""
                ppp_ended = False

                with log_path.open("rb") as reader:
                    try:
                        while process.poll() is None:
                            data = reader.read()
                            if ppp:
                                if ppp.process is None:
                                    chunk = ppp_tail + data
                                    marker = b"MODEMLAB_PPP_DTE_READY"
                                    if marker in chunk:
                                        ppp.parent, _ = ppp_listener.accept()
                                        ppp_listener.close()
                                        ppp_listener = None
                                        ppp.start()
                                    ppp_tail = chunk[-len(marker):]
                                elif ppp.poll() and not ppp_ended:
                                    ppp_reason = "pppd_exited"
                                    ppp_ended = True
                                    try:
                                        ppp.parent.shutdown(socket.SHUT_WR)
                                    except OSError:
                                        pass

                            if data and show_native_log:
                                sys.stdout.buffer.write(data)
                                sys.stdout.buffer.flush()

                            if args.echo and data:
                                ready_data = ready_tail + data

                                if ready_marker in ready_data:
                                    result["echo_ready_seen"] = True

                                ready_tail = ready_data[
                                    -len(ready_marker):
                                ]

                            if not result["sip_socket_observed"]:
                                ready = (
                                    not args.echo
                                    or result["echo_ready_seen"]
                                )

                                if ready and not udp_available(port):
                                    result[
                                        "sip_socket_observed"
                                    ] = True
                                    print(
                                        "\n[OK] SIP socket active",
                                        flush=True,
                                    )

                            if (
                                time.monotonic() - started
                                > duration + 15
                            ):
                                result["error"] = (
                                    "Server runtime exceeded"
                                )
                                break

                            time.sleep(0.1)

                    except KeyboardInterrupt:
                        interrupted = True
                        ppp_reason = "interrupted"
                        print("\n[INFO] Interrupted")

                    finally:
                        if process.poll() is None:
                            process.terminate()
                            try:
                                process.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait()

                        data = reader.read()
                        if data and show_native_log:
                            sys.stdout.buffer.write(data)
                            sys.stdout.buffer.flush()

            result["returncode"] = process.returncode
            result["elapsed_seconds"] = round(
                time.monotonic() - started, 3
            )

            if args.echo:
                native = read_native(
                    directory / "native-echo.json", ppp=dte_service.enabled(args)
                )

                result["native_echo"] = native
                result["sip_audio"] = sip_audio.observe_binmodem(log_path.read_text(errors="replace"))

                lines = log_path.read_text(
                    errors="replace"
                ).splitlines()

                marker = (
                    "MODEMLAB_EC_POLICY "
                    + args.error_control
                )

                methods = {
                    "raw": "raw-answerer-api",
                    "lapm": "lapm-n4",
                    "mnp": "mnp-n2",
                }

                method = methods.get(
                    args.error_control
                )

                result["error_control_applied"] = bool(
                    method
                    and marker in lines
                    and (
                        "MODEMLAB_EC_METHOD " + method
                    ) in lines
                )

                result["error_control_method"] = method

                result["compression_observed"] = native.get("compression")
                value = native.get("error_control", "")

                observe(
                    result,
                    binmodem_protocol(value)
                    if native["connected"]
                    else "unknown",
                    [value] if native["connected"] else [],
                )

                if args.error_control in ("lapm","mnp") and (args.mode in bin_link.MODES):
                    result["bin_link"] = bin_link.observe(compression,args.error_control,args.bin_mnp_class,native,"\n".join(lines))
                    if compression != "auto":
                        result["compression"] = result["bin_link"]

                for key in (
                    "connected",
                    "connect",
                    "rx_bytes",
                    "tx_bytes",
                    "termination",
                ):
                    result[key] = native.get(key)

            if args.smoke:
                # Upstream returns 1 when no call reaches
                # data mode, even after a normal timeout.
                result["success"] = (
                    result["sip_socket_observed"]
                    and process.returncode == 1
                    and result["elapsed_seconds"] >= 4.5
                    and not interrupted
                    and "error" not in result
                    and (
                        not args.echo
                        or (
                            result["echo_ready_seen"]
                            and (
                                args.error_control == "auto"
                                or result["error_control_applied"]
                            )
                            and not native["connected"]
                            and native["termination"]
                            == "runtime_timeout"
                            and native["rx_bytes"] == 0
                            and native["tx_bytes"] == 0
                        )
                    )
                )
            else:
                result["success"] = (
                    process.returncode == 0
                    and not interrupted
                    and "error" not in result
                    and (
                        not args.echo
                        or (
                            result["sip_socket_observed"]
                            and result["echo_ready_seen"]
                            and native["success"]
                            and (
                                args.error_control == "auto"
                                or result["error_control_verified"]
                                is True
                            )
                        )
                    )
                )

            if not args.smoke and "bin_link" in result and not result["bin_link"]["verified"]:
                result["success"] = False
                result["bin_link_error"] = "Native link/class/compression mismatch"
            if bbs_dir:
                result["connected"] = process.returncode == 0  # native modem-sip returns success only after DATA
                result["sip_audio"] = sip_audio.observe_binmodem(log_path.read_text(errors="replace"))
            if audio_options and result["success"] and not bbs_dir:
                result["sip_audio_verified"] = sip_audio.verified(audio_options, result.get("sip_audio", {}))
                if not result["sip_audio_verified"]:
                    result["sip_audio_error"] = "Native negotiated G.711/ptime evidence missing"
                    result["success"] = False

    except Exception as exc:
        ppp_reason = "error"
        result["error"] = str(exc)
        print(f"[ERROR] {exc}")

    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()

        if ppp_listener is not None:
            ppp_listener.close()
        if ppp:
            if ppp_reason == "carrier_lost" and result.get("termination") in ("hold_timeout", "runtime_timeout"):
                ppp_reason = result["termination"]
            result[dte_service.result_key(args)] = ppp.finish(ppp_reason)
            native = result.get("native_echo", {})
            native_ok = native.get("success") or (
                native.get("connected") and native.get("termination") in ("hold_timeout", "runtime_timeout")
                and process is not None and process.returncode == 1
            )
            result["success"] = bool(result[dte_service.result_key(args)]["success"] and native_ok and not interrupted
                                     and "error" not in result and result.get("connected")
                                     and (args.error_control == "auto" or result.get("error_control_verified") is True))
        result["interrupted"] = interrupted

        result["capture"] = packet_capture.stop()

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\n===== RESULT =====")
    print(json.dumps(result, indent=2))

    archived = archive_bundle(directory)

    return 0 if result["success"] and archived == 0 else 1


def main():
    parser = argparse.ArgumentParser(
        description="BinModem headless SIP runner"
    )

    parser.add_argument(
        "mode",
        nargs="?",
        default="v90",
        choices=MODES,
    )

    parser.add_argument(
        "--seconds", type=int, default=3700
    )

    parser.add_argument(
        "--hold", type=int, default=3600
    )

    parser.add_argument(
        "--smoke", action="store_true"
    )

    parser.add_argument(
        "--echo",
        action="store_true",
        help="Use the ModemLab binary echo adapter",
    )

    add_option(parser)
    add_compression_option(parser)
    bin_link.add_option(parser)
    add_peer_option(parser)
    sip_audio.add_option(parser)

    v92p.add_answer_option(parser)
    native_controls.add_answer_at(parser)
    native_controls.add_answer_dsp(parser)
    native_controls.add_bin_answer_options(parser)
    parser.add_argument("--bbs-dir", metavar="DIRECTORY", help="Serve the native BinModem bulletin board instead of echo")
    dte_service.add_option(parser)
    ppp_server.add_options(parser)
    args = parser.parse_args()
    ppp_server.validate(args, parser)
    dte_service.validate(args, parser)

    if args.seconds <= 0 or args.hold <= 0:
        parser.error("Durations must be positive")

    try:
        return ppp_server.run_calls(args, run)
    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
