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
