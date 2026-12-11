# SPDX-License-Identifier: MIT
"""Native transparent/PPP clear-channel transport, not a PPP network stack."""
import argparse
import hashlib
import json
import re
import time
from contextlib import ExitStack
import ppp_session_fixture
import v90_bearer

from analyze_runner import snapshot
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from qualification import install_cancel_handler, require
from software_call import free_sip_port, V90ModemCaller
from dmodem import wait_connection

PROFILES = {"transparent": ("clear", "transparent", 64000),
            "ppp": ("clear", "ppp", 64000),
            "ppp-56": ("clear-56", "ppp", 56000),
            "ppp-session": ("clear", "ppp", 64000),
            "ppp-session-56": ("clear-56", "ppp", 56000)}
CLEAR_PROFILES = tuple(PROFILES)
SYNC_PROFILES = tuple(f"v110-sync-{rate}" for rate in v90_bearer.SYNC_RATES)
PROFILES.update({mode: (mode, "v110-sync", v90_bearer.PROFILES[mode][1])
                 for mode in SYNC_PROFILES})


def fcs(data):
    value = 0xffff
    for octet in data:
        value ^= octet
        for _ in range(8):
            value = (value >> 1) ^ (0x8408 if value & 1 else 0)
    return value


def encode(body):
    raw = body + (fcs(body) ^ 0xffff).to_bytes(2, "little")
    frame = bytearray(b"\x7e")
    for octet in raw:
        if octet < 32 or octet in (0x7d, 0x7e):
            frame.extend((0x7d, octet ^ 0x20))
        else:
            frame.append(octet)
    frame.append(0x7e)
    return bytes(frame)


class Decoder:
    """Strict frame decoder: ignore only out-of-frame flags/transparent mark."""
    def __init__(self, transparent=False):
        self.transparent = transparent
        self.open = False
        self.escaped = False
        self.raw = bytearray()
        self.wire = bytearray()
        self.frames = []

    def feed(self, data):
        for octet in data:
            if octet == 0x7e:
                require(not self.escaped, "Aborted escape")
                if self.raw:
                    require(len(self.raw) >= 4 and fcs(self.raw) == 0xf0b8, "Invalid frame FCS")
                    self.frames.append((bytes(self.raw[:-2]), bytes(self.wire)+b"\x7e"))
                    self.raw.clear()
                    self.open = False
                    self.wire.clear()
                else:
                    self.open = True
                    self.wire[:] = b"\x7e"
                continue
            if not self.open:
                require(self.transparent and octet == 0xff, "Unexpected octet outside frame")
                continue
            # Transparent idle may follow repeated flags before the next frame.
            # Once a frame begins, every octet is evidence, including 0xff.
            # A flag followed by 0xff is ambiguous with the PPP address field;
            # never discard it here.
            self.wire.append(octet)
            if self.escaped:
                self.raw.append(octet ^ 0x20)
                self.escaped = False
            elif octet == 0x7d:
                self.escaped = True
            else:
                self.raw.append(octet)
            require(len(self.wire) <= 4096, "Overlong/unterminated frame")

    def finish(self):
        require(not self.raw and not self.escaped, "Incomplete frame")


def bodies(direction):
    return [b"\xff\x03\x00\x21" + bytes((direction,)) + bytes(range(256)),
            b"\xff\x03\x00\x21" + bytes((i+direction)%256 for i in range(1500)),
            b"\xff\x03\xc0\x21" + bytes((9,direction,0,8,0x7e,0x7d,0,0xff))]


def native_evidence(profile, connect, log, count):
    mode, framing, rate = PROFILES[profile]
    if framing == "v110-sync":
        return v90_bearer.observe(mode, connect, log)
    codecs = re.findall(r"\bCodec:\s+([A-Za-z0-9_-]+)", log)
    restriction = "restricted, bit 8 = 1" if rate == 56000 else "unrestricted"
    name = ("clear channel, transparent (one DTE octet per DS0 octet)" if framing == "transparent"
            else "clear channel, PPP in HDLC framing (sync on the line, RFC 1662 async to the DTE)")
    marker = f"{name}: {rate} bit/s on the DS0 ({restriction}), no V.8"
    totals = re.findall(r"PPP totals: (\d+) frame\(s\) to the DTE, (\d+) to the line, (\d+) bad FCS from the DTE, (\d+) overlong from the DTE", log)
    counters = [tuple(map(int,row)) for row in totals]
    # The native PPP conversion can report an initial zero-count teardown
    # before DATA; require the final active-link counters, not just a flag.
    ppp_ok = framing != "ppp" or bool(counters and counters[-1] == (count,count,0,0)
                                     and all(row[2:] == (0,0) for row in counters))
    return {"codec":codecs,"framing":marker in log,"ppp_totals":counters,
            "verified":bool(codecs and all(c.upper()=="CLEARMODE" for c in codecs)
                and re.fullmatch(r"CONNECT\s+"+str(rate)+r"(?:\s+.*)?",str(connect or ""))
                and marker in log and ppp_ok)}


def drain(port, decoder, raw, seconds, expected=None, other=None):
    deadline = time.monotonic()+seconds
    while time.monotonic()<deadline:
        chunk=port.read(min(port.in_waiting or 1,4096))
        if chunk:
            raw.write(chunk)
            decoder.feed(chunk)
        if other is not None:
            other_port, other_decoder, other_raw = other
            chunk = other_port.read(min(other_port.in_waiting or 1,4096))
            if chunk:
                other_raw.write(chunk)
                other_decoder.feed(chunk)
        if expected is not None and len(decoder.frames)>=expected:
            return
    if expected is not None:
        raise RuntimeError("Frame receive timeout")


def receive_connect(peer, seconds):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        line=peer.response(deadline)
        if line and line.startswith("CONNECT"):
            return line
        if line in ("NO CARRIER","ERROR","BUSY","NO ANSWER"):
            raise RuntimeError(line)
    raise RuntimeError("CONNECT timeout")


def campaign(config, binary, directory, profile):
    mode, framing, rate=PROFILES[profile]
    directory.mkdir()
    (directory/"caller").mkdir()
    (directory/"answerer").mkdir()
    p1=free_sip_port()
    p2=free_sip_port(exclude=(p1,))
    sync=framing=="v110-sync"
    native_framing=None if sync else framing
    caller=V90ModemCaller(binary,directory/"caller",p1,45,p2,mode=mode,clear_framing=native_framing)
    answer=V90ModemCaller(binary,directory/"answerer",p2,45,p1,mode=mode,clear_framing=native_framing)
    session=profile.startswith("ppp-session")
    steps=ppp_session_fixture.steps() if session else [(direction,"frame",body)
        for direction in (1,2) for body in bodies(direction)]
    if sync:
        # The native synchronous DTE is a continuous octet stream, not
        # async characters. A test-only framed fixture distinguishes marks
        # between frames from real 0xff within a protected payload.
        steps=[(d,"sync-frame",bytes((d,n))+payload) for d in (1,2)
               for n,payload in enumerate((bytes(range(256)),b"\xff\x7e\x7d\x00"*16,b"\x00\xff"*32))]
    count=sum(direction==1 for direction,_,_ in steps)
    result={"profile":profile,"rate":rate,"success":False,"frames":[]}
    capture=PacketCapture(config,directory,server="v90modem",loopback=True,include_tcp=True)
    try:
        capture.start()
        answer.start()
        answer.initialize()
        caller.start()
        caller.initialize()
        caller.send_at("ATD99")
        result["answerer_connect"]=wait_connection(answer.control,answer.process,50,answer.transcript)
        result["caller_connect"]=receive_connect(caller,50)
        for key in ("caller_connect","answerer_connect"):
            require(re.fullmatch(r"CONNECT\s+"+str(rate)+r"(?:\s+.*)?",result[key]),"Unexpected CONNECT rate")
        result["connected"]=True
        # Persistent independent decoders preserve frames across protocol turns.
        peers={1:(caller,answer,"caller-to-answerer"),2:(answer,caller,"answerer-to-caller")}
        decoders={d:Decoder(framing=="transparent" or sync) for d in peers}
        indices={1:0,2:0}
        with ExitStack() as stack:
            rx={d:stack.enter_context((directory/(label+".rx")).open("wb")) for d,(_,_,label) in peers.items()}
            tx={d:stack.enter_context((directory/(label+".tx")).open("wb")) for d,(_,_,label) in peers.items()}
            for d,(_,dst,_) in peers.items():
                drain(dst.port,decoders[d],rx[d],.2)
            for direction,phase,body in steps:
                src,dst,label=peers[direction]
                dec=decoders[direction]
                indices[direction]+=1
                index=indices[direction]
                wire=encode(body)
                tx[direction].write(wire)
                require(src.port.write(wire)==len(wire),"Incomplete frame write")
                other_direction=3-direction
                other=(peers[other_direction][1].port,decoders[other_direction],rx[other_direction]) if sync else None
                drain(dst.port,dec,rx[direction],20 if sync else 10,expected=index,other=other)
                got,actual=dec.frames[index-1]
                require(got==body,"Frame payload mismatch")
                if framing=="transparent" or sync:
                    require(actual==wire,"Transparent wire octets changed")
                result["frames"].append({"direction":label,"index":index,"phase":phase,
                    "body_bytes":len(body),"sha256":hashlib.sha256(body).hexdigest(),"fcs_verified":True})
            for d,(_,dst,_) in peers.items():
                drain(dst.port,decoders[d],rx[d],.5)
                decoders[d].finish()
                require(len(decoders[d].frames)==indices[d],"Unexpected extra frames")
        if session:
            result["scripted_ppp_exchange_verified"]=True
        caller.hangup()
        result["caller_hangup"]=caller.hangup_observed
        deadline=time.monotonic()+10
        while time.monotonic()<deadline and answer.process.poll() is None:
            time.sleep(.1)
        result["answerer_natural_shutdown"]=answer.process.poll()==0
    except Exception as exc:
        result["error"]=str(exc)
    finally:
        for label,peer in (("caller",caller),("answerer",answer)):
            state={}
            peer.close(state)
            result[label+"_cleanup"]=state
        result["capture"]=capture.stop()
        for label in ("caller","answerer"):
            path=directory/label/"caller.log"
            result[label+"_native"]=native_evidence(profile,result.get(label+"_connect"),
                path.read_text(errors="replace") if path.is_file() else "",count)
        result["success"]=bool(not result.get("error") and result.get("connected")
            and len(result["frames"])==len(steps) and (not session or result.get("scripted_ppp_exchange_verified")) and result.get("caller_hangup")
            and result.get("answerer_natural_shutdown")
            and result["caller_cleanup"].get("caller_natural_shutdown")
            and all(result[label+"_cleanup"].get("caller_returncode")==0
                    and not any(k.endswith("_error") for k in result[label+"_cleanup"])
                    and result[label+"_native"]["verified"] for label in ("caller","answerer")))
        (directory/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({"profile":profile,"success":result["success"],"error":result.get("error"),
        "frames":len(result["frames"]),"caller_native":result["caller_native"],
        "answerer_native":result["answerer_native"]}),flush=True)
    return result


def selftest():
    checks=[fcs(b"123456789")==0x6f91, ppp_session_fixture.selftest()]
    for _,_,body in ppp_session_fixture.steps():
        dec=Decoder()
        dec.feed(encode(body))
        dec.finish()
        checks.append(dec.frames[0][0]==body)
    for direction in (1,2):
        for body in bodies(direction):
            wire=encode(body)
            dec=Decoder(True)
            for b in b"\xff"*32+wire+b"\xff"*32:
                dec.feed(bytes([b]))
            dec.finish()
            checks.append(dec.frames==[(body,wire)])
    def rejected(data, transparent=False):
        try:
            dec=Decoder(transparent)
            dec.feed(data)
            dec.finish()
        except RuntimeError:
            return True
        return False
    good=encode(b"\xff\x03\x00\x21hello")
    checks.extend([rejected(good[:-2]+b"\x00\x7e"),rejected(good[:-1]),
                   rejected(b"\x01",True),rejected(b"\x7e\x7d\x7e"),
                   rejected(b"\x7e"+b"x"*4097)])
    for profile,(_,framing,rate) in PROFILES.items():
        if framing=="v110-sync":
            log=f"Codec: CLEARMODE\nV.110: {rate} bit/s synchronous on a 38400 bit/s RA0 stream\nV.110: far end's S = X = ON; 107/109 ON, CONNECT {rate}\n"
            checks.extend([native_evidence(profile,f"CONNECT {rate}",log,3)["verified"],
                not native_evidence(profile,f"CONNECT {rate}",log.replace("synchronous","async"),3)["verified"]])
            continue
        name=("clear channel, transparent (one DTE octet per DS0 octet)" if framing=="transparent"
              else "clear channel, PPP in HDLC framing (sync on the line, RFC 1662 async to the DTE)")
        restriction="restricted, bit 8 = 1" if rate==56000 else "unrestricted"
        log=f"Codec: CLEARMODE\n[ME] {name}: {rate} bit/s on the DS0 ({restriction}), no V.8\n"
        if framing=="ppp":
            log+="[ME] PPP totals: 3 frame(s) to the DTE, 3 to the line, 0 bad FCS from the DTE, 0 overlong from the DTE\n"
        connect=f"CONNECT {rate}"
        checks.extend([native_evidence(profile,connect,log,3)["verified"],
            not native_evidence(profile,connect,log.replace("CLEARMODE","PCMU"),3)["verified"],
            not native_evidence(profile,"CONNECT 2400",log,3)["verified"]])
        if framing=="ppp":
            checks.append(not native_evidence(profile,connect,log.replace("3 to the line","2 to the line"),3)["verified"])
    print(f"v90-clear selftest: {sum(checks)}/{len(checks)}")
    return all(checks)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=(*PROFILES,"all","sync-all","selftest"))
    args=parser.parse_args()
    if args.profile=="selftest":
        return 0 if selftest() else 1
    install_cancel_handler()
    config=load_config()
    repo=project_path(config["servers"]["v90modem"]["repository"]).resolve()
    directory=new_bundle(config,"v90-clear").resolve()
    result={"profiles":{},"success":False}
    before=None
    try:
        before=snapshot(repo,"v90modem")
        binary=repo/"sip_v90_modem"
        require(binary.is_file(),"Run ./lab build v90modem first")
        profiles=CLEAR_PROFILES if args.profile=="all" else SYNC_PROFILES if args.profile=="sync-all" else (args.profile,)
        for profile in profiles:
            result["profiles"][profile]=campaign(config,binary,directory/profile,profile)
        result["success"]=set(result["profiles"])==set(profiles) and all(row["success"] for row in result["profiles"].values())
    except KeyboardInterrupt:
        result["interrupted"]=True
    except Exception as exc:
        result["error"]=str(exc)
    finally:
        try:
            result["source_production_unchanged"]=before is not None and snapshot(repo,"v90modem")==before
        except Exception as exc:
            result["snapshot_error"]=str(exc)
            result["source_production_unchanged"]=False
        result["success"]=bool(result["success"] and result["source_production_unchanged"])
        (directory/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and result["success"] else 1


if __name__=="__main__":
    raise SystemExit(main())
