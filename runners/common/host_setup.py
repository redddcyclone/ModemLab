"""Portable Linux host preparation for ModemLab."""

import argparse
import grp
import os
import pwd
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from configuration import ROOT, config_path, load_config
from packet_capture import PacketCapture


GROUP = "modemlab-capture"
SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"

TCPDUMP_PATHS = (
    Path("/usr/sbin/tcpdump"),
    Path("/usr/bin/tcpdump"),
    Path("/sbin/tcpdump"),
    Path("/bin/tcpdump"),
)


def system_command(name):
    return shutil.which(
        name,
        path=SYSTEM_PATH,
    )


def required_command(name):
    command = system_command(name)

    if command is None:
        raise RuntimeError(
            f"Required system command unavailable: {name}"
        )

    return command


def admin(name, *args):
    command = [
        required_command(name),
        *map(str, args),
    ]

    if os.geteuid() != 0:
        command = [
            required_command("sudo"),
            "--",
            *command,
        ]

    print(
        "[ADMIN] " + shlex.join(command),
        flush=True,
    )

    subprocess.run(command, check=True)


def init_config(path=None, template=None):
    path = (
        Path(path)
        if path is not None
        else config_path()
    )

    template = (
        Path(template)
        if template is not None
        else ROOT / "config/lab.example.toml"
    )

    if path.is_file():
        print(f"[OK] Existing configuration: {path}")
        return False

    if path.exists():
        raise RuntimeError(
            f"Invalid configuration path: {path}"
        )

    data = template.read_bytes()

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    fd, temporary = tempfile.mkstemp(
        prefix=".modemlab-config-",
        dir=path.parent,
    )

    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)

        os.chmod(temporary, 0o600)

        try:
            os.link(temporary, path)

        except FileExistsError:
            if not path.is_file():
                raise

            print(
                f"[OK] Existing configuration: {path}"
            )

            return False

    finally:
        os.unlink(temporary)

    print(f"[OK] Created configuration: {path}")
    return True


def installed_tcpdump():
    for candidate in TCPDUMP_PATHS:
        if candidate.is_file():
            return candidate.resolve()

    return None


def capture_probe():
    """Check actual tcpdump startup without a physical call."""

    config = {
        "capture": {
            "enabled": True,
            "rtp": True,
        },
    }

    previous = os.environ.get("MODEMLAB_PCAP")
    os.environ["MODEMLAB_PCAP"] = "1"

    try:
        with tempfile.TemporaryDirectory(
            prefix="modemlab-capture-"
        ) as temporary:

            capture = PacketCapture(
                config,
                Path(temporary),
                loopback=True,
            )

            try:
                capture.start()

                ready = (
                    capture.result["status"] == "running"
                )

                error = capture.result.get(
                    "error", ""
                )

                if capture.log.is_file():
                    error += "\n" + capture.log.read_text(
                        errors="replace"
                    )

                return ready, error

            finally:
                capture.stop()

    finally:
        if previous is None:
            os.environ.pop("MODEMLAB_PCAP", None)
        else:
            os.environ["MODEMLAB_PCAP"] = previous


def permission_failure(message):
    message = message.lower()

    return any(
        marker in message
        for marker in (
            "permission denied",
            "operation not permitted",
            "don't have permission",
            "do not have permission",
            "not permitted",
            "must be root",
        )
    )


def install_capture_packages():
    missing = []

    if installed_tcpdump() is None:
        missing.append("tcpdump")

    capabilities_missing = (
        not system_command("setcap")
        or not system_command("getcap")
    )

    if not missing and not capabilities_missing:
        return

    if system_command("dnf"):
        manager = "dnf"
        capability_package = "libcap"

    elif system_command("yum"):
        manager = "yum"
        capability_package = "libcap"

    elif system_command("apt-get"):
        manager = "apt-get"
        capability_package = "libcap2-bin"

    else:
        raise RuntimeError(
            "Unsupported automatic package manager. "
            "Install tcpdump and the system capability "
            "utilities, then rerun setup --capture."
        )

    if capabilities_missing:
        missing.append(capability_package)

    admin(manager, "install", "-y", *missing)


def ensure_group(user):
    try:
        group = grp.getgrnam(GROUP)

    except KeyError:
        admin("groupadd", GROUP)
        group = grp.getgrnam(GROUP)

    account = pwd.getpwnam(user)

    if (
        user not in group.gr_mem
        and account.pw_gid != group.gr_gid
    ):
        admin("usermod", "-aG", GROUP, user)

    return grp.getgrnam(GROUP)


def group_active(group):
    return group.gr_gid in (
        set(os.getgroups()) | {os.getegid()}
    )


def validate_system_binary(binary):
    info = binary.stat()

    if info.st_uid != 0:
        raise RuntimeError(
            "Refusing to grant privileges to "
            "a non-root-owned binary"
        )

    if not stat.S_ISREG(info.st_mode):
        raise RuntimeError(
            "Expected a regular executable"
        )

    if info.st_mode & (
        stat.S_ISUID
        | stat.S_ISGID
        | stat.S_IWGRP
        | stat.S_IWOTH
    ):
        raise RuntimeError(
            "Refusing unsafe executable permissions"
        )

    group = grp.getgrgid(info.st_gid).gr_name

    if group not in ("root", GROUP):
        raise RuntimeError(
            f"tcpdump already belongs to group {group}; "
            "preserving existing administrator policy"
        )

    for parent in binary.parents:
        directory = parent.stat()

        if (
            directory.st_uid != 0
            or directory.st_mode & 0o022
        ):
            raise RuntimeError(
                f"Unsafe executable parent: {parent}"
            )

    capabilities = subprocess.check_output(
        [required_command("getcap"), str(binary)],
        text=True,
    ).strip()

    if capabilities and group != GROUP:
        raise RuntimeError(
            "tcpdump already has administrator-managed "
            f"capabilities: {capabilities}. "
            "Existing policy was not modified."
        )


def live_selftest(group=None):
    command = [
        sys.executable,
        str(ROOT / "tests/pcap_selftest.py"),
    ]

    if group is not None and not group_active(group):
        command = [
            required_command("sg"),
            GROUP,
            "-c",
            shlex.join(command),
        ]

        print(
            "[INFO] Testing with newly granted group",
            flush=True,
        )

    return subprocess.call(
        command,
        cwd=ROOT,
    )


def configure_capture():
    print("\n===== CAPTURE PREPARATION =====")

    ready, error = capture_probe()

    if ready:
        print(
            "[OK] Existing capture permissions work"
        )

        if os.geteuid() == 0:
            print(
                "[INFO] Running as root: this does not "
                "validate ordinary-user permissions"
            )

        return live_selftest()

    if installed_tcpdump() is None:
        if shutil.which("tcpdump"):
            raise RuntimeError(
                "Custom tcpdump installation detected. "
                "Its privilege policy requires administrator "
                "configuration."
            )

        install_capture_packages()

        ready, error = capture_probe()

        if ready:
            return live_selftest()

    binary = installed_tcpdump()

    if binary is None:
        raise RuntimeError(
            "System tcpdump installation not found"
        )

    if os.geteuid() == 0:
        raise RuntimeError(
            "Capture failed even as root; "
            "check kernel/container restrictions:\n"
            + error
        )

    selected = shutil.which(
        "tcpdump",
        path=os.environ.get("PATH", "")
        + os.pathsep + SYSTEM_PATH,
    )

    if (
        selected is not None
        and Path(selected).resolve() != binary
    ):
        raise RuntimeError(
            "Custom tcpdump takes precedence over "
            "the system installation"
        )

    restricted = not os.access(binary, os.X_OK)

    if not restricted and not permission_failure(error):
        raise RuntimeError(
            "Capture failed for a reason other than "
            "missing privileges:\n" + error
        )

    install_capture_packages()
    validate_system_binary(binary)

    user = pwd.getpwuid(os.getuid()).pw_name

    print(
        "[INFO] Configuring restricted capture access "
        f"for {user}"
    )

    group = ensure_group(user)

    admin("chgrp", GROUP, binary)
    admin("chmod", "0750", binary)
    admin("setcap", "cap_net_raw=ep", binary)

    subprocess.run(
        [
            required_command("getcap"),
            str(binary),
        ],
        check=True,
    )

    status = live_selftest(group)

    if status != 0:
        raise RuntimeError(
            "Capture configuration was applied, "
            "but the live self-test failed"
        )

    if not group_active(group):
        print(
            "\n[INFO] Start a new login session "
            "before ordinary modem calls."
        )

        print(
            "[INFO] For immediate use in this session: "
            "sg modemlab-capture"
        )

    print("[OK] Capture preparation validated")
    return 0


def doctor():
    print("\n===== HOST DOCTOR =====")

    print(f"Python: {sys.version.split()[0]}")
    print(f"Project: {ROOT}")
    print(f"Configuration: {config_path()}")

    config = load_config()

    capture = PacketCapture(
        config,
        ROOT,
        loopback=True,
    )

    if not capture.enabled():
        print("[SKIP] Packet capture disabled")
        print("[OK] Basic host checks passed")
        return 0

    print(
        "tcpdump: "
        + str(
            shutil.which("tcpdump")
            or installed_tcpdump()
            or "NOT FOUND"
        )
    )

    ready, error = capture_probe()

    if not ready:
        print(
            "[WARNING] Optional packet capture unavailable"
        )

        if error.strip():
            print(error.strip())

        print(
            "[INFO] Modem calls remain available "
            "without packet capture"
        )

        print(
            "[INFO] Optional preparation: "
            "./lab setup --capture"
        )

        print("[OK] Basic host checks passed")
        return 0

    status = live_selftest()

    if status:
        print(
            "[WARNING] Optional packet capture "
            "self-test failed"
        )

        print(
            "[INFO] Review the PCAP diagnostic bundle. "
            "Modem calls remain available."
        )

    else:
        print("[OK] Packet capture validated")

    print("[OK] Basic host checks passed")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "action",
        choices=("init", "capture", "doctor"),
    )

    args = parser.parse_args()

    try:
        if args.action == "init":
            init_config()
            load_config()
            return 0

        if args.action == "capture":
            return configure_capture()

        return doctor()

    except (
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
