"""Run V3 with a live terminal dashboard; plain output when redirected."""
import collections
import datetime
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

def main():
    repo = pathlib.Path(__file__).resolve().parents[1]
    product = os.environ.get("V3_PRODUCT", "mouher-shirt-001-test-v3")
    root = pathlib.Path("/content/drive/MyDrive/3Ds")
    if not root.is_dir():
        raise SystemExit("Mount Google Drive in Colab first.")
    folder = root / product / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("tui_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".log")
    tty = sys.stdout.isatty()
    recent = collections.deque(maxlen=12)
    lock = threading.Lock()
    stage = "Environment setup"
    progress = "Waiting for measured progress"
    start = time.monotonic()
    stage_start = start
    print("Full log:", path, flush=True)
    proc = subprocess.Popen(["bash", "scripts/train_v3.sh"], cwd=repo,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        errors="replace", bufsize=1, start_new_session=True,
        env={**os.environ, "PYTHONUNBUFFERED":"1", "NO_COLOR":"1"})
    def reader():
        nonlocal stage, progress, stage_start
        with path.open("a", buffering=1) as log:
            for raw in proc.stdout:
                line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw).strip()
                if not line:
                    continue
                stamped = datetime.datetime.now().strftime("[%H:%M:%S] ") + line
                log.write(stamped + "\n")
                with lock:
                    recent.append(stamped)
                    if re.match(r"\[V3 [1-4]/4\]", line):
                        stage = line
                        stage_start = time.monotonic()
                        progress = "Waiting for measured progress"
                    if "HEARTBEAT" in line or re.search(r"\d+/\d+", line) and not line.startswith("[V3"):
                        progress = line
                if not tty:
                    print(stamped, flush=True)
    thread = threading.Thread(target=reader)
    thread.start()
    try:
        while proc.poll() is None:
            if tty:
                width, height = shutil.get_terminal_size((100, 24))
                with lock:
                    lines = ["MOUHER V3 | LIVE PIPELINE", stage,
                        f"Total: {time.monotonic()-start:.0f}s | Stage: {time.monotonic()-stage_start:.0f}s",
                        progress, "Log: " + str(path), "-"*min(width,100),
                        *list(recent)[-max(1,height-8):]]
                print("\x1b[2J\x1b[H" + "\n".join(x[:max(1,width-1)] for x in lines), flush=True)
            time.sleep(1)
    except KeyboardInterrupt:
        os.killpg(proc.pid, signal.SIGINT)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait()
    finally:
        thread.join()
    print(f"Exit code: {proc.returncode} | Full log: {path}", flush=True)
    return proc.returncode

if __name__ == "__main__":
    sys.exit(main())
