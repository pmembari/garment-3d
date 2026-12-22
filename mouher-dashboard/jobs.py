"""Explicit, single-profile Colab Python jobs using the existing OAuth wrapper."""
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

class Jobs:
    def __init__(self, base):
        self.base = base
        self.lock = threading.Lock()
        self.items = {}
        self.active = set()

    def snapshot(self):
        with self.lock:
            return [dict(j) for j in self.items.values()]

    def launch(self, profile, email, source, gpu):
        if not isinstance(source, str) or not source.strip() or len(source) > 200000:
            raise ValueError("Provide Python code (maximum 200 KB).")
        if gpu not in ("T4", "CPU"):
            raise ValueError("Unsupported accelerator.")
        compile(source, "<remote job>", "exec")
        with self.lock:
            if profile in self.active:
                raise ValueError("A job is already running for this profile.")
            ident = uuid.uuid4().hex
            self.active.add(profile)
            self.items[ident] = dict(id=ident, profile=profile, gpu=gpu, status="Queued", log="", created=time.time())
        threading.Thread(target=self.execute, args=(ident, profile, email, source, gpu), daemon=True).start()
        return ident

    def update(self, ident, **fields):
        with self.lock:
            self.items[ident].update(fields)

    def append(self, ident, line):
        with self.lock:
            self.items[ident]["log"] = (self.items[ident]["log"] + line)[-60000:]

    def execute(self, ident, profile, email, source, gpu):
        import tempfile
        prefix = [str(self.base / "bin/gpu-account"), profile, "colab"]
        try:
            self.update(ident, status="Verifying account")
            r = subprocess.run(prefix + ["whoami"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
            m = re.search(r"^Email:\s*(\S+)", r.stdout, re.M)
            if r.returncode or not m or m[1].casefold() != email.casefold():
                raise RuntimeError("Account identity could not be verified.")
            self.update(ident, status="Checking CLI")
            r = subprocess.run(prefix + ["run", "--help"], capture_output=True, text=True, timeout=30)
            if r.returncode:
                raise RuntimeError("Colab run command unavailable.")
            help_text = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout)
            args = []
            if gpu != "CPU":
                if not re.search(r"--gpu\b", help_text):
                    raise RuntimeError("Installed CLI does not advertise --gpu for run; no runtime launched.")
                args += ["--gpu", gpu]
            with tempfile.TemporaryDirectory(prefix="mouher-job-") as tmp:
                script = Path(tmp) / "job.py"
                script.write_text(source)
                self.update(ident, status="Running")
                with subprocess.Popen(prefix + ["run", *args, str(script)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1) as proc:
                    for line in proc.stdout:
                        self.append(ident, line)
                    rc = proc.wait()
                self.update(ident, status="Completed" if rc == 0 else "Failed", exit_code=rc)
        except Exception as exc:
            self.append(ident, "\n" + str(exc) + "\n")
            self.update(ident, status="Failed")
        finally:
            with self.lock:
                self.active.discard(profile)
