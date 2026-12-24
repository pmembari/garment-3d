"""Explicit, single-profile Colab Python jobs using the existing OAuth wrapper."""

import re
import os
import json
import base64
import tarfile
import io
import subprocess
import threading
import time
import uuid
import copy
import sqlite3
from pathlib import Path


class Jobs:
    def __init__(self, base):
        self.base = base
        self.lock = threading.Lock()
        self.items = {}
        self.active = set()
        self.base.mkdir(parents=True, exist_ok=True)
        self.db = self.base / "jobs.sqlite3"
        with sqlite3.connect(self.db) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            for ident, payload in db.execute("SELECT id,payload FROM jobs"):
                job = json.loads(payload)
                if job["status"] not in (
                    "Completed",
                    "Failed",
                    "Interrupted",
                    "Remote status unavailable",
                ):
                    job["status"] = "Interrupted"
                    for stage in job.get("stages", []):
                        if stage["status"] == "Running":
                            stage.update(status="Unknown", ended=time.time())
                self.items[ident] = job
        for ident in self.items:
            self.persist(ident)

    def persist(self, ident):
        with sqlite3.connect(self.db) as db:
            db.execute(
                "INSERT OR REPLACE INTO jobs VALUES (?,?)",
                (ident, json.dumps(self.items[ident])),
            )

    def stage(self, ident, key, status):
        with self.lock:
            for stage in self.items[ident]["stages"]:
                if stage["id"] == key:
                    stage["status"] = status
                    stage["started" if status == "Running" else "ended"] = time.time()
                    break
            if status == "Running":
                self.items[ident]["log_stage"] = key
            self._append_locked(ident, f"[{key}] {status}\n", key)
            self.persist(ident)

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(list(self.items.values()))

    def launch(
        self,
        profile,
        email,
        source,
        gpu,
        provider="colab",
        directory=None,
        command=None,
        hours=2,
        username=None,
        dataset=None,
        setup=None,
        output=None,
    ):
        if (
            provider not in ("colab", "kaggle")
            or not isinstance(hours, (int, float))
            or not 0 < hours <= 12
        ):
            raise ValueError("Invalid provider or time limit.")
        managed = bool(dataset or setup or output)
        if managed and (provider != "colab" or not directory):
            raise ValueError("Data transfer and setup require a Colab project job.")
        if dataset:
            dataset = Path(dataset).expanduser().resolve()
            if not dataset.is_dir() or dataset in (Path.home(), Path("/")):
                raise ValueError("Choose a specific dataset directory.")
        if output:
            output = Path(output).expanduser().resolve()
            if output.exists() and not output.is_dir():
                raise ValueError("Output must be a directory.")
        if directory is not None:
            if not isinstance(directory, str) or not directory.strip():
                raise ValueError("Enter a project directory.")
            root = Path(directory).expanduser().resolve()
            if not root.is_dir() or root in (Path.home(), Path("/")):
                raise ValueError("Choose a specific existing project directory.")
            if not isinstance(command, str) or not command.strip():
                raise ValueError("Enter a shell command.")
            source = self.package(root, command, hours) if not managed else "pass"
        if provider == "kaggle" and not re.fullmatch(r"[a-zA-Z0-9_-]+", username or ""):
            raise ValueError("Reconnect Kaggle to establish its username first.")
        if (
            not isinstance(source, str)
            or not source.strip()
            or len(source) > 40_000_000
        ):
            raise ValueError("Provide Python code (maximum 40 MB).")
        if gpu not in (
            ("T4", "CPU") if provider == "colab" else ("T4", "CPU", "P100", "T4x2")
        ):
            raise ValueError("Unsupported accelerator.")
        compile(source, "<remote job>", "exec")
        with self.lock:
            if profile in self.active:
                raise ValueError("A job is already running for this profile.")
            ident = uuid.uuid4().hex
            self.active.add(profile)
            self.items[ident] = dict(
                id=ident,
                profile=profile,
                provider=provider,
                gpu=gpu,
                status="Queued",
                log="",
                created=time.time(),
                name=root.name if directory is not None else "Python job",
                hours=hours,
                stages=[
                    dict(
                        id=k,
                        label=v,
                        status="Pending",
                        depends_on=[steps[i - 1][0]] if i else [],
                    )
                    for steps in [
                        (
                            [
                                ("verify", "Verify account"),
                                ("cli", "Check CLI"),
                                ("provision", "Provision runtime"),
                                *(
                                    [
                                        ("upload", "Upload project and data"),
                                        ("setup", "Setup environment"),
                                    ]
                                    if managed
                                    else []
                                ),
                                ("execute", "Execute workload"),
                                *(
                                    [("download", "Download artifacts")]
                                    if managed
                                    else []
                                ),
                                ("cleanup", "Release runtime"),
                            ]
                            if provider == "colab"
                            else [
                                ("prepare", "Prepare submission"),
                                ("submit", "Submit notebook"),
                                ("execute", "Monitor remote execution"),
                            ]
                        )
                    ]
                    for i, (k, v) in enumerate(steps)
                ],
            )
            self.persist(ident)
        threading.Thread(
            target=self.execute,
            args=(
                ident,
                profile,
                email,
                source,
                gpu,
                provider,
                username,
                (root, command, dataset, setup, output) if managed else None,
            ),
            daemon=True,
        ).start()
        return ident

    def update(self, ident, **fields):
        with self.lock:
            self.items[ident].update(fields)
            self.persist(ident)

    def append(self, ident, line):
        with self.lock:
            key = self.items[ident].get("log_stage")
            if line.startswith(("[stdout]", "[stderr]", "[heartbeat]", "[exit]")):
                key = "execute"
            self._append_locked(ident, line, key)
            self.persist(ident)

    def _append_locked(self, ident, line, key):
        job = self.items[ident]
        job["log"] += line
        # Structured samples persist with the job, independent of ANSI output.
        for marker in ("MOUHER_METRICS ", "MOUHER_HEARTBEAT "):
            if marker not in line:
                continue
            try:
                packet = json.loads(line.split(marker, 1)[1].strip())
                if not isinstance(packet, dict):
                    continue
                if marker.startswith("MOUHER_METRICS"):
                    job["training_metrics"] = packet
                    history = job.setdefault("metric_history", [])
                    history.append(packet)
                    del history[:-300]
                else:
                    job["training_heartbeat"] = packet
                    if packet.get("stage") == "train":
                        job["last_train_heartbeat"] = packet
            except (ValueError, TypeError):
                pass
        if key:
            logs = job.setdefault("stage_logs", {})
            logs[key] = logs.get(key, "") + line

    def execute(
        self, ident, profile, email, source, gpu, provider, username, managed=None
    ):
        import tempfile

        prefix = [str(self.base / "bin/gpu-account"), profile, provider]
        try:
            if provider == "kaggle":
                self.kaggle(ident, prefix, source, gpu, username)
                return
            self.stage(ident, "verify", "Running")
            self.update(ident, status="Verifying account")
            r = subprocess.run(
                prefix + ["whoami"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=90,
            )
            m = re.search(r"^Email:\s*(\S+)", r.stdout, re.M)
            if r.returncode or not m or m[1].casefold() != email.casefold():
                raise RuntimeError("Account identity could not be verified.")
            self.stage(ident, "verify", "Completed")
            if managed:
                self.managed_colab(ident, prefix, gpu, *managed)
                return
            self.stage(ident, "cli", "Running")
            self.update(ident, status="Checking CLI")
            r = subprocess.run(
                prefix + ["run", "--help"], capture_output=True, text=True, timeout=30
            )
            if r.returncode:
                raise RuntimeError("Colab run command unavailable.")
            help_text = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout)
            if not re.search(r"--timeout\b", help_text):
                raise RuntimeError("Installed Colab CLI does not advertise --timeout.")
            args = ["--timeout", str(int(self.items[ident]["hours"] * 3600) + 60)]
            if gpu != "CPU":
                if not re.search(r"--gpu\b", help_text):
                    raise RuntimeError(
                        "Installed CLI does not advertise --gpu for run; no runtime launched."
                    )
                args += ["--gpu", gpu]
            with tempfile.TemporaryDirectory(prefix="mouher-job-") as tmp:
                script = Path(tmp) / "job.py"
                script.write_text(source)
                self.stage(ident, "cli", "Completed")
                self.stage(ident, "provision", "Running")
                self.update(ident, status="Running")
                with subprocess.Popen(
                    prefix + ["run", *args, str(script)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    env={**os.environ, "PYTHONUNBUFFERED": "1"},
                ) as proc:
                    for line in proc.stdout:
                        if "[colab] Session READY" in line:
                            self.stage(ident, "provision", "Completed")
                            self.stage(ident, "execute", "Running")
                        elif "[colab] Stopping session" in line:
                            self.stage(ident, "cleanup", "Running")
                        elif "[colab] Session terminated" in line:
                            self.stage(ident, "cleanup", "Completed")
                        self.append(ident, line)
                    rc = proc.wait()
                for job in self.snapshot():
                    if job["id"] == ident:
                        for node in job["stages"]:
                            if node["status"] == "Running":
                                self.stage(
                                    ident,
                                    node["id"],
                                    (
                                        ("Completed" if rc == 0 else "Failed")
                                        if node["id"] == "execute"
                                        else "Unknown"
                                    ),
                                )
                            elif node["status"] == "Pending":
                                self.stage(ident, node["id"], "Unknown")
                self.update(
                    ident, status="Completed" if rc == 0 else "Failed", exit_code=rc
                )
        except Exception as exc:
            self.append(ident, "\n" + str(exc) + "\n")
            for job in self.snapshot():
                if job["id"] == ident:
                    for node in job["stages"]:
                        if node["status"] == "Running":
                            self.stage(ident, node["id"], "Failed")
            self.update(ident, status="Failed")
        finally:
            with self.lock:
                self.active.discard(profile)
                self.items[ident]["ended"] = time.time()
                self.persist(ident)

    def managed_colab(self, ident, prefix, gpu, root, command, dataset, setup, output):
        from transfers import run_colab

        run_colab(self, ident, prefix, gpu, root, command, dataset, setup, output)

    @staticmethod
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

    def kaggle(self, ident, prefix, source, gpu, username):
        import tempfile

        self.stage(ident, "prepare", "Running")
        slug = "mouher-" + ident[:12]
        ref = username + "/" + slug
        with tempfile.TemporaryDirectory(prefix="mouher-kaggle-") as tmp:
            root = Path(tmp)
            (root / "job.py").write_text(source)
            (root / "kernel-metadata.json").write_text(
                json.dumps(
                    dict(
                        id=ref,
                        title=slug,
                        code_file="job.py",
                        language="python",
                        kernel_type="script",
                        is_private=True,
                        enable_gpu=gpu != "CPU",
                        enable_internet=False,
                        dataset_sources=[],
                        competition_sources=[],
                        kernel_sources=[],
                    )
                )
            )
            args = ["kernels", "push", "-p", tmp]
            if gpu != "CPU":
                help_result = subprocess.run(
                    prefix + ["kernels", "push", "--help"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if "--accelerator" not in help_result.stdout:
                    raise RuntimeError(
                        "Installed Kaggle CLI does not advertise accelerator selection."
                    )
                args += [
                    "--accelerator",
                    {
                        "T4": "NvidiaTeslaT4",
                        "T4x2": "NvidiaTeslaT4x2",
                        "P100": "NvidiaTeslaP100",
                    }[gpu],
                ]
            self.stage(ident, "prepare", "Completed")
            self.stage(ident, "submit", "Running")
            self.update(ident, status="Submitting", remote_ref=ref)
            r = subprocess.run(
                prefix + args, capture_output=True, text=True, timeout=180
            )
            self.append(ident, r.stdout + r.stderr)
            if r.returncode:
                raise RuntimeError("Kaggle submission failed.")
            self.stage(ident, "submit", "Completed")
            self.stage(ident, "execute", "Running")
            self.update(ident, status="Submitted")
            while True:
                time.sleep(20)
                r = subprocess.run(
                    prefix + ["kernels", "status", ref],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.append(ident, r.stdout + r.stderr)
                if r.returncode:
                    self.stage(ident, "execute", "Unknown")
                    self.update(ident, status="Remote status unavailable")
                    return
                match = re.search(
                    r"\b(complete|error|cancelled|canceled)\b", r.stdout, re.I
                )
                if match:
                    self.stage(
                        ident,
                        "execute",
                        "Completed" if match[1].lower() == "complete" else "Failed",
                    )
                    self.update(
                        ident,
                        status=(
                            "Completed" if match[1].lower() == "complete" else "Failed"
                        ),
                    )
                    return
