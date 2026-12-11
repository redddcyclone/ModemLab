# SPDX-License-Identifier: MIT
"""Pinned D-Modem external interface qualification; no physical ISDN card required."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from line_runner import clean, revision, fetchcontent_option, inventory, inspect_xml
from qualification import require, run_logged, install_cancel_handler
from packet_capture import PacketCapture

PIN="eca65efb557680bd723bb46d3124465fc7dd9d9b"
GTEST={
    "capi": ("capi_test","capi",13),
    "q931": ("q931_test","dmodemd",14),
}
REFERENCE={
    "misdn": ("dmodemd_misdn",("dmodemd","dmodem_fake_misdn")),
    "embed": ("dmodem_embed",("embed_cat",)),
}
PROFILES=(*GTEST,*REFERENCE)


def evidence(profile,text):
    lines=text.splitlines()
    if profile=="misdn":
        expected=["1. clear channel: CONNECT 64000, caller ID, data both ways",
                  "2. 3.1 kHz audio: CONNECT 2400, data both ways",
                  "3., 4. BUSY, NO ANSWER"]
        passed=[lines.count(x)==1 for x in expected]
    elif profile=="embed":
        expected=["AT and ATI3: OK on both","CONNECT on both:","data from B to A",
                  "C refused the call from 127.0.0.1 (sip_accept_from)"]
        passed=[lines.count(expected[0])==1,
                len([x for x in lines if re.fullmatch(r"CONNECT on both: CONNECT \d+(?:.*)?",x)])==1,
                lines.count(expected[2])==1,lines.count(expected[3])==1]
    else:
        raise ValueError("Unknown reference profile")
    failures=[x for x in lines if x.startswith("FAIL:")]
    verified=all(passed) and lines.count("PASS")==1 and not failures
    return {"checks":dict(zip(expected,passed)),"failure_lines":failures,
            "verified":verified,
            "complete":bool(verified or (len(failures)==1 and lines.count("PASS")==0))}


def selftest():
    m=("1. clear channel: CONNECT 64000, caller ID, data both ways\n"
       "2. 3.1 kHz audio: CONNECT 2400, data both ways\n3., 4. BUSY, NO ANSWER\nPASS\n")
    e=("AT and ATI3: OK on both\nCONNECT on both: CONNECT 2400\n"
       "data from B to A\nC refused the call from 127.0.0.1 (sip_accept_from)\nPASS\n")
    checks=[evidence("misdn",m)["verified"],evidence("embed",e)["verified"],
        not evidence("misdn",m.replace("64000","9600"))["complete"],
        not evidence("embed",e.replace("CONNECT 2400","NO CARRIER"))["verified"],
        not evidence("embed","PASS\n")["complete"],
        evidence("misdn","FAIL: no carrier\n")["complete"],
        not evidence("misdn","FAIL: no carrier\n")["verified"],
        not evidence("embed",e+"FAIL: unexpected\n")["complete"]]
    print(f"Native interface evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def digest(path):
    with path.open("rb") as stream:
        h=hashlib.sha256()
        for data in iter(lambda:stream.read(1024*1024),b""):
            h.update(data)
        return h.hexdigest()


def capture_ok(data):
    return (data.get("success") is True and data.get("packets",0)>0
            and data.get("truncated_packets")==0 and data.get("tcpdump_kernel_dropped")==0)


def gtest(profile,build,item,env,args,entry):
    target,subdir,count=GTEST[profile]
    entry["build_rc"]=run_logged(["cmake","--build",build,"--target",target,"--parallel",str(args.jobs)],
        item/"build.log",build,env,args.timeout)
    require(entry["build_rc"]==0,"Native target build failed")
    exe=build/subdir/target
    entry["binary_sha256"]=digest(exe)
    listing=item/"inventory.log"
    require(run_logged([exe,"--gtest_list_tests"],listing,exe.parent,env,60)==0,"Inventory failed")
    expected=inventory(listing.read_text(errors="replace"))
    require(len(expected)==count,f"Expected {count} cases, found {len(expected)}")
    xml=item/"result.xml"
    rc=run_logged([exe,"--gtest_output=xml:"+str(xml)],item/"native.log",exe.parent,env,args.timeout)
    entry.update(inspect_xml(ET.parse(xml).getroot(),expected))
    entry["returncode"]=rc
    entry["success"]=bool(entry["success"] and rc==0)


def reference(profile,repo,build,item,env,args,config,entry):
    _,targets=REFERENCE[profile]
    entry["build_rc"]=run_logged(["cmake","--build",build,"--target",*targets,"--parallel",str(args.jobs)],
        item/"build.log",build,env,args.timeout)
    require(entry["build_rc"]==0,"Native reference build failed")
    if profile=="misdn":
        daemon=build/"dmodemd/dmodemd"
        fake=build/"dmodemd/libdmodem_fake_misdn.so"
        script=repo/"frontend/dmodemd/test/misdn_test.py"
        cmd=[sys.executable,script,daemon,fake]
        entry["binaries"]={p.name:digest(p) for p in (daemon,fake)}
    else:
        exe=build/"embed/embed_cat"
        script=repo/"frontend/embed/test/embed_test.py"
        cmd=[sys.executable,script,exe]
        entry["binaries"]={exe.name:digest(exe)}
    capture=PacketCapture(config,item,loopback=True) if profile=="embed" else None
    # mISDN fake sockets must have short filesystem paths. Its native
    # diagnostic log is copied into the archive before temporary cleanup.
    with tempfile.TemporaryDirectory(prefix="ml-if-",dir="/tmp") as tmp:
        try:
            if capture:
                capture.start()
            entry["returncode"]=run_logged(cmd,item/"native.log",build,dict(env,TMPDIR=tmp),180)
        finally:
            if capture:
                entry["capture"]=capture.stop()
            native_log=Path(tmp)/"misdn.log"
            if native_log.is_file():
                shutil.copy2(native_log,item/"misdn.log")
    entry.update(evidence(profile,(item/"native.log").read_text(errors="replace")))
    entry["success"]=bool(entry["verified"] and entry["returncode"]==0)


def run(config,args):
    repo=project_path(config["servers"]["dmodem"]["repository"])
    directory=new_bundle(config,"interface").resolve()
    binary=repo/"build/dmodemd/dmodemd"
    report={"kind":"native-dmodem-interface","profile":args.profile,"tests":{},"success":False}
    env={k:v for k,v in os.environ.items() if not k.startswith(("SIP_","DSP_","DMODEM_","GTEST_","FAKE_MISDN","LD_PRELOAD"))}
    profiles=PROFILES if args.profile=="all" else (args.profile,)
    try:
        require(sys.platform.startswith("linux"),"Native interface campaign requires Linux")
        report["revision"]=revision(repo)
        require(report["revision"]==PIN and clean(repo),"Unexpected D-Modem source")
        report["production_before"]=digest(binary)
        with tempfile.TemporaryDirectory(prefix="modemlab-if-",dir="/tmp") as tmp:
            build=Path(tmp)
            cmd=["cmake","-S",repo,"-B",build,"-DCMAKE_BUILD_TYPE=Release","-DDMODEM_TESTS=ON",
                 fetchcontent_option(args.allow_fetch),"-DDMODEM_DMODEMD=ON","-DDMODEM_EMBED=ON",
                 "-DDMODEM_ASTERISK=OFF","-DDMODEM_APP_DMODEM=OFF","-DDMODEM_FREESWITCH=OFF",
                 "-DDMODEM_ARI=OFF","-DDMODEM_USB=OFF"]
            report["configure_rc"]=run_logged(cmd,directory/"configure.log",build,env,args.timeout)
            require(report["configure_rc"]==0,"Native configuration failed")
            for profile in profiles:
                item=directory/profile
                item.mkdir()
                entry={"success":False}
                report["tests"][profile]=entry
                try:
                    if profile in GTEST:
                        gtest(profile,build,item,env,args,entry)
                    else:
                        reference(profile,repo,build,item,env,args,config,entry)
                except Exception as exc:
                    entry["error"]=str(exc)
                print(json.dumps({"profile":profile,**entry}),flush=True)
        report["source_unchanged"]=clean(repo) and revision(repo)==PIN
        report["production_unchanged"]=digest(binary)==report["production_before"]
        report["success"]=bool(report["source_unchanged"] and report["production_unchanged"]
            and set(report["tests"])==set(profiles) and all(e["success"] and not e.get("error") for e in report["tests"].values()))
    except KeyboardInterrupt:
        report["interrupted"]=True
    except Exception as exc:
        report["error"]=str(exc)
    finally:
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile",choices=(*PROFILES,"all","selftest"))
    p.add_argument("--allow-fetch",action="store_true")
    p.add_argument("--jobs",type=int,default=int(os.environ.get("MODEMLAB_JOBS","4")))
    p.add_argument("--timeout",type=int,default=1800)
    args=p.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    if args.jobs<1 or args.timeout<1:
        p.error("jobs and timeout must be positive")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
