"""Opt-in root-only real pppd/IPCP/ping experiment in two private Linux namespaces."""
import argparse
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runners/common"))
from ppp_server import Session, executable, evidence


def command(*args):
    subprocess.run(args, check=True, timeout=20)


def main():
    if os.geteuid() != 0:
        print("SKIP: kernel PPP experiment requires root")
        return 77
    if not all(shutil.which(x) for x in ("ip", "ping")):
        print("SKIP: iproute2 and ping required")
        return 77
    try:
        pppd = executable()
        with open("/dev/ppp", "rb+"):
            pass
    except (OSError, RuntimeError) as exc:
        print(f"SKIP: kernel PPP unavailable: {exc}")
        return 77

    namespaces = ["ml-ppp-a-" + str(os.getpid()), "ml-ppp-b-" + str(os.getpid())]
    created = []
    sessions = []
    try:
        for ns in namespaces:
            try:
                command("ip", "netns", "add", ns)
            except subprocess.CalledProcessError:
                print("SKIP: isolated network namespaces unavailable")
                return 77
            created.append(ns)
            command("ip", "-n", ns, "link", "set", "lo", "up")
        with tempfile.TemporaryDirectory(prefix="modemlab-ppp-kernel-") as tmp:
            root = Path(tmp)
            left, right = socket.socketpair()
            try:
                for index, endpoint in enumerate((left, right)):
                    directory = root / str(index)
                    directory.mkdir()
                    args = argparse.Namespace(ppp_local=f"10.77.0.{index + 1}",
                                              ppp_peer=f"10.77.0.{2 - index}",
                                              ppp_dns=[], ppp_auth="none")
                    session = Session(args, directory, ["ip", "netns", "exec", namespaces[index]] + pppd)
                    sessions.append(session)
                    session.start(endpoint.fileno())
                    endpoint.close()
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline:
                    if any(s.poll() for s in sessions):
                        raise RuntimeError("pppd exited before IPCP")
                    if all(s.reported_up for s in sessions):
                        break
                    time.sleep(0.2)
                else:
                    raise RuntimeError("IPCP timeout")
                for i, ns in enumerate(namespaces):
                    command("ip", "netns", "exec", ns, "ping", "-c", "3", "-W", "2", f"10.77.0.{2-i}")
                results = [s.finish("hold_timeout") for s in sessions]
                if not all(r["established"] and r["success"] for r in results):
                    raise RuntimeError(f"PPP termination failed: {results}")
                for ns in namespaces:
                    links = subprocess.check_output(["ip", "-n", ns, "-o", "link", "show"], text=True)
                    if any(": ppp" in line for line in links.splitlines()):
                        raise RuntimeError("PPP interface survived pppd shutdown")
                print("PASS: two real pppd processes, matching IPCP, bidirectional ping, clean shutdown")
                return 0
            finally:
                left.close()
                right.close()
                for session in sessions:
                    try:
                        if session.path.exists():
                            print(session.path.read_text(errors="replace"))
                        session.finish("error")
                    except Exception as exc:
                        print(f"PPP cleanup: {exc}", file=sys.stderr)
    finally:
        for ns in reversed(created):
            result = subprocess.run(["ip", "netns", "pids", ns], capture_output=True, text=True)
            for pid in result.stdout.split():
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            subprocess.run(["ip", "netns", "del", ns], check=True, timeout=20)


if __name__ == "__main__":
    sys.exit(main())
