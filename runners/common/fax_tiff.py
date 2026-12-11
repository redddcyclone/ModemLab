# SPDX-License-Identifier: MIT
"""External TIFF document transfer using the native libdmodem fax API.

The transport is a bounded in-process line, NOT SIP.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from configuration import ROOT, load_config, project_path
from lab_cli import new_bundle, archive_bundle
from line_runner import revision, clean, fetchcontent_option
from qualification import install_cancel_handler, require, run_logged

PIN = "eca65efb557680bd723bb46d3124465fc7dd9d9b"
PROFILES = ("ulaw", "alaw", "udptl", "fec", "rtp", "tcp", "v34")
STATUS = re.compile(r"^MODEMLAB_TIFF (sender|receiver) done=([01]) complete=([01]) ok=([01]) pages=(\d+) rate=(\d+) ecm=([01]) fine=([01]) error=(\S+)$", re.M)
WIRE = re.compile(r"^MODEMLAB_TIFF_WIRE ticks=(\d+) ab=(\d+) ba=(\d+) ab_bytes=(\d+) ba_bytes=(\d+)$", re.M)


def evidence(log, profile):
    rows = STATUS.findall(log)
    wire = WIRE.findall(log)
    complete = (log.splitlines().count("MODEMLAB_TIFF_READY") == 1
                and len(rows)==2 and {r[0] for r in rows}=={"sender","receiver"}
                and len(wire)==1)
    endpoints = {r[0]: dict(zip(("done","complete","ok","pages","rate","ecm","fine"), map(int,r[1:8])), error=r[8]) for r in rows}
    counts = list(map(int,wire[0])) if len(wire)==1 else []
    audio = profile in ("ulaw","alaw")
    verified = bool(complete and counts[0]>0 and
        (all(n==0 for n in counts[1:]) if audio else all(n>0 for n in counts[1:]))
        and all(e["done"]==e["complete"]==e["ok"]==e["ecm"]==1 and e["pages"]>0
                and e["rate"]>0 and e["error"]=="NO_ERROR"
                and (profile!="v34" or e["rate"]==33600) for e in endpoints.values())
        and endpoints["sender"]["pages"]==endpoints["receiver"]["pages"])
    return {"complete":bool(complete),"verified":verified,"endpoints":endpoints,"wire":counts}


def selftest():
    log = ("MODEMLAB_TIFF_READY\n"
           "MODEMLAB_TIFF sender done=1 complete=1 ok=1 pages=2 rate=14400 ecm=1 fine=1 error=NO_ERROR\n"
           "MODEMLAB_TIFF receiver done=1 complete=1 ok=1 pages=2 rate=14400 ecm=1 fine=1 error=NO_ERROR\n"
           "MODEMLAB_TIFF_WIRE ticks=100 ab=12 ba=12 ab_bytes=200 ba_bytes=200\n")
    checks = [evidence(log,"udptl")["verified"],
              not evidence(log,"ulaw")["verified"],
              not evidence(log,"v34")["verified"],
              not evidence(log.replace("complete=1","complete=0"),"udptl")["verified"],
              not evidence(log.replace("receiver done=1","sender done=1"),"udptl")["complete"],
              not evidence(log.replace("ba=12","ba=0"),"udptl")["verified"]]
    print(f"TIFF evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(config, args):
    directory = new_bundle(config,"fax-tiff").resolve()
    repo = project_path(config["servers"]["dmodem"]["repository"])
    report = {"kind":"native-tiff-line","profile":args.profile,"tests":{},"success":False}
    binary = repo/"build/dmodemd/dmodemd"
    env = {k:v for k,v in os.environ.items() if not k.startswith(("SIP_","DSP_","DMODEM_","GTEST_"))}
    try:
        report["revision"]=revision(repo)
        require(report["revision"]==PIN and clean(repo),"Unexpected D-Modem source")
        report["production_before"]=digest(binary)
        src=directory/"sent.tif"
        if args.file:
            require(args.file.stat().st_size<=64*1024*1024,"TIFF exceeds 64 MiB")
            shutil.copyfile(args.file,src)
        with tempfile.TemporaryDirectory(prefix="modemlab-tiff-",dir="/tmp") as tmp:
            build=Path(tmp)
            command=["cmake","-S",repo,"-B",build,"-DCMAKE_BUILD_TYPE=Release",
                     "-DDMODEM_TESTS=ON",fetchcontent_option(args.allow_fetch),
                     "-DDMODEM_DMODEMD=OFF","-DDMODEM_ASTERISK=OFF",
                     "-DDMODEM_APP_DMODEM=OFF","-DDMODEM_FREESWITCH=OFF",
                     "-DDMODEM_ARI=OFF","-DDMODEM_USB=OFF"]
            require(run_logged(command,directory/"configure.log",build,env,600)==0,"CMake configuration failed")
            require(run_logged(["cmake","--build",build,"--target","dmodem","fax_doc",
                       "--parallel",str(args.jobs)],directory/"build.log",build,env,1800)==0,"Native library build failed")
            libs=list(build.rglob("libdmodem.a"))
            require(len(libs)==1,"Missing or ambiguous library")
            exe=build/"fax-host"
            require(run_logged(["c++","-std=c++17","-O2","-I",repo/"frontend/dmodemd",
                      ROOT/"runners/bridges/dmodem_fax_document.cpp",libs[0],"-pthread","-lm","-o",exe],
                     directory/"adapter-build.log",build,env,180)==0,"Host adapter build failed")
            compare=build/"dsp/test/fax_doc"
            if args.fixture:
                require(run_logged([compare,"light",src],directory/"fixture.log",build,env,60)==0,"Fixture failed")
            report["input_sha256"]=digest(src)
            for profile in PROFILES if args.profile=="all" else (args.profile,):
                item=directory/profile
                item.mkdir()
                out=item/"received.tif"
                entry={"success":False}
                report["tests"][profile]=entry
                entry["returncode"]=run_logged([exe,profile,src,out,str(args.seconds)],item/"native.log",build,env,180)
                entry.update(evidence((item/"native.log").read_text(errors="replace"),profile))
                if out.is_file():
                    entry["received_sha256"]=digest(out)
                    entry["compare_rc"]=run_logged([compare,"compare",src,out],item/"compare.log",build,env,60)
                    result=(item/"compare.log").read_text(errors="replace")
                    n=re.fullmatch(r"PASS: (\d+) pages the same\s*",result)
                    entry["pages_match"]=bool(entry["compare_rc"]==0 and n and
                        all(int(n[1])==e["pages"] for e in entry["endpoints"].values()))
                entry["success"]=bool(entry["returncode"]==0 and entry["verified"] and entry.get("pages_match"))
                print(json.dumps({"profile":profile,**entry}),flush=True)
        report["source_unchanged"]=clean(repo) and revision(repo)==PIN
        report["production_unchanged"]=digest(binary)==report["production_before"]
        report["input_unchanged"]=digest(src)==report["input_sha256"]
        report["success"]=bool(report["source_unchanged"] and report["production_unchanged"]
            and report["input_unchanged"] and report["tests"] and all(e["success"] for e in report["tests"].values()))
    except KeyboardInterrupt:
        report["interrupted"]=True
    except Exception as exc:
        report["error"]=str(exc)
    finally:
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("file",nargs="?",type=Path)
    p.add_argument("--fixture",action="store_true",help="Use native two-page test fixture")
    p.add_argument("--profile",choices=(*PROFILES,"all"),default="all")
    p.add_argument("--seconds",type=int,default=600,help="Maximum simulated line seconds")
    p.add_argument("--jobs",type=int,default=int(os.environ.get("MODEMLAB_JOBS","4")))
    p.add_argument("--allow-fetch",action="store_true")
    p.add_argument("--selftest",action="store_true")
    args=p.parse_args()
    if args.selftest:
        return 0 if selftest() else 1
    if bool(args.file)==args.fixture or not 30<=args.seconds<=900 or args.jobs<1:
        p.error("Provide a TIFF or --fixture and valid duration/jobs")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
