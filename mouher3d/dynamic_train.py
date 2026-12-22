"""V7 experimental temporal Gaussian refinement using existing Nerfstudio/gsplat.

A time-conditioned deformation field, not the upstream 4DGT architecture.
All V6 assets are read-only. Only load trusted locally produced checkpoints.
"""
import argparse
import copy
import math
import os
import random
import subprocess
import tempfile
from pathlib import Path

from .core import atomic_json, file_sha256, read_json
from .training import _dataset_validation, stage_dataset
from .dynamic_inventory import select_window


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    p.add_argument("--product", default="mouher-shirt-001-test-v5-raw")
    p.add_argument("--source-iterations", type=int, default=10000)
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--count", type=int, default=205)
    p.add_argument("--iterations", type=int, default=6000)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--knots", type=int, default=12)
    p.add_argument("--run", default="dynamic_v1")
    p.add_argument("--foreground", action="store_true")
    a = p.parse_args(argv)
    for name in (a.product, a.run):
        if not name or Path(name).name != name or name in (".", ".."):
            p.error("Invalid path component")
    if min(a.iterations, a.source_iterations, a.width) < 1 or a.count < 2 or a.knots < 3:
        p.error("Invalid training parameters")
    import torch
    import torch.nn.functional as F
    # Match the successful ns-train initialization order.
    from nerfstudio.scripts.train import entrypoint  # noqa: F401
    from nerfstudio.utils.eval_utils import eval_setup
    from gsplat import rasterization
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU required; use the existing T4 runtime")
    if not shutil_which_ffmpeg():
        raise RuntimeError("ffmpeg required")
    root = a.root / a.product
    dataset = root / "07_training/dataset"
    report, names = _dataset_validation(root, dataset)
    if report.get("schema") != "raw-gaussian-v1":
        raise RuntimeError("Expected raw dataset")
    raw = read_json(root / "checkpoints/mouher3d/raw_frames.json", {})
    fps = float(raw["fps"])
    if not math.isfinite(fps) or fps <= 0:
        raise RuntimeError("Invalid source FPS")
    frames = select_window(names, a.start, a.count, fps)
    source = root / "07_training/quality_runs" / f"hq_{a.source_iterations}"
    configs = [c for c in source.rglob("config.yml")
               if (c.parent / "nerfstudio_models" /
                   f"step-{a.source_iterations-1:09d}.ckpt").is_file()]
    if len(configs) != 1:
        raise RuntimeError(f"Expected one completed V6 config, found {len(configs)}")
    config_path = configs[0]
    source_ckpt = config_path.parent / "nerfstudio_models" / f"step-{a.source_iterations-1:09d}.ckpt"
    out = root / "10_dynamic_research" / a.run
    identity = {"schema": "temporal-gaussian-v1", "source_sha256": file_sha256(source_ckpt),
                "config_sha256": file_sha256(config_path), "geometry_key": report["key"],
                "frames": frames, "fps": fps, "width": a.width, "knots": a.knots,
                "source_iterations": a.source_iterations, "iterations": a.iterations}
    if a.foreground:
        identity["foreground"] = "deeplab-silhouette-v1"
    manifest = out / "run.json"
    if out.exists() and read_json(manifest) != identity:
        raise RuntimeError("Run identity differs; choose a new --run")
    if not manifest.exists():
        atomic_json(manifest, identity)
    local = stage_dataset(dataset, a.product)
    print(f"REUSE {len(names)} registered images; dynamic window={len(frames)}", flush=True)

    def update_config(cfg):
        cfg.pipeline.datamanager.data = local
        cfg.pipeline.datamanager.dataparser.data = local
        cfg.pipeline.datamanager.cache_images = "cpu"
        cfg.pipeline.datamanager.cache_images_type = "uint8"
        cfg.load_step = a.source_iterations - 1
        return cfg

    cfg, pipeline, loaded, _ = eval_setup(config_path, test_mode="test",
                                          update_config_callback=update_config)
    if loaded.resolve() != source_ckpt.resolve():
        raise RuntimeError("Unexpected source checkpoint")
    model = pipeline.model
    dm = pipeline.datamanager
    # Use the same normalized poses and undistortion as V6.
    cached = dm.cached_train
    index = {Path(n).name: i for i, n in enumerate(dm.train_dataset.image_filenames)}
    observations = []
    for frame in frames:
        i = index[frame["image"]]
        cam = copy.deepcopy(dm.train_cameras[i:i+1]).to("cuda")
        cam.rescale_output_resolution(min(1.0, a.width / int(cam.width.item())))
        w, h = int(cam.width.item()), int(cam.height.item())
        if min(w, h) < 1:
            raise RuntimeError("Invalid resized camera")
        image = cached[i]["image"].cpu()
        image = image.float() / 255 if image.dtype == torch.uint8 else image.float()
        image = F.interpolate(image.permute(2, 0, 1)[None], (h,w),
                              mode="area")[0].permute(1,2,0)
        rgb = (image.clamp(0,1)*255).round().to(torch.uint8).contiguous()
        c2w = cam.camera_to_worlds.detach()
        R = c2w[:, :3, :3] * c2w.new_tensor([1,-1,-1])
        T = c2w[:, :3, 3:4]
        view = torch.eye(4, device="cuda")[None]
        view[:, :3, :3] = R.transpose(1,2)
        view[:, :3, 3:4] = -R.transpose(1,2) @ T
        K = cam.get_intrinsics_matrices().to(device=view.device, dtype=view.dtype).contiguous()
        observations.append((view.contiguous(), K, w, h, rgb))
    base = {k: v.detach().clone() for k,v in model.gauss_params.items()}
    degree = int(model.config.sh_degree)
    if degree < 1:
        raise RuntimeError("Expected spherical harmonic V6 model")
    del cached, dm, model, pipeline
    import gc
    gc.collect()
    torch.cuda.empty_cache()
    n = len(base["means"])
    for value in base.values():
        if not torch.isfinite(value).all():
            raise RuntimeError("Nonfinite source Gaussians")
    if a.foreground:
        from .dynamic_foreground import person_masks, foreground_keep
        masks = person_masks(observations, out)
        keep, stats = foreground_keep(base, observations, masks)
        indices = keep.nonzero().flatten().cpu()
        import hashlib
        digest = hashlib.sha256(indices.numpy().tobytes()).hexdigest()
        stats["indices_sha256"] = digest
        stats_path = out / "foreground_stats.json"
        if stats_path.exists() and read_json(stats_path) != stats:
            raise RuntimeError("Foreground selection changed; use a new run")
        atomic_json(stats_path, stats)
        base = {k:v[keep].contiguous() for k,v in base.items()}
        n = len(base["means"])
        print(f"FOREGROUND retained {n}/{stats['source']} Gaussians", flush=True)
    # Piecewise-linear displacement and opacity residual at each temporal knot.
    # Zero initialization reproduces V6 at every timestamp before refinement.
    motion = torch.nn.Parameter(torch.zeros(a.knots, n, 4, device="cuda"))
    color_delta = torch.nn.Parameter(torch.zeros_like(base["features_dc"]))
    opt = torch.optim.Adam([{"params":[motion], "lr":0.001},
                            {"params":[color_delta], "lr":0.0002}])
    state = out / "latest.pt"
    step0 = 0
    if state.exists():
        saved = torch.load(state, map_location="cuda", weights_only=True)
        if saved["identity"] != identity:
            raise RuntimeError("Checkpoint identity mismatch")
        with torch.no_grad():
            motion.copy_(saved["motion"])
            color_delta.copy_(saved["color_delta"])
        opt.load_state_dict(saved["optimizer"])
        step0 = int(saved["step"])
        del saved
    def save(step):
        with tempfile.NamedTemporaryFile(dir=out, delete=False) as tmp:
            name = tmp.name
        try:
            torch.save({"identity":identity, "step":step, "motion":motion.detach().cpu(),
                        "color_delta":color_delta.detach().cpu(),
                        "optimizer":opt.state_dict()}, name)
            os.replace(name, state)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def render(i, shift=0.0, dynamic=True, time_index=None):
        view,K,w,h,_ = observations[i]
        if shift:
            view = view.clone()
            view[:,0,3] -= shift  # small lateral camera translation in normalized scene units
        u = (i if time_index is None else time_index) / (len(frames)-1) * (a.knots-1)
        lo = min(int(u), a.knots-2)
        f = u-lo
        delta = motion[lo]*(1-f)+motion[lo+1]*f if dynamic else 0
        means = base["means"] + delta[:,:3] if dynamic else base["means"]
        opacity = base["opacities"].reshape(-1) + delta[:,3] if dynamic else base["opacities"].reshape(-1)
        dc = base["features_dc"] + color_delta if dynamic else base["features_dc"]
        rgb, alpha, _ = rasterization(means=means, quats=base["quats"],
            scales=base["scales"].exp(), opacities=opacity.sigmoid(),
            colors=torch.cat((dc[:,None,:],base["features_rest"]),dim=1),
            viewmats=view, Ks=K, width=w,height=h, packed=True,
            sh_degree=degree, render_mode="RGB", rasterize_mode="classic")
        return (rgb[0] + (1-alpha[0])*0.5).clamp(0,1)

    # V6 has seen all views, so report reconstruction metrics, never independent validation.
    rng = random.Random(42)
    for _ in range(step0):
        rng.randrange(len(frames))
    metrics_path = out / "metrics.jsonl"
    import json
    from torchmetrics.functional.image import structural_similarity_index_measure
    for step in range(step0, a.iterations):
        i = rng.randrange(len(frames))
        pred = render(i)
        gt = observations[i][-1].to("cuda").float()/255
        if a.foreground:
            mask = masks[i].to("cuda")[...,None]
            gt = torch.where(mask, gt, .5)
        l1 = (pred-gt).abs().mean()
        ssim = structural_similarity_index_measure(pred.permute(2,0,1)[None],
                     gt.permute(2,0,1)[None], data_range=1.0)
        # regularize the active pair of knots, not every knot at every step
        k = min(int(i/(len(frames)-1)*(a.knots-1)),a.knots-2)
        smooth = (motion[k+1]-motion[k]).square().mean()
        anchor = motion[k].square().mean()+motion[k+1].square().mean()
        loss = .8*l1+.2*(1-ssim)+.01*smooth+.001*anchor
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        if (step+1)%100 == 0 or step+1 == a.iterations:
            if not torch.isfinite(loss):
                raise RuntimeError("Nonfinite loss; previous checkpoint preserved")
            psnr = -10*torch.log10((pred.detach()-gt).square().mean().clamp_min(1e-10))
            row = {"step":step+1,"loss":float(loss.detach()),"l1":float(l1.detach()),
                   "ssim":float(ssim.detach()),"psnr":float(psnr),
                   "motion_reg":float(smooth.detach()),"gaussians":n,
                   "vram_mib":round(torch.cuda.max_memory_allocated()/2**20),
                   "validation":"unavailable; V6 trained on all frames"}
            print("V7 "+json.dumps(row),flush=True)
            with metrics_path.open("a") as log:
                log.write(json.dumps(row)+"\n")
        if (step+1)%500 == 0 or step+1 == a.iterations:
            save(step+1)
    # Render actual time-varying scene at source views and at a fixed camera.
    # Fixed-camera video makes motion distinguishable from camera movement.
    @torch.no_grad()
    def video(path, fixed=False):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            w,h = observations[0][2:4]
            w,h = w//2*2,h//2*2
            from PIL import Image
            for i in range(len(frames)):
                rgb = render(len(frames)//2 if fixed else i, time_index=i)
                rgb = F.interpolate(rgb.permute(2,0,1)[None],(h,w),mode="bilinear",
                                    align_corners=False)[0].permute(1,2,0)
                Image.fromarray((rgb*255).round().byte().cpu().numpy()).save(temp/f"{i:06d}.png")
            target = temp/"preview.mp4"
            subprocess.run(["ffmpeg","-v","error","-y","-framerate",str(fps),
                            "-i",str(temp/"%06d.png"),"-c:v","libx264",
                            "-pix_fmt","yuv420p",str(target)],check=True)
            import shutil
            pending = path.with_suffix(".pending.mp4")
            shutil.copyfile(target,pending)
            os.replace(pending,path)
    video(out/"camera_path.mp4")
    video(out/"fixed_camera.mp4", fixed=True)
    print(f"DYNAMIC OUTPUT {out}",flush=True)

def shutil_which_ffmpeg():
    import shutil
    return shutil.which("ffmpeg")

if __name__ == "__main__":
    main()
