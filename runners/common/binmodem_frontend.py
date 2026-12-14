# SPDX-License-Identifier: MIT
"""Operational BinModem frontends. Use native implementations, not fixtures."""
import argparse
import os
from pathlib import Path
import sys

import native_frontends
from native_controls import at_commands


def port(value):
    number = int(value)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError("port must be 1..65535")
    return number


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def drive(value):
    number = float(value)
    if not 0 < number <= 1:
        raise argparse.ArgumentTypeError("drive must be above 0 and at most 1")
    return number


def audio_options(parser, required=False):
    parser.add_argument("--in", dest="input", required=required, metavar="DEVICE")
    parser.add_argument("--out", dest="output", required=required, metavar="DEVICE")


def sip_file(parser):
    parser.add_argument("--accounts", type=Path, metavar="FILE",
                        help="Native SIP account file (including TCP/trunk settings)")


def gui_controls(parser):
    parser.add_argument("--at", action="append", default=[], help="Native AT line, repeatable")
    parser.add_argument("--fax", action="store_true", help="Open native Fax tab")
    parser.add_argument("--answer-as", choices=("fax", "modem"))
    for flag in ("scopes", "setup", "dialler", "dtmf", "record"):
        parser.add_argument("--" + flag, action="store_true")


def parser_for():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true",
                        help="Build the selected native executable before launching")
    parser.add_argument("--offline", action="store_true", help="Use Cargo offline with --build")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("devices", help="List native audio devices")
    accounts = sub.add_parser("accounts", help="List native SIP accounts")
    sip_file(accounts)

    audio = sub.add_parser("audio", help="Interactive headless AT modem on audio devices")
    audio_options(audio, True)
    audio.add_argument("--rate", type=positive)

    dialin = sub.add_parser("dial-in", help="Headless native PPP/login server or Telnet BBS gateway on audio")
    audio_options(dialin, True)
    dialin.add_argument("--carrier", default="V22B")
    dialin.add_argument("--user")
    dialin.add_argument("--password", help="Lab password; visible in native process arguments")
    dialin.add_argument("--banner")
    dialin.add_argument("--bbs", metavar="HOST[:PORT]")
    dialin.add_argument("--no-v8bis", action="store_true")
    dialin.add_argument("--stats", action="store_true")
    dialin.add_argument("--record", type=Path, metavar="FILE", help="Native f32 audio recording")

    com = sub.add_parser("com", help="Headless DOSBox nullmodem/virtual serial and Telnet listener")
    com.add_argument("port", type=port)
    com.add_argument("--telnet-in", type=port)
    audio_options(com)
    com.add_argument("--carrier")
    com.add_argument("--transparent", action="store_true")
    com.add_argument("--bind", default="127.0.0.1")

    sip = sub.add_parser("sip", help="Headless native SIP caller/answerer")
    sip_file(sip)
    sip.add_argument("--account", required=True)
    sip.add_argument("--at", action="append", default=[])
    sip.add_argument("--answer", action="store_true")
    sip.add_argument("--send")
    sip.add_argument("--seconds", type=positive)
    sip.add_argument("--hold", type=positive)
    sip.add_argument("--record", type=Path)
    sip.add_argument("--memos", type=Path, help="Persistent native V.92 Quick Connect records")
    sip.add_argument("--drive", type=drive)
    sip.add_argument("--bbs", type=Path, metavar="DIRECTORY")
    sip.add_argument("--fax", choices=("g3", "v34"))
    sip.add_argument("--page", type=Path, help="Native 1728-pixel P4 PBM fax page")
    sip.add_argument("--pages", type=positive)
    sip.add_argument("--offer", metavar="V27TER,V29,V17")
    for flag in ("fine", "no-ecm", "no-jbig"):
        sip.add_argument("--" + flag, action="store_true")

    gui = sub.add_parser("gui", help="Native graphical modem, PPP/proxy, fax and file transfers")
    audio_options(gui)
    gui.add_argument("--sip", metavar="ACCOUNT_OR_EASYSIP")
    sip_file(gui)
    gui_controls(gui)
    telnet = sub.add_parser("telnet", help="Native graphical Telnet terminal, without a modem")
    telnet.add_argument("host", nargs="?")
    return parser


def add_values(out, args, *keys):
    for key in keys:
        value = getattr(args, key)
        if value is not None:
            out.extend(("--" + key.replace("_", "-"), str(value)))


def add_flags(out, args, *keys):
    for key in keys:
        if getattr(args, key):
            out.append("--" + key.replace("_", "-"))


def audio_args(args):
    if bool(args.input) != bool(args.output):
        raise ValueError("--in and --out must be supplied together")
    return ["--in", args.input, "--out", args.output] if args.input else []


def invocation(args):
    action = args.action
    if action == "devices":
        return "modem-dial", ["--list"]
    if action == "accounts":
        return "binmodem", ["--accounts"]
    if action == "audio":
        out = audio_args(args)
        add_values(out, args, "rate")
        return "modem-dial", out
    if action == "dial-in":
        if args.bbs and any(value is not None for value in (args.user, args.password, args.banner)):
            raise ValueError("The BBS gateway bypasses native PPP login/banner")
        out = ["--answer", *audio_args(args), "--carrier", args.carrier]
        add_values(out, args, "user", "password", "banner", "bbs", "record")
        add_flags(out, args, "no_v8bis", "stats")
        return "binmodem", out
    if action == "com":
        if args.telnet_in == args.port:
            raise ValueError("COM and Telnet require different ports")
        if not args.input and args.telnet_in is None:
            raise ValueError("Select audio devices, a Telnet listener, or both")
        out = ["--com", str(args.port), *audio_args(args)]
        add_values(out, args, "telnet_in", "carrier", "bind")
        add_flags(out, args, "transparent")
        return "binmodem", out
    if action == "telnet":
        return "binmodem", ["--telnet"] + ([args.host] if args.host else [])
    if action == "gui":
        if args.sip and args.input:
            raise ValueError("Select SIP or audio, not both")
        out = ["--live", *audio_args(args)]
        add_values(out, args, "sip", "answer_as")
        add_flags(out, args, "fax", "scopes", "setup", "dialler", "dtmf", "record")
        for line in at_commands(args.at):
            out.extend(("--type", line))
        return "binmodem", out
    if action == "sip":
        if args.bbs and (not args.answer or args.fax or args.send is not None):
            raise ValueError("Native BBS requires --answer without fax or fixed DATA")
        if args.bbs and not args.bbs.is_dir():
            raise ValueError("BBS directory does not exist")
        if not args.fax and (args.page or args.pages or args.offer or args.fine or args.no_ecm or args.no_jbig):
            raise ValueError("Fax settings require --fax")
        if args.page and not args.page.is_file():
            raise ValueError("Fax page does not exist")
        if args.offer and any(x not in ("v27ter", "v29", "v17") for x in args.offer.split(",")):
            raise ValueError("--offer accepts v27ter,v29,v17")
        out = []
        add_values(out, args, "accounts", "account")
        # Native parser requires --fax before --pages.
        add_values(out, args, "fax", "pages", "page", "offer", "bbs", "seconds",
                   "hold", "send", "record", "memos", "drive")
        add_flags(out, args, "answer", "fine", "no_ecm", "no_jbig")
        for line in at_commands(args.at):
            out.extend(("--type", line))
        return "modem-sip", out
    raise ValueError("Unknown BinModem frontend")


def main(argv=None):
    parser = parser_for()
    args = parser.parse_args(argv)
    if args.offline and not args.build:
        parser.error("--offline requires --build")
    try:
        program, native = invocation(args)
        accounts = getattr(args, "accounts", None)
        if accounts is not None:
            if not accounts.is_file():
                raise ValueError("SIP account file does not exist: " + str(accounts))
            if args.action != "sip":
                os.environ["BINMODEM_SIP_FILE"] = str(accounts.resolve())
        if args.build:
            result = native_frontends.main(["build", program] + (["--offline"] if args.offline else []))
            if result:
                return result
        return native_frontends.main(["run", program, "--", *native])
    except (ValueError, OSError) as exc:
        print("[ERROR] " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
