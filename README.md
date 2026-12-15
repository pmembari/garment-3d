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
