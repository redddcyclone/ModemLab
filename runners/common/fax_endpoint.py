# SPDX-License-Identifier: MIT
"""Independent one-call BinModem SIP fax endpoints for a local laboratory."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import time

from binmodem_echo import binary_for, source_identity
from configuration import load_config, project_path
from fax_document import PROFILES, evidence, read_page, sha
from fax_runner import PIN
from lab_cli import archive_bundle, new_bundle
from packet_capture import PacketCapture
from ppp_sip import account, occupied
from qualification import install_cancel_handler, require


def validate_ports(local, peer):
    if not (1024 <= local <= 65535 and 1024 <= peer <= 65535 and local != peer):
        raise ValueError("Choose two different unprivileged SIP ports")


def received_evidence(log, profile, pages, expected=None, resolution=None):
    """Check saved rasters against the native page events, not remote originals."""
    rows = re.findall(r"^MODEMLAB_FAX_PAGE (\d+) (Standard|Fine) (\d+)$", log, re.M)
    resolutions = {row[1].lower() for row in rows}
    chosen = resolution or (next(iter(resolutions)) if len(resolutions) == 1 else "standard")
    ev = evidence(log, profile, False, len(pages), chosen, [p["height"] for p in pages])
    names = [p["name"] for p in pages]
    ev["resolution"] = chosen
    ev["verified"] = bool(ev["verified"] and 1 <= len(pages) <= 10
        and names == [f"received-{i:03}.pbm" for i in range(1,len(pages)+1)]
        and (expected is None or expected == len(pages))
        and resolutions == {chosen})
    return ev


def selftest():
    log = ("MODEMLAB_FAX_PAGE 1 Fine 160\n"
           "MODEMLAB_FAX_FINAL ended=true done=false failed=false ecm=true t38=true v34=false rate=14400 pages=1 passed=true\n")
    pages = [{"name":"received-001.pbm","height":160,"sha256":"unused"}]
    checks = [received_evidence(log,"t38",pages)["verified"],
              not received_evidence(log,"audio",pages)["verified"],
              not received_evidence(log,"t38",pages,expected=2)["verified"],
              not received_evidence(log,"t38",pages,resolution="standard")["verified"],
              not received_evidence(log,"t38",[dict(pages[0],height=161)])["verified"],
              not received_evidence(log,"t38",[dict(pages[0],name="received-002.pbm")])["verified"],
              not received_evidence(log,"t38",[])["verified"]]
    for local,peer in ((5060,5060),(0,5060),(5060,65536)):
        try:
            validate_ports(local,peer)
            checks.append(False)
        except ValueError:
            checks.append(True)
    validate_ports(15060,15061)
    print(f"Independent fax endpoint: {sum(checks)}/{len(checks)}")
    return all(checks)


def run(config, args):
    caller = args.role == "send"
    directory = new_bundle(config, "fax-"+args.role).resolve()
    directory.chmod(0o700)
    report = {"kind":"fax-endpoint","role":args.role,"profile":args.profile,
              "local_port":args.local_port,"peer_port":args.peer_port,
              "expected_pages":args.expect_pages,"resolution_requested":args.resolution,
              "success":False,"forced":False}
    capture = PacketCapture(config,directory,loopback=True)
    process = None
    try:
        validate_ports(args.local_port,args.peer_port)
        isolated = {name for _,name in socket.if_nameindex()} == {"lo"}
        report["isolated"] = isolated
        require(isolated or args.allow_host_network,
                "Use a loopback-only namespace or explicitly pass --allow-host-network")
        require(not occupied(args.local_port),"Local SIP port already occupied")
        repo = project_path(config["servers"]["binmodem"]["repository"])
        binary = binary_for(repo)
        report["before"] = source_identity(repo)
        require(report["before"]["revision"] == PIN,"Unexpected BinModem revision")
        report["sent"] = []
        inputs = []
        for i, path in enumerate(args.pages,1):
            data,h = read_page(path)
            local = directory/f"sent-{i:03}.pbm"
            local.write_bytes(data)
            inputs.append(str(local))
            report["sent"].append({"height":h,"sha256":sha(data)})
        cfg = directory/"sip.txt"
        account(cfg,args.local_port,args.peer_port)
        if args.profile=="t38" or (args.profile=="fallback" and caller):
            cfg.write_text(cfg.read_text().replace("t38 = no","t38 = yes"))
        command = [str(binary),"--fax-document",str(cfg),"caller" if caller else "server",
                   f"sip:modemlab@127.0.0.1:{args.peer_port}",args.profile,
                   args.resolution or "standard",str(args.timeout),*inputs]
        capture.start()
        logpath=directory/"native.log"
        with logpath.open("wb") as stream:
            process=subprocess.Popen(command,cwd=directory,stdin=subprocess.DEVNULL,
                stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                if process.poll() is not None:
                    raise RuntimeError("Fax endpoint exited during startup")
                if "MODEMLAB_FAX_READY" in logpath.read_text(errors="replace") and occupied(args.local_port):
                    report["ready"]=True
                    print(f"MODEMLAB_ENDPOINT_READY {args.role} {args.local_port}",flush=True)
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("Fax endpoint startup timeout")
            report["returncode"]=process.wait(timeout=args.timeout+10)
        log=logpath.read_text(errors="replace")
        report["received"]=[]
        for path in sorted(directory.glob("received-*.pbm")):
            data,h=read_page(path)
            report["received"].append({"name":path.name,"height":h,"sha256":sha(data)})
        if caller:
            report["native"]=evidence(log,args.profile,True,len(inputs),
                args.resolution or "standard",[p["height"] for p in report["sent"]])
            require(not report["received"],"Unexpected receive data on sender")
        else:
            report["native"]=received_evidence(log,args.profile,report["received"],
                args.expect_pages,args.resolution)
        require(report["native"]["complete"] and report["returncode"] in (0,1)
                and report["native"]["native_passed"]==(report["returncode"]==0),
                "Incomplete or inconsistent native fax result")
        report["after"]=source_identity(repo)
        require(report["before"]==report["after"],"Source identity changed")
        report["success"]=bool(report["returncode"]==0 and report["native"]["verified"])
        # Independent send verifies protocol receipt, not equality with a
        # remote file. The pair CI performs that additional comparison.
        report["remote_raster_verified"]=False
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        if process is not None and process.poll() is None:
            report["forced"]=True
            try:
                os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        report["capture"]=capture.stop()
        if report["forced"] or report.get("error"):
            report["success"]=False
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2),flush=True)
    return 0 if archive_bundle(directory)==0 and report["success"] else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("role",choices=("send","receive","selftest"))
    p.add_argument("pages",nargs="*",type=Path)
    p.add_argument("--local-port",type=int)
    p.add_argument("--peer-port",type=int)
    p.add_argument("--profile",choices=PROFILES,default="t38")
    p.add_argument("--resolution",choices=("standard","fine"))
    p.add_argument("--expect-pages",type=int)
    p.add_argument("--timeout",type=int,default=180)
    p.add_argument("--allow-host-network",action="store_true",
        help="Opt into native wildcard listener on host network; no SIP peer authentication")
    args=p.parse_args()
    if args.role=="selftest":
        return 0 if selftest() else 1
    if args.local_port is None or args.peer_port is None:
        p.error("explicit --local-port and --peer-port required")
    try:
        validate_ports(args.local_port,args.peer_port)
    except ValueError as exc:
        p.error(str(exc))
    if not 30<=args.timeout<=900:
        p.error("timeout must be 30-900 seconds")
    if args.role=="send" and (not 1<=len(args.pages)<=10 or args.expect_pages is not None):
        p.error("send requires 1-10 pages; --expect-pages belongs to receive")
    if args.role=="receive" and (args.pages or (args.expect_pages is not None and not 1<=args.expect_pages<=10)):
        p.error("receive takes no input pages; expected count must be 1-10")
    install_cancel_handler()
    return run(load_config(),args)


if __name__=="__main__":
    raise SystemExit(main())
