# SPDX-License-Identifier: MIT
"""Bounded local D-Modem SMS/Contact ID native service qualification."""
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
from dmodem import wait_connection

PROFILES = ("sms", "sms-deliver", "sms-empty", "contactid", "contactid-retry")
# Use the frozen native core's synthetic test vectors. No external service
# or telephone number is dialled; destination is always a local SIP URI.
INPUTS = {
    "sms": '+4412345,Hello [world]\r0800,Привет\rno comma\r:010005912143F500000AE8329BFD4697D9EC37\r'.encode("utf-8"),
    "sms-deliver": b"<Centre,Your code is 1234\r",
    "sms-empty": b"",
    "contactid": b"1234 18 1131 01 015\r9876181602000034\rXYZ\r",
    "contactid-retry": b"1234181131010151\r1234181131010158\r",
}
EXPECTED = {
    "sms": (b"ERROR\r\nOK\r\nOK\r\nOK\r\n\r\nNO CARRIER\r\n",
            '+SUBMIT: "+4412345"\r\nHello [world]\r\n+SUBMIT: "0800"\r\nПривет\r\n+SUBMIT: "+12345"\r\nhellohello\r\n\r\nNO CARRIER\r\n'.encode("utf-8")),
    "sms-deliver": (b"OK\r\n\r\nNO CARRIER\r\n", None),
    "sms-empty": (b"\r\nNO CARRIER\r\n", b"\r\nNO CARRIER\r\n"),
    "contactid": (b"ERROR\r\nACK\r\nACK\r\n",
                  b"1234181131010158\r\n9876181602000034\r\n"),
    "contactid-retry": (b"NAK\r\nACK\r\n", b"1234181131010158\r\n"),
}
RELEASE = b"\r\nNO CARRIER\r\n"
DELIVERY = re.compile(rb'\+CMT: "Centre",,"[0-9]{2}/[0-9]{2}/[0-9]{2},[0-9]{2}:[0-9]{2}:[0-9]{2}\+00"\r\nYour code is 1234\r\n\r\nNO CARRIER\r\n')


def messages_match(profile, caller, answerer, *, released=False):
    left, right = EXPECTED[profile]
    if profile.startswith("contactid") and released:
        right += RELEASE
    return caller == left and (bool(DELIVERY.fullmatch(answerer))
                                if right is None else answerer == right)


def service(profile):
    return ("SMS", 1200, "sms", "caller", "answerer") if profile.startswith("sms") else (
        "CONTACTID", 40, "contactid", "panel", "receiver")


def native_evidence(profile, connect, log, caller):
    _, rate, tag, left, right = service(profile)
    marker = f"{tag}: create {left if caller else right}"
    return bool(re.fullmatch(r"CONNECT\s+"+str(rate)+r"(?:\s+.*)?", str(connect or ""))
                and marker in log)


def service_readback(mode, lines):
    # The frozen core returns the numeric pump ID, automode and rate limits.
    pump = {"SMS": 12, "CONTACTID": 5}[mode]
    return any(re.fullmatch(rf"{pump},0,\d+,\d+", line.strip()) for line in lines)


def configure(peer, mode):
    from dmodem_caller import at
    for text in ("AT", "ATE0Q0V1", "ATX3", "ATS0=0", "ATS7=45", "ATS113=0", "AT+ES=1,0,1", "AT+MS="+mode+",0"):
        at(peer.port, text, peer.transcript)
    lines = []
    at(peer.port, "AT+ES?", peer.transcript, lines=lines)
    require("+ES:1,0,1" in ["".join(x.split()) for x in lines], "Service RAW readback mismatch")
    lines = []
    at(peer.port, "AT+MS?", peer.transcript, lines=lines)
    require(service_readback(mode, lines),
            "Service modulation readback mismatch")


def collect(peers, buffers, seconds, done, *, quiet=.5):
    deadline = time.monotonic()+seconds
    matched_at = None
    while time.monotonic()<deadline:
        changed = False
        for label, peer in peers.items():
            if peer.port is None:
                continue
            require(peer.process.poll() is None, "Native daemon stopped during service")
            chunk = peer.port.read(min(peer.port.in_waiting or 1,4096))
            if chunk:
                changed = True
                buffers[label].extend(chunk)
                require(len(buffers[label]) <= 16384, "Unexpected service stream length")
        if done():
            if matched_at is None or changed:
                matched_at = time.monotonic()
            if time.monotonic()-matched_at >= quiet:
                return
        else:
            matched_at = None
    raise RuntimeError("Service response or release timeout")


def campaign(config, binary, directory, profile):
    directory.mkdir()
    peers = {}
    buffers = {"caller":bytearray(),"answerer":bytearray()}
    cleanup = {}
    report = {"profile":profile,"success":False}
    capture = PacketCapture(config,directory,server="dmodem",loopback=True)
    mode, _, _, _, _ = service(profile)
    try:
        p1 = free_sip_port()
        p2 = free_sip_port(exclude=(p1,))
        capture.start()
        for label,port in (("answerer",p2),("caller",p1)):
            path = directory/label
            path.mkdir()
            # Use the existing lifecycle, but configure the service directly:
            # ordinary modem initialization/EC would overwrite native service mode.
            peer = DModemCaller(binary,path,port,45,mode="v21",listen=label=="answerer")
            peers[label] = peer
            peer.start()
            configure(peer,mode)
        caller,answerer = peers["caller"],peers["answerer"]
        from dmodem_caller import local_service_uri
        command = "ATD" + local_service_uri(p2)
        caller.transcript.write("> "+command+"\n")
        caller.transcript.flush()
        require(caller.port.write(command.encode("ascii")+b"\r")==len(command)+1,"Short dial write")
        # Answer RING while the caller is dialing, without a second thread.
        for label in ("answerer","caller"):
            peer = peers[label]
            report[label+"_connect"] = wait_connection(peer.port,peer.process,50,
                peer.transcript,complete_crlf=True)
            require(native_evidence(profile,report[label+"_connect"],
                (peer.directory/"caller.log").read_text(errors="replace"),label=="caller")
                or re.fullmatch(r"CONNECT\s+"+str(service(profile)[1])+r"(?:\s+.*)?",report[label+"_connect"]),
                "Unexpected service CONNECT")
        data = INPUTS[profile]
        (directory/"input.bin").write_bytes(data)
        if data:
            require(caller.port.write(data)==len(data),"Short service DTE write")
        if profile.startswith("sms"):
            collect(peers,buffers,45,lambda:all(bytes(buf).endswith(RELEASE) for buf in buffers.values()))
            report["release"] = "native SMS_REL on both DTEs"
            report["messages_match"] = messages_match(profile,*map(bytes,buffers.values()))
        else:
            collect(peers,buffers,45,lambda:messages_match(profile,*map(bytes,buffers.values())))
            caller.hangup()
            collect(peers,buffers,15,lambda:bytes(buffers["answerer"]).endswith(RELEASE))
            report["release"] = "caller HUPCL and answerer NO CARRIER"
            report["messages_match"] = messages_match(profile,*map(bytes,buffers.values()),released=True)
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        for label,peer in peers.items():
            cleanup[label] = {}
            peer.close(cleanup[label])
        report["cleanup"] = cleanup
        report["capture"] = capture.stop()
        report["native"] = {}
        for label,buf in buffers.items():
            (directory/(label+".rx")).write_bytes(buf)
            path = directory/label/"caller.log"
            log = path.read_text(errors="replace") if path.is_file() else ""
            report["native"][label] = native_evidence(profile,report.get(label+"_connect"),log,label=="caller")
        report["success"] = bool(not report.get("error") and report.get("messages_match")
            and report.get("release") and all(report["native"].values())
            and set(cleanup)=={"caller","answerer"}
            and all(not any(k.endswith("_error") for k in row) for row in cleanup.values()))
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"profile":profile,"success":report["success"],"native":report["native"],
                      "error":report.get("error")}),flush=True)
    return report


def selftest():
    checks=[service_readback("SMS",["12,0,300,56000","OK"]),
            service_readback("CONTACTID",["5,0,300,56000","OK"]),
            not service_readback("SMS",["5,0,300,56000"]),
            not service_readback("SMS",["12,1,300,56000"])]
    for profile,(left,right) in EXPECTED.items():
        if right is None:
            right=b'+CMT: "Centre",,"26/12/11,12:40:00+00"\r\nYour code is 1234\r\n\r\nNO CARRIER\r\n'
        checks.extend((messages_match(profile,left,right),
                       not messages_match(profile,left+b"x",right),
                       not messages_match(profile,left,right+b"x")))
        if profile.startswith("contactid"):
            checks.extend((messages_match(profile,left,right+RELEASE,released=True),
                           not messages_match(profile,left,right,released=True)))
        _,rate,tag,a,b=service(profile)
        for caller,role in ((True,a),(False,b)):
            log=f"{tag}: create {role}"
            checks.extend((native_evidence(profile,f"CONNECT {rate}",log,caller),
                           not native_evidence(profile,"CONNECT 9600",log,caller),
                           not native_evidence(profile,f"CONNECT {rate}","",caller)))
    print(f"Service SIP evidence: {sum(checks)}/{len(checks)}")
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
    directory=new_bundle(config,"service-sip").resolve()
    result={"kind":"service-sip","profiles":{},"success":False}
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
