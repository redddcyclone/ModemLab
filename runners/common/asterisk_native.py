"""Optional isolated native Asterisk build and installation."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from configuration import ROOT
from host_setup import admin
from build_dependencies import package_manager


VERSION = "22.12.0"

DOWNLOAD_ROOT = (
    "https://downloads.asterisk.org/"
    "pub/telephony/asterisk"
)

BASE = ROOT / "runtime/asterisk-native" / VERSION
PREFIX = BASE / "prefix"

RPM_PACKAGES = (
    "gcc",
    "gcc-c++",
    "make",
    "binutils",
    "pkgconf-pkg-config",
    "patch",
    "diffutils",
    "findutils",
    "tar",
    "gzip",
    "bzip2",
    "wget",
    "perl",
    "python3",
    "autoconf",
    "automake",
    "libtool",
    "bison",
    "flex",
    "ca-certificates",
    "libedit-devel",
    "jansson-devel",
    "sqlite-devel",
    "libuuid-devel",
    "libxml2-devel",
    "openssl-devel",
    "libcurl-devel",
    "ncurses-devel",
    "zlib-devel",
    "libcap-devel",
)

DEBIAN_PACKAGES = (
    "gcc",
    "g++",
    "make",
    "binutils",
    "pkg-config",
    "patch",
    "diffutils",
    "findutils",
    "tar",
    "gzip",
    "bzip2",
    "wget",
    "perl",
    "python3",
    "autoconf",
    "automake",
    "libtool",
    "bison",
    "flex",
    "ca-certificates",
    "libedit-dev",
    "libjansson-dev",
    "libsqlite3-dev",
    "uuid-dev",
    "libxml2-dev",
    "libssl-dev",
    "libcurl4-openssl-dev",
    "libncurses-dev",
    "zlib1g-dev",
    "libcap-dev",
)

REQUIRED_MODULES = (
    "chan_pjsip.so",
    "res_pjsip.so",
    "res_pjsip_session.so",
    "res_pjsip_registrar.so",
    "res_pjsip_authenticator_digest.so",
    "res_pjsip_endpoint_identifier_user.so",
    "res_pjsip_sdp_rtp.so",
    "res_rtp_asterisk.so",
    "pbx_config.so",
    "app_dial.so",
    "codec_ulaw.so",
)


def run(command, cwd=None, env=None):
    print(
        "[RUN] " + " ".join(map(str, command)),
        flush=True,
    )

    subprocess.run(
        list(map(str, command)),
        cwd=cwd,
        env=env,
        check=True,
    )


def install_dependencies():
    manager, index = package_manager()

    if manager is None:
        raise RuntimeError(
            "Unsupported automatic package manager. "
            "Install the Asterisk build requirements manually."
        )

    packages = list(
        RPM_PACKAGES if index == 0 else DEBIAN_PACKAGES
    )

    # Existing curl-minimal is sufficient on RPM systems.
    if not shutil.which("curl"):
        packages.append("curl")

    print(
        "[INFO] Installing native Asterisk build dependencies",
        flush=True,
    )

    admin(manager, "install", "-y", *packages)

    print("[OK] Native Asterisk dependency installation completed")


def checksum(text, filename):
    lines = text.strip().splitlines()

    if len(lines) != 1:
        raise ValueError("Unexpected SHA-256 manifest")

    fields = lines[0].split()

    if len(fields) not in (1, 2):
        raise ValueError("Invalid SHA-256 manifest")

    if not re.fullmatch(r"[0-9a-fA-F]{64}", fields[0]):
        raise ValueError("Invalid SHA-256 digest")

    if (
        len(fields) == 2
        and fields[1].lstrip("*") != filename
    ):
        raise ValueError("Checksum filename mismatch")

    return fields[0].lower()


def sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for block in iter(
            lambda: stream.read(1024 * 1024),
            b"",
        ):
            digest.update(block)

    return digest.hexdigest()


def verify_download(archive, checksum_file):
    expected = checksum(
        checksum_file.read_text(encoding="utf-8"),
        archive.name,
    )

    actual = sha256(archive)

    if actual != expected:
        raise RuntimeError("Asterisk source checksum mismatch")

    print(f"[OK] Asterisk source SHA-256: {actual}")

    return actual


def download(url, destination):
    run([
        "curl",
        "--proto", "=https",
        "--proto-redir", "=https",
        "--tlsv1.2",
        "--fail",
        "--location",
        "--silent",
        "--show-error",
        "--retry", "3",
        "--connect-timeout", "20",
        "--max-time", "600",
        "--output", destination,
        url,
    ])


def build_jobs():
    value = int(
        os.environ.get(
            "MODEMLAB_JOBS",
            str(min(os.cpu_count() or 1, 4)),
        )
    )

    if not 1 <= value <= 256:
        raise ValueError("Invalid MODEMLAB_JOBS")

    return value


def configure_arguments(prefix):
    prefix = Path(prefix)

    if not prefix.is_absolute():
        raise ValueError("Asterisk prefix must be absolute")

    # Upstream make recipes do not consistently handle
    # whitespace or shell metacharacters in directory names.
    if not re.fullmatch(
        r"/[A-Za-z0-9_./-]+", str(prefix)
    ):
        raise ValueError(
            "Native Asterisk requires a simple Linux project path"
        )

    return [
        f"--prefix={prefix}",
        f"--exec-prefix={prefix}",
        f"--sbindir={prefix / 'sbin'}",
        f"--libdir={prefix / 'lib'}",
        f"--sysconfdir={prefix / 'etc'}",
        f"--localstatedir={prefix / 'var'}",
        f"--includedir={prefix / 'include'}",
        f"--mandir={prefix / 'share/man'}",
        "--with-pjproject-bundled",
    ]


def publish_build(record):
    fd, temporary = tempfile.mkstemp(
        prefix=".build-record-",
        dir=BASE,
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, indent=2)
            stream.write("\n")

        os.replace(temporary, BASE / "build.json")

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def build():
    if PREFIX.exists():
        raise RuntimeError(
            "This native Asterisk version is already installed. "
            "Use native verify."
        )

    arguments = configure_arguments(PREFIX)

    for tool in (
        "curl", "tar", "make", "gcc", "g++", "pkg-config",
    ):
        if not shutil.which(tool):
            raise RuntimeError(
                f"Missing {tool}; run asterisk native deps"
            )

    work = Path(tempfile.mkdtemp(
        prefix="build-",
        dir=BASE,
    ))

    archive = work / f"asterisk-{VERSION}.tar.gz"
    manifest = work / f"asterisk-{VERSION}.sha256"

    print(f"[INFO] Native build directory: {work}")

    download(
        f"{DOWNLOAD_ROOT}/{manifest.name}",
        manifest,
    )

    download(
        f"{DOWNLOAD_ROOT}/{archive.name}",
        archive,
    )

    digest = verify_download(archive, manifest)

    run([
        "tar",
        "--extract",
        "--gzip",
        "--no-same-owner",
        "--no-same-permissions",
        "--file", archive,
        "--directory", work,
    ])

    source = work / f"asterisk-{VERSION}"

    if not (source / "configure").is_file():
        raise RuntimeError("Asterisk configure script missing")

    jobs = build_jobs()

    print("\n===== CONFIGURE ASTERISK =====", flush=True)

    try:
        run(
            ["./configure", *arguments],
            cwd=source,
        )

        print("\n===== ASTERISK MENUSELECT =====", flush=True)

        run(
            ["make", "menuselect.makeopts"],
            cwd=source,
        )

        run(
            [
                "menuselect/menuselect",
                "--disable", "BUILD_NATIVE",
                "menuselect.makeopts",
            ],
            cwd=source,
        )

        print("\n===== BUILD ASTERISK =====", flush=True)

        run(
            ["make", f"-j{jobs}", "all"],
            cwd=source,
        )

    except BaseException:
        artifact = os.environ.get("MODEMLAB_ARTIFACT_DIR")

        if artifact:
            log = source / "config.log"

            if log.is_file():
                target = Path(artifact)
                target.mkdir(parents=True, exist_ok=True)

                shutil.copy2(
                    log,
                    target / "asterisk-config.log",
                )

        print(f"[INFO] Failed build retained: {work}")
        raise

    executable = source / "main/asterisk"

    if not executable.is_file():
        raise RuntimeError("Compiled Asterisk binary missing")

    publish_build({
        "version": VERSION,
        "source": str(source.relative_to(BASE)),
        "sha256": digest,
        "prefix": str(PREFIX),
    })

    print("[OK] Native Asterisk compilation completed")
    print(f"[INFO] Build retained: {source}")


def build_source():
    record = json.loads(
        (BASE / "build.json").read_text()
    )

    if (
        record.get("version") != VERSION
        or record.get("prefix") != str(PREFIX)
    ):
        raise ValueError("Build record does not match installation")

    source = (BASE / record["source"]).resolve()

    if (
        BASE.resolve() not in source.parents
        or not (source / "main/asterisk").is_file()
        or not (source / "Makefile").is_file()
    ):
        raise ValueError("Invalid native build directory")

    return source


def runtime_environment(prefix):
    env = dict(os.environ)

    previous = env.get("LD_LIBRARY_PATH")

    env["LD_LIBRARY_PATH"] = (
        str(prefix / "lib")
        + (":" + previous if previous else "")
    )

    return env


def verify_tree(prefix):
    prefix = Path(prefix)

    executable = prefix / "sbin/asterisk"
    modules = prefix / "lib/asterisk/modules"

    if not executable.is_file():
        raise RuntimeError("Installed Asterisk binary missing")

    if not os.access(executable, os.X_OK):
        raise RuntimeError("Asterisk binary is not executable")

    missing = [
        name for name in REQUIRED_MODULES
        if not (modules / name).is_file()
    ]

    if missing:
        raise RuntimeError(
            "Missing Asterisk modules: " + ", ".join(missing)
        )

    env = runtime_environment(prefix)

    result = subprocess.run(
        [str(executable), "-V"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )

    version = result.stdout.strip()

    if version != f"Asterisk {VERSION}":
        raise RuntimeError(
            f"Unexpected Asterisk version: {version!r}"
        )

    print(f"[OK] {version}")

    for name in REQUIRED_MODULES:
        print(f"[OK] Module available: {name}")

    print("[OK] Native Asterisk installation verified")


def install():
    if PREFIX.exists():
        raise RuntimeError(
            "Native installation already exists; "
            "refusing to overwrite it"
        )

    source = build_source()

    # The upstream install target may execute this
    # distribution-specific global post-install hook.
    # Never invoke an existing host installation hook.
    hook = Path("/usr/sbin/asterisk-post-install")

    if hook.exists() and os.access(hook, os.X_OK):
        raise RuntimeError(
            "Host Asterisk post-install hook detected; "
            "automatic isolated installation refused"
        )

    stage = Path(tempfile.mkdtemp(
        prefix="install-stage-",
        dir=BASE,
    ))

    try:
        print(
            "\n===== STAGED ASTERISK INSTALLATION =====",
            flush=True,
        )

        # DESTDIR also prevents the upstream makefile
        # from rebuilding the global dynamic linker cache.
        run(
            [
                "make",
                f"DESTDIR={stage}",
                "install",
            ],
            cwd=source,
        )

        installed = stage / PREFIX.relative_to("/")

        verify_tree(installed)

        if PREFIX.exists():
            raise RuntimeError(
                "Installation appeared during staging"
            )

        # Publish on the same filesystem, without installing
        # samples, system services or global configuration.
        installed.rename(PREFIX)

    finally:
        shutil.rmtree(stage)

    print(f"[OK] Native Asterisk installed: {PREFIX}")
    print("[INFO] No system Asterisk configuration replaced")
    print("[INFO] No service installed or started")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv

    if argv and argv[0] in ("start", "status", "stop"):
        from asterisk_native_service import main as service_main
        return service_main(argv)

    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Lifecycle commands: start DIRECTORY, status, stop",
    )

    parser.add_argument(
        "action",
        choices=("deps", "build", "install", "verify"),
    )

    args = parser.parse_args(argv)

    try:
        if args.action == "deps":
            install_dependencies()
            return 0

        BASE.mkdir(
            mode=0o700,
            parents=True,
            exist_ok=True,
        )

        # Serialize native build and install operations.
        with (BASE / ".lock").open("a") as lock:
            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

            if args.action == "build":
                build()

            elif args.action == "install":
                install()

            else:
                verify_tree(PREFIX)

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
