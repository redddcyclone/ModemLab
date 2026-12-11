# SPDX-License-Identifier: MIT
"""Native D-Modem V.80 synchronous access over a direct SIP call."""
import argparse
import json
import re
import time
from pathlib import Path

from analyze_runner import snapshot
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from qualification import install_cancel_handler, require
from software_call import DModemCaller, free_sip_port
from dmodem_caller import at, local_service_uri
from dmodem import wait_connection

EM=0x19
FLAG=b"\x19\xb1"
ERR=b"\x19\xb2"
MARK=b"\x19\xb0"
EOT=b"\x19\xba"
ECS=b"\x19\xbb"
RTN=b"\x19\xbd"
RRN=b"\x19\xbc"
RATE=b"\x19\xbe"
SINGLE={0x5c:0x19,0x76:0x99,0xa0:0x11,0xa1:0x13}
ENCODE={v:k for k,v in SINGLE.items()}
PROFILES={f"fcs{crc}-{idle}":(crc,1 if idle=="marks" else 0)
          for crc in range(3) for idle in ("flags","marks")}
PROFILES["recovery"]=(1,0)

def framed(frames):
    wire=bytearray(FLAG)
    for frame in frames:
        for b in frame:
            wire.extend((EM,ENCODE[b]) if b in ENCODE else (b,))
        wire.extend(FLAG)
    return bytes(wire)

def decode(data):
    """The initial transparent stream is not a frame. Hunt indication
    starts decoding; later marks are permitted only between frames."""
    start=data.find(ERR)
    if start<0:
        return {"frames":[],"hunt":False,"complete":False,"marks":0}
    i=start+2
    frame=bytearray()
    frames=[]
    hunt=False
    marks=0
    while i<len(data):
        b=data[i]
        i+=1
        if b!=EM:
            require(not hunt,"V.80 data before hunt completion")
            frame.append(b)
            continue
        if i==len(data):
            return {"frames":frames,"hunt":True,"complete":False,"marks":marks}
        code=data[i]
        i+=1
        if code in SINGLE:
            require(not hunt,"V.80 shielded data before hunt completion")
            frame.append(SINGLE[code])
        elif code==0xb1:
            require(not hunt and bool(frame),"Unexpected good-frame indication")
            frames.append(bytes(frame))
            frame.clear()
        elif code==0xb0:
            require(not frame and not hunt,"Unexpected V.80 frame abort")
            marks+=1
            hunt=True
        elif code==0xb2:
            require(hunt and not frame,"Bad V.80 frame/FCS")
            hunt=False
        else:
            raise RuntimeError(f"Unexpected V.80 indication 0x{code:02x}")
    return {"frames":frames,"hunt":True,"complete":not frame,"marks":marks}

def rate_codes(raw):
    return [(m[0],m[1]) for m in re.findall(rb"\x19\xbe([\x20-\x2e])([\x20-\x2e])",raw)]

def configure(peer,mode,crc,idle):
    def cmd(value):
        rows=[]
        at(peer.port,value,peer.transcript,lines=rows)
        return ["".join(r.split()) for r in rows]
    peer.initialize()
    for value in ("AT+ES=6,,8",f"AT+ESA=0,{idle},0,0,{crc},0,255,255",
                  "AT+ITF=383,128,0","AT+ER=1"):
        cmd(value)
    expected={"+ES":"6,0,8","+ESA":f"0,{idle},0,0,{crc},0,255,255","+ER":"1"}
    for key,value in expected.items():
        require(cmd("AT"+key+"?").count(key+":"+value)==1,"V.80 readback mismatch: "+key)
    return expected

def send(peer,data):
    require(peer.port.write(data)==len(data),"Incomplete V.80 DTE write")

def collect(peers, buffers, timeout, done, quiet=.25):
    deadline=time.monotonic()+timeout
    matched=None
    while time.monotonic()<deadline:
        changed=False
        for label,peer in peers.items():
            require(peer.process.poll() is None,"Native D-Modem stopped")
            data=peer.port.read(min(peer.port.in_waiting or 1,4096))
            if data:
                changed=True
                buffers[label].extend(data)
                require(len(buffers[label])<=65536,"V.80 evidence exceeds limit")
        if done():
            if matched is None or changed:
                matched=time.monotonic()
            if time.monotonic()-matched>=quiet:
                return
        else:
            matched=None
    raise RuntimeError("V.80 receive/indication timeout")

def campaign(config,binary,directory,profile,mode):
    directory.mkdir()
    crc,idle=PROFILES[profile]
    peers={}
    report={"profile":profile,"mode":mode,"crc":crc,"framed_idle":idle,"success":False,"checks":{}}
    checks=report["checks"]
    capture=PacketCapture(config,directory,server="dmodem",loopback=True)
    traces={}
    def phase(name):
        data={role:bytearray() for role in peers}
        traces[name]=data
        return data
    try:
        p1=free_sip_port()
        p2=free_sip_port(exclude=(p1,))
        capture.start()
        for role,port in (("answerer",p2),("caller",p1)):
            path=directory/role
            path.mkdir()
            peer=DModemCaller(binary,path,port,60,mode=mode,listen=role=="answerer")
            peers[role]=peer
            peer.start()
            report[role+"_settings"]=configure(peer,mode,crc,idle)
        caller,answerer=peers["caller"],peers["answerer"]
        send(caller,("ATD"+local_service_uri(p2)+"\r").encode("ascii"))
        for role,peer in peers.items():
            conn=wait_connection(peer.port,peer.process,65,peer.transcript,complete_crlf=True)
            report[role+"_connect"]=conn
            require(re.fullmatch(r"CONNECT\s+[1-9]\d*(?:\s+.*)?",conn),"Missing native CONNECT")
            require("+ER: NONE" in (directory/role/"caller-serial.log").read_text(errors="replace"),
                    "V.80 requires no native error control")
        checks["configuration"]=True
        # Drain initial transparent idle without treating it as framed data.
        initial=phase("transparent")
        collect(peers,initial,3,lambda:all(b"\x19\xb4" in x for x in initial.values()),quiet=0)
        checks["transparent_underrun"]=True
        # Both directions switch to native framing. Send entire frames
        # together so that the serial driver cannot underrun mid-frame.
        payloads={"caller":[b"MODEMLAB-CALLER",bytes(range(256)),b"\x19\x99\x11\x13"],
                  "answerer":[b"MODEMLAB-ANSWERER",bytes(reversed(range(256))),b"\x13\x11\x99\x19"]}
        for role,peer in peers.items():
            wire=framed(payloads[role])
            (directory/(role+".tx")).write_bytes(wire)
            send(peer,wire)
        data=phase("framed")
        def matches():
            for role,remote in (("caller","answerer"),("answerer","caller")):
                ev=decode(data[role])
                if ev["frames"]!=payloads[remote] or not ev["complete"] or (idle and not ev["marks"]):
                    return False
            return True
        collect(peers,data,20,matches)
        checks["bidirectional_frames"]=matches()
        report["frames"]={role:[f.hex() for f in decode(buf)["frames"]] for role,buf in data.items()}
        if profile=="recovery":
            rtn=phase("retrain")
            send(caller,RTN)
            collect(peers,rtn,45,lambda:all(rate_codes(x) for x in rtn.values()))
            checks["retrain"]=RTN in rtn["answerer"] and RTN not in rtn["caller"]
            rrn=phase("renegotiate")
            send(caller,RATE+b"\x2a\x2a"+RRN)
            collect(peers,rrn,35,lambda:all(rate_codes(x) for x in rrn.values()))
            last=rate_codes(rrn["caller"])[-1]
            checks["renegotiate"]=RRN in rrn["answerer"] and all(0x20<=x[0]<=0x2a for x in last)
            report["rate_codes"]={role:[(a.hex(),b.hex()) for a,b in rate_codes(buf)] for role,buf in rrn.items()}
            resume=phase("resume")
            send(caller,framed([b"MODEMLAB-RECOVERY-OK"]))
            collect(peers,resume,15,lambda:b"MODEMLAB-RECOVERY-OK"+FLAG in resume["answerer"])
            checks["post_recovery_frame"]=True
        # Native in-band escape to online command and resume.
        esc=phase("escape")
        send(caller,ECS)
        collect(peers,esc,10,lambda:ECS+b"\r\nOK\r\n" in esc["caller"])
        checks["escape"]=True
        conn=at(caller.port,"ATO",caller.transcript,timeout=15,connect=True)
        checks["online_resume"]=conn.startswith("CONNECT")
        post=phase("online-resume")
        send(caller,framed([b"MODEMLAB-RESUME-OK"]))
        collect(peers,post,15,lambda:b"MODEMLAB-RESUME-OK"+FLAG in post["answerer"])
        checks["post_resume_frame"]=True
        release=phase("release")
        send(caller,EOT)
        collect(peers,release,30,lambda:all(EOT in x and b"NO CARRIER" in x[x.find(EOT)+2:] for x in release.values()))
        checks["carrier_release"]=True
        for peer in peers.values():
            at(peer.port,"ATH",peer.transcript)
        checks["on_hook"]=True
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        for name,data in traces.items():
            for role,raw in data.items():
                (directory/(name+"-"+role+".rx")).write_bytes(raw)
        cleanup={}
        for role,peer in peers.items():
            cleanup[role]={}
            peer.close(cleanup[role])
        report["cleanup"]=cleanup
        report["capture"]=capture.stop()
        expected={"configuration","transparent_underrun","bidirectional_frames","escape","online_resume","post_resume_frame","carrier_release","on_hook"}
        if profile=="recovery":
            expected|={"retrain","renegotiate","post_recovery_frame"}
        report["success"]=bool(not report.get("error") and set(checks)==expected and all(checks.values())
              and set(cleanup)=={"caller","answerer"}
              and all(not any(k.endswith("_error") for k in c) for c in cleanup.values()))
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"profile":profile,"mode":mode,"success":report["success"],"checks":checks,"error":report.get("error")}),flush=True)
    return report

def selftest():
    frames=[bytes(range(256)),b"\x19\x99\x11\x13"]
    data=b"\xff"*3+ERR+framed(frames)[2:]
    assert decode(data)["frames"]==frames
    assert decode(data+MARK)["marks"]==1
    assert decode(data+MARK+ERR+framed([b"again"])[2:])["frames"]==frames+[b"again"]
    assert not decode(data+b"\x19")["complete"]
    assert not decode(b"no hunt")["hunt"]
    for broken in (data+ERR,data+b"x"+MARK,data+b"\x19\xb6"):
        try:
            decode(broken)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Invalid V.80 evidence accepted")
    assert rate_codes(RATE+b"\x2a\x2a")==[(b"\x2a",b"\x2a")]
    print("V.80 evidence selftest passed")
    return True

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile",choices=(*PROFILES,"all","selftest"))
    p.add_argument("--mode",choices=("v32bis","v34"),default="v34")
    args=p.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    if args.profile=="recovery" and args.mode!="v34":
        p.error("Recovery campaign requires V.34")
    install_cancel_handler()
    config=load_config()
    repo=project_path(config["servers"]["dmodem"]["repository"])
    directory=new_bundle(config,"v80-sip").resolve()
    report={"profiles":{},"success":False}
    before=None
    try:
        before=snapshot(repo,"dmodem")
        binary=repo/"build/dmodemd/dmodemd"
        require(binary.is_file(),"Run ./lab build dmodem first")
        profiles=tuple(p for p in PROFILES if p!="recovery" or args.mode=="v34") if args.profile=="all" else (args.profile,)
        for profile in profiles:
            report["profiles"][profile]=campaign(config,binary,directory/profile,profile,args.mode)
        report["success"]=set(report["profiles"])==set(profiles) and all(r["success"] for r in report["profiles"].values())
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        try:
            report["source_production_unchanged"]=before is not None and before==snapshot(repo,"dmodem")
        except Exception as exc:
            report["snapshot_error"]=str(exc)
            report["source_production_unchanged"]=False
        report["success"]=bool(report["success"] and report["source_production_unchanged"])
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and report["success"] else 1

if __name__=="__main__":
    raise SystemExit(main())
