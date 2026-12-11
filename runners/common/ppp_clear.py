# SPDX-License-Identifier: MIT
"""Real native BinModem PPP sessions across v90modem CLEARMODE DTEs."""
import argparse
import json
import os
import re
import subprocess
import time

from analyze_runner import snapshot
from binmodem_echo import binary_for, source_identity
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from qualification import install_cancel_handler, require
from software_call import V90ModemCaller, free_sip_port
from dmodem import wait_connection
from v90_clear import receive_connect

PROFILES={f"{auth}-{rate}":(auth,rate) for auth in ("chap","pap") for rate in (64000,56000)}
TOTALS=re.compile(r"PPP totals: (\d+) frame\(s\) to the DTE, (\d+) to the line, (\d+) bad FCS from the DTE, (\d+) overlong from the DTE")

def observe_stack(log,auth):
    rows=re.findall(r"^PPP_DTE_FINAL (caller|answerer) rx=(\d+) tx=(\d+) bad=(\d+) ended=true$",log,re.M)
    counts={role:(int(rx),int(tx),int(bad)) for role,rx,tx,bad in rows}
    wanted="ChapMd5" if auth=="chap" else "Pap"
    up=[f"PPP_DTE_UP 19777 [192, 0, 2, 1] [192, 0, 2, 2] {wanted}",
        f"PPP_DTE_UP 19778 [192, 0, 2, 2] [192, 0, 2, 1] {wanted}"]
    echoes=re.findall(r"^PPP_DTE_ECHO (\d+) (request|reply) (\d+)$",log,re.M)
    expected={(str(i),kind,str(n)) for i in (19777,19778) for kind in ("request","reply") for n in (1,2,3)}
    verified=(len(rows)==2 and set(counts)=={"caller","answerer"}
              and all(log.splitlines().count(x)==1 for x in up)
              and log.splitlines().count("PPP_DTE_CLOSE")==1
              and len(echoes)==12 and set(echoes)==expected
              and all(rx>6 and tx>6 and bad==0 for rx,tx,bad in counts.values())
              and counts["caller"][:2]==counts["answerer"][:2][::-1])
    return {"verified":verified,"counts":counts,"echoes":echoes}

def observe_wire(log,connect,rate,counts):
    codecs=re.findall(r"\bCodec:\s+([A-Za-z0-9_-]+)",log)
    restriction="restricted, bit 8 = 1" if rate==56000 else "unrestricted"
    marker=f"clear channel, PPP in HDLC framing (sync on the line, RFC 1662 async to the DTE): {rate} bit/s on the DS0 ({restriction}), no V.8"
    totals=[tuple(map(int,row)) for row in TOTALS.findall(log)]
    expected=(counts[0],counts[1],0,0) if counts else None
    return {"verified":bool(codecs and all(x.upper()=="CLEARMODE" for x in codecs)
        and re.fullmatch(r"CONNECT\s+"+str(rate)+r"(?:\s+.*)?",str(connect or ""))
        and marker in log and totals and totals[-1]==expected
        and all(row[2:]==(0,0) for row in totals)),"totals":totals,"expected":expected}

def campaign(config,binary,stack,directory,profile):
    directory.mkdir()
    auth,rate=PROFILES[profile]
    mode="clear" if rate==64000 else "clear-56"
    p1=free_sip_port()
    p2=free_sip_port(exclude=(p1,))
    peers={}
    report={"profile":profile,"rate":rate,"authentication":auth,"success":False}
    capture=PacketCapture(config,directory,server="v90modem",loopback=True,include_tcp=True)
    try:
        capture.start()
        for role,own,other in (("answerer",p2,p1),("caller",p1,p2)):
            path=directory/role
            path.mkdir()
            peer=V90ModemCaller(binary,path,own,45,other,mode=mode,clear_framing="ppp")
            peers[role]=peer
            peer.start()
            peer.initialize()
        caller,answer=peers["caller"],peers["answerer"]
        caller.send_at("ATD99")
        report["answerer_connect"]=wait_connection(answer.control,answer.process,50,answer.transcript)
        report["caller_connect"]=receive_connect(caller,50)
        for role in peers:
            require(re.fullmatch(r"CONNECT\s+"+str(rate)+r"(?:\s+.*)?",report[role+"_connect"]),"Unexpected clear rate")
        fds=(caller.port.fileno(),answer.port.fileno())
        # Parent does not read either DTE while the native stack owns it.
        # Nonblocking descriptors allow both native peers to run independently.
        for fd in fds:
            os.set_blocking(fd,False)
        with (directory/"native-ppp.log").open("wb") as log:
            proc=subprocess.run([str(stack),"--ppp-dte",*map(str,fds),auth],
                pass_fds=fds,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                cwd=directory,timeout=90)
        report["stack_returncode"]=proc.returncode
        report["stack"]=observe_stack((directory/"native-ppp.log").read_text(errors="replace"),auth)
        require(proc.returncode==0 and report["stack"]["verified"],"Native PPP session not established/closed")
        caller.hangup()
        report["caller_hangup"]=caller.hangup_observed
        deadline=time.monotonic()+10
        while answer.process.poll() is None and time.monotonic()<deadline:
            time.sleep(.1)
        report["answerer_natural_shutdown"]=answer.process.poll()==0
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        for role,peer in peers.items():
            state={}
            peer.close(state)
            report[role+"_cleanup"]=state
            path=directory/role/"caller.log"
            report[role+"_wire"]=observe_wire(path.read_text(errors="replace") if path.is_file() else "",
                report.get(role+"_connect"),rate,report.get("stack",{}).get("counts",{}).get(role))
        report["capture"]=capture.stop()
        report["success"]=bool(not report.get("error") and report.get("stack",{}).get("verified")
            and report.get("caller_hangup") and report.get("answerer_natural_shutdown")
            and report.get("caller_cleanup",{}).get("caller_natural_shutdown")
            and set(peers)=={"caller","answerer"} and all(report[role+"_wire"]["verified"]
              and report[role+"_cleanup"].get("caller_returncode")==0
              and not any(k.endswith("_error") for k in report[role+"_cleanup"]) for role in peers))
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report),flush=True)
    return report

def selftest():
    log=("PPP_DTE_UP 19777 [192, 0, 2, 1] [192, 0, 2, 2] ChapMd5\n"
         "PPP_DTE_UP 19778 [192, 0, 2, 2] [192, 0, 2, 1] ChapMd5\n"+
         "".join(f"PPP_DTE_ECHO {i} {k} {n}\n" for i in (19777,19778) for k in ("request","reply") for n in (1,2,3))+
         "PPP_DTE_CLOSE\nPPP_DTE_FINAL caller rx=12 tx=13 bad=0 ended=true\n"
         "PPP_DTE_FINAL answerer rx=13 tx=12 bad=0 ended=true\n")
    assert observe_stack(log,"chap")["verified"]
    assert not observe_stack(log,"pap")["verified"]
    assert not observe_stack(log.replace("rx=13","rx=14"),"chap")["verified"]
    assert not observe_stack(log.replace("reply 3","reply 2"),"chap")["verified"]
    assert not observe_stack(log.replace("bad=0","bad=1"),"chap")["verified"]
    for rate in (64000,56000):
        r="restricted, bit 8 = 1" if rate==56000 else "unrestricted"
        wire=f"Codec: CLEARMODE\nclear channel, PPP in HDLC framing (sync on the line, RFC 1662 async to the DTE): {rate} bit/s on the DS0 ({r}), no V.8\nPPP totals: 12 frame(s) to the DTE, 13 to the line, 0 bad FCS from the DTE, 0 overlong from the DTE\n"
        assert observe_wire(wire,f"CONNECT {rate}",rate,(12,13,0))["verified"]
        assert not observe_wire(wire,f"CONNECT {rate}",rate,(13,12,0))["verified"]
    print("PPP clear evidence selftest passed")
    return True

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile",choices=(*PROFILES,"all","selftest"))
    args=p.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    install_cancel_handler()
    config=load_config()
    v90=project_path(config["servers"]["v90modem"]["repository"])
    binmodem=project_path(config["servers"]["binmodem"]["repository"])
    directory=new_bundle(config,"ppp-clear").resolve()
    report={"profiles":{},"success":False}
    before=None
    try:
        before=(snapshot(v90,"v90modem"),snapshot(binmodem,"binmodem"),source_identity(binmodem))
        stack=binary_for(binmodem)
        binary=v90/"sip_v90_modem"
        require(binary.is_file(),"Run ./lab build v90modem first")
        profiles=tuple(PROFILES) if args.profile=="all" else (args.profile,)
        for profile in profiles:
            report["profiles"][profile]=campaign(config,binary,stack,directory/profile,profile)
        report["success"]=set(report["profiles"])==set(profiles) and all(v["success"] for v in report["profiles"].values())
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        try:
            report["sources_unchanged"]=before is not None and before==(snapshot(v90,"v90modem"),snapshot(binmodem,"binmodem"),source_identity(binmodem))
        except Exception as exc:
            report["snapshot_error"]=str(exc)
            report["sources_unchanged"]=False
        report["success"]=bool(report["success"] and report["sources_unchanged"])
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and report["success"] else 1

if __name__=="__main__":
    raise SystemExit(main())
