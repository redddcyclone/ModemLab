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


# Service selection configures the upstream DTE only. It does not generate
# SMS, alarm frames, fax pages or speech, or require a particular result.
SERVICES = {
    "sms": ("dmodem",), "contactid": ("dmodem",), "v80": ("dmodem",),
    "x2-query": ("dmodem",),
    "voice": ("dmodem",), "asvd": ("dmodem",), "dsvd": ("dmodem",),
    "fax-1": ("dmodem", "v90modem"),
    "fax-2": ("dmodem",),
    "fax-2.0": ("dmodem", "v90modem"),
    "fax-2.1": ("v90modem",),
    "zyxel-fax": ("dmodem",),
}


def line_options(args):
    hardware = bool(args.alsa or args.usb or args.misdn)
    dmodem_only = (hardware or args.alsa_ctl or args.rate is not None
                   or args.speaker or args.dsvd_audio or args.leased
                   or args.misdn_msn or args.misdn_noflip
                   or args.usb_wb_tx_gain is not None or args.usb_wb_rx_gain is not None)
    if dmodem_only and args.backend != "dmodem":
        raise ValueError("Native line, speaker and voice command options require D-Modem")
    if args.alsa_ctl and not args.alsa:
        raise ValueError("--alsa-ctl requires --alsa")
    if (args.misdn_msn or args.misdn_noflip) and not args.misdn:
        raise ValueError("mISDN options require --misdn")
    if (args.usb_wb_tx_gain is not None or args.usb_wb_rx_gain is not None) and not args.usb:
        raise ValueError("Wideband gain options require --usb")
    if args.rate is not None and not (args.alsa or args.usb):
        raise ValueError("--rate requires --alsa or --usb")
    if args.leased and not hardware:
        raise ValueError("A leased-line console requires a native hardware transport")
    if hardware and (args.peer_host or args.peer_port is not None or args.local_port is not None
                     or args.bind_address or args.sip or args.sip_law or args.sip_ptime is not None):
        raise ValueError("SIP settings cannot be combined with native hardware")
    if args.service and args.backend not in SERVICES[args.service]:
        raise ValueError("Service is not supported by this native backend")
    if args.dsvd_audio and args.service not in (None, "asvd", "dsvd"):
        raise ValueError("--dsvd-audio is incompatible with the selected service")
    out = []
    for key in ("alsa", "usb", "misdn", "alsa_ctl", "rate", "speaker", "misdn_msn",
                "usb_wb_tx_gain", "usb_wb_rx_gain"):
        value = getattr(args, key)
        if value is not None:
            out.extend(("--" + key.replace("_", "-"), str(value)))
    if args.misdn_noflip:
        out.append("--misdn-noflip")
    return hardware, out


def configure_v80(args, command):
    # Initial native sub-mode is transparent; an external DTE owns EM
    # shielding, HDLC frame boundaries and all in-band commands.
    for value in ("AT+ES=6,,8",
                  "AT+ESA=" + args.v80_esa,
                  "AT+ITF=" + args.v80_itf, "AT+ER=1"):
        command(value)


def v80_options(args):
    if args.service != "v80":
        if args.v80_esa is not None or args.v80_itf is not None:
            raise ValueError("V.80 settings require --service v80")
        return
    if args.backend != "dmodem" or not args.external:
        raise ValueError("V.80 requires D-Modem and --external (binary DTE)")
    if args.mode not in ("v32bis", "v34"):
        raise ValueError("Select V.32bis or V.34 for the V.80 console")
    import re
    args.v80_esa = args.v80_esa if args.v80_esa is not None else "0,0,0,0,0,0,255,255"
    args.v80_itf = args.v80_itf if args.v80_itf is not None else "383,128,0"
    for name, value, count in (("ESA", args.v80_esa, 8), ("ITF", args.v80_itf, 3)):
        if not re.fullmatch(r"[0-9]+(?:,[0-9]+){" + str(count - 1) + "}", value):
            raise ValueError("Invalid V.80 +" + name + " parameter list")
    # D-Modem's AT interpreter validates parameter ranges and supported
    # modes; the console does not implement its own V.80 state machine.


def configure_service(peer, service, command, handshake):
    if service in ("sms", "contactid"):
        # Same native RAW configuration as service_sip, without a fixed
        # payload or the fixture's 45-second timeout.
        for text in ("AT", "ATE0Q0V1", "ATX3", "ATS0=0",
                     f"ATS7={handshake}", "ATS113=0", "AT+ES=1,0,1",
                     "AT+MS=" + service.upper() + ",0"):
            command(text)
    elif service in ("asvd", "dsvd"):
        for text in ("AT", "ATE0Q0V1", "ATX3", "ATS0=0",
                     f"ATS7={handshake}", "ATS113=0",
                     "AT+A8E=1,1,,1+" + service.upper() + "=1"):
            command(text)
    elif service == "x2-query":
        # Query-only native LAPM feature exchange. This never sets an
        # enable/disable mask or asks the peer to change its EEPROM.
        command("AT+ES=3,3,5")
        command("AT+X2UP=1")
    elif service == "voice":
        command("AT+FCLASS=8")
    elif service == "zyxel-fax":
        command("AT+FCLASS=6")
    elif service.startswith("fax-"):
        command("AT+FCLASS=" + service[4:])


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


def v90_console_options(args, dsp):
    """Preserve native profiles and expose operational V.91 settings."""
    flags = {
        "ME_V91_TRANSPARENT": {"off": "0", "request": "1", "require": "2"}.get(args.v91_transparent),
        "ME_V91_CONTROL_CHANNEL": {"off": "0", "on": "1"}.get(args.v91_control_channel),
        "ME_V91_SPECIFY_DIL": "1" if args.v91_specify_dil else None,
        "ME_V91_STEPDOWN_WINDOW_MS": (str(args.v91_stepdown_ms)
                                     if args.v91_stepdown_ms is not None else None),
    }
    selected = {key: value for key, value in flags.items() if value is not None}
    if selected and (args.backend != "v90modem" or args.mode != "v91"):
        raise ValueError("V.91 console settings require v90modem --mode v91")
    if args.v91_stepdown_ms is not None and not 0 <= args.v91_stepdown_ms <= 2147483647:
        raise ValueError("V.91 stepdown window must be 0..2147483647 ms")
    if selected.keys() & dsp.keys():
        raise ValueError("Do not set the same V.91 option with both named flags and --dsp")
    dsp.update(selected)
    if args.profile is None:
        return None
    if args.backend != "v90modem":
        raise ValueError("--profile requires the native v90modem console")
    if args.service or args.textphone:
        raise ValueError("Use native AT commands to select a service when restoring a profile")
    profile = args.profile.expanduser().resolve()
    if not profile.parent.is_dir() or (profile.exists() and not profile.is_file()):
        raise ValueError("Profile needs an existing parent directory and a regular file or new path")
    return profile


def run(args):
    config = load_config()
    backend = args.backend
    server = config["servers"][backend]
    hardware, line_args = line_options(args)
    v80_options(args)
    mode = args.mode
    if args.textphone:
        if backend != "dmodem":
            raise ValueError("V.18 textphone requires D-Modem")
        mode = "v21"
    if args.seconds < 0 or (args.rings is not None and not 0 <= args.rings <= 255) or not 1 <= args.handshake <= 255:
        raise ValueError("Invalid runtime, ring count or handshake timeout")
    if args.rings and not args.listen:
        raise ValueError("--rings requires --listen")
    if args.external and args.record_terminal:
        raise ValueError("External applications own the DTE; terminal recording is not available")
    peer_ip = bind = remote_port = None
    port = 0
    if not hardware:
        host = args.peer_host or str(config["asterisk"]["host"])
        # Use IPv4 for native SIP, acceptance filtering and packet capture.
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
    profile = v90_console_options(args, dsp)
    native_sip = native_controls.sip_environment(args.sip, backend)
    commands = native_controls.at_commands(args.at)
    if args.service == "x2-query":
        if not args.listen:
            raise ValueError("x2-query is an answering console; use --listen")
        if commands:
            raise ValueError("x2-query has a fixed read-only startup; omit --at")
    binary = project_path(server["repository"]) / ("build/dmodemd/dmodemd" if backend == "dmodem" else "sip_v90_modem")
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError("Run ./lab build " + backend + " first")
    directory = new_bundle(config, backend + "-console-" + (args.textphone or args.service or mode)).resolve()
    peer = None
    capture = None
    if not hardware:
        capture_config = copy.deepcopy(config)
        capture_config["servers"][backend]["pcap_peer"] = peer_ip
        capture = PacketCapture(capture_config, directory, server=backend,
                                include_tcp=native_sip.get("SIP_TCP") == "yes" or native_sip.get("SIP_T38") == "tcp")
    result = {"backend": backend, "mode": mode, "textphone": args.textphone,
              "service": args.service, "listen": args.listen,
              "v80_esa": args.v80_esa, "v80_itf": args.v80_itf,
              "transport": "alsa" if args.alsa else "usb" if args.usb else "misdn" if args.misdn else "sip",
              "line_options": line_args, "leased": args.leased,
              "voice_command_configured": bool(args.dsvd_audio),
              "sip_port": port if not hardware else None, "peer": peer_ip, "peer_port": remote_port, "bind": bind,
              "dsp": dsp, "sip": native_sip, "audio": audio, "at": commands,
              "native_profile": str(profile) if profile is not None else None,
              "native_profile_preserved": profile is not None, "success": False}
    try:
        if capture is not None:
            capture.start()
        if backend == "dmodem":
            peer = DModemCaller(binary, directory, port, args.handshake, mode=mode,
                                listen=args.listen, voice_command=args.dsvd_audio)
            peer.console_hardware = hardware
            peer.console_line_args = line_args
            if not hardware:
                peer.console_network = {"SIP_LISTEN_ADDR": bind, "SIP_ACCEPT_FROM": peer_ip}
            peer.native_sip = native_sip
        else:
            peer = V90ModemCaller(binary, directory, port, args.handshake, remote_port, mode=mode)
            peer.console_network = {"bind": bind, "registrar": f"{peer_ip}:{remote_port}", "listen": args.listen}
            peer.sip_audio = audio
            peer.native_profile = profile
        peer.native_dsp = dsp
        peer.start()
        if profile is not None:
            # AT settings (including Q/V/E, S0 and +MS) belong to the
            # upstream profile. Do not initialize over a restored profile.
            print(f"Native profile: {profile} (startup AT initialization skipped)", flush=True)
        elif args.textphone:
            from textphone import configure
            configure(peer, *TEXT_MODES[args.textphone])
        elif backend == "dmodem" and (hardware or args.listen):
            for text in ("AT", "ATE0Q0V1", "ATX3", "ATS0=0", "ATS7=" + str(args.handshake),
                         peer.MODULATION_COMMANDS[mode]):
                at(peer.port, text, peer.transcript)
            if not hardware and mode in ("v90", "v92"):
                at(peer.port, "ATS117=1", peer.transcript)
        else:
            peer.initialize()
        command = ((lambda text: at(peer.port, text, peer.transcript)) if backend == "dmodem"
                   else (lambda text: at_command(peer.control, text, peer.transcript)))
        if args.service == "v80":
            configure_v80(args, command)
        elif args.service:
            configure_service(peer, args.service, command, args.handshake)
        if args.leased:
            command("AT&L" + ("1" if args.leased == "2" else "2"))
        if args.rings is not None or profile is None:
            command("ATS0=" + str(args.rings if args.rings is not None else 0))
        for text in commands:
            command(text)
        # Native modem remains responsible for ATD/ATA, escape, MOH and hangup.
        # No fixed CONNECT or transfer expectation is imposed.
        if hardware:
            print(f"Native {result['transport']} line; no SIP capture")
        else:
            print(f"SIP {bind}:{port}; peer {peer_ip}:{remote_port}")
        if backend == "dmodem":
            print(f"Command/DATA PTY: {peer.device}")
            print("Dial example: ATD<number>" if hardware else f"Dial example: ATDsip:99@{peer_ip}:{remote_port}")
        else:
            print(f"Control: {peer.control_path}; DATA: {peer.data_path}")
            print("Dial example: ATD99 (configured peer)")
        if args.service == "x2-query":
            print("Read-only x2 feature query armed. Wait for LAPM CONNECT and +X2UP: QUERIED or NO REPLY.", flush=True)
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
        result["capture"] = capture.stop() if capture is not None else {"status": "not_applicable", "reason": "native hardware line"}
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
    service = parser.add_mutually_exclusive_group()
    service.add_argument("--textphone", choices=tuple(TEXT_MODES))
    service.add_argument("--service", choices=tuple(SERVICES))
    parser.add_argument("--v80-esa", metavar="A,B,C,D,E,F,SYN1,SYN2",
                        help="Native +ESA synchronous access parameters")
    parser.add_argument("--v80-itf", metavar="OFF,ON,PERIOD",
                        help="Native +ITF flow control thresholds and report interval")
    line = parser.add_mutually_exclusive_group()
    line.add_argument("--alsa", metavar="PCM")
    line.add_argument("--usb", metavar="DEVICE")
    line.add_argument("--misdn", metavar="DEVICE")
    parser.add_argument("--alsa-ctl")
    parser.add_argument("--rate", type=int, choices=(8000, 9600, 48000, 96000, 192000))
    parser.add_argument("--speaker", metavar="PCM")
    parser.add_argument("--dsvd-audio", metavar="COMMAND",
                        help="Trusted local command for native bidirectional 8 kHz s16le voice")
    parser.add_argument("--misdn-msn")
    parser.add_argument("--misdn-noflip", action="store_true")
    parser.add_argument("--usb-wb-tx-gain", type=float)
    parser.add_argument("--usb-wb-rx-gain", type=float)
    parser.add_argument("--leased", choices=("2", "4"), help="Native two/four-wire leased line")
    parser.add_argument("--listen", action="store_true")
    parser.add_argument("--rings", type=int, help="Override S0 (default 0 without a native profile)")
    parser.add_argument("--profile", type=Path,
                        help="Native v90modem stored-profile file; preserve restored AT settings")
    parser.add_argument("--v91-transparent", choices=("off", "request", "require"),
                        help="V.91 transparent request; require clears down if not granted")
    parser.add_argument("--v91-control-channel", choices=("on", "off"))
    parser.add_argument("--v91-specify-dil", action="store_true")
    parser.add_argument("--v91-stepdown-ms", type=int,
                        help="Repeated RX failure rate-stepdown window; 0 disables")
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
