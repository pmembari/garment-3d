# Mouher 3D — Standalone Colab research tool

A **reproducible, Drive-backed experimental** pipeline for a rotating person wearing Mouher garments. This package is independent from Medusa and the website; its only inputs are a product video and configuration. It does **not** claim photorealistic 3D success without validated camera geometry.

## Launch

Open **[colab/Mouher_3D.ipynb](colab/Mouher_3D.ipynb)** in Google Colab with a GPU runtime. The bootstrap cell clones this standalone public repository directly. No GitHub PAT is needed. After cloning, install the third-party SAM 2 package in a path outside \`/content/sam2\`.

Inputs and outputs are persisted under:

\`\`\`text
MyDrive/3Ds/mouher-shirt-001/
├── 00_source/input.mp4
├── 01_frames/
├── 02_detection/
├── 03_masks/
├── 04_selection/{scores.csv,selected.json}
├── 05_export/{input,masks,transparent}/
├── 06_geometry/{sparse/0,validation.json,approval.json}
├── 07_training/
├── 08_evaluation/
├── 09_web_export/
├── previews/
└── checkpoints/{frames.json,sam2.1_hiera_small.pt,mouher3d/*.json}
\`\`\`

The previous \`checkpoints/frames.json\` is never overwritten by the new engine. The new engine writes into \`checkpoints/mouher3d/\`, and can reuse existing frame images by checking file integrity. Masks use the original \`000001.png\` names; COLMAP masks are exported as \`000001.jpg.png\` per its mask convention.

## CLI (after Drive mount and runtime setup)

\`\`\`bash
cd /content/garment-3d
python -m mouher3d.cli frames --run-mode auto
python -m mouher3d.cli masks --run-mode ask
python -m mouher3d.cli select --run-mode auto
python -m mouher3d.cli geometry --run-mode ask
python -m mouher3d.cli status
\`\`\`

Run \`python -m mouher3d.cli train\` **only** after geometry validation and explicit approval. Use notebook controls for stage execution; do not make a blanket Run All bypass human review.

### Resume semantics

- \`auto\`: skip a stage only when its key matches and its expected files pass validation.
- \`ask\`: prompt to skip/rerun **completed** stages and run/quit incomplete stages.
- \`force\`: recompute. Existing trusted files remain until replacements are ready.
- SAM 2 tracks within independent chunks, so GPU hidden state is **not** resumed exactly. Review each chunk preview and boundaries.
- Geometry must meet numeric thresholds and have manual \`approval.json\` bound to the exact geometry fingerprint. A new reconstruction invalidates approval automatically.
- Training uses Nerfstudio and writes logs/checkpoints to Drive. **True training resume and web export still require runtime-specific verification; do not treat them as proven**.

### Important limitations

- Frame selection uses **temporal coverage**, not proven 360-degree angle coverage.
- COLMAP assumes a rigid scene; segmentation alone does not remove clothing/body deformation.
- Geometry threshold metrics are checks, **not** proof of garment accuracy.
- Re-run Colab dependency installation after a VM reset.
- Review licensing: the original INRIA 3DGS repository is not an approved commercial default. Review terms for SAM 2 weights, Ultralytics YOLO weights (AGPL/enterprise), Nerfstudio, and other dependencies before commercial deployment.
- No original videos, model weights, secrets, or Drive images should be committed to this repository.

## Tests

\`python -m unittest discover -s tests -v\`

The tests cover checkpoint validation, rerun decisions, and safe state writes. GPU integration needs a live Colab runtime and remains unverified.


## Resume approved V2 training with long-running process telemetry

Open the **last single-cell section** of `colab/Mouher_3D.ipynb` on your existing T4 runtime. Do not rerun preprocessing. It requires the already-approved `MyDrive/3Ds/mouher-shirt-001-test-v2/07_training/dataset` from the successful 80/80 COLMAP reconstruction.

```bash
python -u -m mouher3d.training --product mouher-shirt-001-test-v2 --iterations 7000 --max-jobs 3 --heartbeat 15 --export
```

The command writes `logs/training_<UTC timestamp>/training.log`, `events.jsonl`, and atomic `status.json` on Google Drive. Every 15 seconds, it reports elapsed time, last *observed* compiler/training progress, GPU utilization/VRAM, available system RAM, and an ETA **only when a usable progress rate exists**. `nvidia-smi` may show an idle GPU while CUDA extensions compile on CPU. Missing iteration counters are reported as unknown rather than inventing a percentage.

### Local SSD input cache

The approved training dataset is staged once per Colab runtime from `07_training/dataset` on Drive to `/content/mouher-training-cache/<product>/dataset`. Training reads images and COLMAP data locally instead of over Drive FUSE. Subsequent runs reuse this local cache when the Drive source signatures match. **Drive is the authoritative source**; the cache can disappear on runtime reset. Checkpoints, logs and final export are written to Drive throughout the run. Only input reads are moved to local SSD, so slow checkpoint writes may remain.

### Resume behavior

The runner scans `07_training/runs` for the latest nonempty `step-*.ckpt` and passes its parent to Nerfstudio `--load-dir`. It never reruns COLMAP, detection, segmentation or selection. Saving every 500 steps means work after the latest checkpoint can be lost when interrupted. Do not stop a run during a checkpoint write. If compilation fails, the tool retains torch's cache and all Drive artifacts. `--run-dir` selects a run to search for checkpoints. Progress in the compile stage depends on Ninja emitting counters; otherwise it is explicitly unknown while heartbeat/resource telemetry continues. Training progress depends on Nerfstudio's actual emitted counters. CUDA/Torch/gsplat compilation and export remain to be verified on a live Colab T4; these changes have unit tests but are not an end-to-end GPU acceptance test.


## V3: foreground-only masked training with face/eye QA (experimental)

V3 **never overwrites successful V2**. The baseline uses the approved V2 80/80
camera poses, 80 RGB images, and SAM2 masks, writes a new product folder
`mouher-shirt-001-test-v3`, and trains a separate Gaussian model.
It does not pretend that 2D augmentation creates additional 3D views.

### One Colab cell — approved 80-view V3

Keep the previous Drive mount, prebuilt Python 3.10 Nerfstudio environment,
Colab GPU, and Git checkout. Run:

```bash
cd /content/garment-3d
git pull --ff-only
bash scripts/train_v3.sh
```

The launcher prepares a separate **CPU-only MediaPipe 0.10.21** virtual
environment, computes face/eye landmarks once and caches the result on Drive,
prepares foreground-only black-background JPEGs and **binary masks** at the
**original image resolution** (no cropping, preserving COLMAP intrinsics),
and runs Splatfacto using `colmap --masks-path masks` with precompiled gsplat.
After export, a conservative CPU-only PLY cleanup creates `splat_clean.ply`
and an isolated-splat QA report without touching the original `splat.ply`.
The eye QA removes only unreliable blinking, blur, or temporally anomalous
eye **pixels** from mask supervision; useful garment pixels in those frames
remain. The original face is never retouched, beautified, or synthesized.
Training masks are applied in Splatfacto's image loss; facial QA is not a
separate neural model and not a custom region-weighted training loss.

Foreground normalization changes exposure by at most 6%, without modifying
hue directly. The original images and camera reconstructions are preserved.
Drive outputs include
`08_evaluation/{face_landmarks.json,face_quality.csv}`,
`07_training/{dataset,v3_manifest.json,runs}` and `09_web_export/`.
The training dataset is staged to Colab SSD and training/checkpoint/export
logs are preserved on Google Drive. Repeating the launcher reuses cached
face analysis and automatically resumes the V3 model when a checkpoint exists.

**Important:** V3's baseline retains **80** real camera views. The
`--target 96` argument is an upper preference, not permission to invent
16 cameras. Splatfacto's foreground loss does not guarantee removal of all
floating Gaussians or correct nonrigid body deformation, especially at eyes.
Inspect the exported PLY and an actual rendered camera path.

### Optional: ~205 real candidates, select 96 and recompute geometry

Use only if you wish to spend more segmentation/COLMAP time than the safe
80-camera baseline. This creates **new** `mouher-shirt-001-test-v3-dense`
source data using the **actual source video**, 10 fps, 8% padded person
detection before SAM2, silhouette-quality temporal selection, and a
**new** masked COLMAP reconstruction:

```bash
cd /content/garment-3d
bash scripts/prepare_dense_v3.sh
```

The new COLMAP model must pass the numeric validation gate **and be visually
inspected and manually approved** in its own `06_geometry/approval.json`
(with `approved: true` and `geometry_key` equal to its validation key).
The script intentionally does **not** auto-approve it.
After approval, execute the independent foreground/face training:

```bash
SOURCE_PRODUCT=mouher-shirt-001-test-v3-dense \
V3_PRODUCT=mouher-shirt-001-test-v3-dense-fg \
bash scripts/train_v3.sh
```

Dense extraction and SAM2 need the original preprocessing dependencies,
checkpoint weights, and a GPU. COLMAP may still fail for rotating people.
Candidate count depends on video duration; temporal bins improve time
coverage but do **not** prove geometric angle coverage. No flips, synthetic
viewpoint generation, strong hue shifts, or costly extra training iterations
are introduced.

### Engineering caveats

- The isolated Face Mesh virtual environment is required because its Protobuf
  requirement conflicts with Nerfstudio 1.1.5. Never pip-install it inside
  `/content/mouher-prebuilt-py310`.
- Face quality thresholds and the eye suppression policy are conservative
  heuristics, not empirically validated accuracy metrics.
- CPU unit tests validate frame/mask shape, eye masking and V2 isolation.
  **Live T4 GPU quality and V3 end-to-end accuracy must be checked in Colab**.
- Existing legal/licensing cautions for Ultralytics YOLO, SAM2 and other
  libraries still apply before any commercial deployment.


## Runtime-aware V3: CPU -> GPU -> CPU, from one command

The V3 runner now uses `mouher3d.runtime_v3` for **durable stage transitions**.
It detects an NVIDIA GPU with `nvidia-smi`, validates completed Drive
artifacts, and saves status atomically in
`MyDrive/3Ds/<V3_PRODUCT>/checkpoints/mouher3d/runtime_v3.json`.
**Colab cannot change runtime type programmatically.** When a switch is
required it displays `WAITING FOR GPU` or `WAITING FOR CPU`, exits
successfully (a pause, not full completion), and tells you to change the
runtime manually. Re-execute the exact same command afterward; valid stages
are skipped. Never rerun successful V2 segmentation or COLMAP.

Use the same Colab cell on **each** runtime (mount Drive if the runtime reset):

```python
from google.colab import drive
drive.mount("/content/drive")
import os, subprocess
repo = "/content/garment-3d"
if not os.path.isdir(repo + "/.git"):
    subprocess.run(["git", "clone", "https://github.com/pmembari/garment-3d.git", repo], check=True)
else:
    subprocess.run(["git", "-C", repo, "pull", "--ff-only"], check=True)
subprocess.run(["python", "-u", "scripts/tui_v3.py"], cwd=repo, check=True)
```

- **CPU 1:** isolated Face Mesh quality analysis, original-resolution masks,
  foreground exposure preparation and Drive dataset/checkpoint persistence.
  Stops with `WAITING FOR GPU`. The CUDA/Nerfstudio environment is not installed
  in this phase.
- **GPU:** after switching Colab to T4/GPU, rerun the same cell. The prepared
  data are reused; the precompiled CUDA environment is installed only here.
  Splatfacto training resumes its existing V3 checkpoint when available,
  exports `splat.ply`, and stops with `WAITING FOR CPU`.
- **CPU 2:** after switching back to CPU, rerun the same cell.
  `splat_clean.ply` and the non-destructive QA report are produced with no
  Gaussian retraining. Final status becomes `completed`.

If a user starts on GPU without the CPU preparation, the runner requests CPU
first instead of silently consuming GPU quota on face/mask preprocessing.
Stage checkpoints are validated against the approved source selection and
geometry key; changing the input source requires a *different V3 product ID*.
The TUI keeps progress bars, resource telemetry and ETA ephemeral on the
screen. The persistent TUI log records substantive stdout, stderr, status and
failures, not every dashboard redraw. The training module has its own separate
technical log with heartbeats for debugging.

**Limitations:** preparation still copies approved V2 poses and masks (no
new camera views); Colab runtime switching is manual; a VM reset clears
local dependencies and requires reinstalls but not redoing successful Drive
stages. CUDA training itself still requires a real T4/GPU acceptance test.


## V4: reuse already-segmented frames; sample only valuable additional real views

V4 is **an isolated experiment** for the approved V2 video. The existing
`mouher-shirt-001-test-v2` and V3 Gaussian PLY/checkpoints are read-only.
Instead of re-segmenting every 10fps frame, V4 maps 5fps source timestamps to
their exact matching 10fps indices, copies each **existing image + person
mask**, and requests GPU SAM2 only for a bounded set of *new* intermediate
frames. Defaults: 10fps candidates, at most 60 additional SAM2 masks, select
up to 160 real images (typically ~103 cached + 60 new). The exact result is
reported by the runner, not assumed. No generative padding or hallucinated
viewpoints. Unselected intermediate JPEGs are never written to Drive.

After foreground-quality and temporal-bin selection, COLMAP recomputes all
camera poses **separately** using CPU SIFT and sequential matching with
10-frame overlap, plus bounded explicit end-to-start match pairs to check
360-degree closure. Unlike a vocabulary-tree loop detector this does not need
large pre-trained weights. Sequential matching does **not** guarantee good
geometry on rotating or deforming people; inspect the sparse model.

### Google Colab: same cell after each runtime change

Start with **CPU runtime** and run the cell below; mount Google Drive again
after each Colab VM reset. Use the same cell each time:

```python
from google.colab import drive
from pathlib import Path
import subprocess
drive.mount("/content/drive")
repo=Path("/content/garment-3d")
if repo.exists() and not (repo/".git").is_dir():
    repo=Path("/content/garment-3d-v4")
if not (repo/".git").is_dir():
    subprocess.run(["git","clone","https://github.com/pmembari/garment-3d.git",str(repo)],check=True)
else:
    subprocess.run(["git","-C",str(repo),"pull","--ff-only"],check=True)
subprocess.run(["python","-u","scripts/tui_v4.py"],cwd=repo,check=True)
```

This one-entrypoint runner pauses at these **manual** transitions:
1. **CPU**: decode video into temporary SSD, reuse all valid V2 frame-mask
   pairs, choose 60 extra candidates without storing unchosen images.
   Prints `WAITING FOR GPU` when new masks are required.
2. **GPU**: install SAM2 only if needed; segment *only* missing new frames,
   saving masks to V4 Drive workspace. Prints `WAITING FOR CPU`.
3. **CPU**: select up to 160 real high-quality foreground frames, install
   COLMAP if unavailable, compute fresh 3D geometry with cheaper sequential
   matching. Stops at `WAITING FOR APPROVAL` or `GEOMETRY_GATE_FAILED`.
4. **Review and approve**: On CPU, render diagnostic previews:
   `python -u -m mouher3d.v4_review`. Review
   `MyDrive/3Ds/mouher-shirt-001-test-v4-dense/previews/v4_sparse_3d.html`
   and `v4_selected_sheet.jpg`, then **only if acceptable** execute
   `python -m mouher3d.v4_review --approve --confirm I_REVIEWED_THE_NEW_V4_GEOMETRY`.
   Numeric gate alone is not permission to train; a failed gate cannot be
   approved.
5. **CPU -> GPU -> CPU**: Rerun the same V4 cell; it delegates approved V4
   poses to the existing V3 mask-aware foreground dataset, facial QA,
   precompiled Gaussian training (7000 iterations) and conservative PLY
   cleanup. A Colab runtime must still be switched manually as instructed.

For a **zero additional SAM2** experiment, run
`python -u -m mouher3d.runtime_v4 --new-budget 0 --target 103`
instead of `scripts/tui_v4.py`, with a **separate V4 product ID**; this
uses up to all 103 cached frames and skips the V4 segmentation GPU phase.
Changing parameters on an existing V4 workspace intentionally errors instead
of silently altering an approved camera/geometry set.

Checkpoints:
- `v4-dense/07_training/v4_plan.json`: image/mask provenance and pending SAM2.
- `v4-dense/checkpoints/mouher3d/runtime_v4.json`: durable runtime stage.
- `v4-dense/06_geometry/validation.json`: *new* camera gate.
- `v4-dense/06_geometry/approval.json`: deliberately separate approval.
- `v4-dense-fg/07_training/runs` and `09_web_export`: trained Gaussian and PLY.
- `v4-dense/logs/stream_*.log`: substantive stdout/stderr; live CPU/GPU
  progress is kept on the screen, not appended as dashboard snapshots.

**Limitations:** CPU unit tests and syntax checks do not prove SAM2 GPU
availability, COLMAP compatibility on the specific Colab image, or better
three-dimensional accuracy. Matching count, registration and mean
reprojection error are *not* proof of complete facial/garment fidelity.
Never approve a sparse model with obviously incorrect camera/body geometry.


## Optional V5 Raw Gaussian Mode (no foreground preprocessing)

**Existing V2/V3/V4 are unchanged.** Use this mode to compare a baseline trained
from every real sampled RGB frame. This route extracts ~200 frames at 10 fps
(the actual count depends on video duration), runs unmasked COLMAP, builds a
dataset only from cameras **COLMAP successfully registers**, then launches
existing resumable Splatfacto training and PLY export. It does **not** run
SAM2, YOLO, MediaPipe/Face QA, mask-supervised training, temporal frame filtering,
or cleanup. It is not a direct video-to-Gaussian method without camera poses.

On one Google Colab T4 GPU runtime, run this single cell:

\`\`\`python
from google.colab import drive
from pathlib import Path
import os, subprocess, sys
drive.mount("/content/drive")
repo = Path("/content/garment-3d-raw")
if not (repo / ".git").exists():
    subprocess.run(["git", "clone", "https://github.com/pmembari/garment-3d.git", str(repo)], check=True)
else:
    subprocess.run(["git", "-C", str(repo), "pull", "--ff-only"], check=True)
env = dict(os.environ, MPLBACKEND="Agg", PYTHONUNBUFFERED="1")
subprocess.run([sys.executable, "-u", "scripts/run_raw.py", "--source",
                "mouher-shirt-001-test-v2", "--product", "mouher-shirt-001-test-v5-raw",
                "--fps", "10", "--iterations", "7000"], cwd=repo, env=env, check=True)
\`\`\`

Source: \`MyDrive/3Ds/mouher-shirt-001-test-v2/00_source/input.mp4\` (read-only).
Output: \`MyDrive/3Ds/mouher-shirt-001-test-v5-raw/\` with raw
\`01_frames/\`, \`06_geometry/sparse/0/\`, registered-only
\`07_training/dataset/\`, resumable \`07_training/runs/\`, and
\`09_web_export/**/splat.ply\`.

The same cell resumes completed extraction/geometry/dataset and checkpointed
training in the same product. Do not change fps or source video on an existing
raw product; choose a different product name. If a previously written geometry
or frame manifest conflicts, the runner refuses to overwrite anything.
Check the registered/expected count; **200 sampled frames is not a guarantee of
200 registered cameras**. A rotating nonrigid person on an unmasked background
can be reconstructed poorly or COLMAP may lock onto the background.
Even when the numeric gate passes, visually review results before production.
The raw mode does not silently inherit V4 geometry approval.
GPU COLMAP/Splatfacto behavior must be validated on the actual Colab runtime.
