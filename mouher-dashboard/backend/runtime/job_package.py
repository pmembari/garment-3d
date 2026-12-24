"""Build the portable remote job bootstrap."""
import os
import io
import tarfile
import base64
from pathlib import Path

def package(root, command, hours):
    excluded = {
        ".git",
        ".venv",
        "venv",
        "env",
        ".cache",
        "__pycache__",
        "node_modules",
        ".ssh",
        ".aws",
        ".config",
        ".colab",
        ".kaggle",
        ".gnupg",
        ".idea",
    }
    buf = io.BytesIO()
    total = 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for folder, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [
                d
                for d in dirs
                if d not in excluded
                and not d.startswith(".")
                and not (Path(folder) / d).is_symlink()
            ]
            for name in files:
                p = Path(folder) / name
                if (
                    name.startswith(".")
                    or name.lower().endswith((".pem", ".key", ".p12", ".env"))
                    or any(
                        x in name.lower()
                        for x in (
                            "credential",
                            "secret",
                            "token",
                            "kaggle.json",
                            "id_rsa",
                        )
                    )
                    or p.is_symlink()
                    or not p.is_file()
                ):
                    continue
                total += p.stat().st_size
                if total > 25_000_000:
                    raise ValueError(
                        "Project exceeds 25 MB; stage large datasets separately."
                    )
                tar.add(p, arcname=str(p.relative_to(root)), recursive=False)
    payload = base64.b64encode(buf.getvalue()).decode("ascii")
    return (
        "import os, io, tarfile, base64, subprocess, tempfile\n"
        "root = tempfile.mkdtemp(prefix='mouher-project-')\n"
        "with tarfile.open(fileobj=io.BytesIO(base64.b64decode("
        + repr(payload)
        + ")), mode='r:gz') as t:\n"
        "    t.extractall(root, filter='data')\n"
        "print('Working directory:', root, flush=True)\n"
        "import threading, time, signal\n"
        "proc = subprocess.Popen(['bash', '-lc', "
        + repr(command)
        + "], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace', bufsize=1, start_new_session=True, env={**os.environ, 'PYTHONUNBUFFERED':'1'})\n"
        "lock = threading.Lock()\n"
        "def emit(kind, line):\n"
        "    with lock:\n"
        "        print('[' + kind + '] ' + line.rstrip('\\n'), flush=True)\n"
        "def drain(pipe, kind):\n"
        "    with pipe:\n"
        "        for line in pipe:\n"
        "            emit(kind, line)\n"
        "threads = [threading.Thread(target=drain, args=(pipe, kind), daemon=True) for pipe, kind in [(proc.stdout,'stdout'),(proc.stderr,'stderr')]]\n"
        "for thread in threads: thread.start()\n"
        "started = time.monotonic()\n"
        "deadline = started + " + repr(hours * 3600) + "\n"
        "try:\n"
        "    while proc.poll() is None:\n"
        "        if time.monotonic() >= deadline: raise subprocess.TimeoutExpired(proc.args, "
        + repr(hours * 3600)
        + ")\n"
        "        emit('heartbeat', 'Running: %.0fs' % (time.monotonic()-started))\n"
        "        try: proc.wait(timeout=min(5, max(0.01, deadline-time.monotonic())))\n"
        "        except subprocess.TimeoutExpired: pass\n"
        "finally:\n"
        "    if proc.poll() is None:\n"
        "        os.killpg(proc.pid, signal.SIGKILL)\n"
        "        proc.wait()\n"
        "    for thread in threads: thread.join(timeout=5)\n"
        "    emit('exit', str(proc.returncode))\n"
        "if proc.returncode: raise subprocess.CalledProcessError(proc.returncode, proc.args)\n"
    )
