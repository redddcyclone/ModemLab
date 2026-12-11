# SPDX-License-Identifier: MIT
"""Native BinModem BBS and ZMODEM over an isolated localhost SIP call."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import termios
import time

from analyze_runner import snapshot
from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from packet_capture import PacketCapture
from qualification import require, install_cancel_handler
from software_call import DModemCaller
from dmodem_caller import local_service_uri
from dmodem import stop_process
from ppp_sip import account, occupied, ports

MODES = {"v32bis":"V32B,0", "v34":"V34,1"}
PROFILES = ("terminal", "download-text", "download-binary")
WELCOME = b"\x1b[2J\x1b[H\x1b[36mMODEMLAB BBS\x1b[0m\r\n"
BULLETIN = b"MODEMLAB BULLETIN 42\r\n"
MENU = b"[B] Bulletin [C] Chat [D] Download [W] Who [G] Goodbye\r\n"
GOODBYE = b"MODEMLAB GOODBYE\r\n"
COMMAND = b"Command: "

def fixture(path, profile, file=None):
    path.mkdir(mode=0o700)
    for name, data in (("welcome.ans",WELCOME),("menu.ans",MENU),
                       ("bulletins.ans",BULLETIN),("logoff.ans",GOODBYE),
                       ("chat.txt",b"== join\n0 sysop MODEMLAB CHAT READY\n== after 1\n0 sysop MODEMLAB CHAT REPLY\n")):
        (path/name).write_bytes(data)
    if profile=="terminal":
        return None
    files=path/"files"
    files.mkdir(mode=0o700)
    if file is not None:
        require(file.is_file() and 0<file.stat().st_size<=65536,"File must be 1..65536 bytes")
        data=file.read_bytes()
        require(0<len(data)<=65536,"File changed or too large")
    elif profile=="download-text":
        data=b"ModemLab native ZMODEM\r\n"*80
    else:
        data=bytes(range(256))*8
    source=files/"MODEMLAB.BIN"
    source.write_bytes(data)
    return source

class Conversation:
    def __init__(self, port, log):
        self.port=port
        self.log=log

    def expect(self, needle, timeout=25):
        received=bytearray()
        deadline=time.monotonic()+timeout
        # Read one byte at a time; leave following binary protocol octets
        # in the DTE for rz. Never flush the input between phases.
        while time.monotonic()<deadline and len(received)<65536:
            b=self.port.read(1)
            if not b:
                continue
            self.log.write(b)
            self.log.flush()
            received.extend(b)
            if received.endswith(needle):
                return bytes(received)
        raise RuntimeError("Terminal response timeout: "+repr(needle)+" tail="+repr(bytes(received[-160:])))

    def send(self, data):
        require(self.port.write(data)==len(data),"Incomplete terminal write")

def receive_file(port, directory, rz):
    # rz owns the same DTE while ZMODEM is active, then returns it.
    # Preserve both the OS file status and tty settings changed by rz.
    fd=port.fileno()
    blocking=os.get_blocking(fd)
    attrs=termios.tcgetattr(fd)
    with (directory.parent/"rz.log").open("wb") as log:
        try:
            os.set_blocking(fd,True)
            proc=subprocess.Popen([rz,"-b","-R"],cwd=directory,stdin=fd,stdout=fd,
                                  stderr=log,start_new_session=True)
            try:
                return proc.wait(timeout=100)
            finally:
                stop_process(proc)
        finally:
            termios.tcsetattr(fd,termios.TCSANOW,attrs)
            os.set_blocking(fd,blocking)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def native_evidence(log, mode, download):
    carriers=re.findall(r"(?m)^\[\s*[\d.]+\] bbs: a caller at (.+)$",log)
    normalized=[x.lower().replace(".","").replace(" ","") for x in carriers]
    carrier=bool(len(normalized)==1 and re.fullmatch(r"v32bis[1-9]\d*" if mode=="v32bis" else r"v34[1-9]\d*",normalized[0]))
    goodbye=len(re.findall(r"(?m)^\[\s*[\d.]+\] the caller said goodbye; hanging up$",log))==1
    sending=re.findall(r"(?m)^\[\s*[\d.]+\] bbs: sending MODEMLAB\.BIN \((\d+) bytes\) by ZMODEM$",log)
    finished=re.findall(r"(?m)^\[\s*[\d.]+\] bbs: the download ended (.+?) after [\d.]+ s$",log)
    transfer=(not sending and not finished) if download is None else sending==[str(download)] and finished==["Done"]
    return {"verified":bool(carrier and goodbye and transfer and "out of time" not in log and "held long enough" not in log),
            "carriers":carriers,"goodbye":goodbye,"download_bytes":sending,"download_states":finished}

def campaign(config, repo, dmodem, directory, profile, mode, file):
    directory.mkdir(mode=0o700)
    source=fixture(directory/"board",profile,file)
    caller_dir=directory/"caller"
    caller_dir.mkdir()
    received_dir=directory/"received"
    received_dir.mkdir(mode=0o700)
    own,peer=ports()
    cfg=directory/"bbs-sip.txt"
    account(cfg,own,peer)
    report={"profile":profile,"mode":mode,"success":False,"checks":{}}
    checks=report["checks"]
    capture=PacketCapture(config,directory,server="binmodem",loopback=True)
    caller=None
    server=None
    try:
        rz=shutil.which("rz") if source else None
        require(not source or rz,"Independent lrzsz rz executable required")
        binary=repo/"target/release/modem-sip"
        require(binary.is_file() and dmodem.is_file(),"Build binmodem and dmodem first")
        capture.start()
        with (directory/"board.log").open("wb") as log, (directory/"board-dte.rx").open("wb") as dte:
            server=subprocess.Popen([str(binary),"--accounts",str(cfg),"--account","modemlab",
                "--type","AT+MS="+MODES[mode],"--answer","--bbs",str(directory/"board"),
                "--seconds","240","--hold","180"],cwd=directory,stdin=subprocess.DEVNULL,
                stdout=dte,stderr=log,start_new_session=True)
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                require(server.poll() is None,"BBS stopped before listening")
                if occupied(own) and "typed: AT+MS=" in (directory/"board.log").read_text(errors="replace"):
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("BBS readiness timeout")
            caller=DModemCaller(dmodem,caller_dir,peer,60,mode=mode)
            caller.start()
            caller.initialize()
            if mode=="v34":
                # Exercise V.8 negotiation; fallback remains a failure.
                from dmodem_caller import at
                at(caller.port,"AT+MS=34,1",caller.transcript)
            report["connect"]=caller.dial(local_service_uri(own))
            with (directory/"terminal.rx").open("wb") as transcript:
                c=Conversation(caller.port,transcript)
                checks["welcome"]=WELCOME in c.expect(b"login: ")
                c.send(b"MODEMLAB\r")
                c.expect(b"password: ")
                c.send(b"demo\r")
                login=c.expect(COMMAND)
                checks["login"]=b"Welcome back, MODEMLAB." in login and MENU in login and b"****" in login
                checks["password_not_echoed"]=b"demo" not in login
                c.send(b"B")
                checks["bulletin"]=BULLETIN in c.expect(b"[ press any key ]")
                c.send(b" ")
                checks["menu_return"]=MENU in c.expect(COMMAND)
                c.send(b"W")
                checks["online"]=b"MODEMLAB" in c.expect(COMMAND)
                c.send(b"C")
                checks["chat_join"]=b"MODEMLAB CHAT READY" in c.expect(b"MODEMLAB CHAT READY")
                c.send(b"hello\r")
                checks["chat_reply"]=b"MODEMLAB CHAT REPLY" in c.expect(b"MODEMLAB CHAT REPLY")
                c.send(b"/quit\r")
                checks["chat_exit"]=MENU in c.expect(COMMAND)
                if source:
                    # Start receiving immediately; rz scans the BBS preamble
                    # and performs its own ZMODEM handshake with native Sender.
                    c.send(b"D")
                    report["rz_returncode"]=receive_file(caller.port,received_dir,rz)
                    target=received_dir/source.name
                    checks["file_exact"]=(report["rz_returncode"]==0 and target.is_file()
                        and set(x.name for x in received_dir.iterdir())=={source.name}
                        and target.read_bytes()==source.read_bytes())
                    report["source_sha256"]=digest(source)
                    report["received_sha256"]=digest(target) if target.is_file() else None
                    done=c.expect(COMMAND,35)
                    checks["transfer_complete"]=b"Transfer complete:" in done and MENU in done
                c.send(b"G")
                checks["goodbye"]=GOODBYE in c.expect(GOODBYE)
                checks["remote_release"]=b"NO CARRIER" in c.expect(b"NO CARRIER",25)
            report["server_returncode"]=server.wait(timeout=15)
            require(report["server_returncode"]==0,"Native BBS exit failure")
    except (Exception,KeyboardInterrupt) as exc:
        report["error"]=str(exc) or type(exc).__name__
    finally:
        cleanup={}
        if caller is not None:
            caller.close(cleanup)
        report["caller_cleanup"]=cleanup
        stop_process(server)
        report["capture"]=capture.stop()
        log=directory/"board.log"
        report["native"]=native_evidence(log.read_text(errors="replace") if log.is_file() else "",mode,
                                         source.stat().st_size if source else None)
        expected={"welcome","login","password_not_echoed","bulletin","menu_return","online","chat_join","chat_reply","chat_exit","goodbye","remote_release"}
        if source:
            expected|={"file_exact","transfer_complete"}
        report["success"]=bool(not report.get("error") and set(checks)==expected and all(checks.values())
            and report.get("server_returncode")==0 and report["native"]["verified"]
            and not any(k.endswith("_error") for k in cleanup))
        (directory/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report),flush=True)
    return report

def selftest():
    base="[ 1.0] bbs: a caller at V.32bis 14400\n[ 9.0] the caller said goodbye; hanging up\n"
    extra="[ 5.0] bbs: sending MODEMLAB.BIN (2048 bytes) by ZMODEM\n[ 7.0] bbs: the download ended Done after 2.0 s\n"
    checks=[native_evidence(base,"v32bis",None)["verified"],
        native_evidence(base+extra,"v32bis",2048)["verified"],
        not native_evidence(base+extra,"v32bis",2049)["verified"],
        not native_evidence(base+extra.replace("Done","Failed"),"v32bis",2048)["verified"],
        not native_evidence(base.replace("V.32bis","V.22"),"v32bis",None)["verified"],
        not native_evidence(base.replace("V.32bis","V.32"),"v32bis",None)["verified"],
        not native_evidence(base,"v34",None)["verified"],
        native_evidence(base.replace("V.32bis 14400","V.34 33600"),"v34",None)["verified"],
        not native_evidence(base+"out of time\n","v32bis",None)["verified"],
        not native_evidence(base.splitlines()[0],"v32bis",None)["verified"]]
    print(f"BBS evidence: {sum(checks)}/{len(checks)}")
    return all(checks)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=(*PROFILES,"all","selftest","file"))
    parser.add_argument("--mode",choices=tuple(MODES),default="v32bis")
    parser.add_argument("--file",type=Path)
    args=parser.parse_args()
    if (args.profile=="file") != (args.file is not None):
        parser.error("file profile requires exactly one --file")
    if args.profile=="selftest":
        return 0 if selftest() else 1
    install_cancel_handler()
    config=load_config()
    repo=project_path(config["servers"]["binmodem"]["repository"])
    dm=project_path(config["servers"]["dmodem"]["repository"])
    directory=new_bundle(config,"bbs-sip").resolve()
    directory.chmod(0o700)
    result={"profiles":{},"success":False}
    before=None
    try:
        before=[snapshot(repo,"binmodem"),snapshot(dm,"dmodem")]
        for profile in PROFILES if args.profile=="all" else (args.profile,):
            result["profiles"][profile]=campaign(config,repo,dm/"build/dmodemd/dmodemd",
                directory/profile,profile,args.mode,args.file)
        result["success"]=all(r["success"] for r in result["profiles"].values())
    except (Exception,KeyboardInterrupt) as exc:
        result["error"]=str(exc) or type(exc).__name__
    finally:
        try:
            result["source_production_unchanged"]=before is not None and before==[snapshot(repo,"binmodem"),snapshot(dm,"dmodem")]
        except Exception as exc:
            result["snapshot_error"]=str(exc)
            result["source_production_unchanged"]=False
        result["success"]=bool(result["success"] and result["source_production_unchanged"])
        (directory/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    return 0 if archive_bundle(directory)==0 and result["success"] else 1

if __name__=="__main__":
    raise SystemExit(main())
