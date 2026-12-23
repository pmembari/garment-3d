#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-$HOME/mouher/runtimes/v9-t4}"
mkdir -p "$DEST"
DEST="$(realpath "$DEST")"
FINGERPRINT="$(sha256sum runtime/Dockerfile.v9 scripts/setup_v8.sh scripts/setup_v9.sh | sha256sum | cut -d' ' -f1)"
export FINGERPRINT
if python3 - "$DEST" "$FINGERPRINT" <<'PY'
import hashlib,json,sys
from pathlib import Path
try:
    d=Path(sys.argv[1]); m=json.loads((d/"manifest.json").read_text())
    assert m["schema"]==1 and m["runtime"]=="v9-t4" and m["build_fingerprint"]==sys.argv[2]
    h=m["sha256"]; assert len(h)==64 and all(c in "0123456789abcdef" for c in h)
    p=d/(h+".tar.zst"); assert p.is_file() and not p.is_symlink() and p.stat().st_size==m["bytes"]
    with p.open("rb") as f: assert hashlib.file_digest(f,"sha256").hexdigest()==h
    print("CACHE HIT: verified existing runtime; skipping Docker and export",flush=True)
except (OSError,ValueError,KeyError,TypeError,AssertionError):sys.exit(1)
PY
then exit 0; fi
command -v docker >/dev/null || { echo "Install Docker Engine and enable local access first"; exit 1; }
docker info >/dev/null
python3 - "$DEST" <<'PY'
import os, shutil, subprocess, sys
from pathlib import Path
dest=Path(sys.argv[1])
root=Path(subprocess.check_output(["docker","info","--format","{{.DockerRootDir}}"],text=True).strip())
if not root.exists():raise SystemExit("Cannot inspect Docker storage locally; use a local Docker daemon")
g=1024**3
# Conservative initial estimates, not measured requirements. Account for shared filesystem.
same=os.stat(root).st_dev==os.stat(dest).st_dev
requirements=[(root,35 if same else 25)] if same else [(root,25),(dest,10)]
for path,minimum in requirements:
    free=shutil.disk_usage(path).free/g
    print(f"DISK PREFLIGHT {path}: {free:.1f} GiB free; estimated minimum {minimum} GiB",flush=True)
    if free<minimum:raise SystemExit("Insufficient build space; free space or move Docker storage first")
PY
CTX="$(mktemp -d)"
trap 'rm -rf "$CTX"' EXIT
mkdir "$CTX/scripts"
cp scripts/setup_v8.sh scripts/setup_v9.sh "$CTX/scripts/"
cp runtime/Dockerfile.v9 "$CTX/Dockerfile"
DOCKER_BUILDKIT=1 docker build --platform linux/amd64 --target export --progress plain -t mouher-v9-t4:local "$CTX"
TMP="$(mktemp "$DEST/.bundle.XXXXXX")"
trap 'rm -rf "$CTX"; rm -f "$TMP"' EXIT
docker run --rm --entrypoint bash mouher-v9-t4:local -o pipefail -c 'tar --exclude=.git --exclude=__pycache__ --exclude="*.pyc" --exclude=.pytest_cache --exclude=.ruff_cache -C /content -cf - mouher-python mouher-v9-segment mouher-v9-weights mouher-lhmpp mouher-lhmpp-env mouher-torch-cache mouher-model-path | zstd -T2 -8' > "$TMP"
test -s "$TMP"
echo "COMPRESSED RUNTIME BYTES $(stat -c %s "$TMP")"
docker image inspect mouher-v9-t4:local --format 'EXPORT IMAGE BYTES {{.Size}}'
HASH="$(sha256sum "$TMP" | cut -d' ' -f1)"
mv "$TMP" "$DEST/$HASH.tar.zst"
python3 - "$DEST" "$HASH" <<'PY'
import json,sys,time,os
from pathlib import Path
d=Path(sys.argv[1]); h=sys.argv[2]; p=d/(h+".tar.zst")
m={"schema":1,"runtime":"v9-t4","sha256":h,"bytes":p.stat().st_size,"built_at":time.time(),"gpu_smoke_test":False,"build_mode":"slim","build_fingerprint":os.environ["FINGERPRINT"],"torch_abis":["2.5.1+cu124","2.3.0+cu121"]}
tmp=d/"manifest.pending.json";tmp.write_text(json.dumps(m,indent=2));os.replace(tmp,d/"manifest.json")
print("LOCAL BUILD COMPLETE",p,flush=True)
PY
