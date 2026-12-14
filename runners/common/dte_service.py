"""Attach a user-selected local program to a connected binary DTE.

Reuse the PPP transport, not its authentication, privileges or result semantics.
The child receives the modem data stream on stdin/stdout, stderr is archived.
"""
import os
import shlex
import shutil
import signal
import subprocess
import time
import ppp_server


def add_option(parser):
    parser.add_argument("--dte-command", metavar="COMMAND",
                        help="Run a local program on connected DATA instead of echo/PPP (no shell)")


def enabled(args):
    return bool(args.ppp or getattr(args, "dte_command", None))


def result_key(args):
    return "ppp" if args.ppp else "dte_service"


def validate(args, parser):
    value = getattr(args, "dte_command", None)
    if value is None:
        return
    if args.ppp or args.smoke or getattr(args, "echo", False) or getattr(args, "expected_bytes", None) is not None:
        parser.error("--dte-command replaces echo/PPP and requires a real call")
    try:
        command = shlex.split(value)
        if not command:
            raise ValueError("Empty DTE command")
        path = shutil.which(command[0])
        if not path:
            raise ValueError("DTE executable not found: " + command[0])
        args.dte_argv = [os.path.abspath(path), *command[1:]]
    except ValueError as exc:
        parser.error(str(exc))
    # The existing external DTE adapter is for asynchronous byte streams,
    # not arbitrary synchronous/framed bit channels.
    if args.mode not in ("v21", "b103", "b212", "v22", "v22-1200", "v22bis",
                         "v32", "v32bis", "v34", "v90", "v92", "vfc", "x2", "k56", "k56flex", "hst"):
        parser.error("External DTE command requires a conventional asynchronous full-duplex mode")


class CommandSession(ppp_server.Session):
    def __init__(self, args, directory):
        self.args = args
        self.path = directory / "dte-service.log"
        self.command = args.dte_argv
        self.process = None
        self.parent = self.child = None
        self.started = None
        self.final_result = None

    def start(self, fd=None):
        if self.process is not None:
            return
        if fd is None:
            fd = self.parent.fileno()
        with self.path.open("wb") as log:
            self.process = subprocess.Popen(self.command, stdin=fd, stdout=fd, stderr=log,
                                            start_new_session=True)
        self.started = time.monotonic()
        print("[DTE] Local application started", flush=True)

    def poll(self):
        return self.process is not None and self.process.poll() is not None

    def finish(self, reason):
        if self.final_result is not None:
            return self.final_result
        self.close_child()
        if self.parent is not None:
            self.parent.close()
            self.parent = None
        forced = False
        if self.process is not None:
            if self.process.poll() is None:
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(self.process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        self.process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        forced = True
                        try:
                            os.killpg(self.process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        self.process.wait(timeout=5)
            # Terminate descendants which retained the DTE even if the
            # session leader exited normally.
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        rc = self.process.returncode if self.process is not None else None
        result = {"started": self.process is not None, "returncode": rc,
                  "end_reason": "application_exited" if reason == "pppd_exited" else reason,
                  "forced_cleanup": forced,
                  "success": rc == 0 and not forced and reason not in ("error", "interrupted")}
        self.final_result = result
        print(f"[DTE] Application rc={rc}; end={result['end_reason']}", flush=True)
        return result


def session(args, directory):
    if args.ppp:
        return ppp_server.Session(args, directory, args.ppp_command)
    return CommandSession(args, directory)
