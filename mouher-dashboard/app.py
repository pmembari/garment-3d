from backend import install

install()

import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file

BASE = Path.home() / ".colab/config"
app = Flask(__name__)
from jobs import Jobs

os.umask(0o077)
jobs = Jobs(BASE)
token = secrets.token_urlsafe(32)
lock = threading.RLock()
pool = ThreadPoolExecutor(4)
onboarding = {}
states = {}
events = []
busy = set()
auto = False
next_refresh = 0


def profiles():
    return json.loads((BASE / "accounts.json").read_text())["profiles"]


def log(p, msg):
    with lock:
        record = dict(time=time.strftime("%H:%M:%S"), profile=p, message=msg)
        events.append(record)
        del events[:-200]
        (BASE / "logs").mkdir(parents=True, exist_ok=True)
        with os.fdopen(
            os.open(
                BASE / "logs/dashboard.jsonl",
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            ),
            "a",
        ) as f:
            f.write(json.dumps(record) + "\n")


def run(p, v, args):
    r = subprocess.run(
        [str(BASE / "bin/gpu-account"), p, v, *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=90,
    )
    return r.returncode, r.stdout


def number(text, pattern):
    m = re.search(pattern, text, re.I | re.M)
    return float(m[1]) if m else None


def check(p, v, refresh=False):
    expected = profiles()[p]["email"]
    s = dict(
        status="Unverified",
        email=expected,
        actual="",
        sessions="Not checked",
        quota="—",
        id="—",
        gpu="—",
        remaining_hours=None,
        runtime_remaining="Unavailable",
        vram="Unavailable",
        utilization="Unavailable",
        oauth_expiry="—",
        checked_at=time.strftime("%H:%M:%S"),
        quota_detail="",
    )
    try:
        if v == "colab":
            rc, out = run(p, v, ["whoami"])
            m = re.search(r"^Email:\s*(\S+)", out, re.M)
            expiry = re.search(r"^Expires in:\s*(.+)$", out, re.M)
            if expiry:
                s["oauth_expiry"] = expiry[1]
            if rc == 0 and m:
                s["actual"] = m[1]
                s["status"] = (
                    "Verified"
                    if m[1].lower() == expected.lower()
                    else "Identity mismatch"
                )
            if s["status"] == "Verified":
                if refresh:
                    rc, _ = run(p, v, ["refresh"])
                    log(p, "Refresh succeeded" if rc == 0 else "Refresh failed")
                path = BASE / "logs" / f"{p}.identity.json"
                if path.exists():
                    d = json.loads(path.read_text())
                    if d.get("email", "").lower() == expected.lower():
                        s["id"] = d.get("google_id", "—")
                rc, out = run(p, v, ["usage"])
                m = re.search(r"Current balance:\s*([\d.]+)", out)
                s["quota"] = m[1] if rc == 0 and m else "—"
                balance = number(out, r"Current balance:\s*([\d.]+)")
                rate = number(out, r"Usage rate:\s*([\d.]+)")
                if balance is not None and rate is not None and rate > 0:
                    s["remaining_hours"] = round(balance / rate, 2)
                s["quota_detail"] = out.strip()[:2000]
                rc, out = run(p, v, ["sessions"])
                s["sessions"] = out.strip()[:4000] if rc == 0 else "Unavailable"
                if rc == 0:
                    models = re.findall(
                        r"\b(?:NVIDIA\s+)?(?:Tesla\s+)?(?:T4|L4|A100|H100|V100|P100|L40S|A10G)\b",
                        out,
                        re.I,
                    )
                    if models:
                        s["gpu"] = ", ".join(dict.fromkeys(models))
        else:
            s["status"] = "Identity unverified"
            rc, out = run(p, v, ["quota"])
            s["quota_detail"] = out.strip()[:2000] if rc == 0 else "Unavailable"
            s["quota"] = "Unavailable"
            if rc == 0:
                s["status"] = "Connected (email unverified)"
                fields = re.sub(r"\x1b\[[0-9;]*m", "", out).split()
                for i, field in enumerate(fields):
                    if field.upper() == "GPU" and len(fields) > i + 3:
                        try:
                            used, remaining, total = [
                                float(x.lower().removesuffix("h"))
                                for x in fields[i + 1 : i + 4]
                            ]
                        except ValueError:
                            continue
                        s["remaining_hours"] = remaining
                        s["quota"] = f"{remaining:.2f} / {total:.2f} h"
                        break
                if s["remaining_hours"] is None:
                    s["quota"] = "See quota details"
            else:
                s["status"] = "Authentication/API unavailable"
            rc, out = run(p, v, ["kernels", "list", "--mine"])
            s["sessions"] = (
                "Notebook history (not active sessions):\n" + out.strip()[:4000]
                if rc == 0
                else "Unavailable"
            )

        log(p, v + " check: " + s["status"])
    except Exception as e:
        log(p, "Check failed: " + type(e).__name__)
    finally:
        with lock:
            states[p + ":" + v] = s
            busy.discard(p + ":" + v)


def connect_kaggle(p):
    k = p + ":kaggle"
    try:
        onboarding[p] = {"phase": "authorizing"}
        log(p, "Opening official Kaggle authorization")
        r = subprocess.run(
            [str(BASE / "bin/gpu-account"), p, "kaggle", "auth", "login"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=600,
        )
        m = re.search(r"logged in as \[([\w.-]+)\]", r.stdout + "\n" + r.stderr, re.I)
        if r.returncode != 0:
            onboarding[p] = {"phase": "failed"}
            return
        onboarding[p] = {"phase": "checking", "username": m[1] if m else ""}
        check(p, "kaggle")
        ok = states.get(k, {}).get("status", "").startswith("Connected")
        onboarding[p] = {
            "phase": "done" if ok else "failed",
            "username": m[1] if m else "",
        }
    except Exception:
        onboarding[p] = {"phase": "failed"}
    finally:
        with lock:
            busy.discard(k)


def submit(p, v, refresh=False):
    k = p + ":" + v
    with lock:
        if k in busy:
            return
        busy.add(k)
    pool.submit(check, p, v, refresh)


@app.before_request
def guard():
    if request.host not in ("127.0.0.1:8765", "localhost:8765"):
        abort(403)
    if request.method == "POST" and request.headers.get("X-Control-Token") != token:
        abort(403)


@app.get("/")
def index():
    return render_template("index.html", token=token)


@app.get("/api/state")
def state():
    with lock:
        return jsonify(
            profiles=profiles(),
            states=states,
            events=events,
            busy=list(busy),
            auto=auto,
            next_refresh=next_refresh,
            onboarding=onboarding,
        )


maintenance = {"status": "Idle", "message": ""}
ROOT = Path(__file__).resolve().parent.parent

def running_revision():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short=12", "HEAD"], cwd=ROOT,
            text=True, timeout=3, stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"

BUILD_REVISION = running_revision()

@app.context_processor
def build_context():
    return {"build_revision": BUILD_REVISION}

@app.after_request
def prevent_stale_capture_assets(response):
    if request.path in ("/", "/capture") or (
        request.path.startswith("/static/") and request.path.endswith((".js", ".mjs", ".css"))
    ):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["X-Mouher-Revision"] = BUILD_REVISION
    return response

capture_tasks = {}


@app.get("/capture")
def capture_page():
    return render_template("capture.html", token=token)


capture_qa_lock = threading.Lock()
from dataset_storage import (
    records as dataset_records,
    record_path,
    paths_for,
    write_record,
    copy as dataset_copy,
    migrate as migrate_dataset,
    summary as dataset_summary,
    record_files,
)


def eco_path(session):
    if not isinstance(session, str) or not re.fullmatch(r"[a-f0-9-]{36}", session):
        raise ValueError("Invalid session")
    return Path.home() / "mouher/captures/eco" / session


# Direct execution and imports must share one application instance.
if __name__ == "__main__":
    sys.modules["app"] = sys.modules[__name__]

from dashboard_runtime import runtime_bundle, disk_preflight, RUNTIME_SETUP, runtime_build, RUNTIME_LOG, RUNTIME_STATE, load_runtime_build, persist_runtime_build, build_local_runtime, docker_inventory, docker_remove, storage_inventory, bundle_remove, runtimes_page, runtime_status, runtime_build_start
from dashboard_system import maintenance_task, maintenance_status, maintenance_start, health, directories
from dashboard_models import viewer, model_artifacts, models, model_frame, model_file, clean_state, clean_lock, clean_worker, clean_status, clean_start, job_list
from dashboard_capture_qa import annotation_regions, capture_subject_quality
from dashboard_capture_accept import eco_accept
from dashboard_capture_review import eco_review, eco_extract, eco_approve_review, eco_discard, eco_session, eco_manifest, capture_datasets
from dashboard_video import capture_files, capture_worker, capture_start, capture_status
from backend.routes.video_recording import register as register_video
register_video(app, eco_path)

@app.post("/api/jobs")
def job_launch():
    if maintenance["status"] in ("Running", "Restarting"):
        return jsonify(error="Maintenance in progress."), 409
    d = request.get_json() or {}
    p = d.get("profile")
    if p not in profiles() or d.get("provider") not in ("colab", "kaggle"):
        abort(400)
    try:
        if runtime_build["status"] == "Running":
            raise ValueError("Local runtime build is active")
        if "scripts/train_v9.py" in (d.get("command") or ""):
            if (
                d.get("setup") != RUNTIME_SETUP
                or d.get("provider") != "colab"
                or d.get("gpu") != "T4"
            ):
                raise ValueError("V9 requires the prebuilt Colab T4 runtime")
            runtime_bundle(False)
        ident = jobs.launch(
            p,
            profiles()[p]["email"],
            None,
            d.get("gpu"),
            provider=d["provider"],
            directory=d.get("directory"),
            command=d.get("command"),
            hours=d.get("hours", 2),
            username=onboarding.get(p, {}).get("username"),
            dataset=d.get("dataset"),
            setup=d.get("setup"),
            output=d.get("output"),
        )
    except (ValueError, SyntaxError, OSError) as e:
        return jsonify(error=str(e)), 400
    return jsonify(id=ident), 202


@app.post("/api/action")
def action():
    global auto, next_refresh
    if maintenance["status"] in ("Running", "Restarting"):
        return jsonify(error="Maintenance in progress."), 409
    d = request.get_json()
    p = d.get("profile")
    v = d.get("provider")
    a = d.get("action")
    if v not in ("colab", "kaggle") or p not in profiles():
        abort(400)
    if a == "connect" and v == "kaggle":
        with lock:
            if any(x.endswith(":kaggle") for x in busy):
                return jsonify(ok=False), 409
            busy.add(p + ":kaggle")
            onboarding[p] = {"phase": "authorizing"}
        pool.submit(connect_kaggle, p)
    elif a in ("check", "refresh"):
        submit(p, v, a == "refresh" and v == "colab")
    elif a == "auto":
        auto = bool(d.get("enabled"))
        next_refresh = time.time() + 2700 if auto else 0
    elif a == "all":
        for p in profiles():
            submit(p, v)
    else:
        abort(400)
    return jsonify(ok=True)


def worker():
    global next_refresh
    while True:
        time.sleep(2)
        if (
            auto
            and maintenance["status"] not in ("Running", "Restarting")
            and time.time() >= next_refresh
        ):
            next_refresh = time.time() + 2700
            for p in profiles():
                if states.get(p + ":colab", {}).get("status") == "Verified":
                    submit(p, "colab", True)


from studio import register as register_studio

register_studio(app, token)

if __name__ == "__main__":
    os.umask(0o077)
    threading.Thread(target=worker, daemon=True).start()
    app.run(host="127.0.0.1", port=8765, debug=False)
