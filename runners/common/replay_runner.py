# SPDX-License-Identifier: MIT
"""Offline native replay and capture conversion for the frozen libv90modem."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from line_runner import clean, revision
from qualification import require, run_logged, install_cancel_handler

PIN="1078843fb7cf902b5b8ff89a15389e81de60d905"
FIXTURES=("cxa","v34a","v21a","usr7","usr6","x2r2","x2b","usrc1","ht802-move","usrb1")
PROGRAMS=("v90m-replay","rec_orig","rec_hst","hst-scan","bench_hst","hst-call-replay")
SCRIPTS={
    "options":("replay-opts.sh",("v90m-replay","rec_orig"),"replay options: pass"),
    "hst":("replay-hst.sh",("v90m-replay","rec_hst","hst-scan","bench_hst"),"replay HST: pass"),
    "courier-reversal":("replay-courier-rev.sh",("v90m-replay",),"replay Courier reversal: pass"),
    "courier-answer":("replay-courier-ans.sh",("hst-call-replay",),"replay Courier answering: pass"),
}
RTP_CASES=("pcap, IPv4","telephone-events beside G.711","pcapng, IPv6, RFC 2198",
           "RFC 2198 from the first packet","RFC 2198, two layers, from the first packet",
           "RFC 2198, an empty redundant block, from the first packet","--sent")
MODULATION=re.compile(r"modulation (\d+), (\d+) bit/s down, (\d+) up")
LIMIT=259200008


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda:stream.read(1024*1024),b""):
            h.update(data)
    return h.hexdigest()


def recording(path):
    size=path.stat().st_size
    with path.open("rb") as stream:
        linear=stream.read(8)==b"V90DLIN1"
    offset=8 if linear else 0
    block=240 if linear else 160
    require(0<size<=LIMIT and size>offset and (size-offset)%block==0,"Invalid or truncated native recording")
    samples=(size-offset)//block*80
    require(samples<=3*3600*8000,"Recording exceeds native duration limit")
    return {"linear_receive":linear,"samples":samples,"bytes":size,"sha256":digest(path)}


def fixture_inventory(text):
    rows={}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name=line.split()[0]
        found=MODULATION.search(line)
        require(name.endswith(".raw.xz") and found and name[:-7] not in rows,"Invalid fixture inventory")
        rows[name[:-7]]=found[0]
    require(tuple(rows)==FIXTURES,"Pinned fixture inventory mismatch")
    return rows


def observe_fixtures(log,expected,rc):
    lines=log.splitlines()
    rows={name:lines.count(f"  {name}.raw.xz: {mod}; trace identical")==1 for name,mod in expected.items()}
    failed=[line for line in lines if line.startswith("  FAIL ")]
    skipped=any("not here, skipped" in line for line in lines)
    complete=not skipped and ((rc==0 and all(rows.values()) and lines.count("fixtures: all present ones pass")==1 and not failed)
        or (rc==1 and lines.count("FIXTURES FAILED")==1 and all(rows[n] or any(s.startswith("  FAIL "+n+".raw.xz:") for s in failed) for n in expected)))
    return {"complete":bool(complete),"success":bool(complete and rc==0),"cases":rows}


def observe_script(name,log,rc):
    lines=log.splitlines()
    if name=="rtp":
        passed={case:lines.count("rtp2rec self-test: "+case+": pass")==1 for case in RTP_CASES}
        failed={case:any(line.startswith("rtp2rec self-test: "+case+": FAIL") for line in lines) for case in RTP_CASES}
        complete=all(passed[c]!=failed[c] for c in RTP_CASES) and rc==(0 if all(passed.values()) else 1)
        return {"complete":bool(complete),"success":bool(complete and rc==0),"cases":passed}
    marker=SCRIPTS[name][2]
    failures=[line for line in lines if line.startswith("  FAIL:")]
    complete=(rc==0 and lines.count(marker)==1 and not failures) or (rc==1 and bool(failures) and marker not in lines)
    return {"complete":bool(complete),"success":bool(complete and rc==0),"failures":failures}


def selftest():
    expected={"v34a":"modulation 5, 31200 bit/s down, 28800 up"}
    good="  v34a.raw.xz: "+expected["v34a"]+"; trace identical\nfixtures: all present ones pass\n"
    rtp="\n".join("rtp2rec self-test: "+c+": pass" for c in RTP_CASES)
    checks=[observe_fixtures(good,expected,0)["success"],
        not observe_fixtures(good.replace("trace identical","not here, skipped"),expected,0)["complete"],
        observe_fixtures("  FAIL v34a.raw.xz: replay exit 1\nFIXTURES FAILED\n",expected,1)["complete"],
        not observe_fixtures(good,expected,1)["complete"],
        observe_script("options","replay options: pass\n",0)["success"],
        not observe_script("options","replay options: pass\n  FAIL: error\n",0)["complete"],
        observe_script("rtp",rtp,0)["success"],
        not observe_script("rtp",rtp.replace(": pass",": FAIL",1),0)["complete"]]
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/"input.raw"
        for data,linear in ((bytes(160),False),(b"V90DLIN1"+bytes(240),True)):
            p.write_bytes(data)
            checks.append(recording(p)["linear_receive"]==linear and recording(p)["samples"]==80)
        p.write_bytes(bytes(159))
        try:
            recording(p)
            checks.append(False)
        except RuntimeError:
            checks.append(True)
    print(f"Replay evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def native_build(repo,build,directory,env,args,programs):
    rc=run_logged(["make","-C",repo,"BUILD="+str(build),"-j"+str(args.jobs),
                    *[str(build/p) for p in programs]],directory/"build.log",repo,env,args.timeout)
    require(rc==0,"Native replay build failed")
    require(all((build/p).is_file() and os.access(build/p,os.X_OK) for p in programs),"Missing replay executable")


def fixtures(repo,build,directory,env,args,report):
    root=repo/"test/fixtures"
    expected=fixture_inventory((root/"fixtures.txt").read_text())
    report["fixture_sha256"]={}
    for name in FIXTURES:
        for path in (root/(name+".raw.xz"),root/"golden"/(name+".txt")):
            require(path.is_file(),"Missing public fixture: "+path.name)
            report["fixture_sha256"][str(path.relative_to(root))]=digest(path)
    for name in ("courier-hst-rev","courier-hst-ans"):
        path=root/(name+".raw.xz")
        report["fixture_sha256"][path.name]=digest(path)
    native_build(repo,build,directory,env,args,PROGRAMS)
    commands={"recordings":[root/"check.sh",build/"v90m-replay"]}
    commands.update({name:[root/script,*[build/p for p in programs]]
                     for name,(script,programs,_) in SCRIPTS.items()})
    commands["rtp"]=[sys.executable,repo/"tools/rtp2rec.py","--self-test"]
    report["tests"]={}
    for name,cmd in commands.items():
        log=directory/(name+".log")
        rc=run_logged(cmd,log,repo,env,args.timeout)
        text=log.read_text(errors="replace")
        result=observe_fixtures(text,expected,rc) if name=="recordings" else observe_script(name,text,rc)
        report["tests"][name]=dict(result,returncode=rc)
        print(json.dumps({"case":name,**report["tests"][name]}),flush=True)
    require(all(digest(root/name)==value for name,value in report["fixture_sha256"].items()),"Fixture changed")
    return all(v["success"] for v in report["tests"].values())


def user_tool(repo,build,directory,env,args,report):
    source=args.file.resolve()
    require(source.is_file() and 0<source.stat().st_size<=LIMIT,"Input missing or too large")
    local=directory/("input.raw" if args.profile in ("answer","fields","levels","hst") else "input.pcap" if args.profile in ("pcap","streams") else "input.g711")
    shutil.copyfile(source,local)
    report["input_sha256"]=digest(local)
    if args.profile in ("answer","fields","levels","hst"):
        report["recording"]=recording(local)
    if args.profile=="levels":
        require(not report["recording"]["linear_receive"] and not args.alaw,"Native capinfo only supports companded mu-law")
        command=[sys.executable,repo/"tools/capinfo.py",local]
    elif args.profile in ("pcap","streams"):
        command=[sys.executable,repo/"tools/rtp2rec.py"]
        if args.profile=="streams":
            command+=["--list",local]
        else:
            if args.sent: command+=["--sent",args.sent]
            if args.red is not None: command+=["--red",str(args.red)]
            if args.start_time is not None: command+=["--from",str(args.start_time)]
            if args.end_time is not None: command+=["--to",str(args.end_time)]
            command += [local,directory/"converted.raw"]
    else:
        program={"answer":"v90m-replay","fields":"v90m-fields","hst":"hst-call-replay","caller":"call-replay"}[args.profile]
        native_build(repo,build,directory,env,args,(program,))
        command=[build/program]
        if args.alaw: command+=["-a"]
        if args.profile=="answer":
            command+=args.native_options+["-b",directory/"bits.txt"]
        elif args.profile=="caller":
            command+=["-x" if args.modulation=="x2" else "-k"]
        command.append(local)
    log=directory/"native.log"
    report["returncode"]=run_logged(command,log,directory,env,args.timeout)
    if args.profile=="pcap" and report["returncode"]==0:
        report["converted"]=recording(directory/"converted.raw")
    text=log.read_text(errors="replace")
    report["modulation"]=[list(map(int,m)) for m in MODULATION.findall(text)]
    require(digest(local)==report["input_sha256"] and digest(source)==report["input_sha256"],"Input changed")
    print(text[-12000:])
    # A successful replay is an offline analysis, not evidence of CONNECT.
    return report["returncode"]==0


def run(config,args):
    repo=project_path(config["servers"]["libv90modem"]["repository"])
    directory=new_bundle(config,"replay").resolve()
    directory.chmod(0o700)
    report={"kind":"native-library-replay","profile":args.profile,"success":False}
    library=repo/"build/libv90modem.a"
    try:
        head=revision(repo)
        require(clean(repo) and (args.profile!="fixtures" or head==PIN),"Unexpected library source")
        report["revision"]=head
        report["production_before"]=digest(library) if library.is_file() else None
        env={k:v for k,v in os.environ.items() if k not in ("MAKEFLAGS","MFLAGS","GNUMAKEFLAGS","BUILD","CFLAGS","CPPFLAGS","LDFLAGS","EXTRA_CPPFLAGS","V90M_FIXTURE_DIR","V90M_FIXTURE_LIST","V92_TRACE","RXBITS","TXBITS","TXOWN")}
        with tempfile.TemporaryDirectory(prefix="modemlab-replay-",dir="/tmp") as tmp:
            build=Path(tmp)
            ok=fixtures(repo,build,directory,env,args,report) if args.profile=="fixtures" else user_tool(repo,build,directory,env,args,report)
        report["source_unchanged"]=revision(repo)==head and clean(repo)
        report["production_unchanged"]=(digest(library) if library.is_file() else None)==report["production_before"]
        report["success"]=bool(ok and report["source_unchanged"] and report["production_unchanged"])
    except KeyboardInterrupt:
        report["interrupted"]=True
    except Exception as exc:
        report["error"]=str(exc)
    finally:
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile",choices=("fixtures","answer","caller","hst","fields","levels","pcap","streams","selftest"))
    p.add_argument("file",nargs="?",type=Path)
    p.add_argument("--alaw",action="store_true")
    p.add_argument("--modulation",choices=("x2","k56"),default="x2")
    p.add_argument("--sent")
    p.add_argument("--red",type=int)
    p.add_argument("--start-time",type=float)
    p.add_argument("--end-time",type=float)
    p.add_argument("--jobs",type=int,default=int(os.environ.get("MODEMLAB_JOBS","4")))
    p.add_argument("--timeout",type=int,default=600)
    # Native options are explicitly allowlisted; never allow arbitrary file
    # destinations such as -b, which the runner owns.
    p.add_argument("--native-options",nargs=argparse.REMAINDER,default=[])
    args=p.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    if (args.profile=="fixtures")!=(args.file is None) or args.jobs<1 or args.timeout<1:
        p.error("Provide one input except for fixtures; positive jobs/timeout required")
    if args.native_options and args.profile!="answer":
        p.error("Native options belong to answer replay")
    if args.alaw and args.profile not in ("answer","caller","fields"):
        p.error("A-law selection is supported only by answer, caller and fields")
    if args.profile!="pcap" and any(x is not None for x in (args.sent,args.red,args.start_time,args.end_time)):
        p.error("RTP stream selection and time range belong to pcap conversion")
    flags={"-V","-3","-E","-E0","-T","-N","-9","-Q","-x","-A","-k","-K","-1","-R","-L","-W","-B","-H","-C","-M","-F","-X"}
    values={"-u","-d","-l","-r","-e","-P","-q","-s"}
    i=0
    while i<len(args.native_options):
        flag=args.native_options[i]
        if flag in flags:
            i+=1
        elif flag in values and i+1<len(args.native_options) and re.fullmatch(r"-?(?:\d+(?:\.\d+)?|0[xX][0-9a-fA-F]+)",args.native_options[i+1]):
            i+=2
        else:
            p.error("Unsupported native option: "+flag)
    if args.red is not None and not 0<=args.red<=127:
        p.error("Invalid RTP RED payload type")
    if any(x is not None and (not math.isfinite(x) or x<0) for x in (args.start_time,args.end_time)):
        p.error("Invalid time range")
    if args.start_time is not None and args.end_time is not None and args.start_time>=args.end_time:
        p.error("Invalid time range")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
