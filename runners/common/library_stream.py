# SPDX-License-Identifier: MIT
"""Native libv90modem stream endpoint: binary audio stdin/stdout; DATA over a socket."""
import argparse
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile

from configuration import ROOT, load_config, project_path
import library_tuning
import library_options
from error_control import POLICIES, validate_server_policy, LIB_RAW_MODES

MODES = ("v21", "b103", "b212", "v22-1200", "v22bis", "v23c", "v23-600",
         "v23-reverse", "v23-reverse-600", "v32", "v32bis",
         "v32bis-4800", "v32bis-7200", "v32bis-9600", "v32bis-12000", "v32bis-14400",
         "v32terbo", "v34", "vfc", "v90", "v92", "x2", "k56", "hst", "hst-xid")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
        epilog="Audio is headerless 8000 samples/s, 80 samples per block. "
               "No automatic pacing, SIP or sound-card driver; caller must provide the line clock.")
    parser.add_argument("role", choices=("caller", "answerer"))
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--format", choices=("g711", "lin-rx", "linear"), required=True)
    parser.add_argument("--law", choices=("ulaw", "alaw"), default="ulaw")
    parser.add_argument("--rx-unquantized", action="store_true",
                        help="Answerer receives linear samples not previously G.711 quantized")
    parser.add_argument("--error-control", choices=POLICIES, default="auto")
    parser.add_argument("--compression", choices=("auto", "none", "v42bis", "v44"), default="auto")
    parser.add_argument("--tuning", action="append", default=[], metavar="FIELD=VALUE")
    parser.add_argument("--library-option", action="append", choices=tuple(library_options.OPTIONS), default=[])
    data = parser.add_mutually_exclusive_group(required=True)
    data.add_argument("--data-socket", type=Path, help="Connect to an external Unix stream socket")
    data.add_argument("--data-fd", type=int, help="Already-open inherited bidirectional stream socket")
    data.add_argument("--echo", action="store_true", help="Native answerer DATA echo")
    parser.add_argument("--spectrum-dir", type=Path, help="New directory for native startup RX/TX V9SP")
    args = parser.parse_args(argv)
    try:
        if sys.stdin.isatty() or sys.stdout.isatty():
            raise ValueError("Binary audio requires redirected stdin and stdout")
        caller = args.role == "caller"
        if caller and args.echo:
            raise ValueError("--echo is answerer-only; caller needs a DATA socket")
        if args.rx_unquantized and (caller or args.format == "g711"):
            raise ValueError("--rx-unquantized requires a linear answering input")
        if caller and args.mode in ("x2", "k56") and args.format != "g711":
            raise ValueError("The proprietary digital test caller requires exact G.711 codewords")
        if caller and args.mode == "hst":
            raise ValueError("Direct HST is answerer-only; use hst-xid for origination")
        if caller and args.error_control == "mnp":
            raise ValueError("Generic MNP cannot originate")
        if caller and args.error_control == "raw" and args.mode not in LIB_RAW_MODES:
            raise ValueError("RAW requires a supported native legacy mode")
        if not caller:
            validate_server_policy("libv90modem", args.mode, args.error_control)
        if args.compression != "auto" and (args.error_control != "lapm" or args.mode not in ("v34","v90","v92")):
            raise ValueError("Explicit compression requires native V.34/V.90/V.92 LAPM")
        options = library_options.validate(args.library_option, "libv90modem", "libv90modem", args.mode)
        for option in options:
            if library_options.OPTIONS[option][1] not in ("both", args.role):
                raise ValueError("Library option is not applicable to this stream role: " + option)
        tuning = library_tuning.settings(args.tuning, "libv90modem", args.mode, args.role,
                                         args.error_control, args.compression)
        if "startup_spectrum" in tuning:
            raise ValueError("Use --spectrum-dir for stream spectrum capture")
        if not caller and args.mode in ("v90","v92","x2","k56") and args.format == "linear":
            print("[WARNING] PCM downstream needs exact codewords; linear output alone cannot guarantee that.",file=sys.stderr)
        repo = project_path(load_config()["servers"]["libv90modem"]["repository"])
        archive = repo / "build/libv90modem.a"
        if not archive.is_file():
            raise ValueError("Library not built; run ./lab build libv90modem")
        # No inherited private profile settings from an earlier experiment.
        env = {k:v for k,v in os.environ.items() if not k.startswith("MODEMLAB_LIB_")}
        env.update(MODEMLAB_LIB_STREAM_FORMAT=args.format,
                   MODEMLAB_LIB_STREAM_UNQUANTIZED="1" if args.rx_unquantized else "0",
                   MODEMLAB_LIB_G711=args.law, MODEMLAB_LIB_COMPRESSION=args.compression,
                   MODEMLAB_LIB_OPTIONS=format(library_options.mask(options,args.role),"x"),
                   MODEMLAB_LIB_RECOVERY="off", MODEMLAB_LIB_CLEARDOWN="0")
        if args.spectrum_dir:
            directory = args.spectrum_dir.expanduser().resolve()
            directory.mkdir(mode=0o700, parents=False, exist_ok=False)
            tuning["startup_spectrum"] = 1
            env.update(MODEMLAB_LIB_SPEC_RX=str(directory/"rx.v9sp"),
                       MODEMLAB_LIB_SPEC_TX=str(directory/"tx.v9sp"))
        env.update(library_tuning.environment(tuning))
        with tempfile.TemporaryDirectory(prefix="modemlab-stream-") as tmp:
            bridge = Path(tmp)/"bridge"
            subprocess.run(shlex.split(os.environ.get("CC","cc")) + [
                "-O2","-std=c99","-Wall","-Wextra","-I"+str(repo/"include"),
                str(ROOT/"runners/bridges/libv90_bridge.c"),str(archive),"-lm","-o",str(bridge)],
                stdout=sys.stderr, check=True, timeout=120)
            command = [str(bridge),args.mode,args.error_control]
            conn = None
            try:
                fd = args.data_fd
                if args.data_socket:
                    conn = socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
                    conn.settimeout(10)
                    conn.connect(str(args.data_socket.expanduser().resolve()))
                    conn.settimeout(None)
                    fd = conn.fileno()
                if fd is not None:
                    if fd < 3:
                        raise ValueError("DATA descriptor must be at least 3")
                    # Duplicate only for validation; the inherited descriptor remains owned by its host.
                    with socket.socket(fileno=os.dup(fd)) as check:
                        if check.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE) != socket.SOCK_STREAM:
                            raise ValueError("DATA must be a connected stream socket")
                        check.getpeername()
                    command += ["--originate" if caller else "--answer-dte",str(fd)]
                print(f"Native library stream: {args.role} {args.mode}, {args.format}, {args.law}",file=sys.stderr,flush=True)
                return subprocess.run(command,env=env,pass_fds=() if fd is None else (fd,)).returncode
            finally:
                if conn is not None:
                    conn.close()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print("[ERROR]",exc,file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
