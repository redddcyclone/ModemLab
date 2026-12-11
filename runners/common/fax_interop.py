# SPDX-License-Identifier: MIT
"""Mixed native fax engines over the existing BinModem SIP PCMU line."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

from binmodem_echo import binary_for, source_identity
from configuration import ROOT, load_config, project_path
from fax_document import canonical, evidence, read_page, sha
from fax_runner import PIN as BIN_PIN
from fax_tiff import PIN as D_PIN, STATUS, digest
from lab_cli import new_bundle, archive_bundle
from line_runner import clean, revision, fetchcontent_option
from packet_capture import PacketCapture
from ppp_sip import account, occupied, ports
from qualification import require, run_logged, install_cancel_handler

DIRECTIONS=("binmodem-to-dmodem","dmodem-to-binmodem")


def image_module():
    try:
        from PIL import Image
        return Image
    except ImportError as exc:
        raise RuntimeError("Fax interoperability requires Pillow in the lab Python environment") from exc


def tiff_write(path,pages,resolution):
    import io
    Image=image_module()
    images=[Image.open(io.BytesIO(p)).convert("1") for p in pages]
    images[0].save(path,format="TIFF",save_all=True,append_images=images[1:],
        compression="group4",dpi=(204,196 if resolution=="fine" else 98))


def tiff_read(path,resolution):
    import io
    Image=image_module()
    pages=[]
    with Image.open(path) as image:
        for i in range(image.n_frames):
            image.seek(i)
            require(image.mode=="1" and image.width==1728 and 1<=image.height<=2287,"Unexpected TIFF raster")
            # D-Modem reports negotiated fine/standard separately; check
            # TIFF vertical resolution with tolerances for metric tags.
            dpi=image.info.get("dpi")
            require(dpi and abs(dpi[1]-(196 if resolution=="fine" else 98))<=5,"Unexpected TIFF resolution")
            stream=io.BytesIO()
            image.save(stream,format="PPM")
            pages.append(canonical(stream.getvalue())[0])
            require(len(pages)<=10,"Unexpected page count")
    return pages


def observe(log,caller,count,resolution):
    rows=STATUS.findall(log)
    wire=re.findall(r"^MODEMLAB_EXTERNAL_FAX ended=(true|false) blocks=(\d+) engine_rc=(\d+)$",log,re.M)
    blocks=re.findall(r"^MODEMLAB_PCM_BLOCKS (\d+)$",log,re.M)
    complete=len(rows)==len(wire)==len(blocks)==1 and rows[0][0]==("sender" if caller else "receiver")
    if not complete:
        return {"complete":False,"verified":False}
    row=rows[0]
    fields=dict(zip(("done","complete","ok","pages","rate","ecm","fine"),map(int,row[1:8])))
    verified=bool(wire[0][0]=="true" and int(wire[0][1])==int(blocks[0])>0 and wire[0][2]=="0"
        and fields["done"]==fields["complete"]==fields["ok"]==fields["ecm"]==1
        and fields["pages"]==count and fields["rate"]>0 and fields["fine"]==int(resolution=="fine")
        and row[8]=="NO_ERROR")
    return {"complete":True,"verified":verified,"status":fields,"blocks":int(blocks[0]),"engine_rc":int(wire[0][2])}


def observe_t38(log,caller,count,resolution):
    rows=STATUS.findall(log)
    native=re.findall(r"^MODEMLAB_IFP blocks=(\d+) tx=(\d+) rx=(\d+) version=(\d+)$",log,re.M)
    sip=re.findall(r"^MODEMLAB_EXTERNAL_T38 ended=(true|false) blocks=(\d+) tx=(\d+) rx=(\d+) engine_rc=(\d+)$",log,re.M)
    negotiated=re.findall(r"^MODEMLAB_T38_NEGOTIATED version=(\d+) max=(\d+)$",log,re.M)
    if not (len(rows)==len(native)==len(sip)==len(negotiated)==1):
        return {"complete":False,"verified":False}
    # Reuse the native TIFF status proof, but require both IFP counters
    # and the negotiated T.38 version instead of the PCM-only markers.
    synthetic=("\n".join(line for line in log.splitlines() if line.startswith("MODEMLAB_TIFF "))
        +f"\nMODEMLAB_PCM_BLOCKS {native[0][0]}\n"
        +f"MODEMLAB_EXTERNAL_FAX ended={sip[0][0]} blocks={sip[0][1]} engine_rc={sip[0][4]}\n")
    ev=observe(synthetic,caller,count,resolution)
    ev["verified"]=bool(ev["verified"] and native[0][:3]==sip[0][1:4]
        and int(native[0][1])>0 and int(native[0][2])>0
        and native[0][3]==negotiated[0][0] and int(native[0][3])<=2 and int(negotiated[0][1])>=96)
    ev.update(t38=True,ifp_tx=int(native[0][1]),ifp_rx=int(native[0][2]),version=int(native[0][3]))
    return ev


def selftest():
    log=("MODEMLAB_TIFF receiver done=1 complete=1 ok=1 pages=2 rate=14400 ecm=1 fine=1 error=NO_ERROR\n"
         "MODEMLAB_PCM_BLOCKS 100\nMODEMLAB_EXTERNAL_FAX ended=true blocks=100 engine_rc=0\n")
    checks=[observe(log,False,2,"fine")["verified"],
            not observe(log,True,2,"fine")["complete"],
            not observe(log,False,1,"fine")["verified"],
            not observe(log,False,2,"standard")["verified"],
            not observe(log.replace("blocks=100","blocks=99"),False,2,"fine")["verified"],
            not observe(log.replace("engine_rc=0","engine_rc=1"),False,2,"fine")["verified"]]
    t38=log.split("MODEMLAB_PCM_BLOCKS")[0]+(
        "MODEMLAB_T38_NEGOTIATED version=0 max=400\n"
        "MODEMLAB_IFP blocks=100 tx=11 rx=12 version=0\n"
        "MODEMLAB_EXTERNAL_T38 ended=true blocks=100 tx=11 rx=12 engine_rc=0\n")
    checks += [observe_t38(t38,False,2,"fine")["verified"],
        not observe_t38(t38.replace("rx=12 engine","rx=13 engine"),False,2,"fine")["verified"],
        not observe_t38(t38.replace("version=0 max","version=1 max"),False,2,"fine")["verified"],
        not observe_t38(t38.replace("MODEMLAB_IFP","IGNORED"),False,2,"fine")["complete"]]
    print(f"Mixed fax evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def build_host(repo,build,directory,allow_fetch):
    env={k:v for k,v in os.environ.items() if not k.startswith(("SIP_","DSP_","DMODEM_","GTEST_"))}
    cmd=["cmake","-S",repo,"-B",build,"-DCMAKE_BUILD_TYPE=Release","-DDMODEM_TESTS=OFF",
         fetchcontent_option(allow_fetch),"-DDMODEM_DMODEMD=OFF","-DDMODEM_ASTERISK=OFF",
         "-DDMODEM_APP_DMODEM=OFF","-DDMODEM_FREESWITCH=OFF","-DDMODEM_ARI=OFF","-DDMODEM_USB=OFF"]
    require(run_logged(cmd,directory/"configure.log",build,env,600)==0,"Native configure failed")
    require(run_logged(["cmake","--build",build,"--target","dmodem","--parallel",os.environ.get("MODEMLAB_JOBS","4")],
        directory/"build.log",build,env,1800)==0,"Native build failed")
    libs=list(build.rglob("libdmodem.a"))
    require(len(libs)==1,"Missing native archive")
    host=build/"fax-pcm"
    require(run_logged(["c++","-std=c++17","-O2","-I",repo/"frontend/dmodemd",
        ROOT/"runners/bridges/dmodem_fax_pcm.cpp",libs[0],"-pthread","-lm","-o",host],
        directory/"adapter-build.log",build,env,180)==0,"External fax engine build failed")
    return host


def call(config,directory,binary,host,pages,resolution,direction,timeout,profile="audio"):
    directory.mkdir()
    report={"direction":direction,"profile":profile,"success":False,"resolution":resolution,"forced":[]}
    capture=PacketCapture(config,directory,loopback=True)
    procs={}
    d_sender=direction=="dmodem-to-binmodem"
    try:
        inputs=[]
        heights=[]
        for i,data in enumerate(pages,1):
            path=directory/f"sent-{i:03}.pbm"
            path.write_bytes(data)
            inputs.append(str(path))
            heights.append(canonical(data)[1])
        tiff=directory/("sent.tif" if d_sender else "received.tif")
        if d_sender:
            tiff_write(tiff,pages,resolution)
            require(tiff_read(tiff,resolution)==pages,"TIFF input conversion changed raster")
        caller,server=ports()
        capture.start()
        for role,own,peer in (("server",server,caller),("caller",caller,server)):
            is_d=(role=="caller")==d_sender
            cfg=directory/(role+"-sip.txt")
            account(cfg,own,peer)
            if profile=="t38":
                cfg.write_text(cfg.read_text().replace("t38 = no","t38 = yes"))
            uri=f"sip:modemlab@127.0.0.1:{peer}"
            cmd=([str(binary),"--fax-external-t38" if profile=="t38" else "--fax-external",str(cfg),role,uri,str(host),str(tiff),str(timeout)]
                 if is_d else [str(binary),"--fax-document",str(cfg),role,uri,profile,resolution,str(timeout)]
                 + (inputs if role=="caller" else []))
            with (directory/(role+".log")).open("wb") as log:
                procs[role]=subprocess.Popen(cmd,cwd=directory,stdin=subprocess.DEVNULL,stdout=log,
                    stderr=subprocess.STDOUT,start_new_session=True)
            if role=="server":
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    require(procs[role].poll() is None,"Receiver startup failed")
                    if "MODEMLAB_FAX_READY" in (directory/"server.log").read_text(errors="replace") and occupied(own):
                        report["server_ready"]=True
                        break
                    time.sleep(.05)
                else:
                    raise RuntimeError("Receiver startup timeout")
        deadline=time.monotonic()+timeout+15
        for proc in procs.values():
            proc.wait(timeout=max(1,deadline-time.monotonic()))
        report["endpoints"]={}
        for role,proc in procs.items():
            is_d=(role=="caller")==d_sender
            log=(directory/(role+".log")).read_text(errors="replace")
            ev=(observe_t38 if profile=="t38" else observe)(log,role=="caller",len(pages),resolution) if is_d else evidence(log,profile,role=="caller",len(pages),resolution,heights)
            require(ev["complete"] and proc.returncode in (0,1),"Incomplete endpoint result: "+role)
            if not is_d:
                require(ev["native_passed"]==(proc.returncode==0),"Native result mismatch")
            report["endpoints"][role]=dict(ev,returncode=proc.returncode,backend="dmodem" if is_d else "binmodem")
        got=[]
        if d_sender:
            got=[read_page(p)[0] for p in sorted(directory.glob("received-*.pbm"))]
        elif tiff.exists():
            got=tiff_read(tiff,resolution)
            for i,data in enumerate(got,1):
                (directory/f"received-{i:03}.pbm").write_bytes(data)
        report["sent"]=[sha(p) for p in pages]
        report["received"]=[sha(p) for p in got]
        report["pages_match"]=got==pages
        report["success"]=report["pages_match"] and all(e["verified"] and e["returncode"]==0 for e in report["endpoints"].values())
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        for role,proc in procs.items():
            if proc.poll() is None:
                report["forced"].append(role)
                try:
                    os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        report["capture"]=capture.stop()
        if report["forced"] or report.get("error"):
            report["success"]=False
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report),flush=True)
    return report


def run(config,args):
    directory=new_bundle(config,"fax-interop").resolve()
    directory.chmod(0o700)
    report={"kind":"mixed-fax-sip","direction":args.direction,"profile":args.profile,"tests":{},"success":False}
    try:
        d=project_path(config["servers"]["dmodem"]["repository"])
        b=project_path(config["servers"]["binmodem"]["repository"])
        require(revision(d)==D_PIN and clean(d),"Unexpected D-Modem source")
        binary=binary_for(b)
        report["before"]={"dmodem":revision(d),"daemon":digest(d/"build/dmodemd/dmodemd"),"binmodem":source_identity(b)}
        require(report["before"]["binmodem"]["revision"]==BIN_PIN,"Unexpected BinModem source")
        pages=[read_page(p)[0] for p in args.pages]
        with tempfile.TemporaryDirectory(prefix="modemlab-fax-interop-",dir="/tmp") as tmp:
            host=build_host(d,Path(tmp),directory,args.allow_fetch)
            for direction in DIRECTIONS if args.direction=="all" else (args.direction,):
                report["tests"][direction]=call(config,directory/direction,binary,host,pages,args.resolution,direction,args.timeout,args.profile)
        report["after"]={"dmodem":revision(d),"daemon":digest(d/"build/dmodemd/dmodemd"),"binmodem":source_identity(b)}
        report["success"]=bool(clean(d) and report["before"]==report["after"]
            and report["tests"] and all(e["success"] for e in report["tests"].values()))
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pages",nargs="*",type=Path)
    p.add_argument("--direction",choices=(*DIRECTIONS,"all"),default="all")
    p.add_argument("--profile",choices=("audio","t38"),default="audio")
    p.add_argument("--resolution",choices=("standard","fine"),default="fine")
    p.add_argument("--timeout",type=int,default=180)
    p.add_argument("--allow-fetch",action="store_true")
    p.add_argument("--selftest",action="store_true")
    args=p.parse_args()
    if args.selftest:
        return 0 if selftest() else 1
    if not 1<=len(args.pages)<=10 or not 30<=args.timeout<=900:
        p.error("Provide 1-10 PBM pages and a timeout of 30-900 seconds")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
