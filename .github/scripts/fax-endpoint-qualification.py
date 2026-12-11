"""Exercise standalone fax endpoints as separate CLI processes and archives."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import time
from importlib import import_module

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from fax_document import canonical
from fax_runner import PIN,capture_ok
from ppp_sip import ports
from qualification import require
fixture=import_module("fax-document-qualification").fixture


def read_result(directory,role,profile,rc,local,peer):
    archives=list(directory.glob("fax-"+role+"-*.tgz"))
    require(len(archives)==1,"Missing independent archive: "+role)
    with tarfile.open(archives[0],"r:gz") as archive:
        prefix=archives[0].name[:-4]
        report=json.load(archive.extractfile(prefix+"/result.json"))
        require(report.get("kind")=="fax-endpoint" and report.get("role")==role
            and report.get("profile")==profile and report.get("ready")
            and report.get("local_port")==local and report.get("peer_port")==peer
            and report.get("isolated") is True and not report.get("error") and not report.get("forced")
            and report.get("before")==report.get("after") and report["before"]["revision"]==PIN
            and capture_ok(report["capture"]) and rc in (0,1) and report["success"]==(rc==0)
            and report["native"]["complete"] and report["remote_raster_verified"] is False,
            "Incomplete endpoint evidence: "+role)
        name="sent" if role=="send" else "received"
        files=sorted(m for m in archive.getnames() if m.startswith(prefix+"/"+name+"-") and m.endswith(".pbm"))
        pages=[archive.extractfile(m).read() for m in files]
        return report,pages


def one(directory,profile):
    directory.mkdir()
    send,recv=ports()
    inputs=[]
    for n in range(2):
        path=directory/f"input-{n+1}.pbm"
        path.write_bytes(fixture(160+n*40,n+1))
        inputs.append(path)
    expected=[canonical(p.read_bytes())[0] for p in inputs]
    procs={}
    try:
        for role,local,peer in (("receive",recv,send),("send",send,recv)):
            own=directory/role
            own.mkdir()
            cmd=[str(ROOT/"lab"),"fax",role,*([str(p) for p in inputs] if role=="send" else []),
                "--local-port",str(local),"--peer-port",str(peer),"--profile",profile,
                "--timeout","180"]
            cmd+=["--resolution","fine"] if role=="send" else ["--expect-pages","2"]
            with (own/"console.log").open("wb") as log:
                procs[role]=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                    env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(own)),start_new_session=True)
            if role=="receive":
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    require(procs[role].poll() is None,"Receiver exited before caller launch")
                    if f"MODEMLAB_ENDPOINT_READY receive {recv}" in (own/"console.log").read_text(errors="replace"):
                        break
                    time.sleep(.1)
                else:
                    raise RuntimeError("Receiver readiness timeout")
        deadline=time.monotonic()+205
        for proc in procs.values():
            proc.wait(timeout=max(1,deadline-time.monotonic()))
        sr,sent=read_result(directory/"send","send",profile,procs["send"].returncode,send,recv)
        rr,received=read_result(directory/"receive","receive",profile,procs["receive"].returncode,recv,send)
        require(sent==expected,"Sender archive input mismatch")
        matched=received==expected
        if sr["success"] and rr["success"]:
            require(matched and rr["native"]["resolution"]=="fine","Independent raster/resolution mismatch")
        return {"status":"PASS" if sr["success"] and rr["success"] and matched else "QUALIFICATION_FAILED",
                "sender":sr["native"],"receiver":rr["native"],"pages_match":matched}
    finally:
        for proc in procs.values():
            if proc.poll() is None:
                # Let the CLI's SIGTERM handler archive and stop its child.
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid,signal.SIGKILL)
                    proc.wait()


def main():
    root=ROOT/"artifacts/fax-endpoint-qualification"
    root.mkdir(parents=True,exist_ok=False)
    rows=[]
    for profile in ("audio","t38"):
        try:
            row=one(root/profile,profile)
        except Exception as exc:
            row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc)}
        row["profile"]=profile
        rows.append(row)
        print(json.dumps(row),flush=True)
        (root/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    return int(any(r["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for r in rows))


if __name__=="__main__":
    raise SystemExit(main())
