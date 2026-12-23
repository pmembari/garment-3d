"""Read-only inventory of the configured local Docker daemon."""
import json
import subprocess
import time

def command(*args):
    r=subprocess.run(["docker",*args],capture_output=True,text=True,timeout=12,stdin=subprocess.DEVNULL)
    if r.returncode:raise RuntimeError(r.stderr.strip()[:1000] or "Docker command failed")
    return r.stdout.strip()

def rows(*args):
    return [json.loads(line) for line in command(*args,"--format","{{json .}}").splitlines() if line.strip()]

def inventory():
    out={"connected":False,"errors":{},"checked_at":time.time()}
    try:
        context=command("context","show")
        endpoint=json.loads(command("context","inspect",context))[0]["Endpoints"]["docker"]["Host"]
        import os
        endpoint=os.environ.get("DOCKER_HOST",endpoint) if not os.environ.get("DOCKER_CONTEXT") else endpoint
        if not endpoint.startswith("unix://"):raise RuntimeError("Only a local Unix-socket Docker daemon is supported")
        out.update(context=context,endpoint=endpoint)
        info=json.loads(command("info","--format","{{json .}}"))
        out.update(connected=True,version=info.get("ServerVersion"),root=info.get("DockerRootDir"),driver=info.get("Driver"))
    except (OSError,ValueError,KeyError,IndexError,RuntimeError,subprocess.SubprocessError) as e:
        out["errors"]["daemon"]=str(e)
        return out
    for name,args in [("images",("image","ls","-a","--no-trunc")),("containers",("container","ls","-a","--no-trunc")),("volumes",("volume","ls")),("usage",("system","df")),("cache",("builder","du"))]:
        try:
            out[name]=rows(*args) if name!="cache" else command("buildx","du")
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:out["errors"][name]=str(e)
    return out
