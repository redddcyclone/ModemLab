# SPDX-License-Identifier: MIT
"""Live controls for a running native libv90modem bridge (Linux/WSL)."""
import argparse
import os
import secrets
import socket
import sys
from pathlib import Path


BREAKS = {"inseq": 0, "expedited": 64, "destructive": 192}


def integer(lo, hi):
    def parse(value):
        try:
            n = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("expected an integer") from None
        if not lo <= n <= hi:
            raise argparse.ArgumentTypeError(f"expected {lo}..{hi}")
        return n
    return parse


def address(pid):
    return f"\0modemlab-lib-{os.getuid()}-{pid}"


def list_bridges():
    prefix = f"@modemlab-lib-{os.getuid()}-"
    for line in Path("/proc/net/unix").read_text().splitlines():
        fields = line.split()
        if fields and fields[-1].startswith(prefix):
            pid = fields[-1][len(prefix):]
            if pid.isdecimal():
                print(pid)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Use 'list' instead of PID COMMAND to discover active bridges.")
    parser.add_argument("pid", type=integer(1, 2147483647))
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "abort", "retrain", "renegotiate"):
        sub.add_parser(name)
    brk = sub.add_parser("break", help="Send a native break; destructive can discard queued data")
    brk.add_argument("kind", choices=BREAKS)
    brk.add_argument("length", type=integer(0, 255), help="Length in 10-ms units")
    gap = sub.add_parser("gap", help="Notify actual host fill; does not generate an impairment")
    gap.add_argument("sample", type=integer(0, 4294967295))
    gap.add_argument("count", type=integer(1, 8000))
    for name in ("slip", "hint"):
        p = sub.add_parser(name, help="Notify actual host sample discontinuity")
        p.add_argument("delta", type=integer(-480, 480))
        p.add_argument("sample", type=integer(0, 4294967295))
    if not sys.platform.startswith("linux"):
        print("[ERROR] Live bridge controls require Linux/WSL", file=sys.stderr)
        return 1
    try:
        if argv == ["list"]:
            return list_bridges()
        args = parser.parse_args(argv)
        command = [args.command]
        if args.command == "break":
            command += [str(BREAKS[args.kind]), str(args.length)]
        elif args.command == "gap":
            command += [str(args.sample), str(args.count)]
        elif args.command in ("slip", "hint"):
            if args.command == "slip" and args.delta == 0:
                parser.error("slip delta cannot be zero; use hint for unknown displacement")
            command += [str(args.delta), str(args.sample)]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as conn:
            conn.bind(f"\0modemlab-lib-client-{os.getuid()}-{os.getpid()}-{secrets.token_hex(8)}")
            conn.settimeout(3)
            conn.connect(address(args.pid))
            conn.send(" ".join(command).encode("ascii"))
            reply = conn.recv(1024).decode("ascii", errors="replace")
        print(reply)
        return 0 if reply.startswith("OK ") else 1
    except (OSError, RuntimeError) as exc:
        print("[ERROR] " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
