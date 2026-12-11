# SPDX-License-Identifier: MIT
"""Shared native qualification safeguards (Linux/WSL)."""
import os
import signal
import subprocess
import time


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def direct_environment(env):
    return {k: v for k, v in env.items()
            if not k.startswith(("DSP_", "SIP_", "DMODEM_"))}


def install_cancel_handler():
    def cancelled(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, cancelled)


def run_logged(command, logfile, cwd, env, timeout):
    print("$", " ".join(map(str, command)), flush=True)
    with logfile.open("wb") as log:
        process = subprocess.Popen(
            list(map(str, command)), cwd=cwd, env=env,
            stdin=subprocess.DEVNULL, stdout=log,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
        try:
            deadline = time.monotonic() + timeout
            next_progress = time.monotonic() + 30
            while True:
                rc = process.poll()
                if rc is not None:
                    break
                now = time.monotonic()
                remaining = deadline - now
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                if now >= next_progress:
                    print("[RUNNING]", logfile.name, flush=True)
                    next_progress = now + 30
                # Keep signal delivery outside a long subprocess.wait().
                time.sleep(min(0.1, remaining))
        except BaseException as exc:
            # Kill the whole group, including compiler/test descendants.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            if not isinstance(exc, subprocess.TimeoutExpired):
                raise
            log.write(f"\n[ERROR] Timeout after {timeout} seconds\n".encode())
            rc = 124
    if rc:
        print(logfile.read_text(errors="replace")[-6000:], flush=True)
    return rc
