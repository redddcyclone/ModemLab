"""Configure and supervise Windows RFC 2217 serial bridges."""

import argparse
import ipaddress
import json
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "runners/bridges/rfc2217_bridge.py"
DEFAULT = ROOT / "windows/serial.local.json"

KIT = (
    "windows/serial_map.py",
    "windows/serial.example.json",
    "windows/README.md",
    "runners/bridges/rfc2217_bridge.py",
    "requirements.txt",
)


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")

    bind = ipaddress.IPv4Address(data["bind"])

    if (
        bind.is_unspecified
        or bind.is_multicast
        or str(bind) == "255.255.255.255"
    ):
        raise ValueError(
            "Use a specific unicast IPv4 interface"
        )

    allowed = data.get("allow", [])

    if not isinstance(allowed, list):
        raise ValueError("allow must be an array")

    if not allowed and bind.is_loopback:
        allowed = ["127.0.0.1/32"]

    nets = [
        ipaddress.IPv4Network(n)
        for n in allowed
    ]

    if not nets or any(n.prefixlen == 0 for n in nets):
        raise ValueError(
            "Restricted client networks are required"
        )

    ports = data["ports"]

    if not isinstance(ports, dict) or not ports:
        raise ValueError(
            "At least one port mapping is required"
        )

    devices = set()
    tcp = set()
    names = set()
    normalized = {}

    for name, entry in ports.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError(f"Invalid modem name: {name}")

        folded = name.upper()

        if (
            folded in names
            or re.fullmatch(
                r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]",
                folded,
            )
        ):
            raise ValueError(
                f"Duplicate or reserved modem name: {name}"
            )

        if not isinstance(entry, dict):
            raise ValueError(
                f"Invalid mapping: {name}"
            )

        device = entry["device"]

        if not isinstance(device, str):
            raise ValueError("Invalid serial device")

        device = device.upper()
        port = entry["port"]
        baud = entry.get("baudrate", 115200)

        if not re.fullmatch(r"COM[1-9][0-9]*", device):
            raise ValueError(
                f"Invalid Windows device: {device}"
            )

        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError(f"Invalid TCP port: {port}")

        if type(baud) is not int or baud <= 0:
            raise ValueError("Invalid baudrate")

        if device in devices or port in tcp:
            raise ValueError("Duplicate COM or TCP port")

        names.add(folded)
        devices.add(device)
        tcp.add(port)

        normalized[name] = {
            "device": device,
            "port": port,
            "baudrate": baud,
        }

    return {
        "bind": str(bind),
        "allow": list(map(str, nets)),
        "ports": normalized,
    }


def unique_pairs(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")

        result[key] = value

    return result


def read_map(path):
    return validate(
        json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=unique_pairs,
        )
    )


def urls(data):
    return {
        name: (
            f"rfc2217://{data['bind']}:"
            f"{entry['port']}?timeout=3"
        )
        for name, entry in data["ports"].items()
    }


def compare(data, config):
    mismatches = []

    for name, url in urls(data).items():
        actual = (
            config.get("modems", {})
            .get(name, {})
            .get("serial", "")
        )

        try:
            a = urlsplit(actual)
            b = urlsplit(url)

            match = (
                a.scheme == "rfc2217"
                and a.hostname == b.hostname
                and a.port == b.port
                and not a.username
                and not a.password
            )

        except (ValueError, TypeError, AttributeError):
            match = False

        if not match:
            mismatches.append(name)

        status = "OK" if match else "MISMATCH"

        print(
            f"[{status}] {name}: "
            f"{actual or 'UNASSIGNED'}"
        )

        print(f"    Expected: {url}")

    return mismatches


def present(data, devices):
    available = {
        device.upper()
        for device in devices
    }

    missing = [
        entry["device"]
        for entry in data["ports"].values()
        if entry["device"] not in available
    ]

    if missing:
        raise ValueError(
            "Missing serial ports: "
            + ", ".join(missing)
        )


def specifications(data):
    result = []

    for name, entry in data["ports"].items():
        command = [
            sys.executable,
            "-u",
            str(Path(__file__).resolve()),
            "_bridge",
            "--device", entry["device"],
            "--bind", data["bind"],
            "--listen-port", str(entry["port"]),
            "--baudrate", str(entry["baudrate"]),
        ]

        for network in data["allow"]:
            command += ["--allow", network]

        result.append((
            name,
            command,
            f"READY {data['bind']}:{entry['port']}",
        ))

    return result


def stop_all(children):
    forced = False

    for child in children:
        if child.poll() is None:
            try:
                child.send_signal(
                    signal.CTRL_BREAK_EVENT
                    if sys.platform == "win32"
                    else signal.SIGINT
                )

            except OSError:
                if child.poll() is None:
                    forced = True

    for child in children:
        try:
            child.wait(timeout=5)

        except subprocess.TimeoutExpired:
            forced = True
            child.terminate()

            try:
                child.wait(timeout=3)

            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)

    return not forced


def run_group(
    specs,
    directory,
    startup=10,
    monitor=True,
):
    children = []
    entries = []

    try:
        for name, command, marker in specs:
            log = directory / (name + ".log")

            options = (
                {
                    "creationflags":
                    subprocess.CREATE_NEW_PROCESS_GROUP
                }
                if sys.platform == "win32"
                else {"start_new_session": True}
            )

            with log.open("wb") as stream:
                child = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                    **options,
                )

            children.append(child)
            entries.append(
                (name, child, log, marker)
            )

        deadline = time.monotonic() + startup
        pending = set(range(len(entries)))

        while pending:
            for index, entry in enumerate(entries):
                name, child, log, marker = entry

                if child.poll() is not None:
                    raise RuntimeError(
                        f"Bridge {name} exited: {log}"
                    )

                if index not in pending:
                    continue

                lines = log.read_text(
                    errors="replace"
                ).splitlines()

                if marker in lines:
                    pending.remove(index)

                    print(
                        f"[OK] {name}: {marker}",
                        flush=True,
                    )

            if pending and time.monotonic() >= deadline:
                raise RuntimeError(
                    "Bridge startup timeout"
                )

            if pending:
                time.sleep(0.05)

        if monitor:
            print(
                "[OK] All bridges ready. "
                "Ctrl+C stops them.",
                flush=True,
            )

            print(f"Logs: {directory}", flush=True)

            while True:
                for name, child, log, _ in entries:
                    if child.poll() is not None:
                        raise RuntimeError(
                            f"Bridge {name} exited: {log}"
                        )

                time.sleep(0.2)

    except KeyboardInterrupt:
        print(
            "[INFO] Stopping bridges",
            flush=True,
        )

    finally:
        if not stop_all(children):
            raise RuntimeError(
                "Forced bridge shutdown; "
                "check physical carrier"
            )

    return children


def export_kit(destination):
    for relative in KIT:
        if not (ROOT / relative).is_file():
            raise RuntimeError(
                f"Missing kit source: {relative}"
            )

    destination.mkdir(
        parents=True,
        exist_ok=False,
    )

    try:
        for relative in KIT:
            target = destination / relative

            target.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            shutil.copy2(
                ROOT / relative,
                target,
            )

    except BaseException:
        shutil.rmtree(destination)
        raise


def parse_mapping(items):
    ports = {}

    for item in items:
        name, endpoint = item.split("=", 1)
        device, tcp = endpoint.split(":", 1)

        if name in ports:
            raise ValueError(
                f"Duplicate modem name: {name}"
            )

        ports[name] = {
            "device": device,
            "port": int(tcp),
        }

    return ports


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "_bridge":
        if sys.platform == "win32":
            signal.signal(
                signal.SIGBREAK,
                signal.default_int_handler,
            )

        sys.argv = [
            str(BRIDGE)
        ] + sys.argv[2:]

        runpy.run_path(
            str(BRIDGE),
            run_name="__main__",
        )

        return 0

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--map",
        type=Path,
        default=DEFAULT,
    )

    sub = parser.add_subparsers(
        dest="command",
        required=True,
    )

    sub.add_parser("list")

    init = sub.add_parser("init")

    init.add_argument(
        "--bind",
        default="127.0.0.1",
    )

    init.add_argument(
        "--allow",
        action="append",
        default=[],
    )

    init.add_argument(
        "--port",
        action="append",
        required=True,
        metavar="NAME=COM:TCP",
    )

    for name in (
        "check",
        "urls",
        "compare",
        "start",
    ):
        sub.add_parser(name)

    sub.add_parser("kit").add_argument(
        "destination",
        type=Path,
    )

    args = parser.parse_args()

    try:
        if args.command == "kit":
            export_kit(args.destination)
            print(f"[OK] Exported: {args.destination}")
            return 0

        if args.command == "list":
            from serial.tools import list_ports

            for port in sorted(list_ports.comports()):
                print(
                    f"{port.device}: "
                    f"{port.description} | {port.hwid}"
                )

            return 0

        if args.command == "init":
            data = validate({
                "bind": args.bind,
                "allow": args.allow,
                "ports": parse_mapping(args.port),
            })

            # Never overwrite an existing local map.
            with args.map.open(
                "x", encoding="utf-8"
            ) as stream:
                json.dump(data, stream, indent=2)
                stream.write("\n")

            print(f"[OK] Created: {args.map}")
            return 0

        data = read_map(args.map)

        if args.command == "compare":
            sys.path.insert(
                0, str(ROOT / "runners/common")
            )

            from configuration import load_config

            return int(
                bool(compare(data, load_config()))
            )

        for name, url in urls(data).items():
            print(
                f"{name}: "
                f"{data['ports'][name]['device']} -> {url}"
            )

        if args.command != "start":
            return 0

        if sys.platform != "win32":
            raise ValueError(
                "Run start using native Windows Python"
            )

        from serial.tools import list_ports

        present(
            data,
            [p.device for p in list_ports.comports()],
        )

        base = ROOT / "runtime/windows-bridge"

        base.mkdir(
            parents=True,
            exist_ok=True,
        )

        directory = Path(
            tempfile.mkdtemp(
                prefix="run-",
                dir=base,
            )
        )

        run_group(
            specifications(data),
            directory,
        )

        return 0

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        AttributeError,
        ImportError,
    ) as exc:
        print(
            f"[ERROR] {exc}",
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":
    sys.exit(main())
