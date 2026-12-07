"""Direct SIP interoperability self-test."""

import argparse
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runners/common"))

from configuration import load_config
from orchestrator import execute_one
from software_call import build_software_plan
from roundtrip import parse_size, parse_rate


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
        config = load_config()
        args.modem = "dmodem"
        args.server = "v90modem"
        args.mode = "v34"
        args.client_mode = "v34"
        args.error_control = "auto"
        args.startup_timeout = 20

        plan = build_software_plan(config, args)
        plan["selftest"] = True

        report, archived, _ = execute_one(config, plan)

        return 0 if report["success"] and archived else 1

    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
