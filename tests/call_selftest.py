"""End-to-end SIP modem interoperability self-test."""

import argparse
import json
import os
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import termios
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "runners/common"))
sys.path.insert(0, str(ROOT / "runners/servers"))

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from roundtrip import transfer, parse_size, parse_rate
from dmodem import (
    allocate_device,
    free_udp_port,
    wait_device,
    stop_process,
)


def read_reply(port, transcript, timeout, connect=False):
    deadline = time.monotonic() + timeout
    buffer = bytearray()

    while time.monotonic() < deadline:
        byte = port.read(1)

        if not byte:
            continue

        buffer.extend(byte)

        if byte != b"\n":
            continue

        line = buffer.decode(
            "ascii", errors="replace"
        ).strip()

        buffer.clear()

        if not line:
            continue

        print(line, flush=True)
        transcript.write(line + "\n")
        transcript.flush()

        if connect and line.startswith("CONNECT"):
            return line

        if not connect and line == "OK":
            return line

        if (
            line in (
                "ERROR",
                "BUSY",
                "NO ANSWER",
                "NO DIALTONE",
                "NO DIAL TONE",
            )
            or line.startswith("NO CARRIER")
            or line.startswith("+CME ERROR")
        ):
            raise RuntimeError(line)

    raise RuntimeError("AT response timeout")


def at(port, command, transcript, timeout=5, connect=False):
    print(f"> {command}", flush=True)

    transcript.write(f"> {command}\n")
    transcript.flush()

    port.write(command.encode("ascii") + b"\r")

    return read_reply(
        port, transcript, timeout, connect
    )


def hangup(port, transcript):
    """Hang up by closing the D-Modem PTY with HUPCL."""

    attributes = termios.tcgetattr(port.fileno())

    attributes[2] |= termios.HUPCL

    termios.tcsetattr(
        port.fileno(),
        termios.TCSANOW,
        attributes,
    )

    current = termios.tcgetattr(port.fileno())

    if not current[2] & termios.HUPCL:
        raise RuntimeError(
            "Unable to enable PTY HUPCL"
        )

    message = "> CLOSE PTY (HUPCL)"

    print(message, flush=True)

    transcript.write(message + "\\n")
    transcript.flush()

    port.close()


def wait_server(process, log, timeout=20):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        text = log.read_text(errors="replace")

        if process.poll() is not None:
            raise RuntimeError(
                f"Answerer stopped: {process.returncode}"
            )

        if "[OK] SIP and both PTYs ready" in text:
            return

        time.sleep(0.1)

    raise RuntimeError("Answerer startup timeout")


def finish_server(process):
    if process is None:
        return

    try:
        process.wait(timeout=10)

    except subprocess.TimeoutExpired:
        process.send_signal(signal.SIGINT)

        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def read_server_result(directory):
    archives = list(directory.glob("*.tgz"))

    if len(archives) != 1:
        raise RuntimeError(
            f"Expected one answerer bundle, "
            f"found {len(archives)}"
        )

    with tarfile.open(archives[0], "r:gz") as archive:
        matches = [
            member
            for member in archive.getmembers()
            if member.isfile()
            and Path(member.name).name == "result.json"
        ]

        if len(matches) != 1:
            raise RuntimeError(
                "Answerer result.json unavailable"
            )

        with archive.extractfile(matches[0]) as stream:
            return json.load(stream)


def make_test_config(
    directory, config, answerer_port, handshake_timeout
):
    repository = project_path(
        config["servers"]["v90modem"]["repository"]
    )

    path = directory / "test-config.toml"

    def quoted(value):
        return json.dumps(str(value))

    content = "\n".join([
        "[lab]",
        'name = "ModemLab SIP self-test"',
        "artifact_dir = " + quoted(
            directory / "answerer-bundles"
        ),
        "",
        "[asterisk]",
        'host = "127.0.0.1"',
        "port = 5060",
        "",
        "[servers.v90modem]",
        "repository = " + quoted(repository),
        'extension = "selftest"',
        f"sip_port = {answerer_port}",
        'listen_address = "127.0.0.1"',
        "rtp_port = 0",
        "",
        "[testing]",
        f"handshake_timeout = {handshake_timeout}",
        "",
        "[capture]",
        "audio = true",
        "",
    ])

    path.write_text(content, encoding="utf-8")

    return path


def run(args):
    if os.geteuid() != 0:
        raise RuntimeError(
            "Run the call self-test with sudo"
        )

    config = load_config()

    repository = project_path(
        config["servers"]["dmodem"]["repository"]
    )

    binary = repository / "build/dmodemd/dmodemd"

    if not binary.is_file():
        raise RuntimeError("D-Modem is not compiled")

    handshake = int(
        config.get("testing", {}).get(
            "handshake_timeout", 90
        )
    )

    if not 1 <= handshake <= 255:
        raise ValueError(
            "Handshake timeout must be 1-255 seconds"
        )

    directory = new_bundle(
        config, "sip-call-selftest"
    )

    answerer_port = free_udp_port()

    answerer_config = make_test_config(
        directory, config,
        answerer_port, handshake,
    )

    packet_capture = PacketCapture(
        config,
        directory,
        loopback=True,
    )

    result = {
        "caller": "dmodem",
        "answerer": "v90modem",
        "mode_requested": "v34",
        "answerer_port": answerer_port,
        "requested_bytes": args.size,
        "requested_rate_bps": args.rate,
        "connected": False,
        "hangup_confirmed": False,
        "data_success": False,
        "success": False,
    }

    server = None
    caller = None
    port = None
    work = None
    transcript = None
    caller_log = None
    server_log = None

    started = time.monotonic()

    try:
        packet_capture.start()

        server_env = os.environ.copy()

        # The parent owns the capture for both modems.
        server_env["MODEMLAB_PCAP"] = "0"

        server_env["MODEMLAB_CONFIG"] = str(
            answerer_config
        )

        # Keep the two DSP logs separate during self-tests.
        server_env.setdefault("MODEMLAB_LIVE_LOG", "0")

        server_log_path = (
            directory / "answerer.log"
        )

        server_log = server_log_path.open("wb")

        server = subprocess.Popen(
            [
                sys.executable,
                str(
                    ROOT
                    / "runners/servers/v90modem.py"
                ),
                "v34",
                "--seconds", str(handshake + 20),
                "--hold", str(args.timeout + 30),
            ],
            cwd=str(ROOT),
            env=server_env,
            stdout=server_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        print(
            f"Answerer SIP port: {answerer_port}",
            flush=True,
        )

        wait_server(server, server_log_path)

        print(
            "[OK] v90modem answerer ready",
            flush=True,
        )

        caller_port = free_udp_port()

        result["caller_port"] = caller_port

        name, device = allocate_device()

        result["caller_pty"] = str(device)

        nobody = pwd.getpwnam("nobody")

        work = Path(tempfile.mkdtemp(
            prefix="modemlab-caller-"
        ))

        os.chown(
            work, nobody.pw_uid, nobody.pw_gid
        )

        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith((
                "SIP_", "DMODEM_",
            ))
        }

        env.update({
            "SIP_LOGIN": "anonymous",
            "SIP_PORT": str(caller_port),
            "SIP_LISTEN_ADDR": "127.0.0.1",
            "SIP_ACCEPT_FROM": "127.0.0.1",
            "SIP_TCP": "no",
            "SIP_RED": "no",
            "SIP_T38": "no",
            "SIP_SRTP": "no",
            "SIP_LOG_LEVEL": "4",
            "DMODEM_NVRAM": "none",
            "DMODEM_REC": str(work / "audio"),
        })

        caller_log = (
            directory / "caller.log"
        ).open("wb")

        transcript = (
            directory / "caller-serial.log"
        ).open("w", encoding="utf-8")

        caller = subprocess.Popen(
            [
                str(binary),
                "-d9",
                "--nvram", "none",
                "--perm", "0600",
                name,
            ],
            cwd=str(work),
            env=env,
            stdout=caller_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        wait_device(caller, device)

        port = serial.Serial(
            str(device),
            baudrate=115200,
            timeout=0.1,
            write_timeout=10,
            rtscts=False,
            xonxoff=False,
        )

        port.reset_input_buffer()

        for command in (
            "AT",
            "ATE0Q0V1",
            "ATX3",
            "AT+MS=34,0",
            "AT+MS?",
            "ATS0=0",
            f"ATS7={handshake}",
        ):
            at(port, command, transcript)

        print(
            "\n===== DIALING =====",
            flush=True,
        )

        dial = (
            "ATDsip:v90modem@"
            f"127.0.0.1:{answerer_port}"
        )

        result["connect"] = at(
            port,
            dial,
            transcript,
            timeout=handshake + 5,
            connect=True,
        )

        result["connected"] = True

        print(
            "\n===== BINARY ROUNDTRIP =====",
            flush=True,
        )

        def progress(state):
            print(
                f"TX={state['sent_bytes']} "
                f"RX={state['received_bytes']} "
                f"verified={state['verified_bytes']}"
                f"/{args.size}",
                flush=True,
            )

        rt = transfer(
            port,
            args.size,
            rate_bps=args.rate,
            window=args.window,
            timeout=args.timeout,
            idle_timeout=args.idle_timeout,
            seed=args.seed,
            progress=progress,
        )

        result["roundtrip"] = rt
        result["data_success"] = rt["success"]

        print(
            json.dumps(rt, indent=2),
            flush=True,
        )

        if rt["status"] != "interrupted":
            try:
                hangup(port, transcript)
                port = None

                result["hangup_method"] = "pty_hupcl"
                result["hangup_requested"] = True

                # Wait for the answerer to observe the disconnect
                # before stopping the caller process.
                server.wait(timeout=15)

                result["answerer_disconnected"] = True
            except Exception as exc:
                result["hangup_error"] = str(exc)
                print(f"[WARNING] Hangup: {exc}")

    except KeyboardInterrupt:
        result["interrupted"] = True
        print("\n[INFO] Interrupted", flush=True)

    except Exception as exc:
        result["error"] = str(exc)
        print(f"[ERROR] {exc}", flush=True)

    finally:
        if port is not None:
            try:
                port.close()
            except Exception as exc:
                result["serial_close_error"] = str(exc)

        try:
            stop_process(caller)
        except Exception as exc:
            result["caller_stop_error"] = str(exc)

        if caller is not None:
            result["caller_returncode"] = caller.returncode

        if work is not None:
            try:
                for item in work.iterdir():
                    if item.is_file() and not item.is_symlink():
                        shutil.copy2(
                            item,
                            directory / ("caller-" + item.name),
                        )

                shutil.rmtree(work)

            except Exception as exc:
                result["runtime_cleanup_error"] = str(exc)
                result["runtime_directory"] = str(work)

        for stream in (transcript, caller_log):
            if stream is not None:
                stream.close()

        try:
            finish_server(server)

        except Exception as exc:
            result["answerer_stop_error"] = str(exc)

        if server is not None:
            result["answerer_returncode"] = server.returncode

        if server_log is not None:
            server_log.close()

        try:
            answer = read_server_result(
                directory / "answerer-bundles"
            )

            result["answerer_result"] = answer

            caller_native_log = (
                directory / "caller.log"
            ).read_text(errors="replace")

            result["hupcl_observed"] = (
                "closed with HUPCL: hanging up"
                in caller_native_log
            )

            result["hangup_confirmed"] = (
                result.get("hangup_requested", False)
                and result.get("answerer_disconnected", False)
                and result["hupcl_observed"]
                and answer.get("connected", False)
                and answer.get("data_end_reason") in (
                    "no_carrier", "server_exited",
                )
                and answer.get("returncode") == 0
            )

            result["answerer_byte_match"] = (
                answer.get("rx_bytes")
                == answer.get("tx_bytes")
                == args.size
            )

        except Exception as exc:
            result["answerer_result_error"] = str(exc)

        result["success"] = (
            result["data_success"]
            and result["hangup_confirmed"]
            and result.get("answerer_byte_match", False)
            and result.get(
                "answerer_result", {}
            ).get("success", False)
            and result.get("caller_returncode") == 0
            and result.get("answerer_returncode") == 0
            and not result.get("interrupted", False)
            and not any(
                key == "error"
                or key.endswith("_error")
                for key in result
            )
        )

        result["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

        result["capture"] = packet_capture.stop()

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\n===== FINAL RESULT =====")
    print(json.dumps(result, indent=2))

    archived = archive_bundle(directory)

    return (
        0 if result["success"] and archived == 0
        else 1
    )


def main():
    parser = argparse.ArgumentParser(
        description="Direct SIP interoperability self-test"
    )

    parser.add_argument(
        "--size", type=parse_size, default=4096
    )

    parser.add_argument(
        "--rate", type=parse_rate, default=0
    )

    parser.add_argument(
        "--window", type=int, default=4096
    )

    parser.add_argument(
        "--timeout", type=int, default=3600
    )

    parser.add_argument(
        "--idle-timeout", type=float, default=30
    )

    parser.add_argument(
        "--seed", type=int, default=2026
    )

    args = parser.parse_args()

    if (
        args.window <= 0
        or args.timeout <= 0
        or args.idle_timeout <= 0
    ):
        parser.error("Invalid window or timeout")

    try:
        return run(args)

    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
