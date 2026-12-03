"""Hardware profile resolution and validation tests."""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "runners/common"))
sys.path.insert(0, str(ROOT / "runners/clients"))

from configuration import load_config
from lab_cli import new_bundle, archive_bundle
from modem_profiles import resolve_modem, load_profile
from serial_modem import build_initialization


def run():
    config = load_config()

    directory = new_bundle(
        config, "profile-selftest"
    )

    results = []

    def test(name, callback):
        entry = {
            "test": name,
            "passed": False,
        }

        try:
            details = callback()

            if details is not None:
                entry["details"] = details

            entry["passed"] = True

        except Exception as exc:
            entry["error"] = str(exc)

        results.append(entry)

        print(
            f"[{'PASS' if entry['passed'] else 'FAIL'}] "
            f"{name}",
            flush=True,
        )

    def rejects(callback):
        try:
            callback()

        except ValueError:
            return

        raise AssertionError(
            "Invalid configuration was accepted"
        )

    def courier():
        modem = resolve_modem({
            "profile": "usr-courier",
            "rtscts": True,
        })

        commands = build_initialization(
            modem, "auto"
        )

        for command in (
            "AT&B1",
            "AT&H1",
            "AT&R2",
            "AT&I0",
            "AT&C1",
            "AT&D2",
        ):
            assert command in commands

        assert "x2" not in modem["mode_commands"]

        return commands

    def sportster():
        modem = resolve_modem({
            "profile": "usr-sportster",
        })

        commands = build_initialization(
            modem, "auto"
        )

        assert "AT&B1" in commands
        assert "ATS6=2" in commands

        assert commands.index("AT&F1") < (
            commands.index("ATS6=2")
        )

        assert commands.index("ATX3") < (
            commands.index("ATS6=2")
        )

        assert not any(
            command.startswith("ATS32=")
            for command in commands
        )

        return commands

    def agere():
        modem = resolve_modem({
            "profile": "agere",
        })

        output = {}

        for mode in ("v90", "v92", "v34"):
            commands = build_initialization(
                modem, mode
            )

            assert "AT&K3" in commands
            assert r"AT\N3" in commands

            assert (
                f"AT+MS={mode.upper()},0"
                in commands
            )

            output[mode] = commands

        return output

    def generic():
        modem = resolve_modem({})

        assert modem["profile"] == "generic"
        assert modem["init_commands"] == []
        assert modem["mode_commands"] == {}

        return build_initialization(
            modem, "auto"
        )

    def overrides():
        modem = resolve_modem({
            "profile": "agere",
            "init_commands": ["ATX4"],
            "mode_commands": {
                "v90": ["AT+MS=V90,1"],
            },
        })

        assert modem["init_commands"] == ["ATX4"]

        assert modem["mode_commands"]["v90"] == [
            "AT+MS=V90,1"
        ]

        assert modem["mode_commands"]["v92"] == [
            "AT+MS=V92,0"
        ]

        return modem

    def connection_settings():
        modem = resolve_modem({
            "profile": "usr-courier",
            "serial": "loop://",
            "baudrate": 57600,
            "phone_line": "test",
        })

        assert modem["serial"] == "loop://"
        assert modem["baudrate"] == 57600
        assert modem["phone_line"] == "test"

    def flow_control():
        rejects(
            lambda: resolve_modem({
                "profile": "usr-courier",
                "rtscts": False,
            })
        )

    def invalid_profiles():
        for name in (
            "../generic",
            "/generic",
            "missing-profile",
            "",
        ):
            rejects(
                lambda: load_profile(name)
            )

    def invalid_commands():
        rejects(
            lambda: resolve_modem({
                "profile": "generic",
                "init_commands": ["ATZ\rATD99"],
            })
        )

        rejects(
            lambda: resolve_modem({
                "profile": "generic",
                "mode_commands": {
                    "v90": [],
                },
            })
        )

    def invalid_mode():
        modem = resolve_modem({
            "profile": "usr-courier",
        })

        rejects(
            lambda: build_initialization(
                modem, "x2"
            )
        )

    def custom_profile():
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)

            (base / "custom.toml").write_text(
                'description = "Custom modem"\n'
                'init_commands = ["ATX3"]\n',
                encoding="utf-8",
            )

            modem = resolve_modem(
                {"profile": "custom"},
                directory=base,
            )

            assert modem["init_commands"] == [
                "ATX3"
            ]

            (base / "invalid.toml").write_text(
                'serial = "COM1"\n',
                encoding="utf-8",
            )

            rejects(
                lambda: load_profile(
                    "invalid", directory=base
                )
            )

    def local_configuration():
        resolved = {}

        for name, modem in config.get(
            "modems", {}
        ).items():

            settings = resolve_modem(modem)

            commands = build_initialization(
                settings, "auto"
            )

            resolved[name] = {
                "profile": settings["profile"],
                "commands": commands,
                "modes": sorted(
                    settings["mode_commands"]
                ),
            }

        return resolved

    def factory_baseline():
        expected = {
            "usr-courier": [
                "AT&F1",
                "ATQ0V1E0",
            ],
            "usr-sportster": [
                "AT&F1",
                "ATQ0V1E0",
            ],
            "agere": [
                "AT&F",
                "ATQ0V1E0",
                "ATM0",
            ],
        }

        output = {}

        for profile, reset in expected.items():
            for policy in ("auto", "raw", "lapm"):
                modem = resolve_modem({
                    "profile": profile,
                    "error_control_policy": policy,
                })

                commands = build_initialization(
                    modem, "auto"
                )

                assert commands[:2] == [
                    "ATQ0V1E0", "AT"
                ]

                assert commands[2:2 + len(reset)] == reset

                assert commands[-4:] == [
                    "ATE0Q0V1",
                    "AT&C1",
                    "AT&D2",
                    "ATS0=0",
                ]

                assert not any(
                    command.startswith("AT&W")
                    or command.startswith("ATZ")
                    for command in commands
                )

                output[f"{profile}/{policy}"] = commands

        return output

    def factory_local_overrides():
        modem = resolve_modem({
            "profile": "usr-sportster",
            "init_commands": ["ATM0", "ATX3"],
        })

        commands = build_initialization(modem, "auto")

        assert commands[:6] == [
            "ATQ0V1E0",
            "AT",
            "AT&F1",
            "ATQ0V1E0",
            "ATM0",
            "ATX3",
        ]

        modem = resolve_modem({
            "profile": "agere",
            "init_commands": ["ATX3"],
        })

        commands = build_initialization(
            modem, "v90"
        )

        assert commands.index("AT&F") < (
            commands.index("ATM0")
        )

        assert commands.index("ATM0") < (
            commands.index("AT+MS=V90,0")
        )

        modem = resolve_modem({
            "profile": "usr-courier",
            "reset_commands": [],
        })

        commands = build_initialization(modem, "auto")

        assert "AT&F1" not in commands

        modem = resolve_modem({})

        assert modem["reset_commands"] == []

        rejects(
            lambda: resolve_modem({
                "profile": "generic",
                "reset_commands": ["AT&F\rATD99"],
            })
        )

    tests = [
        ("factory_baseline", factory_baseline),
        ("factory_local_overrides", factory_local_overrides),
        ("courier_profile", courier),
        ("sportster_profile", sportster),
        ("agere_profile", agere),
        ("generic_profile", generic),
        ("local_overrides", overrides),
        ("preserve_connection_settings", connection_settings),
        ("enforce_hardware_flow_control", flow_control),
        ("invalid_profile_names", invalid_profiles),
        ("invalid_at_commands", invalid_commands),
        ("reject_unsupported_modulation", invalid_mode),
        ("custom_profile", custom_profile),
        ("local_configuration", local_configuration),
    ]

    for name, callback in tests:
        test(name, callback)

    passed = sum(
        entry["passed"]
        for entry in results
    )

    summary = {
        "passed": passed,
        "total": len(tests),
        "success": passed == len(tests),
        "tests": results,
    }

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"\nPassed: {passed}/{len(tests)}",
        flush=True,
    )

    archived = archive_bundle(directory)

    return (
        0 if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(run())
