"""Windows serial mapping and bridge supervisor tests."""

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "windows"))
sys.path.insert(0, str(ROOT / "runners/common"))

from configuration import load_config
from lab_cli import new_bundle, archive_bundle

from serial_map import (
    validate,
    read_map,
    urls,
    compare,
    present,
    specifications,
    parse_mapping,
    run_group,
    export_kit,
    KIT,
)


def main():
    directory = new_bundle(
        load_config(),
        "windows-map-selftest",
    )

    example = read_map(
        ROOT / "windows/serial.example.json"
    )

    results = []

    def check(name, callback):
        try:
            callback()

            results.append({
                "test": name,
                "passed": True,
            })

            print(f"[PASS] {name}", flush=True)

        except Exception as exc:
            results.append({
                "test": name,
                "passed": False,
                "error": repr(exc),
            })

            print(
                f"[FAIL] {name}: {exc!r}",
                flush=True,
            )

    def rejected(callback):
        try:
            callback()
        except ValueError:
            return

        raise AssertionError(
            "Invalid configuration accepted"
        )

    def valid_map():
        assert len(example["ports"]) == 3

        assert urls(example)["courier"] == (
            "rfc2217://127.0.0.1:7000?timeout=3"
        )

        specs = specifications(example)

        assert len(specs) == 3
        assert "--device" in specs[0][1]
        assert "--allow" in specs[0][1]

    def duplicate_com():
        data = copy.deepcopy(example)
        data["ports"]["sportster"]["device"] = "com3"

        rejected(lambda: validate(data))

    def duplicate_tcp():
        data = copy.deepcopy(example)
        data["ports"]["sportster"]["port"] = 7000

        rejected(lambda: validate(data))

    def invalid_endpoints():
        for device, port in (
            ("ttyUSB0", 7000),
            ("COM0", 7000),
            ("COM3", 0),
            ("COM3", 65536),
            ("COM3", True),
        ):
            data = copy.deepcopy(example)

            data["ports"] = {
                "test": {
                    "device": device,
                    "port": port,
                },
            }

            rejected(lambda: validate(data))

        data = copy.deepcopy(example)

        data["ports"]["CON"] = {
            "device": "COM12",
            "port": 7012,
        }

        rejected(lambda: validate(data))

        data = copy.deepcopy(example)

        data["ports"]["Courier"] = {
            "device": "COM12",
            "port": 7012,
        }

        rejected(lambda: validate(data))

    def network_restrictions():
        for bind, allow in (
            ("0.0.0.0", ["127.0.0.1/32"]),
            ("192.0.2.1", []),
            ("192.0.2.1", ["0.0.0.0/0"]),
            ("224.0.0.1", ["192.0.2.2/32"]),
        ):
            data = copy.deepcopy(example)
            data["bind"] = bind
            data["allow"] = allow

            rejected(lambda: validate(data))

        data = copy.deepcopy(example)

        data["bind"] = "192.0.2.1"
        data["allow"] = ["192.0.2.2/32"]

        assert validate(data)["bind"] == "192.0.2.1"

    def duplicate_json():
        path = directory / "duplicate.json"

        path.write_text(
            '{"bind":"127.0.0.1",'
            '"bind":"192.0.2.1",'
            '"ports":{}}'
        )

        rejected(lambda: read_map(path))

    def missing_port():
        present(
            example,
            ["COM3", "com4", "COM5"],
        )

        rejected(
            lambda: present(
                example, ["COM3", "COM4"]
            )
        )

    def mapping_arguments():
        parsed = parse_mapping([
            "courier=COM12:7000",
            "agere=COM19:7002",
        ])

        assert parsed["courier"]["device"] == "COM12"
        assert parsed["agere"]["port"] == 7002

        rejected(
            lambda: parse_mapping([
                "courier=COM3:7000",
                "courier=COM4:7001",
            ])
        )

    def config_comparison():
        config = {
            "modems": {
                name: {"serial": url}
                for name, url in urls(example).items()
            }
        }

        assert not compare(example, config)

        config["modems"]["agere"]["serial"] = "/dev/ttyUSB0"

        assert compare(example, config) == ["agere"]

    def portable_kit():
        destination = directory / "kit"

        export_kit(destination)

        actual = {
            str(path.relative_to(destination))
            for path in destination.rglob("*")
            if path.is_file()
        }

        assert actual == set(KIT)
        assert not (
            destination / "windows/serial.local.json"
        ).exists()

        for relative in KIT:
            assert (
                destination / relative
            ).read_bytes() == (
                ROOT / relative
            ).read_bytes()

        try:
            export_kit(destination)
        except FileExistsError:
            return

        raise AssertionError(
            "Existing kit was overwritten"
        )

    def independent_processes():
        case = directory / "processes"
        case.mkdir()

        fixture = (
            "import signal,time,sys;"
            "signal.signal(signal.SIGINT,"
            "lambda *a:sys.exit(0));"
            "print(sys.argv[1],flush=True);"
            "time.sleep(30)"
        )

        specs = [
            (
                name,
                [sys.executable, "-c", fixture, name],
                name,
            )
            for name in ("first", "second")
        ]

        processes = run_group(
            specs,
            case,
            startup=3,
            monitor=False,
        )

        assert len(processes) == 2

        assert all(
            process.returncode == 0
            for process in processes
        )

    def startup_failure():
        case = directory / "startup-failure"
        case.mkdir()

        specs = [
            (
                "broken",
                [
                    sys.executable,
                    "-c",
                    "raise SystemExit(1)",
                ],
                "READY",
            ),
        ]

        try:
            run_group(
                specs,
                case,
                startup=2,
                monitor=False,
            )

        except RuntimeError:
            return

        raise AssertionError(
            "Failed bridge accepted"
        )

    checks = (
        ("valid_map", valid_map),
        ("duplicate_com", duplicate_com),
        ("duplicate_tcp", duplicate_tcp),
        ("invalid_endpoints", invalid_endpoints),
        ("network_restrictions", network_restrictions),
        ("duplicate_json_keys", duplicate_json),
        ("missing_serial_port", missing_port),
        ("mapping_arguments", mapping_arguments),
        ("linux_config_comparison", config_comparison),
        ("portable_windows_kit", portable_kit),
        ("independent_processes", independent_processes),
        ("startup_failure", startup_failure),
    )

    for name, callback in checks:
        check(name, callback)

    passed = sum(
        entry["passed"]
        for entry in results
    )

    summary = {
        "passed": passed,
        "total": len(checks),
        "success": passed == len(checks),
        "tests": results,
    }

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"\nPassed: {passed}/{len(checks)}",
        flush=True,
    )

    archived = archive_bundle(directory)

    return (
        0
        if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
