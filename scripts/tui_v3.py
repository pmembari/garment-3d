"""Streaming V3 terminal logger, without screen clearing or hidden output."""
import datetime
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time

def main():
    repo = pathlib.Path(__file__).resolve().parents[1]
    root = pathlib.Path("/content/drive/MyDrive/3Ds")
    if not root.is_dir():
        raise SystemExit("Mount Google Drive first")
    folder = root / os.environ.get("MOUHER_LOG_PRODUCT", os.environ.get("V3_PRODUCT", "mouher-shirt-001-test-v3")) / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("stream_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".log")
    lock = threading.Lock()
    stop = threading.Event()
    started = time.monotonic()
    stage = "setup"
    live = {}
    tty = sys.stdout.isatty()
    def clear_live():
        if tty:
            sys.stdout.write("\\r\\x1b[2K".replace("\\r", "\r").replace("\\x1b", "\x1b"))
            sys.stdout.flush()
    def draw_live():
        if tty:
            import shutil
            width = shutil.get_terminal_size((120, 24)).columns
            sys.stdout.write("\r\x1b[2K" + " | ".join(live.values())[:max(1,width-1)])
            sys.stdout.flush()
    counters = {}
    with path.open("a", buffering=1) as log:
        def emit(channel, message):
            with lock:
                line = f"[{datetime.datetime.now():%H:%M:%S}] [{channel}] {message}"
                if channel in ("PROGRESS", "RESOURCE"):
                    live[channel] = message
                    # A true TTY redraws one ephemeral line in place. Colab
                    # notebook subprocess output is not a TTY, so print a
                    # readable live update, but NEVER write it to the log.
                    if tty:
                        draw_live()
                    else:
                        print(line, flush=True)
                    return
                clear_live()
                if "HEARTBEAT" not in message and not re.search(r"\d+\s*\(\s*\d+(?:\.\d+)?\s*%\s*\)", message):
                    log.write(line + "\n")
                print(line, file=sys.stderr if channel == "STDERR" else sys.stdout, flush=True)
                draw_live()
        emit("INFO", f"Full log: {path}")
        script = os.environ.get("MOUHER_RUNNER_SCRIPT", "scripts/train_v3.sh")
        proc = subprocess.Popen(["bash", script], cwd=repo,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            errors="replace", bufsize=1, start_new_session=True,
            env={**os.environ, "PYTHONUNBUFFERED":"1", "NO_COLOR":"1"})
        def reader(stream, channel):
            nonlocal stage
            for raw in stream:
                line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw).rstrip()
                if not line:
                    continue
                emit(channel, line)
                if line.startswith(("RUNTIME:", "V4 RUNTIME:", "V4 FRAMES:", "CHECKPOINTS:", "COMMAND:", "WAITING FOR", "V3 SUCCESS:", "V4 SUCCESS:", "GEOMETRY_GATE_FAILED:", "[SKIP]")):
                    stage = line[:150]
                match = re.search(r"(FACE QA|V3 foreground|V4 SAM2 NEW-ONLY|V4 QUALITY|V4 EXPORT|V4 COLMAP STAGING)\s+(\d+)/(\d+)", line)
                if match:
                    name, done, total = match.group(1), int(match.group(2)), int(match.group(3))
                else:
                    match = re.search(r"(\d+)\s*\(\s*(\d+(?:\.\d+)?)\s*%\s*\)", line)
                    if not match:
                        continue
                    name, done, total = "Training", int(match.group(1)), 7000
                if total <= 0 or not 0 <= done <= total:
                    continue
                with lock:
                    first, initial = counters.setdefault(name, (time.monotonic(), done))
                rate = (done-initial)/max(time.monotonic()-first, 0.001)
                eta = f"{(total-done)/rate:.0f}s" if rate > 0 else "unknown"
                n = int(30*done/total)
                emit("PROGRESS", f"{name} [{'#'*n}{'-'*(30-n)}] {done}/{total} {100*done/total:.1f}% | ETA {eta}")
        def monitor():
            while not stop.is_set():
                try:
                    gpu = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
                    gpu_text = "; ".join(gpu.stdout.strip().splitlines()) if gpu.returncode == 0 else "unavailable"
                except (OSError, subprocess.TimeoutExpired):
                    gpu_text = "unavailable"
                try:
                    mem = dict((line.split(":")[0], line.split(":")[1].strip()) for line in pathlib.Path("/proc/meminfo").read_text().splitlines() if ":" in line)
                    ram = (int(mem["MemTotal"].split()[0])-int(mem["MemAvailable"].split()[0]))/1048576
                    ram_text = f"{ram:.2f} GiB used"
                except (OSError, KeyError, ValueError):
                    ram_text = "unavailable"
                emit("RESOURCE", f"Elapsed {time.monotonic()-started:.0f}s | GPU %, VRAM used/total MiB, temp C: {gpu_text} | RAM {ram_text} | {stage}")
                stop.wait(15)
        readers = [threading.Thread(target=reader,args=(proc.stdout,"STDOUT")), threading.Thread(target=reader,args=(proc.stderr,"STDERR"))]
        heartbeat = threading.Thread(target=monitor)
        for t in readers+[heartbeat]:
            t.start()
        try:
            proc.wait()
        except KeyboardInterrupt:
            os.killpg(proc.pid, signal.SIGINT)
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        finally:
            stop.set()
            for t in readers+[heartbeat]:
                t.join()
        with lock:
            live.clear()
            clear_live()
        emit("INFO", f"Exit code {proc.returncode} | elapsed {time.monotonic()-started:.1f}s")
        return proc.returncode

if __name__ == "__main__":
    sys.exit(main())
