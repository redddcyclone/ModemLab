"""Interactive native modem console with optional external PTY application."""
import argparse
import copy
import ipaddress
import json
import os
from pathlib import Path
import select
import signal
import socket
import sys
import termios
import time
import tty

from configuration import ROOT, load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
import native_controls
import sip_audio
from qualification import install_cancel_handler

sys.path.insert(0, str(ROOT / "runners/clients"))
from dmodem_caller import DModemCaller, at
from v90modem_caller import V90ModemCaller
from dmodem import at_command, udp_available, free_udp_port

TEXT_MODES = {
    "v18": (1, None), "tty": (2, None),
    "tty50": (2, "50,1400,1800,0"), "telex": (2, "50,2125,2295,1"),
    "dtmf": (3, None), "edt": (4, None), "v21": (5, None),
    "minitel": (6, None), "bell103": (7, None),
}


def write_all(fd, data):
    while data:
        n = os.write(fd, data)
        if n <= 0:
            raise OSError("Terminal write failed")
        data = data[n:]


def terminal(peer, split, deadline, traffic=None):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Interactive console requires a terminal; use --external for an external DTE")
    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
    data = peer.port
    control = peer.control if split else data
    active = control
    ports = [control, data] if split else [data]
    old = termios.tcgetattr(stdin)
    escaped = False
    print("Ctrl-] then q: quit; c: control; d: data; ]: literal Ctrl-].", flush=True)
    try:
        tty.setraw(stdin)
        while peer.process.poll() is None and (deadline is None or time.monotonic() < deadline):
            fds = [stdin] + [p.fileno() for p in ports]
            ready, _, _ = select.select(fds, [], [], 0.2)
            for port in ports:
                if port.fileno() not in ready:
                    continue
                chunk = port.read(min(port.in_waiting or 1, 4096))
                if chunk:
                    if traffic:
                        traffic.write((b"C < " if port is control else b"D < ") + repr(chunk).encode() + b"\n")
                        traffic.flush()
                    # Never silently discard control events while using DATA.
                    if split and port is control and active is data:
                        write_all(stdout, b"\r\n[CONTROL] " + chunk)
                    else:
                        write_all(stdout, chunk)
            if stdin not in ready:
                continue
            chunk = os.read(stdin, 4096)
            if not chunk:
                return "terminal_eof"
            for byte in chunk:
                if escaped:
                    escaped = False
                    if byte == ord("q"):
                        return "operator_stop"
                    if byte in (ord("c"), ord("d")):
                        active = control if byte == ord("c") else data
                        write_all(stdout, b"\r\n[CONTROL]\r\n" if active is control else b"\r\n[DATA]\r\n")
                        continue
                    if byte != 29:
                        continue
                elif byte == 29:
                    escaped = True
                    continue
                value = bytes([byte])
                if active.write(value) != 1:
                    raise OSError("Incomplete modem write")
                if traffic:
                    traffic.write((b"C > " if active is control else b"D > ") + repr(value).encode() + b"\n")
                    traffic.flush()
        return "native_exit" if peer.process.poll() is not None else "duration"
    finally:
        termios.tcsetattr(stdin, termios.TCSADRAIN, old)


def external(peer, deadline):
    print("External DTE mode: use the PTY(s) printed above. Ctrl+C stops the modem.", flush=True)
    while peer.process.poll() is None and (deadline is None or time.monotonic() < deadline):
        time.sleep(0.2)
    return "native_exit" if peer.process.poll() is not None else "duration"


def run(args):
    config = load_config()
    backend = args.backend
    server = config["servers"][backend]
    mode = args.mode
    if args.textphone:
        if backend != "dmodem":
            raise ValueError("V.18 textphone requires D-Modem")
        mode = "v21"
    if args.seconds < 0 or not 0 <= args.rings <= 255 or args.handshake <= 0:
        raise ValueError("Invalid runtime, ring count or handshake timeout")
    if args.rings and not args.listen:
        raise ValueError("--rings requires --listen")
    if args.external and args.record_terminal:
        raise ValueError("External applications own the DTE; terminal recording is not available")
    host = args.peer_host or str(config["asterisk"]["host"])
    # Use an IPv4 address for native SIP, acceptance filter and packet capture.
    peer_ip = socket.gethostbyname(host)
    bind = str(ipaddress.IPv4Address(args.bind_address or server.get("listen_address", "127.0.0.1")))
    remote_port = args.peer_port if args.peer_port is not None else int(config["asterisk"]["port"])
    port = args.local_port if args.local_port is not None else (int(server["sip_port"]) if args.listen else free_udp_port())
    if not 1 <= remote_port <= 65535 or not 1 <= port <= 65535 or not udp_available(port):
        raise ValueError("Invalid or occupied SIP port")
    audio = sip_audio.settings(args, backend, backend)
    if audio and backend != "v90modem":
        raise ValueError("Console G.711/ptime controls require v90modem")
    dsp = native_controls.dsp_environment(args.dsp, backend)
    native_sip = native_controls.sip_environment(args.sip, backend)
    commands = native_controls.at_commands(args.at)
    binary = project_path(server["repository"]) / ("build/dmodemd/dmodemd" if backend == "dmodem" else "sip_v90_modem")
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError("Run ./lab build " + backend + " first")
    directory = new_bundle(config, backend + "-console-" + (args.textphone or mode)).resolve()
    peer = None
    capture_config = copy.deepcopy(config)
    capture_config["servers"][backend]["pcap_peer"] = peer_ip
    capture = PacketCapture(capture_config, directory, server=backend,
                            include_tcp=native_sip.get("SIP_TCP") == "yes" or native_sip.get("SIP_T38") == "tcp")
    result = {"backend": backend, "mode": mode, "textphone": args.textphone, "listen": args.listen,
              "sip_port": port, "peer": peer_ip, "peer_port": remote_port, "bind": bind,
              "dsp": dsp, "sip": native_sip, "audio": audio, "at": commands, "success": False}
    try:
        capture.start()
        if backend == "dmodem":
            peer = DModemCaller(binary, directory, port, args.handshake, mode=mode, listen=args.listen)
            peer.console_network = {"SIP_LISTEN_ADDR": bind, "SIP_ACCEPT_FROM": peer_ip}
            peer.native_sip = native_sip
        else:
            peer = V90ModemCaller(binary, directory, port, args.handshake, remote_port, mode=mode)
            peer.console_network = {"bind": bind, "registrar": f"{peer_ip}:{remote_port}", "listen": args.listen}
            peer.sip_audio = audio
        peer.native_dsp = dsp
        peer.start()
        if args.textphone:
            from textphone import configure
            configure(peer, *TEXT_MODES[args.textphone])
        elif backend == "dmodem" and args.listen:
            for text in ("AT", "ATE0Q0V1", "ATX3", "ATS0=0", "ATS7=" + str(args.handshake),
                         peer.MODULATION_COMMANDS[mode]):
                at(peer.port, text, peer.transcript)
            if mode in ("v90", "v92"):
                at(peer.port, "ATS117=1", peer.transcript)
        else:
            peer.initialize()
        command = ((lambda text: at(peer.port, text, peer.transcript)) if backend == "dmodem"
                   else (lambda text: at_command(peer.control, text, peer.transcript)))
        command("ATS0=" + str(args.rings))
        for text in commands:
            command(text)
        # Native modem remains responsible for ATD/ATA, escape, MOH and hangup.
        # No fixed CONNECT or transfer expectation is imposed.
        print(f"SIP {bind}:{port}; peer {peer_ip}:{remote_port}")
        if backend == "dmodem":
            print(f"Command/DATA PTY: {peer.device}")
            print(f"Dial example: ATDsip:99@{peer_ip}:{remote_port}")
        else:
            print(f"Control: {peer.control_path}; DATA: {peer.data_path}")
            print("Dial example: ATD99 (configured peer)")
        print("Use only a trusted lab network. Captures can contain your communication.", flush=True)
        deadline = time.monotonic() + args.seconds if args.seconds else None
        if args.external:
            result["end_reason"] = external(peer, deadline)
        elif args.record_terminal:
            with (directory / "terminal.log").open("wb") as log:
                result["end_reason"] = terminal(peer, backend == "v90modem", deadline, log)
        else:
            result["end_reason"] = terminal(peer, backend == "v90modem", deadline)
        result["success"] = result["end_reason"] != "native_exit" or peer.process.returncode == 0
    except KeyboardInterrupt:
        result["end_reason"] = "operator_stop"
        result["success"] = peer is not None and peer.process is not None
    except Exception as exc:
        result["error"] = str(exc)
    finally:
        if peer is not None:
            try:
                peer.close(result)
            except Exception as exc:
                result["cleanup_error"] = str(exc)
        result["success"] = bool(result["success"] and not any(k.endswith("_error") or k == "error" for k in result))
        result["capture"] = capture.stop()
        (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2), flush=True)
    # Do not archive while a native process may still write into the bundle.
    if peer is not None and peer.process is not None and peer.process.poll() is None:
        print(f"[WARNING] Native process still active; sources retained: {directory}")
        return 1
    archived = archive_bundle(directory)
    return 0 if result["success"] and archived == 0 else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=("dmodem", "v90modem"))
    parser.add_argument("--mode", default="v34")
    parser.add_argument("--textphone", choices=tuple(TEXT_MODES))
    parser.add_argument("--listen", action="store_true")
    parser.add_argument("--rings", type=int, default=0)
    parser.add_argument("--peer-host")
    parser.add_argument("--peer-port", type=int)
    parser.add_argument("--local-port", type=int)
    parser.add_argument("--bind-address")
    parser.add_argument("--seconds", type=int, default=0, help="0: until stopped")
    parser.add_argument("--handshake", type=int, default=90)
    parser.add_argument("--at", action="append", default=[])
    parser.add_argument("--dsp", action="append", default=[])
    parser.add_argument("--sip", action="append", default=[])
    parser.add_argument("--external", action="store_true")
    parser.add_argument("--record-terminal", action="store_true")
    sip_audio.add_option(parser)
    install_cancel_handler()
    try:
        return run(parser.parse_args())
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
