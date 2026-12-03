"""Optional dedicated Asterisk container lifecycle."""

import argparse
import ipaddress
import json
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

from configuration import ROOT


IMAGE = "modemlab-asterisk:22"
DEFAULT_NAME = "modemlab-asterisk"
LABEL = "org.modemlab.role"
ROLE = "asterisk"

CONFIG_FILES = (
    "pjsip.conf",
    "pjsip-modemlab.conf",
    "pjsip-atas.conf",
    "extensions.conf",
    "extensions-modemlab.conf",
    "rtp.conf",
    "manager.conf",
    "http.conf",
    "logger.conf",
    "modules.conf",
)


def container_name(value):
    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}",
        value,
    ):
        raise ValueError("Invalid container name")

    return value


def inspect_config(directory, allow_lan=False):
    directory = Path(directory).expanduser().resolve()

    if not directory.is_dir():
        raise ValueError("Configuration directory not found")

    if "," in str(directory):
        raise ValueError("Configuration path contains a comma")

    if stat.S_IMODE(directory.stat().st_mode) & 0o077:
        raise ValueError("Configuration directory must be private")

    for name in CONFIG_FILES + ("manifest.json",):
        path = directory / name

        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or unsafe file: {name}")

        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ValueError(f"Configuration file not private: {name}")

    manifest = json.loads(
        (directory / "manifest.json").read_text()
    )

    if manifest.get("dedicated") is not True:
        raise ValueError("Dedicated configuration required")

    address = ipaddress.IPv4Address(manifest["bind"])
    port = manifest["sip_port"]

    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid SIP port")

    binds = re.findall(
        r"(?m)^\s*bind\s*=\s*(\S+)\s*$",
        (directory / "pjsip.conf").read_text(),
    )

    if binds != [f"{address}:{port}"]:
        raise ValueError("SIP binding differs from manifest")

    if not address.is_loopback and not allow_lan:
        raise ValueError(
            "Non-loopback SIP binding requires --allow-lan. "
            "Restrict network access before starting the PBX."
        )

    return directory, manifest


def docker_binary():
    path = shutil.which("docker")

    if not path:
        raise RuntimeError(
            "Docker unavailable; native Asterisk "
            "integration remains supported"
        )

    return path


def docker(args, capture=False, check=True, timeout=None):
    return subprocess.run(
        [docker_binary()] + list(args),
        capture_output=capture,
        text=True,
        check=check,
        timeout=timeout,
    )


def build():
    docker([
        "build",
        "--tag", IMAGE,
        str(ROOT / "asterisk/container"),
    ])

    print(f"[OK] Built {IMAGE}")


def managed(name):
    name = container_name(name)

    result = docker(
        [
            "inspect", "--type", "container",
            "--format",
            '{{index .Config.Labels "' + LABEL + '"}}',
            name,
        ],
        capture=True,
        check=False,
        timeout=15,
    )

    if result.returncode:
        raise RuntimeError(
            f"Container not found or inaccessible: {name}"
        )

    if result.stdout.strip() != ROLE:
        raise RuntimeError(
            f"Refusing to manage unrelated container: {name}"
        )

    return name


def cli(name, command):
    return docker(
        [
            "exec", name,
            "/usr/sbin/asterisk",
            "-rx", command,
        ],
        capture=True,
        check=False,
        timeout=10,
    )


def start(directory, name, allow_lan=False):
    name = container_name(name)

    directory, manifest = inspect_config(
        directory, allow_lan
    )

    print(
        "[INFO] Using Linux host networking",
        flush=True,
    )

    print(
        f"[INFO] SIP bind: {manifest['bind']}:"
        f"{manifest['sip_port']}",
        flush=True,
    )

    result = docker([
        "run",
        "--detach",
        "--rm",
        "--init",
        "--name", name,
        "--label", f"{LABEL}={ROLE}",
        "--network", "host",
        "--mount",
        f"type=bind,source={directory},"
        "target=/modemlab-config,readonly",
        IMAGE,
    ], capture=True, check=False)

    if result.returncode:
        raise RuntimeError(
            result.stderr.strip() or "Docker start failed"
        )

    container_id = result.stdout.strip()

    if not re.fullmatch(r"[0-9a-f]{64}", container_id):
        raise RuntimeError("Unexpected Docker container ID")

    try:
        deadline = time.monotonic() + 45

        while time.monotonic() < deadline:
            result = cli(container_id, "core show uptime")

            if (
                result.returncode == 0
                and "System uptime" in result.stdout
            ):
                break

            time.sleep(0.5)

        else:
            raise RuntimeError("Asterisk startup timeout")

        result = cli(
            container_id,
            "pjsip show endpoints",
        )

        if result.returncode:
            raise RuntimeError("PJSIP endpoint query failed")

        for route in manifest["routes"]:
            endpoint = route["endpoint"]

            if not re.search(
                r"(?m)^\s*Endpoint:\s+"
                + re.escape(endpoint)
                + r"(?:\s|/|$)",
                result.stdout,
            ):
                raise RuntimeError(
                    f"Endpoint unavailable: {endpoint}"
                )

        transport = cli(
            container_id,
            "pjsip show transport modemlab-udp",
        )

        expected = (
            f"{manifest['bind']}:{manifest['sip_port']}"
        )

        if (
            transport.returncode
            or expected not in transport.stdout
        ):
            raise RuntimeError("SIP transport unavailable")

    except BaseException:
        # Only stop the specific container created above.
        docker(
            ["stop", "--time", "10", container_id],
            check=False,
            timeout=20,
        )
        raise

    print(f"[OK] Asterisk ready: {name}")


def status(name):
    name = managed(name)

    result = cli(name, "core show uptime")

    if (
        result.returncode
        or "System uptime" not in result.stdout
    ):
        raise RuntimeError("Asterisk is not ready")

    print(result.stdout.rstrip())

    result = cli(name, "pjsip show contacts")

    if result.returncode:
        raise RuntimeError("PJSIP contact query failed")

    print(result.stdout.rstrip())


def stop(name):
    name = managed(name)

    docker(
        ["stop", "--time", "15", name],
        timeout=30,
    )

    print("[OK] Dedicated Asterisk stopped")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)

    commands = parser.add_subparsers(
        dest="action", required=True
    )

    commands.add_parser("build")

    launch = commands.add_parser("start")
    launch.add_argument("directory")
    launch.add_argument("--name", default=DEFAULT_NAME)
    launch.add_argument("--allow-lan", action="store_true")

    for action in ("status", "stop"):
        command = commands.add_parser(action)
        command.add_argument("--name", default=DEFAULT_NAME)

    args = parser.parse_args(argv)

    try:
        if args.action == "build":
            build()

        elif args.action == "start":
            start(
                args.directory,
                args.name,
                args.allow_lan,
            )

        elif args.action == "status":
            status(args.name)

        else:
            stop(args.name)

        return 0

    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
