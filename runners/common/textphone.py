# SPDX-License-Identifier: MIT
"""Bounded native D-Modem V.18 text telephone sessions over localhost SIP."""
import argparse
import json
import re
import time

from analyze_runner import snapshot
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from qualification import install_cancel_handler, require
from software_call import DModemCaller, free_sip_port
from dmodem_caller import at
from service_sip import collect, RELEASE

# Caller mode, answerer mode, CONNECT receive rates, transmitted text,
# expected text, optional caller/answerer Baudot settings.
PROFILES = {
    "tty": (2,2,45,45,b"Hello 123-?\r\n",b"HELLO 123-?\r\n",None,None),
    "telex": (2,2,50,50,b"RYRY 1/2=3+4\r\n",b"RYRY 1/2=3+4\r\n","50,2125,2295,1","50,2125,2295,1"),
    "edt": (4,4,110,110,b"Hello, edt!\r\n",b"Hello, edt!\r\n",None,None),
    "dtmf": (3,3,10,10,b"Hi, DTMF 42?\r\n",b"Hi, DTMF 42?\r\n",None,None),
    "v21": (5,5,300,300,b"Hej, V.21 {*}\r\n",b"Hej, V.21 {*}\r\n",None,None),
    "bell103": (7,7,300,300,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
    "minitel": (6,6,1200,75,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
    "v18": (1,1,300,300,b"Hello, V.18\r\n",b"Hello, V.18\r\n",None,None),
    "auto-tty": (2,1,45,45,b"GA\r\n",b"GA\r\n",None,None),
    "auto-tty50": (2,1,50,50,b"GA 12\r\n",b"GA 12\r\n","50,1400,1800,0",None),
    "auto-edt": (4,1,110,110,b"Hi edt\r\n",b"Hi edt\r\n",None,None),
    "auto-dtmf": (3,1,10,10,b"Hi dtmf\r\n",b"Hi dtmf\r\n",None,None),
    "auto-v21": (5,1,300,300,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
    "auto-minitel": (6,1,1200,75,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
    "call-minitel": (1,6,1200,75,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
    "auto-bell103": (7,1,300,300,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
    "call-bell103": (1,7,300,300,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
    "call-v21": (1,5,300,300,b"Hello GA\r\n",b"Hello GA\r\n",None,None),
}
NAMES = {1:"V.18",2:"5-bit",3:"DTMF",4:"EDT",5:"V.21",6:"V.23",7:"Bell 103"}


def configure(peer, mode, baudot):
    def command(text):
        rows = []
        at(peer.port,text,peer.transcript,lines=rows)
        return rows
    for text in ("AT","ATE0Q0V1","ATX3","ATS0=0","ATS7=60","ATS113=0","AT+ES=1,0,1"):
        command(text)
    require("+ES:1,0,1" in ["".join(x.split()) for x in command("AT+ES?")], "Textphone RAW readback mismatch")
    if baudot:
        command("AT+MBAUDOT="+baudot)
        require("+MBAUDOT:"+baudot in ["".join(x.split()) for x in command("AT+MBAUDOT?")],
                "Baudot readback mismatch")
    command("AT+MV18S="+str(mode))
    require(any(re.fullmatch(r"\+MV18S:"+str(mode)+r",\d+,\d+,\d+,\d+", "".join(x.split()))
                for x in command("AT+MV18S?")), "Text mode readback mismatch")
    report = int(mode==1)
    command("AT+MV18R="+str(report))
    require("+MV18R:"+str(report) in ["".join(x.split()) for x in command("AT+MV18R?")],
            "Mode report readback mismatch")


class Stream:
    """Split AT results from DATA without discarding a byte after CONNECT."""
    def __init__(self):
        self.pending=bytearray()
        self.data=bytearray()
        self.lines=[]
        self.connect=None
        self.rings=0

    def feed(self, chunk):
        if self.connect is not None:
            self.data.extend(chunk)
            return
        self.pending.extend(chunk)
        require(len(self.pending)<=16384,"Unexpected AT stream")
        while b"\r\n" in self.pending:
            line,_,tail=self.pending.partition(b"\r\n")
            self.pending[:]=tail
            if not line:
                continue
            text=line.decode("ascii")
            self.lines.append(text)
            if text=="RING":
                self.rings+=1
            elif re.fullmatch(r"CONNECT \d+",text):
                self.connect=text
                self.data.extend(self.pending)
                self.pending.clear()
                break
            elif not re.fullmatch(r"\+MV18R: [1-7]",text):
                raise RuntimeError("Unexpected call result: "+text)


def observe(profile,label,stream,log):
    a,b,ra,rb,_,_,ba,bb=PROFILES[profile]
    mode,other,rate,settings=(a,b,ra,ba) if label=="caller" else (b,a,rb,bb)
    found=other if mode==1 else mode
    reports=[x for x in stream.lines if x.startswith("+MV18R:")]
    expected=["+MV18R: "+str(found)] if mode==1 else []
    # Create marker must match the role and selected pump, not just a
    # string in an AT transcript. Auto mode additionally identifies peer.
    created=re.findall(r"text: create (V\.18|5-bit|DTMF|EDT|V\.21|V\.23|Bell 103) (caller|answerer), (\d+\.\d+) bit/s, (\d+)/(\d+) Hz",log)
    discovered=re.findall(r"text: the remote is (V\.18|5-bit|DTMF|EDT|V\.21|V\.23|Bell 103)(?:, sending (?:low|high))?",log)
    good=(len(created)==1 and created[0][:2]==(NAMES[mode],label)
          and stream.connect==f"CONNECT {rate}" and reports==expected
          and discovered==([NAMES[found]] if mode==1 else []))
    if good and settings:
        baud,mark,space,_=settings.split(",")
        good=created[0][2:]==(baud+".00",mark,space)
    return {"verified":bool(good),"connect":stream.connect,"mode_reports":reports,
            "created":created,"discovered":discovered}


def send(peer, data):
    require(peer.port.write(data)==len(data),"Incomplete DTE write")


def campaign(config,binary,directory,profile):
    directory.mkdir()
    a,b,_,_,typed,want,ba,bb=PROFILES[profile]
    peers={}
    streams={k:Stream() for k in ("caller","answerer")}
    buffers={k:v.data for k,v in streams.items()}
    report={"profile":profile,"success":False}
    cleanup={}
    capture=PacketCapture(config,directory,server="dmodem",loopback=True)
    try:
        p1=free_sip_port()
        p2=free_sip_port(exclude=(p1,))
        capture.start()
        for label,port,mode,setting in (("answerer",p2,b,bb),("caller",p1,a,ba)):
            path=directory/label
            path.mkdir()
            peer=DModemCaller(binary,path,port,60,mode="v21",listen=label=="answerer")
            peers[label]=peer
            peer.start()
            configure(peer,mode,setting)
        caller,answerer=peers["caller"],peers["answerer"]
        from dmodem_caller import local_service_uri
        command="ATD"+local_service_uri(p2)+"\r"
        caller.transcript.write("> "+command.strip()+"\n")
        caller.transcript.flush()
        send(caller,command.encode("ascii"))
        deadline=time.monotonic()+65
        answered=False
        first_sent=False
        caller_online=None
        while time.monotonic()<deadline:
            for label,peer in peers.items():
                require(peer.process.poll() is None,"Native daemon stopped during handshake")
                state=streams[label]
                previous=len(state.lines)
                state.feed(peer.port.read(min(peer.port.in_waiting or 1,4096)))
                for line in state.lines[previous:]:
                    peer.transcript.write(line+"\n")
                peer.transcript.flush()
                if label=="answerer" and state.rings and not answered:
                    send(peer,b"ATA\r")
                    answered=True
            if streams["caller"].connect and caller_online is None:
                caller_online=time.monotonic()
            if all(s.connect for s in streams.values()):
                break
            if (not first_sent and caller_online is not None and a in (2,3,4)
                    and b==1 and time.monotonic()-caller_online>=2.5):
                send(caller,typed)
                first_sent=True
        require(answered and all(s.connect for s in streams.values()),"Textphone handshake incomplete")
        for label,state in streams.items():
            report[label+"_connect"]=state.connect
            report[label+"_at_lines"]=state.lines
        (directory/"typed.bin").write_bytes(typed)
        (directory/"expected.bin").write_bytes(want)
        report["early_probe_text"]=first_sent
        if first_sent:
            # Discovery can consume part of the first burst. Preserve it
            # separately; only fresh post-CONNECT data counts as payload.
            until=time.monotonic()+6
            collect(peers,buffers,15,lambda:time.monotonic()>=until,quiet=1.5)
            report["probe_rx_hex"]={label:bytes(data).hex() for label,data in buffers.items()}
            for label,data in buffers.items():
                (directory/(label+".probe.rx")).write_bytes(data)
                data.clear()
        send(caller,typed)
        report["payload_phase"]="caller-to-answerer"
        # Give the half-duplex pump its full post-transmit silence guard.
        collect(peers,buffers,40,lambda:bytes(buffers["answerer"])==want,quiet=1.0)
        require(bytes(buffers["caller"])==b"","Unexpected caller echo/data")
        report["payload_phase"]="answerer-to-caller"
        send(answerer,typed)
        collect(peers,buffers,40,lambda:bytes(buffers["caller"])==want,quiet=1.0)
        require(bytes(buffers["answerer"])==want,"Unexpected answerer echo/data")
        report["bidirectional_match"]=True
        report["payload_phase"]="release"
        caller.hangup()
        collect(peers,buffers,15,lambda:bytes(buffers["answerer"])==want+RELEASE)
        report["release_verified"]=bytes(buffers["caller"])==want and bytes(buffers["answerer"])==want+RELEASE
    except Exception as exc:
        report["error"]=str(exc)
        report["failure_rx_hex"]={label:bytes(data).hex() for label,data in buffers.items()}
    finally:
        for label,peer in peers.items():
            cleanup[label]={}
            peer.close(cleanup[label])
        report["cleanup"]=cleanup
        report["capture"]=capture.stop()
        report["native"]={}
        for label,state in streams.items():
            (directory/(label+".rx")).write_bytes(state.data)
            path=directory/label/"caller.log"
            report["native"][label]=observe(profile,label,state,path.read_text(errors="replace") if path.is_file() else "")
        report["success"]=bool(not report.get("error") and report.get("bidirectional_match")
            and report.get("release_verified") and all(x["verified"] for x in report["native"].values())
            and set(cleanup)=={"caller","answerer"}
            and all(not any(k.endswith("_error") for k in x) for x in cleanup.values()))
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"profile":profile,"success":report["success"],"native":report["native"],
                      "error":report.get("error"),"payload_phase":report.get("payload_phase"),
                      "probe_rx_hex":report.get("probe_rx_hex"),"failure_rx_hex":report.get("failure_rx_hex")}),flush=True)
    return report


def selftest():
    checks=[]
    for profile,(a,b,ra,rb,typed,want,ba,bb) in PROFILES.items():
        for label,mode,other,rate,setting in (("caller",a,b,ra,ba),("answerer",b,a,rb,bb)):
            state=Stream()
            data=(f"\r\n+MV18R: {other}\r\n" if mode==1 else "\r\n")+f"CONNECT {rate}\r\n"
            for byte in data.encode("ascii")[:-2]:
                state.feed(bytes([byte]))
            state.feed(b"\r\n"+want)
            checks.append(bytes(state.data)==want and not state.pending)
            baud,mark,space,_=(setting or "45,1400,1800,0").split(",")
            log=f"text: create {NAMES[mode]} {label}, {baud}.00 bit/s, {mark}/{space} Hz\n"
            if mode==1:
                log+=f"text: the remote is {NAMES[other]}\n"
            checks.extend([observe(profile,label,state,log)["verified"],
                           not observe(profile,label,state,"")["verified"],
                           not observe(profile,label,state,log.replace("create","missing"))["verified"]])
            state.connect="CONNECT 9600"
            checks.append(not observe(profile,label,state,log)["verified"])
            state.connect=f"CONNECT {rate}"
            state.lines.insert(0,"+MV18R: 7")
            checks.append(not observe(profile,label,state,log)["verified"])
    try:
        Stream().feed(b"\r\nNO CARRIER\r\n")
        checks.append(False)
    except RuntimeError:
        checks.append(True)
    print(f"Textphone evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=(*PROFILES,"all","selftest"))
    args=parser.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    install_cancel_handler()
    config=load_config()
    repo=project_path(config["servers"]["dmodem"]["repository"]).resolve()
    directory=new_bundle(config,"textphone").resolve()
    result={"kind":"textphone","profiles":{},"success":False}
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
