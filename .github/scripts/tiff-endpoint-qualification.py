"""Two independent TIFF endpoints, exact raster comparison across archives."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from importlib import import_module
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"runners/common"))
from fax_document import canonical
from fax_interop import tiff_write,tiff_read,D_PIN,BIN_PIN
from fax_runner import capture_ok
from ppp_sip import ports
from qualification import require
fixture=import_module("fax-document-qualification").fixture

def one(root,resolution,expected_count):
    root.mkdir()
    pages=[canonical(fixture(160+i*40,i+1))[0] for i in range(2)]
    source=root/"input.tif"
    tiff_write(source,pages,resolution)
    send,recv=ports()
    procs={}
    try:
        for role,local,peer in (("receive",recv,send),("send",send,recv)):
            directory=root/role
            directory.mkdir()
            cmd=[str(ROOT/"lab"),"fax","tiff-endpoint",role,*([str(source)] if role=="send" else []),
                 "--local-port",str(local),"--peer-port",str(peer),"--timeout","180","--resolution",resolution]
            if role=="receive":
                cmd+=["--expect-pages",str(expected_count)]
            with (directory/"console.log").open("wb") as log:
                procs[role]=subprocess.Popen(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                    env=dict(os.environ,MODEMLAB_ARTIFACT_DIR=str(directory)),start_new_session=True)
            if role=="receive":
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    require(procs[role].poll() is None,"Receiver startup failed")
                    if f"MODEMLAB_TIFF_ENDPOINT_READY receive {recv}" in (directory/"console.log").read_text(errors="replace"):
                        break
                    time.sleep(.1)
                else:
                    raise RuntimeError("Receiver not ready")
        deadline=time.monotonic()+205
        results={}
        for role,proc in procs.items():
            rc=proc.wait(timeout=max(1,deadline-time.monotonic()))
            archives=list((root/role).glob("fax-tiff-"+role+"-*.tgz"))
            require(len(archives)==1,"Missing endpoint archive")
            with tarfile.open(archives[0],"r:gz") as archive:
                prefix=archives[0].name[:-4]
                report=json.load(archive.extractfile(prefix+"/result.json"))
                require(report.get("kind")=="fax-tiff-endpoint" and report.get("role")==role
                    and report.get("isolated") and report.get("ready") and not report.get("forced") and not report.get("error")
                    and report.get("before")==report.get("after")
                    and report["before"]["dmodem"]["revision"]==D_PIN
                    and report["before"]["binmodem"]["revision"]==BIN_PIN
                    and capture_ok(report["capture"]) and rc in (0,1) and report["success"]==(rc==0)
                    and report["native"]["complete"],"Incomplete endpoint evidence")
                name="sent" if role=="send" else "received"
                if report.get(name):
                    with tempfile.TemporaryDirectory() as tmp:
                        path=Path(tmp)/"document.tif"
                        path.write_bytes(archive.extractfile(prefix+"/"+name+".tif").read())
                        require(tiff_read(path,resolution)==pages,"TIFF raster mismatch")
                results[role]=report
        if expected_count!=2:
            passed=results["send"]["success"] and not results["receive"]["success"] and (
                results["receive"].get("received") and len(results["receive"]["received"]["pages"])==2
                and results["receive"]["native"]["status"]["pages"]==2
                and results["receive"]["native"]["engine_rc"]==0
                and results["receive"]["returncode"]==0)
        else:
            passed=all(r["success"] for r in results.values())
        return {"status":"PASS" if passed else "QUALIFICATION_FAILED",
                "expected_pages":expected_count,"endpoints":{k:v["native"] for k,v in results.items()}}
    finally:
        for proc in procs.values():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid,signal.SIGKILL)
                    proc.wait()

def main():
    root=ROOT/"artifacts/tiff-endpoint-qualification"
    root.mkdir(parents=True,exist_ok=False)
    subprocess.run([str(ROOT/"lab"),"fax","tiff-endpoint","build"],cwd=ROOT,check=True)
    rows=[]
    for name,resolution,count in (("fine","fine",2),("standard","standard",2),("count-reject","fine",3)):
        try:
            row=one(root/name,resolution,count)
        except Exception as exc:
            row={"status":"INTEGRATION_OR_EVIDENCE_FAILURE","error":str(exc)}
        row["case"]=name
        rows.append(row)
        print(json.dumps(row),flush=True)
        (root/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
    return int(any(r["status"]=="INTEGRATION_OR_EVIDENCE_FAILURE" for r in rows))

if __name__=="__main__":
    raise SystemExit(main())
