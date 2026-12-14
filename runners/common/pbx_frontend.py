# SPDX-License-Identifier: MIT
"""Build, stage and run original D-Modem PBX interfaces, without installing them."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from configuration import ROOT, load_config, project_path

# target: (output relative to native build, install component)
TARGETS = {
    "dmodem-ari": ("ari/dmodem-ari", "dmodem-ari"),
    "dmodem-ari-diag": ("ari/dmodem-ari-diag", "dmodem-ari-diag"),
    "app_dmodem": ("asterisk/app_dmodem.so", "asterisk"),
    "app_dmodem_diag": ("asterisk/app_dmodem_diag.so", "app_dmodem_diag"),
    "codec_clearmode": ("asterisk/codec_clearmode.so", "asterisk"),
    "mod_dmodem": ("freeswitch/mod_dmodem.so", "freeswitch"),
    "mod_dmodem_diag": ("freeswitch/mod_dmodem_diag.so", "mod_dmodem_diag"),
    "freepbx_module": ("freepbx/dmodem-*.tgz", "freepbx"),
}
ARI = ("dmodem-ari", "dmodem-ari-diag")
AST = ("app_dmodem", "app_dmodem_diag", "codec_clearmode")
FS = ("mod_dmodem", "mod_dmodem_diag")
DEFINES = ("ASTERISK_INCLUDE_DIR", "ASTERISK_MODULES_DIR", "ASTERISK_CONF_DIR",
           "FREESWITCH_PKGCONFIG", "FREESWITCH_MODULES_DIR", "FREESWITCH_CONF_DIR",
           "CMAKE_INSTALL_PREFIX", "DMODEM_SYSTEMD_UNIT_DIR",
           "DMODEM_FREEPBX_MODULES_DIR", "DMODEM_FREEPBX_ASTERISK_DIR")


def source_revision(repo):
    rev = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", rev):
        raise ValueError("Invalid upstream revision")
    return rev


def outputs(build, target):
    pattern = TARGETS[target][0]
    return sorted(p for p in build.glob(pattern) if p.is_file())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    p = sub.add_parser("build")
    p.add_argument("target", choices=TARGETS)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--define", action="append", default=[], metavar="KEY=VALUE")
    p = sub.add_parser("stage", help="Stage native install component using DESTDIR; no system install")
    p.add_argument("target", choices=TARGETS)
    p.add_argument("directory", type=Path)
    p = sub.add_parser("run", help="Run native ARI service in foreground")
    p.add_argument("target", choices=ARI)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--app")
    p.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "list":
        for name, (_, component) in TARGETS.items():
            print(f"{name}\t{component}")
        return 0
    try:
        repo = project_path(load_config()["servers"]["dmodem"]["repository"])
        rev = source_revision(repo)
        target = args.target
        build = ROOT / "build" / "pbx" / rev / target
        if target.startswith("app_dmodem"):
            print("[NOTICE] Native Asterisk module is for your own installation only; do not distribute its binary.", flush=True)
        if args.action == "build":
            if not 1 <= args.jobs <= 64:
                raise ValueError("jobs must be 1..64")
            defs = {}
            for item in args.define:
                key, sep, value = item.partition("=")
                if not sep or key not in DEFINES or key in defs or not value:
                    raise ValueError("Unsupported or repeated CMake definition: " + key)
                defs[key] = value
            if not shutil.which("cmake"):
                raise ValueError("CMake missing; no installation attempted")
            options = {"DMODEM_TESTS":"OFF","DMODEM_DMODEMD":"OFF","DMODEM_EMBED":"OFF",
                       "DMODEM_ASTERISK":"ON" if target in AST else "OFF",
                       "DMODEM_APP_DMODEM":"ON" if target.startswith("app_dmodem") else "OFF",
                       "DMODEM_FREESWITCH":"ON" if target in FS else "OFF",
                       "DMODEM_ARI":"ON" if target in ARI else "OFF", **defs}
            subprocess.run(["cmake","-S",str(repo),"-B",str(build),
                            *["-D"+k+"="+v for k,v in options.items()]],check=True)
            subprocess.run(["cmake","--build",str(build),"--target",target,
                            "--parallel",str(args.jobs)],check=True)
        built = outputs(build,target)
        if not built:
            raise ValueError("Native target output missing; run ./lab pbx build " + target)
        if args.action == "stage":
            dest = args.directory.expanduser().resolve()
            dest.mkdir(mode=0o700,parents=False,exist_ok=False)
            subprocess.run(["cmake","--install",str(build),"--component",TARGETS[target][1]],
                           env=dict(os.environ,DESTDIR=str(dest)),check=True)
            print("Staged native component:",dest)
        elif args.action == "run":
            config = args.config.expanduser().resolve()
            if not config.is_file():
                raise ValueError("Native ARI configuration file is missing")
            command = [str(built[0]),"-c",str(config)]
            if args.app:
                if not re.fullmatch(r"[A-Za-z0-9_-]+",args.app):
                    raise ValueError("Invalid ARI app name")
                command += ["-a",args.app]
            if args.verbose:
                command.append("-v")
            os.execv(command[0],command)
        else:
            for path in built:
                print(path)
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("[ERROR]",exc,file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
