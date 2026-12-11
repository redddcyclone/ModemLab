# SPDX-License-Identifier: MIT
"""Independent native D-Modem TIFF endpoint over the BinModem SIP PCMU line."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import time

from binmodem_echo import binary_for, source_identity
from configuration import ROOT, load_config, project_path
from fax_document import sha
from fax_endpoint import validate_ports
from fax_interop import D_PIN, BIN_PIN, build_host, observe, tiff_read, image_module
from fax_tiff import digest
from lab_cli import new_bundle, archive_bundle
from line_runner import clean, revision
from packet_capture import PacketCapture
from ppp_sip import account, occupied
from qualification import require, install_cancel_handler

BUILD=ROOT/"build/dmodem-fax-pcm"
HOST=BUILD/"fax-pcm"
STAMP=BUILD/"build-info.json"


def identity(repo):
    require(revision(repo)==D_PIN and clean(repo),"Unexpected D-Modem source")
    return {"revision":D_PIN,"daemon":digest(repo/"build/dmodemd/dmodemd"),
            "adapter":digest(ROOT/"runners/bridges/dmodem_fax_pcm.cpp"),
            "builder":digest(ROOT/"runners/common/fax_interop.py")}


def checked_host(repo):
    actual=identity(repo)
    require(HOST.is_file() and os.access(HOST,os.X_OK) and STAMP.is_file(),
            "Build the TIFF endpoint with ./lab fax tiff-endpoint build")
    actual["binary"]=digest(HOST)
    require(json.loads(STAMP.read_text())==actual,"Stale TIFF endpoint build; rebuild")
    return HOST


def build(config,args):
    directory=new_bundle(config,"fax-tiff-endpoint-build").resolve()
    directory.chmod(0o700)
    report={"success":False}
    try:
        repo=project_path(config["servers"]["dmodem"]["repository"])
        before=identity(repo)
        BUILD.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="modemlab-tiff-host-",dir="/tmp") as tmp:
            host=build_host(repo,Path(tmp),directory,args.allow_fetch)
            require(identity(repo)==before,"Source changed during build")
            # Publish only a complete executable and matching receipt.
            with tempfile.TemporaryDirectory(prefix=".publish-",dir=BUILD) as publish:
                staged=Path(publish)/"fax-pcm"
                shutil.copy2(host,staged)
                receipt=dict(before,binary=digest(staged))
                info=Path(publish)/"build-info.json"
                info.write_text(json.dumps(receipt,indent=2)+"\n")
                staged.replace(HOST)
                info.replace(STAMP)
        checked_host(repo)
        report.update(success=True,identity=receipt)
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2),flush=True)
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def inspect_tiff(path,resolution=None):
    Image=image_module()
    with Image.open(path) as image:
        require(image.format=="TIFF" and 1<=image.n_frames<=10,"Expected TIFF with 1-10 pages")
        dpi=image.info.get("dpi")
        require(dpi and abs(dpi[0]-204)<=5,"Expected fax TIFF horizontal resolution near 204 dpi")
        mode="fine" if abs(dpi[1]-196)<=5 else "standard" if abs(dpi[1]-98)<=5 else None
        require(mode is not None and (resolution is None or mode==resolution),"Unexpected TIFF resolution")
        for i in range(image.n_frames):
            image.seek(i)
            dpi=image.info.get("dpi")
            require(dpi and abs(dpi[0]-204)<=5 and abs(dpi[1]-(196 if mode=="fine" else 98))<=5,
                    "TIFF pages must share fax resolution")
    pages=tiff_read(path,mode)
    return {"resolution":mode,"sha256":digest(path),
            "pages":[{"sha256":sha(p)} for p in pages]}


def check_document(log,caller,document,expected,resolution):
    if document:
        count=len(document["pages"])
        mode=document["resolution"]
    else:
        count=expected or 0
        mode=resolution or "fine"
    ev=observe(log,caller,count,mode)
    ev["verified"]=bool(ev["verified"] and document and count>0
        and (expected is None or count==expected)
        and (resolution is None or mode==resolution))
    return ev


def selftest():
    log=("MODEMLAB_TIFF receiver done=1 complete=1 ok=1 pages=2 rate=14400 ecm=1 fine=1 error=NO_ERROR\n"
         "MODEMLAB_PCM_BLOCKS 100\nMODEMLAB_EXTERNAL_FAX ended=true blocks=100 engine_rc=0\n")
    doc={"resolution":"fine","pages":[{},{}]}
    tests=[check_document(log,False,doc,None,None)["verified"],
           not check_document(log,False,doc,1,None)["verified"],
           not check_document(log,False,doc,2,"standard")["verified"],
           not check_document(log,False,None,2,"fine")["verified"],
           not check_document(log,True,doc,2,"fine")["complete"],
           check_document(log,False,doc,2,"fine")["verified"]]
    print(f"TIFF endpoint evidence: {sum(tests)}/{len(tests)}")
    return all(tests)


def run(config,args):
    caller=args.role=="send"
    directory=new_bundle(config,"fax-tiff-"+args.role).resolve()
    directory.chmod(0o700)
    report={"kind":"fax-tiff-endpoint","role":args.role,"profile":"audio",
            "local_port":args.local_port,"peer_port":args.peer_port,
            "expected_pages":args.expect_pages,"resolution_requested":args.resolution,
            "success":False,"forced":False,"remote_raster_verified":False}
    capture=PacketCapture(config,directory,loopback=True)
    proc=None
    try:
        isolated={name for _,name in socket.if_nameindex()}=={"lo"}
        report["isolated"]=isolated
        require(isolated or args.allow_host_network,
                "Use a loopback-only namespace or explicitly pass --allow-host-network")
        require(not occupied(args.local_port),"Local SIP port already occupied")
        d=project_path(config["servers"]["dmodem"]["repository"])
        b=project_path(config["servers"]["binmodem"]["repository"])
        host=checked_host(d)
        binary=binary_for(b)
        report["before"]={"dmodem":identity(d),"host":digest(host),"binmodem":source_identity(b)}
        require(report["before"]["binmodem"]["revision"]==BIN_PIN,"Unexpected BinModem revision")
        image_module()
        tiff=directory/("sent.tif" if caller else "received.tif")
        document=None
        if caller:
            require(args.file.stat().st_size<=64*1024*1024,"TIFF exceeds 64 MiB")
            shutil.copyfile(args.file,tiff)
            document=inspect_tiff(tiff,args.resolution)
            report["sent"]=document
        cfg=directory/"sip.txt"
        account(cfg,args.local_port,args.peer_port)
        cmd=[str(binary),"--fax-external",str(cfg),"caller" if caller else "server",
             f"sip:modemlab@127.0.0.1:{args.peer_port}",str(host),str(tiff),str(args.timeout)]
        capture.start()
        logpath=directory/"native.log"
        with logpath.open("wb") as stream:
            proc=subprocess.Popen(cmd,cwd=directory,stdin=subprocess.DEVNULL,
                stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                require(proc.poll() is None,"TIFF endpoint startup failed")
                if "MODEMLAB_FAX_READY" in logpath.read_text(errors="replace") and occupied(args.local_port):
                    report["ready"]=True
                    print(f"MODEMLAB_TIFF_ENDPOINT_READY {args.role} {args.local_port}",flush=True)
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("TIFF endpoint startup timeout")
            report["returncode"]=proc.wait(timeout=args.timeout+10)
        if caller:
            require(digest(tiff)==document["sha256"],"Input TIFF changed")
        elif tiff.is_file():
            # A failed partial fax can still have a valid document; preserve
            # it even when the requested count/resolution does not match.
            try:
                document=inspect_tiff(tiff)
                report["received"]=document
            except Exception as exc:
                report["document_error"]=str(exc)
        report["native"]=check_document(logpath.read_text(errors="replace"),caller,document,
                                        args.expect_pages,args.resolution)
        require(report["native"]["complete"] and report["returncode"] in (0,1),"Incomplete native TIFF evidence")
        checked_host(d)
        binary_for(b)
        report["after"]={"dmodem":identity(d),"host":digest(host),"binmodem":source_identity(b)}
        require(report["before"]==report["after"],"Source or adapter changed")
        report["success"]=bool(report["returncode"]==0 and report["native"]["verified"])
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        if proc is not None and proc.poll() is None:
            report["forced"]=True
            try:
                os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        report["capture"]=capture.stop()
        if report["forced"] or report.get("error"):
            report["success"]=False
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2),flush=True)
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("role",choices=("build","send","receive","selftest"))
    p.add_argument("file",nargs="?",type=Path)
    p.add_argument("--local-port",type=int)
    p.add_argument("--peer-port",type=int)
    p.add_argument("--resolution",choices=("standard","fine"))
    p.add_argument("--expect-pages",type=int)
    p.add_argument("--timeout",type=int,default=180)
    p.add_argument("--allow-fetch",action="store_true")
    p.add_argument("--allow-host-network",action="store_true")
    args=p.parse_args()
    if args.role=="selftest":
        return 0 if selftest() else 1
    install_cancel_handler()
    if args.role=="build":
        if args.file is not None or args.local_port is not None or args.peer_port is not None:
            p.error("build does not take documents or ports")
        return build(load_config(),args)
    if args.local_port is None or args.peer_port is None:
        p.error("explicit local and peer SIP ports required")
    try:
        validate_ports(args.local_port,args.peer_port)
    except ValueError as exc:
        p.error(str(exc))
    if not 30<=args.timeout<=900:
        p.error("timeout must be 30-900 seconds")
    if args.role=="send" and (args.file is None or args.expect_pages is not None):
        p.error("send requires one TIFF; expected count belongs to receive")
    if args.role=="receive" and (args.file is not None or
        (args.expect_pages is not None and not 1<=args.expect_pages<=10)):
        p.error("receive takes no file; expected count must be 1-10")
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
