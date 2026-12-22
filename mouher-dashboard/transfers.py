"""Explicit Colab lifecycle with file transfers independent of notebook output."""
import os
import subprocess
import tarfile
import tempfile
import hashlib
import json
from pathlib import Path

def archive(root, target):
    with tarfile.open(target, "w:gz") as tar:
        for folder, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {"env","venv","node_modules","__pycache__"} and not (Path(folder)/d).is_symlink()]
            for name in files:
                p = Path(folder)/name
                if name.startswith(".") or p.is_symlink() or not p.is_file() or name.lower().endswith((".pem",".key",".p12",".env")) or any(x in name.lower() for x in ("credential","secret","token","kaggle.json","id_rsa")):
                    continue
                tar.add(p, arcname=str(p.relative_to(root)), recursive=False)

def run_colab(jobs, ident, prefix, gpu, root, command, dataset, setup, output):
    session = "mouher-" + ident[:12]
    remote = "/content/mouher-job"
    hours = next(j["hours"] for j in jobs.snapshot() if j["id"] == ident)
    def call(args, timeout=300):
        jobs.append(ident, "[cli] " + args[0] + "\n")
        with tempfile.TemporaryFile() as log:
            # Use a pipe for live logs; a timer bounds even silent CLI calls.
            import threading
            with subprocess.Popen(prefix+args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1) as proc:
                timer = threading.Timer(timeout, proc.kill)
                timer.start()
                try:
                    for line in proc.stdout:
                        jobs.append(ident,line)
                    rc = proc.wait()
                finally:
                    timer.cancel()
                if rc:
                    raise RuntimeError(f"Colab {args[0]} failed ({rc})")
    def ssh(cmd, timeout=300):
        call(["ssh","-s",session,"--",cmd],timeout)
    def stage(key, fn):
        jobs.stage(ident,key,"Running")
        try:
            fn()
        except Exception:
            jobs.stage(ident,key,"Failed")
            raise
        jobs.stage(ident,key,"Completed")
    jobs.update(ident,status="Running",remote_ref=session)
    attempted = False
    with tempfile.TemporaryDirectory(prefix="mouher-transfer-") as tmp:
        tmp = Path(tmp)
        def prepare():
            for cmd in ("new","upload","download","ssh","stop"):
                call([cmd,"--help"],30)
            archive(root,tmp/"project.tar.gz")
            if dataset:
                archive(dataset,tmp/"data.tar.gz")
        stage("cli",prepare)
        try:
            attempted = True
            stage("provision",lambda:call(["new","-s",session]+([] if gpu=="CPU" else ["--gpu",gpu]),300))
            def upload():
                ssh(f"mkdir -p {remote}/project {remote}/data {remote}/output")
                for name in ("project","data"):
                    p=tmp/(name+".tar.gz")
                    if p.exists():
                        call(["upload","-s",session,str(p),f"{remote}/{p.name}"],1800)
                        ssh(f"tar -xzf {remote}/{p.name} -C {remote}/{name}")
            stage("upload",upload)
            def shell(cmd):
                import shlex
                ssh("cd "+remote+"/project && export MOUHER_DATA="+remote+"/data MOUHER_OUTPUT="+remote+"/output PYTHONUNBUFFERED=1 && timeout "+str(int(hours*3600))+" bash -lc "+shlex.quote(cmd),int(hours*3600)+60)
            if setup:
                stage("setup",lambda:shell(setup))
            else:
                jobs.stage(ident,"setup","Completed")
            stage("execute",lambda:shell(command))
            def download():
                if not output:
                    return
                ssh(f"tar -czf {remote}/output.tar.gz -C {remote}/output .")
                p=tmp/"output.tar.gz"
                call(["download","-s",session,f"{remote}/output.tar.gz",str(p)],1800)
                output.mkdir(parents=True,exist_ok=True)
                dest=output/ident
                dest.mkdir(mode=0o700)
                with tarfile.open(p,"r:gz") as tar:
                    members=tar.getmembers()
                    if not any(m.isfile() and m.size>0 for m in members):
                        raise RuntimeError("No nonempty output artifacts")
                    if any(not (m.isfile() or m.isdir()) for m in members):
                        raise RuntimeError("Unsupported artifact type")
                    tar.extractall(dest,filter="data")
                artifacts=[]
                for f in dest.rglob("*"):
                    if f.is_file():
                        with f.open("rb") as stream:
                            digest=hashlib.file_digest(stream,"sha256").hexdigest()
                        artifacts.append(dict(path=str(f),bytes=f.stat().st_size,sha256=digest))
                jobs.update(ident,artifacts=artifacts,output_directory=str(dest))
                jobs.append(ident,"Artifacts saved: "+str(dest)+"\n")
            stage("download",download)
        finally:
            if attempted:
                stage("cleanup",lambda:call(["stop","-s",session],120))
    jobs.update(ident,status="Completed",exit_code=0)
