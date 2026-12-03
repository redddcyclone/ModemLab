"""Build prerequisites for pinned ModemLab upstreams."""

import argparse
import ctypes
import ctypes.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from configuration import ROOT
from host_setup import admin, system_command


PROJECTS = {
    "v90modem": "v90modem",
    "libv90modem": "libv90modem",
    "dmodem": "D-Modem",
    "binmodem": "BinModem",
}

MANIFESTS = {
    "v90modem": "makefile",
    "libv90modem": "Makefile",
    "dmodem": "CMakeLists.txt",
    "binmodem": "Cargo.toml",
}

ALIASES = {
    "d-modem": "dmodem",
    "binmodem-echo": "binmodem",
}

# requirement: (RPM package, Debian package)
PACKAGES = {
    "git": ("git", "git"),
    "gcc": ("gcc", "gcc"),
    "cc": ("gcc", "gcc"),
    "c++": ("gcc-c++", "g++"),
    "make": ("make", "make"),
    "ar": ("binutils", "binutils"),
    "cmp": ("diffutils", "diffutils"),
    "diff": ("diffutils", "diffutils"),
    "cmake": ("cmake", "cmake"),
    "pkg-config": ("pkgconf-pkg-config", "pkg-config"),
    "rustc": ("rust", "rustc"),
    "cargo": ("cargo", "cargo"),
    "libtiff-4": ("libtiff-devel", "libtiff-dev"),
    "libjpeg": ("libjpeg-turbo-devel", "libjpeg-dev"),
    "openssl": ("openssl-devel", "libssl-dev"),
    "uuid": ("libuuid-devel", "uuid-dev"),
    "alsa": ("alsa-lib-devel", "libasound2-dev"),
    "libavformat": (
        "pkgconfig(libavformat)", "libavformat-dev"
    ),
    "libavcodec": (
        "pkgconfig(libavcodec)", "libavcodec-dev"
    ),
    "libswscale": (
        "pkgconfig(libswscale)", "libswscale-dev"
    ),
    "libavutil": (
        "pkgconfig(libavutil)", "libavutil-dev"
    ),
    "libv4l2": ("libv4l-devel", "libv4l-dev"),
    "opus": ("opus-devel", "libopus-dev"),
    "libpulse": ("pulseaudio-libs-devel", "libpulse-dev"),
    "libpipewire-0.3": (
        "pipewire-devel", "libpipewire-0.3-dev"
    ),
    "libclang": ("clang-devel", "libclang-dev"),
}

TOOLS = {
    "v90modem": (
        "git", "gcc", "c++", "make", "ar",
        "cmp", "diff", "pkg-config",
    ),
    "libv90modem": (
        "git", "cc", "make", "ar", "cmp",
    ),
    "dmodem": (
        "git", "cc", "c++", "make",
        "cmake", "pkg-config",
    ),
    "binmodem": (
        "git", "cc", "ar", "pkg-config",
        "rustc", "cargo",
    ),
}

LIBRARIES = {
    "v90modem": (
        "libtiff-4", "libjpeg", "openssl", "uuid",
        "alsa", "libavformat", "libavcodec",
        "libswscale", "libavutil", "libv4l2", "opus",
    ),
    "libv90modem": (),
    "dmodem": (),
    "binmodem": (
        "alsa", "libpulse", "libpipewire-0.3",
    ),
}

MINIMUM = {
    "cmake": (3, 16),
    # The pinned BinModem revision uses
    # isolate_lowest_one(), stabilized in Rust 1.97.
    "rustc": (1, 97),
    "cargo": (1, 97),
}


def select_projects(target):
    target = target.lower()
    target = ALIASES.get(target, target)

    if target == "all":
        return list(PROJECTS)

    if target not in PROJECTS:
        raise ValueError(f"Unknown project: {target}")

    return [target]


def command_output(command, cwd=None):
    result = subprocess.run(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )

    if result.returncode:
        raise RuntimeError(
            result.stderr.strip()
            or f"Command failed: {command[0]}"
        )

    return result.stdout.strip()


def version_tuple(text):
    match = re.search(
        r"\b(\d+)\.(\d+)(?:\.(\d+))?",
        text,
    )

    if not match:
        raise ValueError(f"Unknown version: {text}")

    return tuple(
        int(value or 0)
        for value in match.groups()
    )


def tool_status(name):
    path = shutil.which(name)

    if path is None:
        return "missing", "executable not found"

    if name not in MINIMUM:
        return "ok", path

    try:
        output = command_output([path, "--version"])
        version = version_tuple(output)

    except (
        OSError, RuntimeError, ValueError,
        subprocess.SubprocessError,
    ) as exc:
        return "invalid", str(exc)

    minimum = MINIMUM[name]

    if version[:len(minimum)] < minimum:
        return (
            "outdated",
            f"{output.splitlines()[0]}; "
            f"minimum {'.'.join(map(str, minimum))}",
        )

    return "ok", output.splitlines()[0]


def library_status(name):
    pkg = shutil.which("pkg-config")

    if pkg is None:
        return "deferred", "pkg-config unavailable"

    result = subprocess.run(
        [pkg, "--modversion", name],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=15,
    )

    if result.returncode:
        return "missing", "development module not found"

    return "ok", result.stdout.strip()


def libclang_candidates():
    candidates = []

    override = os.environ.get("LIBCLANG_PATH")

    if override:
        path = Path(override)

        if path.is_file():
            return [str(path)]

        if path.is_dir():
            return [
                str(p)
                for p in sorted(path.glob("libclang*.so*"))
            ]

        return []

    detected = ctypes.util.find_library("clang")

    if detected:
        candidates.append(detected)

    ldconfig = system_command("ldconfig")

    if ldconfig:
        try:
            output = command_output([ldconfig, "-p"])

            for line in output.splitlines():
                if re.match(
                    r"\s*libclang(?:-\d+)?\.so",
                    line,
                ) and "=>" in line:
                    candidates.append(
                        line.split("=>", 1)[1].strip()
                    )

        except (
            OSError, RuntimeError,
            subprocess.SubprocessError,
        ):
            pass

    for base in (
        Path("/usr/lib64"),
        Path("/usr/lib"),
        Path("/usr/local/lib"),
    ):
        candidates.extend(
            str(p)
            for p in base.glob("libclang*.so*")
        )

    for base in Path("/usr/lib").glob("llvm-*"):
        candidates.extend(
            str(p)
            for p in (base / "lib").glob("libclang*.so*")
        )

    return list(dict.fromkeys(candidates))


def libclang_status():
    for candidate in libclang_candidates():
        try:
            library = ctypes.CDLL(candidate)
            getattr(library, "clang_createIndex")

            return "ok", candidate

        except (OSError, AttributeError):
            continue

    return "missing", "loadable libclang not found"


def source_status(project):
    relative = PROJECTS[project]
    path = ROOT / relative

    if not (path / ".git").exists():
        return "missing", "submodule not initialized"

    try:
        pinned = command_output(
            ["git", "rev-parse", f"HEAD:{relative}"],
            ROOT,
        )

        actual = command_output(
            ["git", "rev-parse", "HEAD"],
            path,
        )

    except (
        OSError, RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        return "invalid", str(exc)

    if pinned != actual:
        return (
            "mismatch",
            f"expected {pinned[:12]}, "
            f"found {actual[:12]}",
        )

    if not (path / MANIFESTS[project]).is_file():
        return "invalid", "build manifest missing"

    return "ok", actual[:12]


def check_project(project):
    checks = []

    def add(kind, name, result):
        status, details = result

        checks.append({
            "kind": kind,
            "name": name,
            "status": status,
            "details": details,
        })

    add("source", project, source_status(project))

    for tool in TOOLS[project]:
        add("tool", tool, tool_status(tool))

    for library in LIBRARIES[project]:
        add("library", library, library_status(library))

    if project == "binmodem":
        add("library", "libclang", libclang_status())

    return checks


def package_manager():
    for name, index in (
        ("dnf", 0),
        ("yum", 0),
        ("apt-get", 1),
    ):
        if system_command(name):
            return name, index

    return None, None


def missing_packages(checks, index):
    return sorted({
        PACKAGES[entry["name"]][index]
        for entry in checks
        if entry["kind"] != "source"
        and entry["status"] in ("missing", "deferred")
        and entry["name"] in PACKAGES
    })


def report(projects):
    checks = []

    for project in projects:
        print(f"\n===== DEPENDENCIES: {project} =====")

        entries = check_project(project)

        for entry in entries:
            print(
                f"[{entry['status'].upper()}] "
                f"{entry['name']}: {entry['details']}"
            )

        checks.extend(entries)

    failures = [
        entry for entry in checks
        if entry["status"] != "ok"
    ]

    print(
        f"\nRequirements satisfied: "
        f"{len(checks) - len(failures)}/{len(checks)}"
    )

    return checks, failures


def initialize_missing_sources(projects):
    for project in projects:
        status, details = source_status(project)

        if status == "ok":
            continue

        if status != "missing":
            raise RuntimeError(
                f"{project}: {details}; "
                "refusing to change existing checkout"
            )

        subprocess.run(
            [
                "git", "submodule", "update",
                "--init", "--recursive", "--",
                PROJECTS[project],
            ],
            cwd=ROOT,
            check=True,
        )

        status, details = source_status(project)

        if status != "ok":
            raise RuntimeError(f"{project}: {details}")


def install(projects):
    for project in projects:
        status, details = source_status(project)

        if status not in ("ok", "missing"):
            raise RuntimeError(f"{project}: {details}")

    manager, index = package_manager()

    checks, failures = report(projects)

    if not failures:
        print("[OK] Dependencies already satisfied")
        return 0

    if index is None:
        packages = []

        if any(
            e["kind"] != "source"
            for e in failures
        ):
            raise RuntimeError(
                "Unsupported automatic package manager. "
                "Install the reported requirements manually."
            )

    else:
        packages = missing_packages(checks, index)

    if packages:
        print(
            "\n[INFO] Requested system packages: "
            + " ".join(packages),
            flush=True,
        )

        if index == 0 and any(
            package.startswith("pkgconfig(libav")
            or package == "pkgconfig(libswscale)"
            for package in packages
        ):
            print(
                "[INFO] FFmpeg development providers "
                "must be available in enabled repositories."
            )
            print(
                "[INFO] Enterprise Linux may require "
                "CRB and EPEL."
            )
            print(
                "[INFO] Repository configuration "
                "remains administrator-owned."
            )

        admin(manager, "install", "-y", *packages)

    initialize_missing_sources(projects)

    checks, failures = report(projects)

    if failures:
        print(
            "[ERROR] Some prerequisites remain unavailable"
        )

        if any(
            entry["status"] == "outdated"
            for entry in failures
        ):
            print(
                "[INFO] Update the reported toolchain "
                "using a trusted distribution package "
                "or an existing user-managed toolchain."
            )
            if any(
                entry["name"] in ("rustc", "cargo")
                and entry["status"] == "outdated"
                for entry in failures
            ):
                print(
                    "[INFO] BinModem requires Rust/Cargo 1.97+."
                )
                print(
                    "[INFO] Rustup: https://rustup.rs/"
                )
                print(
                    '[INFO] Put the selected toolchain first '
                    'in PATH before retrying.'
            )

        return 1

    print("[OK] Build prerequisites satisfied")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "action",
        choices=("check", "install"),
    )

    parser.add_argument(
        "target",
        nargs="?",
        default="all",
    )

    args = parser.parse_args()

    try:
        projects = select_projects(args.target)

        if args.action == "install":
            return install(projects)

        checks, failures = report(projects)

        if failures:
            manager, index = package_manager()

            if index is not None:
                packages = missing_packages(checks, index)

                if packages:
                    print(
                        "[INFO] Candidate packages: "
                        + " ".join(packages)
                    )

            print(
                f"[INFO] Preparation: "
                f"./lab deps install {args.target}"
            )

            return 1

        print("[OK] Build prerequisites satisfied")
        return 0

    except (
        OSError, ValueError, RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
