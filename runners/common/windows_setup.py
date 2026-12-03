"""Prepare the managed native Windows serial bridge from WSL."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from configuration import ROOT, load_config

sys.path.insert(0, str(ROOT / "windows"))

from serial_map import (
    compare,
    export_kit,
    parse_mapping,
    read_map,
    urls,
    validate,
)

LOCAL = ROOT / "windows/bridge.local.json"

PYTHON_CHECK = (
    "import sys; "
    "assert sys.platform == 'win32'; "
    "assert sys.version_info >= (3, 9); "
    "print('MODEMLAB_WINDOWS_PYTHON')"
)

SERIAL_CHECK = (
    "import sys, serial; "
    "from serial.tools import list_ports; "
    "assert sys.platform == 'win32'; "
    "assert sys.version_info >= (3, 9); "
    "print('Windows Python:', sys.version.split()[0]); "
    "print('PySerial:', serial.VERSION); "
    "print('Serial devices:', len(list_ports.comports()))"
)


def windows_path(path):
    return subprocess.check_output(
        ["wslpath", "-w", str(path)],
        text=True,
        encoding="utf-8",
        timeout=15,
    ).strip()


def linux_path(path):
    output = subprocess.check_output(
        ["wslpath", "-u", path],
        text=True,
        encoding="utf-8",
        timeout=15,
    ).strip()

    return Path(output)


def native_python():
    for name, arguments in (
        ("py.exe", ["-3"]),
        ("python.exe", []),
    ):
        executable = shutil.which(name)

        if not executable:
            continue

        command = [executable] + arguments

        try:
            result = subprocess.run(
                command + ["-c", PYTHON_CHECK],
                capture_output=True,
                text=True,
                timeout=20,
            )

        except (OSError, subprocess.TimeoutExpired):
            continue

        if (
            result.returncode == 0
            and "MODEMLAB_WINDOWS_PYTHON" in result.stdout
        ):
            return command

    raise RuntimeError(
        "Native Windows Python 3.9+ not found. "
        "Install Python on Windows with its launcher "
        "or expose python.exe to WSL interoperability."
    )


def local_appdata():
    powershell = shutil.which("powershell.exe")

    if not powershell:
        raise RuntimeError(
            "Windows PowerShell unavailable through WSL"
        )

    result = subprocess.check_output(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "[Console]::OutputEncoding = "
            "[System.Text.Encoding]::UTF8; "
            "[Environment]::GetFolderPath('LocalApplicationData')",
        ],
        encoding="utf-8-sig",
        timeout=20,
    ).strip()

    if not result:
        raise RuntimeError("Windows LOCALAPPDATA unavailable")

    path = linux_path(result)

    if not path.is_absolute() or not path.is_dir():
        raise RuntimeError("Invalid Windows LOCALAPPDATA path")

    return path / "ModemLab"


def existing_kit(previous):
    if previous is None:
        return None

    data = json.loads(previous.decode("utf-8"))
    kit = Path(data["kit"])

    if not kit.is_absolute():
        raise ValueError("Existing Windows kit path is not absolute")

    return kit


def select_map(previous, map_file=None, ports=()):
    if map_file is not None and ports:
        raise ValueError("Specify either --map or --port")

    if map_file is not None:
        mapping = read_map(Path(map_file).expanduser())

    elif ports:
        mapping = validate({
            "bind": "127.0.0.1",
            "allow": ["127.0.0.1/32"],
            "ports": parse_mapping(ports),
        })

    else:
        kit = existing_kit(previous)

        if kit is None:
            raise ValueError(
                "No existing managed kit. "
                "Specify --port NAME=COM:TCP or --map FILE."
            )

        mapping = read_map(
            kit / "windows/serial.local.json"
        )

    if (
        mapping["bind"] != "127.0.0.1"
        or mapping["allow"] != ["127.0.0.1/32"]
    ):
        raise ValueError(
            "Automatic WSL management requires "
            "127.0.0.1 and allow 127.0.0.1/32"
        )

    return mapping


def run_native(command, cwd):
    subprocess.run(
        command,
        cwd=cwd,
        check=True,
    )


def publish(pointer, previous, kit):
    """Publish a complete installation only after validation."""

    current = (
        pointer.read_bytes()
        if pointer.exists() else None
    )

    if current != previous:
        raise RuntimeError(
            "Managed bridge configuration changed during installation"
        )

    fd, temporary = tempfile.mkstemp(
        prefix=".bridge-", dir=pointer.parent
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"kit": str(kit)}, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())

        if previous is None:
            # Atomic initial creation without overwriting.
            os.link(temporary, pointer)
        else:
            os.replace(temporary, pointer)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def install(config, pointer=LOCAL, map_file=None, ports=()):
    previous = (
        pointer.read_bytes()
        if pointer.exists() else None
    )

    mapping = select_map(previous, map_file, ports)

    print("\n===== WINDOWS SERIAL MAPPING =====")

    if compare(mapping, config):
        raise ValueError(
            "Linux serial configuration does not match the map. "
            "Use the expected RFC2217 URLs printed above. "
            "No configuration was changed."
        )

    for name, entry in mapping["ports"].items():
        modem = config["modems"][name]
        baudrate = modem.get("baudrate", 115200)

        if baudrate != entry["baudrate"]:
            raise ValueError(
                f"Baudrate mismatch for {name}: "
                f"Linux={baudrate}, Windows={entry['baudrate']}"
            )

    launcher = native_python()
    base = local_appdata()
    base.mkdir(parents=True, exist_ok=True)

    kit = base / ("serial-kit-" + uuid.uuid4().hex)

    created = False
    published = False

    try:
        print("\n===== EXPORTING WINDOWS KIT =====", flush=True)

        export_kit(kit)
        created = True

        map_path = kit / "windows/serial.local.json"

        with map_path.open("x", encoding="utf-8") as stream:
            json.dump(mapping, stream, indent=2)
            stream.write("\n")

        venv = kit / "windows/.venv"

        print("\n===== NATIVE WINDOWS VENV =====", flush=True)

        run_native(
            launcher + ["-m", "venv", windows_path(venv)],
            kit,
        )

        python = venv / "Scripts/python.exe"

        if not python.is_file():
            raise RuntimeError(
                "Windows virtual environment was not created"
            )

        print("\n===== WINDOWS PYTHON REQUIREMENTS =====", flush=True)

        run_native(
            [
                str(python), "-m", "pip", "install",
                "-r", windows_path(kit / "requirements.txt"),
            ],
            kit,
        )

        print("\n===== WINDOWS PYTHON VALIDATION =====", flush=True)

        run_native(
            [str(python), "-c", SERIAL_CHECK],
            kit,
        )

        run_native(
            [
                str(python),
                windows_path(kit / "windows/serial_map.py"),
                "check",
            ],
            kit,
        )

        publish(pointer, previous, kit)
        published = True

    finally:
        if created and not published:
            shutil.rmtree(kit)

    print(f"[OK] Active Windows kit: {kit}")

    if previous is not None:
        print(
            f"[INFO] Previous kit retained: "
            f"{existing_kit(previous)}"
        )

    print("[INFO] Linux TOML preserved")
    print("[INFO] No physical serial port opened")
    print("[INFO] No networking or firewall settings changed")
    print("[INFO] Validate loopback: ./lab serial lease-test")

    return kit


def main():
    parser = argparse.ArgumentParser(description=__doc__)

    group = parser.add_mutually_exclusive_group()

    group.add_argument("--map", type=Path)
    group.add_argument(
        "--port",
        action="append",
        default=[],
        metavar="NAME=COM:TCP",
    )

    args = parser.parse_args()

    try:
        install(
            load_config(),
            map_file=args.map,
            ports=args.port,
        )

        return 0

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
