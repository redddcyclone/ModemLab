# SPDX-License-Identifier: MIT
"""Explicit entry points to pinned original modem frontends."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from configuration import ROOT, load_config, project_path
from line_runner import clean, revision
from qualification import require

PINS={"binmodem":"147ca40cab6ace0f09f6ce5868423a54fc8b486c",
      "dmodem":"eca65efb557680bd723bb46d3124465fc7dd9d9b",
      "v90modem":"d65c2a8c086351a8aed81afa359f77eee1eb762b"}
PROGRAMS={
    "binmodem":("binmodem","gui","binmodem --telnet"),
    "dialsnoop":("binmodem","gui","dialsnoop"),
    "modem-sip":("binmodem","modem","modem-sip"),
    "modem-dial":("binmodem","modem","modem-dial"),
    "modem-call":("binmodem","modem","modem-call"),
    "line-check":("binmodem","modem","line-check"),
    "varc-link":("binmodem","modem","varc-link"),
    "dmodemd":("dmodem",None,"dmodemd"),
    "sip_v90_modem":("v90modem",None,"sip_v90_modem"),
}
BUILD_ROOT=ROOT/"build"/"native-frontends"

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def path_for(program,repo,rev=None):
    backend,package,_=PROGRAMS[program]
    if package:
        return BUILD_ROOT/(rev or PINS[backend])/"release"/program
    return repo/("build/dmodemd/dmodemd" if backend=="dmodem" else program)

def cargo_command(program,offline=False,rev=None):
    backend,package,_=PROGRAMS[program]
    require(package,"Use ./lab build "+backend)
    return ["cargo","build","--locked","--release","--package",package,"--bin",program,
            "--target-dir",str(BUILD_ROOT/(rev or PINS[backend]))]+(["--offline"] if offline else [])

def source(repo,backend):
    # Operational frontends follow the checked-out upstream, not a historical campaign pin.
    return revision(repo)

def selftest():
    assert len(PROGRAMS)==9
    for name,(backend,package,_) in PROGRAMS.items():
        assert path_for(name,Path("/tmp/upstream")).name==name
        if package:
            cmd=cargo_command(name,True)
            assert cmd[:4]==["cargo","build","--locked","--release"]
            assert cmd[cmd.index("--bin")+1]==name and cmd[-1]=="--offline"
    print("Native frontend command selftest passed")
    return True

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("list","selftest","build","check","run"))
    p.add_argument("program",nargs="?",choices=PROGRAMS)
    p.add_argument("--offline",action="store_true")
    argv=list(sys.argv[1:] if argv is None else argv)
    if "--" in argv:
        i=argv.index("--")
        own,native=argv[:i],argv[i+1:]
    else:
        own,native=argv,[]
    args=p.parse_args(own)
    if args.action in ("list","selftest"):
        if args.program or native or args.offline:
            p.error("Unexpected argument")
        if args.action=="selftest":
            return 0 if selftest() else 1
        for name,(backend,package,_) in PROGRAMS.items():
            print(f"{name}\t{backend}\t{'isolated cargo build' if package else 'production binary'}")
        return 0
    if args.program is None or (native and args.action!="run") or (args.offline and args.action!="build"):
        p.error("Select a program; native arguments only with run --")
    backend,package,marker=PROGRAMS[args.program]
    try:
        repo=project_path(load_config()["servers"][backend]["repository"])
        before=source(repo,backend)
        exe=path_for(args.program,repo,before)
        if not clean(repo):
            print("[WARNING] Upstream working tree has local changes",file=sys.stderr)
        if args.action=="build":
            require(package,"Use ./lab build "+backend)
            require(shutil.which("cargo"),"Cargo missing; no installation attempted")
            env={k:v for k,v in os.environ.items() if k not in
                 ("RUSTFLAGS","CARGO_ENCODED_RUSTFLAGS","CARGO_TARGET_DIR","CARGO_BUILD_TARGET")}
            proc=subprocess.run(cargo_command(args.program,args.offline,before),cwd=repo,env=env)
            require(proc.returncode==0,"Native frontend build failed")
        require(exe.is_file() and os.access(exe,os.X_OK),"Missing executable: "+str(exe))
        if args.action=="run":
            print("Native "+args.program+" ("+before+")",file=sys.stderr,flush=True)
            os.execv(str(exe),[str(exe),*native])
        elif args.action=="check":
            result=subprocess.run([str(exe),"--help"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                  timeout=20,cwd=ROOT)
            text=result.stdout.decode(errors="replace")
            print(text,end="")
            # varc-link uses its usage() error path for --help.
            expected_rc=2 if args.program=="varc-link" else 0
            require(result.returncode==expected_rc and marker.lower() in text.lower(),"Native help not verified")
        require(source(repo,backend)==before,"Native source changed")
        print(json.dumps({"program":args.program,"revision":before,"executable":str(exe),
                          "sha256":digest(exe),"action":args.action,"source_unchanged":True}))
        return 0
    except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
        print("[ERROR] "+str(exc),file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
