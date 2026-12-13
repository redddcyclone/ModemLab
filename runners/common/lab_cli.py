"""Configuration, inventory and serial diagnostics."""

import argparse
import importlib.metadata
import json
import re
import shutil
import subprocess
import sys
import time

from datetime import datetime
from pathlib import Path

from configuration import (
    ROOT,
    artifact_dir,
    config_path,
    load_config,
    modem_config,
    RESERVED_ORIGINATORS,
)


def run_command(args, timeout=20):
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        return result.stdout + result.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{exc}\n"


def bundle_component(value):
    # Keep arbitrary caller/profile labels out of filesystem paths.
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", str(value or "unknown")).strip(".-")[:80] or "unknown"


def route_prefix(caller, answerer, mode=None):
    parts = [bundle_component(caller), "to", bundle_component(answerer)]
    if mode:
        parts.append(bundle_component(mode))
    return "-".join(parts)


def new_bundle(config, prefix):
    base = artifact_dir(config)
    base.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )

    prefix = bundle_component(prefix)
    # mkdir reserves the name atomically; preserve existing archives and
    # partial files, including when multiple calls start in the same second.
    index = 1
    while True:
        suffix = "" if index == 1 else f"-{index:02d}"
        directory = base / f"{prefix}-{stamp}{suffix}"
        archive = directory.with_name(directory.name + ".tgz")
        if archive.exists() or archive.is_symlink():
            index += 1
            continue
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            index += 1
            continue
        if archive.exists() or archive.is_symlink():
            directory.rmdir()
            index += 1
            continue
        (directory / ".modemlab-bundle").write_text("ModemLab bundle v1\n")
        return directory


def archive_bundle(directory):
    return subprocess.run([
        str(ROOT / "runners/common/archive-bundle"),
        str(directory),
    ]).returncode


def check_config(config):
    errors = []

    modems = config.get("modems", {})
    servers = config.get("servers", {})

    if not modems:
        errors.append("No modems configured")

    if not servers:
        errors.append("No servers configured")

    print(f"Configuration: {config_path()}")
    print(f"Artifacts: {artifact_dir(config)}")

    print("\n===== MODEMS =====")

    for name, modem in modems.items():
        if name in RESERVED_ORIGINATORS:
            errors.append(f"Physical modem name is reserved: {name}")
        device = modem.get("serial") or "UNASSIGNED"
        baud = modem.get("baudrate", 115200)

        print(
            f"{name}: {modem.get('model', name)}"
            f" | {device} | {baud}"
        )

        if not isinstance(baud, int) or baud <= 0:
            errors.append(f"{name}: invalid baudrate")

    print("\n===== SERVERS =====")

    extensions = set()
    sip_ports = set()

    for name, server in servers.items():
        extension = str(server.get("extension", ""))
        port = server.get("sip_port")

        print(
            f"{name}: extension={extension}"
            f" SIP={port}"
        )

        if not extension:
            errors.append(
                f"{name}: missing extension"
            )
        elif extension in extensions:
            errors.append(
                f"Duplicate extension: {extension}"
            )

        extensions.add(extension)

        if not isinstance(port, int) or not 1 <= port <= 65535:
            errors.append(
                f"{name}: invalid SIP port"
            )
        elif port in sip_ports:
            errors.append(
                f"Duplicate SIP port: {port}"
            )

        sip_ports.add(port)

    if errors:
        for error in errors:
            print(f"[ERROR] {error}")
        return 1

    print("\n[OK] Configuration valid")
    return 0


def inventory(config):
    directory = new_bundle(config, "inventory")

    sections = [
        (
            "MODEMLAB",
            run_command([str(ROOT / "lab"), "status"]),
        ),
        ("OS", Path("/etc/os-release").read_text()
            if Path("/etc/os-release").exists()
            else "Unavailable"),
        ("KERNEL", run_command(["uname", "-a"])),
        ("CPU", run_command(["lscpu"])),
        ("MEMORY", run_command(["free", "-h"])),
        (
            "SUBMODULES",
            run_command([
                "git", "-C", str(ROOT),
                "submodule", "status",
            ]),
        ),
        ("UDP SOCKETS", run_command(["ss", "-lun"])),
    ]

    tools = [
        "gcc", "g++", "clang", "make", "cmake",
        "cargo", "rustc", "python3",
        "pkg-config", "tcpdump", "asterisk",
        "pppd", "socat",
    ]

    sections.append((
        "TOOLS",
        "\n".join(
            f"{tool}: {shutil.which(tool) or 'MISSING'}"
            for tool in tools
        ),
    ))

    devices = []

    for pattern in (
        "ttyUSB*", "ttyACM*", "ttyS*",
        "serial/by-id/*",
    ):
        devices.extend(
            str(path)
            for path in Path("/dev").glob(pattern)
        )

    sections.append((
        "SERIAL DEVICES",
        "\n".join(sorted(devices)) or "None",
    ))

    context = config.get(
        "asterisk", {}
    ).get("context")

    asterisk = shutil.which("asterisk")

    if asterisk and context:
        sections.append((
            "ASTERISK",
            run_command([
                asterisk, "-rx",
                f"dialplan show {context}",
            ]),
        ))

    report = "\n\n".join(
        f"===== {name} =====\n{content}"
        for name, content in sections
    ) + "\n"

    (directory / "inventory.txt").write_text(
        report, encoding="utf-8"
    )

    print(report)

    return archive_bundle(directory)


def serial_list(config):
    from serial.tools import list_ports

    print("===== LOCAL SERIAL PORTS =====")

    ports = sorted(list_ports.comports())

    for port in ports:
        print(
            f"{port.device:<24}"
            f" {port.description}"
            f" | {port.hwid}"
        )

    if not ports:
        print("No local serial ports detected")

    print("\n===== CONFIGURED MODEMS =====")

    for name, modem in config.get("modems", {}).items():
        print(
            f"{name:<16}"
            f" {modem.get('serial') or 'UNASSIGNED'}"
        )

    return 0


def serial_probe(config, name):
    import serial

    modem = modem_config(config, name)
    device = modem.get("serial")

    if not device:
        print(f"[ERROR] Serial port not assigned: {name}")
        return 1

    directory = new_bundle(
        config, f"serial-probe-{name}"
    )

    result = {
        "modem": name,
        "model": modem.get("model"),
        "serial": device,
        "baudrate": modem.get("baudrate", 115200),
        "commands": [],
        "success": False,
    }

    transcript = []
    port = None

    try:
        port = serial.serial_for_url(
            device,
            baudrate=result["baudrate"],
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            rtscts=modem.get("rtscts", True),
            xonxoff=False,
            timeout=0.1,
            write_timeout=(
                None
                if device.startswith("rfc2217://")
                else 10
            ),
            do_not_open=True,
        )

        port.dtr = True
        port.open()

        time.sleep(0.5)

        result["pyserial"] = (
            importlib.metadata.version("pyserial")
        )

        for signal in ("cts", "dsr", "cd", "ri"):
            try:
                result[signal] = bool(
                    getattr(port, signal)
                )
            except Exception:
                result[signal] = None

        commands = modem.get(
            "probe_commands",
            ["AT", "ATI", "ATI3", "ATI7"],
        )

        for command in commands:
            port.reset_input_buffer()

            port.write(
                command.encode("ascii") + b"\r"
            )

            deadline = time.monotonic() + 5
            received = bytearray()
            status = "TIMEOUT"

            while time.monotonic() < deadline:
                received.extend(
                    port.read(port.in_waiting or 1)
                )

                lines = re.split(
                    rb"[\r\n]+", received
                )

                complete = lines[:-1]

                for line in complete:
                    value = line.strip().upper()

                    if value in (b"OK", b"0"):
                        status = "OK"
                    elif value in (
                        b"ERROR", b"4",
                        b"NO CARRIER", b"3",
                    ):
                        status = "ERROR"

                if status != "TIMEOUT":
                    break

            text = received.decode(
                "ascii", errors="replace"
            )

            entry = {
                "command": command,
                "status": status,
                "response": text,
            }

            result["commands"].append(entry)

            block = (
                f"> {command}\n"
                f"{text}\n"
                f"[{status}]\n"
            )

            print(block)
            transcript.append(block)

            if command == "AT":
                result["success"] = status == "OK"

                if not result["success"]:
                    break

    except (Exception, KeyboardInterrupt) as exc:
        result["error"] = str(exc) or type(exc).__name__
        result["success"] = False

        print(f"[ERROR] {result['error']}")
        transcript.append(result["error"])

    finally:
        if port is not None:
            try:
                port.close()
            except Exception as exc:
                result["close_error"] = str(exc)

        (directory / "serial.log").write_text(
            "\n".join(transcript),
            encoding="utf-8",
        )

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

    archived = archive_bundle(directory)

    return 0 if result["success"] and archived == 0 else 1


def main():
    parser = argparse.ArgumentParser(
        description="ModemLab common tools"
    )

    sub = parser.add_subparsers(
        dest="command", required=True
    )

    sub.add_parser("check")
    sub.add_parser("inventory")
    sub.add_parser("serial-list")

    probe = sub.add_parser("serial-probe")
    probe.add_argument("modem")

    args = parser.parse_args()

    try:
        config = load_config()

        if args.command == "check":
            return check_config(config)

        if args.command == "inventory":
            return inventory(config)

        if args.command == "serial-list":
            return serial_list(config)

        if args.command == "serial-probe":
            return serial_probe(config, args.modem)

    except ImportError as exc:
        print(f"[ERROR] Missing dependency: {exc}")
        print("Run ./lab setup")
        return 1

    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
