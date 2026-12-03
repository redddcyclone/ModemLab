"""Manage an isolated native Asterisk instance."""

import argparse
import fcntl
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from asterisk_native import (
    BASE,
    PREFIX,
    runtime_environment,
    verify_tree,
    configure_arguments,
)

from asterisk_container import (
    CONFIG_FILES,
    inspect_config,
)


def state_path():
    return BASE / "active.json"


def private_write(path, content):
    fd = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )

    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)


def boot_id():
    return Path(
        "/proc/sys/kernel/random/boot_id"
    ).read_text().strip()


def executable():
    return PREFIX / "sbin/asterisk"


def process_identity(pid):
    """Return Linux process identity, not just its PID."""

    if type(pid) is not int or pid <= 1:
        raise ValueError("Invalid managed PID")

    path = Path("/proc") / str(pid)

    try:
        value = (path / "stat").read_text()
        fields = value.rsplit(")", 1)[1].split()

        if fields[0] in ("Z", "X"):
            return None

        binary = os.readlink(path / "exe")

    except (FileNotFoundError, ProcessLookupError):
        return None

    return {
        "pid": pid,
        "starttime": fields[19],
        "executable": binary,
        "boot_id": boot_id(),
    }


def active_state():
    path = state_path()

    if not path.exists():
        return None

    record = json.loads(path.read_text())

    instance = Path(record["instance"])

    if (
        instance.parent != BASE
        or not re.fullmatch(
            r"pbx-[A-Za-z0-9_-]+", instance.name
        )
        or instance.is_symlink()
    ):
        raise ValueError("Invalid managed instance directory")

    identity = process_identity(record["process"]["pid"])

    if identity != record["process"]:
        return None

    if identity["executable"] != str(executable().resolve()):
        raise RuntimeError(
            "Managed process executable mismatch"
        )

    # Ensure this process uses this particular configuration.
    command = (
        Path("/proc")
        / str(identity["pid"])
        / "cmdline"
    ).read_bytes().split(b"\0")

    expected = os.fsencode(instance / "etc/asterisk.conf")

    if expected not in command:
        raise RuntimeError(
            "Managed process configuration mismatch"
        )

    return record


def create_instance(directory):
    instance = Path(tempfile.mkdtemp(
        prefix="pbx-",
        dir=BASE,
    ))

    try:
        paths = {
            "astcachedir": instance / "cache",
            "astetcdir": instance / "etc",
            "astmoddir": PREFIX / "lib/asterisk/modules",
            "astvarlibdir": instance / "data",
            "astdbdir": instance / "db",
            "astkeydir": instance / "keys",
            "astdatadir": PREFIX / "var/lib/asterisk",
            "astagidir": instance / "agi",
            "astspooldir": instance / "spool",
            "astrundir": instance / "run",
            "astlogdir": instance / "log",
            "astsbindir": PREFIX / "sbin",
        }

        # Linux AF_UNIX pathname limit.
        if len(os.fsencode(
            paths["astrundir"] / "asterisk.ctl"
        )) > 107:
            raise ValueError(
                "Native control socket path is too long"
            )

        for path in set(paths.values()):
            if instance in path.parents:
                path.mkdir(mode=0o700, parents=True)

        for name in CONFIG_FILES:
            private_write(
                paths["astetcdir"] / name,
                (directory / name).read_text(
                    encoding="utf-8"
                ),
            )

        lines = ["[directories]"]

        for key, path in paths.items():
            lines.append(f"{key} => {path}")

        lines.extend([
            "",
            "[options]",
            "nofork = yes",
            "verbose = 2",
            "nocolor = yes",
            "",
            "[files]",
            "astctlpermissions = 0600",
            "astctl = asterisk.ctl",
            "",
        ])

        private_write(
            paths["astetcdir"] / "asterisk.conf",
            "\n".join(lines),
        )

        return instance

    except BaseException:
        shutil.rmtree(instance)
        raise


def cli(instance, command):
    return subprocess.run(
        [
            str(executable()),
            "-C",
            str(instance / "etc/asterisk.conf"),
            "-rx",
            command,
        ],
        env=runtime_environment(PREFIX),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


def ready(instance):
    result = cli(instance, "core show uptime")

    return (
        result.returncode == 0
        and "System uptime" in result.stdout
    )


def verify_live(instance, manifest):
    if not ready(instance):
        raise RuntimeError("Asterisk CLI is not ready")

    result = cli(instance, "pjsip show endpoints")

    if result.returncode:
        raise RuntimeError("PJSIP endpoint query failed")

    expected = [
        route["endpoint"]
        for route in manifest["routes"]
    ]

    expected.extend(
        account["extension"]
        for account in manifest["ata_accounts"]
    )

    for endpoint in expected:
        if not re.search(
            r"(?m)^\s*Endpoint:\s+"
            + re.escape(endpoint)
            + r"(?:\s|/|$)",
            result.stdout,
        ):
            raise RuntimeError(
                f"Endpoint unavailable: {endpoint}"
            )

        print(f"[OK] Live endpoint: {endpoint}")

    result = cli(
        instance,
        "pjsip show transport modemlab-udp",
    )

    address = (
        f"{manifest['bind']}:{manifest['sip_port']}"
    )

    if result.returncode or address not in result.stdout:
        raise RuntimeError("SIP transport unavailable")

    print(f"[OK] Live SIP transport: {address}")

    for route in manifest["routes"]:
        result = cli(
            instance,
            f"dialplan show {route['extension']}@"
            f"{manifest['route_context']}",
        )

        if (
            result.returncode
            or f"PJSIP/{route['endpoint']}" not in result.stdout
        ):
            raise RuntimeError(
                f"Dialplan route missing: {route['extension']}"
            )

        print(
            f"[OK] Live dialplan: {route['extension']}"
        )


def publish_state(record):
    private_write(
        state_path(),
        json.dumps(record, indent=2) + "\n",
    )


def stop_started_process(process):
    if process.poll() is not None:
        return

    process.terminate()

    try:
        process.wait(timeout=10)

    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def check_privileges(manifest, allow_root):
    address = ipaddress.IPv4Address(manifest["bind"])

    if os.geteuid() == 0:
        if not allow_root or not address.is_loopback:
            raise RuntimeError(
                "Run native Asterisk as an unprivileged user. "
                "--allow-root is permitted only for explicit "
                "loopback testing."
            )


def start(directory, allow_lan=False, allow_root=False):
    if active_state() is not None:
        raise RuntimeError(
            "Native Asterisk is already running"
        )

    # A previous process may have exited unexpectedly.
    # Remove only its stale state pointer.
    state_path().unlink(missing_ok=True)

    directory, manifest = inspect_config(
        directory,
        allow_lan,
    )

    check_privileges(manifest, allow_root)

    configure_arguments(PREFIX)
    verify_tree(PREFIX)

    instance = create_instance(directory)
    log = instance / "console.log"
    process = None
    published = False

    print(f"[INFO] Native instance: {instance}")
    print(f"[INFO] Native log: {log}", flush=True)

    try:
        fd = os.open(
            log,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )

        with os.fdopen(fd, "wb") as stream:
            process = subprocess.Popen(
                [
                    str(executable()),
                    "-C",
                    str(instance / "etc/asterisk.conf"),
                    "-f",
                    "-n",
                ],
                cwd=instance,
                env=runtime_environment(PREFIX),
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

        identity = process_identity(process.pid)

        if (
            identity is None
            or identity["executable"]
            != str(executable().resolve())
        ):
            raise RuntimeError(
                "Cannot identify native Asterisk process"
            )

        record = {
            "instance": str(instance),
            "process": identity,
        }

        publish_state(record)
        published = True

        deadline = time.monotonic() + 45

        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(
                    f"Asterisk stopped: rc={process.returncode}"
                )

            try:
                if ready(instance):
                    break
            except subprocess.TimeoutExpired:
                pass

            time.sleep(0.25)

        else:
            raise RuntimeError("Native Asterisk startup timeout")

        verify_live(instance, manifest)

    except BaseException:
        if process is not None:
            stop_started_process(process)

        if published:
            state_path().unlink(missing_ok=True)

        print(
            f"[INFO] Failed instance retained: {instance}"
        )

        raise

    print("[OK] Native Asterisk ready")


def status():
    record = active_state()

    if record is None:
        raise RuntimeError("Native Asterisk is not running")

    instance = Path(record["instance"])

    print(f"Instance: {instance}")
    print(f"PID: {record['process']['pid']}")

    for command in (
        "core show uptime",
        "pjsip show contacts",
    ):
        result = cli(instance, command)

        if result.returncode:
            raise RuntimeError(
                f"Native Asterisk CLI failed: {command}"
            )

        if (
            command == "core show uptime"
            and "System uptime" not in result.stdout
        ):
            raise RuntimeError("Asterisk CLI not ready")

        print(result.stdout.rstrip())

    return instance


def stop():
    record = active_state()

    if record is None:
        raise RuntimeError("Native Asterisk is not running")

    instance = Path(record["instance"])

    # Address the private control socket through the
    # instance's own absolute asterisk.conf.
    cli(instance, "core stop now")

    deadline = time.monotonic() + 20

    while time.monotonic() < deadline:
        identity = process_identity(
            record["process"]["pid"]
        )

        if identity != record["process"]:
            state_path().unlink(missing_ok=True)

            print("[OK] Native Asterisk stopped")
            print(f"[INFO] Logs retained: {instance}")

            return

        time.sleep(0.25)

    # Do not send signals to a guessed PID.
    raise RuntimeError(
        "Native Asterisk shutdown unconfirmed; "
        "instance state retained"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)

    commands = parser.add_subparsers(
        dest="action",
        required=True,
    )

    launch = commands.add_parser("start")
    launch.add_argument("directory")
    launch.add_argument(
        "--allow-lan", action="store_true"
    )
    launch.add_argument(
        "--allow-root", action="store_true"
    )

    commands.add_parser("status")
    commands.add_parser("stop")

    args = parser.parse_args(argv)

    try:
        if not BASE.is_dir():
            raise RuntimeError(
                "Native Asterisk is not installed"
            )

        with (BASE / ".lock").open("a") as lock:
            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

            if args.action == "start":
                start(
                    args.directory,
                    args.allow_lan,
                    args.allow_root,
                )

            elif args.action == "status":
                status()

            else:
                stop()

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
