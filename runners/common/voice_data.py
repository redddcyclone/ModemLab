# SPDX-License-Identifier: MIT
"""Qualify native V.61/V.70 speech pipes concurrently with DTE traffic."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import shlex
import signal
import struct
import sys
import time

PROFILES = ("v61", "v70")
RATE = 8000
FRAME = 160
FREQUENCIES = {"caller":440, "answerer":700}


def tone_block(freq, offset, count=FRAME):
    return struct.pack("<"+"h"*count, *(round(8000*math.sin(2*math.pi*freq*i/RATE))
                       for i in range(offset,offset+count)))


def audio_worker(freq):
    """Native --dsvd-audio child; stdout contains only microphone PCM."""
    stopping=False
    def stop(*_):
        nonlocal stopping
        stopping=True
    signal.signal(signal.SIGTERM,stop)
    os.set_blocking(0,False)
    os.set_blocking(1,False)
    offset=0
    deadline=time.monotonic()+90
    pending=b""
    with open("voice-rx.pcm","wb",buffering=0) as raw, open("voice-rx.tsv","w",buffering=1) as index:
        while not stopping and time.monotonic()<deadline:
            readable,writable,_=select.select([0],[1],[],.02)
            if readable:
                chunk=os.read(0,4096)
                if not chunk:
                    break
                raw.write(chunk)
                index.write(f"{time.monotonic():.9f}\t{len(chunk)}\n")
            if writable:
                if not pending:
                    pending=tone_block(freq,offset)
                    offset+=FRAME
                try:
                    n=os.write(1,pending)
                    pending=pending[n:]
                except BlockingIOError:
                    pass
                except BrokenPipeError:
                    break
    return 0


def energy(samples,freq):
    if not samples:
        return 0.0
    mean=sum(samples)/len(samples)
    centered=[x-mean for x in samples]
    total=sum(x*x for x in centered)
    if total<=0:
        return 0.0
    angle=2*math.pi*freq/RATE
    a=sum(x*math.cos(i*angle) for i,x in enumerate(centered))
    b=sum(x*math.sin(i*angle) for i,x in enumerate(centered))
    return 2*(a*a+b*b)/len(samples)/total


def audio_evidence(raw,index,start,end,remote_freq,local_freq):
    offset=0
    last=-1.0
    selected=bytearray()
    valid=True
    for line in index.splitlines():
        try:
            stamp_s,count_s=line.split("\t")
            stamp,count=float(stamp_s),int(count_s)
        except (ValueError,TypeError):
            valid=False
            break
        if not math.isfinite(stamp) or stamp<last or count<=0 or count%2 or offset+count>len(raw):
            valid=False
            break
        if start<=stamp<=end:
            selected.extend(raw[offset:offset+count])
        offset+=count
        last=stamp
    samples=[s[0] for s in struct.iter_unpack("<h",selected)]
    # Sum independent 200 ms spectral windows: codec phase discontinuities
    # must not cancel the measured opposite-tone energy.
    windows=[samples[i:i+1600] for i in range(0,len(samples)-1599,1600)]
    remote=[energy(w,remote_freq) for w in windows]
    local=[energy(w,local_freq) for w in windows]
    positive=sum(a>=.12 and a>=2*b and max(w)-min(w)>=500
                 for a,b,w in zip(remote,local,windows))
    return {"verified":bool(valid and offset==len(raw) and positive>=2),
            "overlap_samples":len(samples),"remote_energy":remote,
            "local_energy":local,"positive_windows":positive}


def native(profile,connect,log):
    service,tag=("ASVD","V.61") if profile=="v61" else ("DSVD","DSVD")
    lifecycle=re.findall(re.escape(tag)+r": voice channel (open|closed)\b",log)
    good=(f"v8bis: {service} chosen" in log or f"V.8 bis: {service} ({'V.61' if profile=='v61' else 'V.70'})" in log)
    good=good and lifecycle==["open","closed"] and "dsvd: voice through" in log
    rate=re.match(r"^CONNECT\s+(\d+)\b",str(connect or ""))
    if profile=="v61":
        good=good and rate is not None and rate[1]=="4800" and "v61: voice plus data" in log
    else:
        good=good and rate is not None and int(rate[1])>0 and "v76:" in log
    return {"verified":bool(good),"lifecycle":lifecycle,"connect":connect}


def configure(peer,profile):
    from dmodem_caller import at
    def command(s):
        lines=[]
        at(peer.port,s,peer.transcript,lines=lines)
        return ["".join(x.split()) for x in lines]
    for s in ("AT","ATE0Q0V1","ATX3","ATS0=0","ATS7=60","ATS113=0"):
        command(s)
    feature="ASVD" if profile=="v61" else "DSVD"
    command("AT+A8E=1,1,,1+"+feature+"=1")
    if "+A8E:1,1,0,1" not in command("AT+A8E?") or "+"+feature+":1" not in command("AT+"+feature+"?"):
        raise RuntimeError("Native voice feature readback mismatch")


def campaign(config,binary,directory,profile):
    from packet_capture import PacketCapture
    from qualification import require
    from software_call import DModemCaller,free_sip_port
    from dmodem import wait_connection
    from service_sip import collect,RELEASE
    directory.mkdir()
    peers={}
    buffers={k:bytearray() for k in FREQUENCIES}
    payloads={k:bytearray() for k in FREQUENCIES}
    report={"profile":profile,"success":False}
    cleanup={}
    capture=PacketCapture(config,directory,server="dmodem",loopback=True)
    try:
        p1=free_sip_port()
        p2=free_sip_port(exclude=(p1,))
        capture.start()
        for label,port in (("answerer",p2),("caller",p1)):
            path=directory/label
            path.mkdir()
            # No user-supplied shell content. exec lets native DsvdAudio
            # terminate exactly the Python process that owns the pipes.
            command="exec "+shlex.join([sys.executable,str(Path(__file__).resolve()),"--audio-worker",str(FREQUENCIES[label])])
            peer=DModemCaller(binary,path,port,60,mode="v34",
                              listen=label=="answerer",voice_command=command)
            peers[label]=peer
            peer.start()
            configure(peer,profile)
        caller=peers["caller"]
        answer=peers["answerer"]
        from dmodem_caller import local_service_uri
        dial=("ATD"+local_service_uri(p2)+"\r").encode("ascii")
        require(caller.port.write(dial)==len(dial),"Short dial")
        for label in ("answerer","caller"):
            peer=peers[label]
            report[label+"_connect"]=wait_connection(peer.port,peer.process,65,peer.transcript,complete_crlf=True)
        # Wait for the real native voice pipes to open on both ends.
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if all((p.work/"voice-rx.tsv").is_file() and (p.work/"voice-rx.tsv").stat().st_size
                   for p in peers.values()):
                break
            time.sleep(.1)
        else:
            raise RuntimeError("Native voice pipes never produced speech")
        start=time.monotonic()
        report["data_start"]=start
        for i in range(16):
            for label,peer in peers.items():
                data=hashlib.sha256(f"{label}:{i}".encode()).digest()*2
                require(peer.port.write(data)==len(data),"Short DTE write")
                payloads[label].extend(data)
            collect(peers,buffers,12,
                    lambda:buffers["caller"]==payloads["answerer"] and buffers["answerer"]==payloads["caller"],
                    quiet=.15)
        end=time.monotonic()
        report["data_end"]=end
        report["data_match"]=buffers["caller"]==payloads["answerer"] and buffers["answerer"]==payloads["caller"]
        for label in peers:
            (directory/(label+".tx")).write_bytes(payloads[label])
            (directory/(label+".rx")).write_bytes(buffers[label])
        caller.hangup()
        collect(peers,buffers,15,lambda:buffers["answerer"]==payloads["caller"]+RELEASE)
        report["release_verified"]=buffers["answerer"]==payloads["caller"]+RELEASE
        # A remote NO CARRIER may precede log flushing by one event cycle.
        time.sleep(.3)
    except Exception as exc:
        report["error"]=str(exc)
    finally:
        for label,peer in peers.items():
            cleanup[label]={}
            peer.close(cleanup[label])
        report["cleanup"]=cleanup
        report["capture"]=capture.stop()
        report["native"]={}
        report["audio"]={}
        for label in FREQUENCIES:
            path=directory/label
            log=path/"caller.log"
            report["native"][label]=native(profile,report.get(label+"_connect"),log.read_text(errors="replace") if log.is_file() else "")
            pcm,ts=path/"caller-voice-rx.pcm",path/"caller-voice-rx.tsv"
            other="answerer" if label=="caller" else "caller"
            report["audio"][label]=audio_evidence(pcm.read_bytes() if pcm.is_file() else b"",
                ts.read_text(errors="replace") if ts.is_file() else "",
                report.get("data_start",0),report.get("data_end",0),FREQUENCIES[other],FREQUENCIES[label])
        report["success"]=bool(not report.get("error") and report.get("data_match") and report.get("release_verified")
            and all(row["verified"] for row in report["native"].values())
            and all(row["verified"] for row in report["audio"].values())
            and set(cleanup)==set(FREQUENCIES)
            and all(not any(k.endswith("_error") for k in row) for row in cleanup.values()))
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"profile":profile,"success":report["success"],"error":report.get("error"),
                      "native":report["native"],"audio":report["audio"]}),flush=True)
    return report


def selftest():
    raw=tone_block(700,0,6400)
    idx=f"10.0\t{len(raw)}\n"
    checks=[audio_evidence(raw,idx,9,11,700,440)["verified"],
            not audio_evidence(raw,idx,9,11,440,700)["verified"],
            not audio_evidence(raw,idx,11,12,700,440)["verified"],
            not audio_evidence(raw[:-2],idx,9,11,700,440)["verified"],
            not audio_evidence(bytes(len(raw)),idx,9,11,700,440)["verified"]]
    for profile in PROFILES:
        tag="V.61" if profile=="v61" else "DSVD"
        service="ASVD" if profile=="v61" else "DSVD"
        rate=4800 if profile=="v61" else 24000
        log=f"v8bis: {service} chosen\n{tag}: voice channel open\ndsvd: voice through\n{tag}: voice channel closed\n"
        log+= "v61: voice plus data\n" if profile=="v61" else "v76: initiator\n"
        checks.extend([native(profile,f"CONNECT {rate}",log)["verified"],
                       not native(profile,f"CONNECT {rate}",log.replace("channel closed","channel lost"))["verified"],
                       not native(profile,f"CONNECT {rate}",log.replace("voice through","missing"))["verified"]])
    print(f"Voice/data evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def main():
    if len(sys.argv)==3 and sys.argv[1]=="--audio-worker":
        freq=int(sys.argv[2])
        if freq not in FREQUENCIES.values():
            return 2
        return audio_worker(freq)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=(*PROFILES,"all","selftest"))
    args=parser.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    from analyze_runner import snapshot
    from configuration import load_config,project_path
    from lab_cli import new_bundle,archive_bundle
    from qualification import install_cancel_handler,require
    install_cancel_handler()
    config=load_config()
    repo=project_path(config["servers"]["dmodem"]["repository"]).resolve()
    directory=new_bundle(config,"voice-data").resolve()
    result={"kind":"voice-data","profiles":{},"success":False}
    before=None
    try:
        before=snapshot(repo,"dmodem")
        binary=repo/"build/dmodemd/dmodemd"
        require(binary.is_file(),"Run ./lab build dmodem first")
        for profile in PROFILES if args.profile=="all" else (args.profile,):
            result["profiles"][profile]=campaign(config,binary,directory/profile,profile)
        result["success"]=all(row["success"] for row in result["profiles"].values())
    except (Exception,KeyboardInterrupt) as exc:
        result["error"]=str(exc) or type(exc).__name__
    finally:
        try:
            result["source_production_unchanged"]=before is not None and snapshot(repo,"dmodem")==before
        except Exception as exc:
            result["snapshot_error"]=str(exc)
            result["source_production_unchanged"]=False
        result["success"]=bool(result["success"] and result["source_production_unchanged"])
        (directory/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and result["success"] else 1


if __name__=="__main__":
    raise SystemExit(main())
