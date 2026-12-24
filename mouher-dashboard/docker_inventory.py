"""Read-only inventory of the configured local Docker daemon."""

import json
import subprocess
import time


def command(*args):
    r = subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        timeout=12,
        stdin=subprocess.DEVNULL,
    )
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:1000] or "Docker command failed")
    return r.stdout.strip()


def rows(*args):
    return [
        json.loads(line)
        for line in command(*args, "--format", "{{json .}}").splitlines()
        if line.strip()
    ]


def inventory():
    out = {"connected": False, "errors": {}, "checked_at": time.time()}
    try:
        context = command("context", "show")
        endpoint = json.loads(command("context", "inspect", context))[0]["Endpoints"][
            "docker"
        ]["Host"]
        import os

        endpoint = (
            os.environ.get("DOCKER_HOST", endpoint)
            if not os.environ.get("DOCKER_CONTEXT")
            else endpoint
        )
        if not endpoint.startswith("unix://"):
            raise RuntimeError("Only a local Unix-socket Docker daemon is supported")
        out.update(context=context, endpoint=endpoint)
        info = json.loads(command("info", "--format", "{{json .}}"))
        out.update(
            connected=True,
            version=info.get("ServerVersion"),
            root=info.get("DockerRootDir"),
            driver=info.get("Driver"),
        )
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as e:
        out["errors"]["daemon"] = str(e)
        return out
    for name, args in [
        ("images", ("image", "ls", "-a", "--no-trunc")),
        ("containers", ("container", "ls", "-a", "--no-trunc")),
        ("volumes", ("volume", "ls")),
        ("usage", ("system", "df")),
        ("cache", ("builder", "du")),
    ]:
        try:
            out[name] = rows(*args) if name != "cache" else command("buildx", "du")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
            out["errors"][name] = str(e)
    return out


def remove_resource(kind, ident):
    import re

    info = inventory()
    if not info["connected"]:
        raise RuntimeError("Local Docker daemon unavailable")
    if (
        kind == "image"
        and re.fullmatch(r"sha256:[0-9a-f]{64}", ident)
        and any(x.get("ID") == ident for x in info.get("images", []))
    ):
        args = ["image", "rm", ident]
    elif (
        kind == "volume"
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", ident)
        and any(x.get("Name") == ident for x in info.get("volumes", []))
    ):
        args = ["volume", "rm", ident]
    elif (
        kind == "container"
        and re.fullmatch(r"[0-9a-f]{64}", ident)
        and any(
            x.get("ID") == ident and x.get("State") in ("exited", "created", "dead")
            for x in info.get("containers", [])
        )
    ):
        args = ["container", "rm", ident]
    elif kind == "cache" and re.fullmatch(r"[a-z0-9]{20,64}", ident):
        # Only exact reclaimable records from the current builder; never broad prune.
        matches = [line.split() for line in info.get("cache", "").splitlines()]
        if not any(
            len(x) > 2 and x[0].rstrip("*") == ident and x[1] == "true" for x in matches
        ):
            raise ValueError("Cache record is not currently reclaimable")
        args = ["buildx", "prune", "--force", "--filter", "id=" + ident]
    else:
        raise ValueError("Resource not found or in use")
    p = subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[:2000] or "Docker removal failed")
    return p.stdout.strip()
