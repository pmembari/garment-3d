#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-$HOME/mouher/runtimes/v9-t4}"
mkdir -p "$DEST"
DEST="$(realpath "$DEST")"
command -v docker >/dev/null || { echo "Install Docker Engine and enable local access first"; exit 1; }
docker info >/dev/null
CTX="$(mktemp -d)"
trap 'rm -rf "$CTX"' EXIT
mkdir "$CTX/scripts"
cp scripts/setup_v8.sh scripts/setup_v9.sh "$CTX/scripts/"
cp runtime/Dockerfile.v9 "$CTX/Dockerfile"
docker build --platform linux/amd64 --progress plain -t mouher-v9-t4:local "$CTX"
TMP="$(mktemp "$DEST/.bundle.XXXXXX")"
trap 'rm -rf "$CTX"; rm -f "$TMP"' EXIT
docker run --rm --entrypoint bash mouher-v9-t4:local -o pipefail -c 'tar --exclude=.git --exclude=__pycache__ -C /content -cf - mouher-python mouher-v9-segment mouher-v9-weights mouher-lhmpp mouher-lhmpp-env mouher-torch-cache mouher-model-path | zstd -T2 -3' > "$TMP"
test -s "$TMP"
HASH="$(sha256sum "$TMP" | cut -d' ' -f1)"
mv "$TMP" "$DEST/$HASH.tar.zst"
python3 - "$DEST" "$HASH" <<'PY'
import json,sys,time,os
from pathlib import Path
d=Path(sys.argv[1]); h=sys.argv[2]; p=d/(h+".tar.zst")
m={"schema":1,"runtime":"v9-t4","sha256":h,"bytes":p.stat().st_size,"built_at":time.time(),"gpu_smoke_test":False}
tmp=d/"manifest.pending.json";tmp.write_text(json.dumps(m,indent=2));os.replace(tmp,d/"manifest.json")
print("LOCAL BUILD COMPLETE",p,flush=True)
PY
