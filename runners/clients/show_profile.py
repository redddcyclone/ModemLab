"""Display the resolved AT configuration without opening a modem."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "runners/common"))

from configuration import load_config
from error_control import add_option, select_policy
from modem_profiles import resolve_modem
from serial_modem import build_initialization


def main():
    parser = argparse.ArgumentParser(
        description="Inspect a resolved hardware profile"
    )

    parser.add_argument("modem")
    parser.add_argument("--mode", default="auto")

    add_option(parser)

    args = parser.parse_args()

    try:
        config = load_config()

        if args.modem not in config.get("modems", {}):
            raise ValueError(
                f"Unknown modem: {args.modem}"
            )

        modem = resolve_modem(
            config["modems"][args.modem]
        )

        modem["error_control_policy"] = select_policy(
            config, args.error_control
        )

        commands = build_initialization(
            modem, args.mode
        )

        print(
            "Error-control policy: "
            + modem["error_control_policy"]
        )

        print(f"Modem: {args.modem}")
        print(f"Profile: {modem['profile']}")
        print(f"Description: {modem['profile_description']}")
        print(f"RTS/CTS: {modem['rtscts']}")
        print(f"Mode requested: {args.mode}")

        print(
            "Available client modes: "
            + ", ".join(
                ["auto"] + sorted(
                    modem["mode_commands"]
                )
            )
        )

        print("\n===== AT INITIALIZATION =====")

        for command in commands:
            print(command)

        print(
            "Online diagnostics: "
            + (
                "enabled"
                if modem["online_diagnostics"]
                else "disabled"
            )
        )

        print("\n===== POST-CALL DIAGNOSTICS =====")

        if modem["diagnostic_commands"]:
            for command in modem["diagnostic_commands"]:
                print(command)
        else:
            print("Disabled")

        print(
            "\n[OK] Profile valid; no serial device opened"
        )

        return 0

    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
