# SPDX-License-Identifier: MIT
"""Stage pinned native D-Modem x2 upgrade exec profiles; never deploy automatically."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from configuration import load_config, project_path
from qualification import require

PIN="eca65efb557680bd723bb46d3124465fc7dd9d9b"
PROFILE="modemlab-x2upgrade"
QUERY=b'\r\n+X2UP: QUERIED,"0000000000000001",015,015\r\n'

def revision(repo, frozen=True):
    head=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
    dirty=subprocess.check_output(["git","-C",str(repo),"status","--porcelain","--untracked-files=no"],text=True).strip()
    require(not dirty and (not frozen or head==PIN),
            "D-Modem must have clean tracked sources" + (" at the frozen revision" if frozen else ""))
    return head

def safe_path(path):
    value=str(path)
    if not path.is_absolute() or not re.fullmatch(r"[A-Za-z0-9_./ -]+",value):
        raise ValueError("Use an absolute path without shell/config metacharacters")
    return shlex.quote(value)

def render(destination, implementation, extension, timeout, idle, python):
    if implementation not in ("python","go") or not re.fullmatch(r"[0-9]{2,15}",extension):
        raise ValueError("Invalid native host implementation or extension")
    if not all(math.isfinite(n) and 0<n<=3600 for n in (timeout,idle)):
        raise ValueError("Timeout and idle must be in (0, 3600] seconds")
    host=destination/("x2upgrade-host.py" if implementation=="python" else "x2upgrade-host")
    command=([safe_path(python),"-B",safe_path(host)] if implementation=="python" else [safe_path(host)])
    # No automatic feature change: query first, menu applies only on A.
    command+=["--timeout",str(timeout),"--idle",str(idle),"--log",safe_path(destination/"x2upgrade.log")]
    dmodem=f"[{PROFILE}]\nmode = exec\ninit = AT+X2UP=1\ncommand = exec {' '.join(command)}\n"
    dialplan=f"[{PROFILE}]\nexten => {extension},1,DModem({PROFILE})\n same => n,Hangup()\n"
    return dmodem,dialplan

def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def stage(repo,destination,implementation,extension,timeout,idle,*, operational=False,pbx="asterisk",ari_app="dmodem"):
    before=revision(repo, frozen=not operational)
    destination=destination.resolve()
    interpreter=Path(sys.executable).resolve()
    # Prefer a stable system interpreter rather than the lab's venv.
    system=shutil.which("python3")
    if system:
        interpreter=Path(system).resolve()
    profile,dialplan=render(destination,implementation,extension,timeout,idle,interpreter)
    destination.mkdir(mode=0o700,parents=False,exist_ok=False)
    if implementation=="python":
        host=destination/"x2upgrade-host.py"
        source=repo/"tools/x2upgrade-host.py"
        shutil.copyfile(source,host)
        host.chmod(0o600)
        require(hash_file(host)==hash_file(source),"Native Python copy differs")
        executable=[str(interpreter),"-B",str(host)]
    else:
        host=destination/"x2upgrade-host"
        go=shutil.which("go")
        require(go,"Go 1.22+ is required; no installation attempted")
        env=dict(os.environ,GOTOOLCHAIN="local",GOPROXY="off",GOSUMDB="off",GOFLAGS="",GOWORK="off")
        subprocess.run([go,"build","-trimpath","-o",str(host),"."],cwd=repo/"tools/x2upgrade-host",
                       env=env,check=True,timeout=180)
        host.chmod(0o700)
        executable=[str(host)]
    require(revision(repo, frozen=not operational)==before,"Upstream changed while staging")
    if operational and pbx == "ari":
        if not re.fullmatch(r"[A-Za-z0-9_-]+", ari_app):
            raise ValueError("Invalid ARI application name")
        dialplan=f"[{PROFILE}]\nexten => {extension},1,Stasis({ari_app},{PROFILE})\n same => n,Hangup()\n"
    if operational and pbx == "freeswitch":
        from xml.etree.ElementTree import Element, SubElement, tostring
        node=Element("profile", name=PROFILE)
        for key,value in (("mode","exec"),("init","AT+X2UP=1"),
                          ("command",profile.split("command = ",1)[1].strip())):
            SubElement(node,"param",name=key,value=value)
        ext=Element("extension",name=PROFILE)
        cond=SubElement(ext,"condition",field="destination_number",expression="^"+extension+"$")
        SubElement(cond,"action",application="dmodem",data=PROFILE)
        SubElement(cond,"action",application="hangup")
        files=(("profile.xml",tostring(node,encoding="unicode")+"\n"),
               ("dialplan.xml",tostring(ext,encoding="unicode")+"\n"))
    else:
        files=(("dmodem.conf",profile),("extensions.conf",dialplan))
    for name,content in files:
        path=destination/name
        path.write_text(content)
        path.chmod(0o600)
    if operational:
        meta={"revision":before,"implementation":implementation,"extension":extension,
              "profile":PROFILE,"pbx":pbx,"host_sha256":hash_file(host),
              "deployed":False,"source_unchanged":revision(repo,frozen=False)==before}
        (destination/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")
        require(meta["source_unchanged"],"Upstream changed while preparing host")
        print(json.dumps(meta,indent=2),flush=True)
        print("Prepared native query-first menu. Review and include the generated snippets in your PBX; grant its service user access to the private host directory and log. No call or feature write was performed.")
        return meta
    # A read-only fixture against the staged *real* executable, with no
    # DMODEM_CONTROL fd and a synthetic report, cannot change any modem.
    env={k:v for k,v in os.environ.items() if not k.startswith("DMODEM_")}
    env["DMODEM_CALLERID"]="modemlab-fixture"
    fixture_log=destination/"fixture.log"
    proc=subprocess.run([*executable,"--timeout","1","--idle","1","--log",str(fixture_log)],
                        input=QUERY,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,timeout=15)
    (destination/"fixture.stdout").write_bytes(proc.stdout)
    (destination/"fixture.stderr").write_bytes(proc.stderr)
    record=fixture_log.read_text() if fixture_log.is_file() else ""
    verified=(proc.returncode==0 and b"Serial number: 0000000000000001" in proc.stdout
              and b"Feature record: 015 before, 015 after" in proc.stdout
              and b"Goodbye." in proc.stdout and "QUERIED" in record
              and "features=015->015" in record and len(record.splitlines())==1)
    meta={"revision":before,"implementation":implementation,"extension":extension,
          "profile":PROFILE,"host_sha256":hash_file(host),"query_fixture_verified":verified,
          "deployed":False,"source_unchanged":revision(repo)==before}
    (destination/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")
    require(verified and meta["source_unchanged"],"Native staged query fixture failed; directory preserved")
    print(json.dumps(meta),flush=True)
    print("Staged only. Install the native app_dmodem or configure dmodem-ari separately; review paths, service permissions and an isolated dialplan context.")
    return meta

def selftest():
    dest=Path("/tmp/modemlab x2")
    py=Path("/usr/bin/python3")
    d,e=render(dest,"python","5553000",60,300,py)
    assert "init = AT+X2UP=1\n" in d and "AT+X2UP=2" not in d
    assert "mode = exec" in d and "exec /usr/bin/python3 -B '/tmp/modemlab x2/x2upgrade-host.py'" in d
    assert "exten => 5553000,1,DModem(modemlab-x2upgrade)" in e
    g,_=render(dest,"go","5553000",60,300,py)
    assert "exec '/tmp/modemlab x2/x2upgrade-host'" in g
    for path,impl,ext,t,i in ((Path("/tmp/a;b"),"python","55",60,300),
                             (Path("relative"),"python","55",60,300),
                             (dest,"python","_X.",60,300),(dest,"unknown","55",60,300),
                             (dest,"python","55",float("nan"),300),(dest,"go","55",60,0)):
        try:
            render(path,impl,ext,t,i,py)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid config accepted")
    print("x2 host render selftest passed")
    return True

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("selftest")
    for action in ("render","prepare"):
        p=sub.add_parser(action)
        p.add_argument("directory",type=Path)
        p.add_argument("--implementation",choices=("python","go"),default="python")
        p.add_argument("--extension",required=True)
        p.add_argument("--timeout",type=float,default=60)
        p.add_argument("--idle",type=float,default=300)
        if action=="prepare":
            p.add_argument("--pbx",choices=("ari","asterisk","freeswitch"),default="ari")
            p.add_argument("--ari-app",default="dmodem")
    args=parser.parse_args()
    if args.action=="selftest":
        return 0 if selftest() else 1
    config=load_config()
    repo=project_path(config["servers"]["dmodem"]["repository"])
    try:
        stage(repo,args.directory,args.implementation,args.extension,args.timeout,args.idle,
              operational=args.action=="prepare",pbx=getattr(args,"pbx","asterisk"),
              ari_app=getattr(args,"ari_app","dmodem"))
        return 0
    except Exception as exc:
        print(f"[ERROR] {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
