"""Conservative foreground initialization for temporal Gaussian research."""
from pathlib import Path
import numpy as np
import torch
import torch.nn.functional as F

@torch.no_grad()
def person_masks(observations, out):
    """Segment rectified training images, never modify originals."""
    from torchvision.models.segmentation import (
        deeplabv3_resnet50, DeepLabV3_ResNet50_Weights)
    from PIL import Image
    weights = DeepLabV3_ResNet50_Weights.DEFAULT
    transform = weights.transforms()
    model = deeplabv3_resnet50(weights=weights).eval().cuda()
    person = weights.meta["categories"].index("person")
    masks = []
    preview = Path(out) / "mask_previews"
    preview.mkdir(exist_ok=True)
    for i, (_, _, w, h, rgb) in enumerate(observations):
        x = transform(rgb.permute(2,0,1)).unsqueeze(0).cuda()
        prob = model(x)["out"].softmax(1)[:,person:person+1]
        prob = F.interpolate(prob, (h,w), mode="bilinear", align_corners=False)
        mask = (prob[0,0] >= .5).cpu()
        fraction = float(mask.float().mean())
        if not .005 <= fraction <= .95:
            raise RuntimeError(f"Unreliable person mask frame {i}: {fraction:.3f}")
        masks.append(mask)
        if i % 20 == 0 or i == len(observations)-1:
            Image.fromarray(mask.numpy().astype(np.uint8)*255).save(preview/f"{i:04d}.png")
            print(f"PERSON MASK {i+1}/{len(observations)} area={fraction:.3f}",flush=True)
    del model
    torch.cuda.empty_cache()
    return masks

@torch.no_grad()
def foreground_keep(base, observations, masks):
    """Project Gaussian centers into dilated silhouettes. Not an occlusion test."""
    xyz = base["means"]
    n = len(xyz)
    seen = torch.zeros(n, device=xyz.device, dtype=torch.int32)
    hits = torch.zeros_like(seen)
    for i in np.unique(np.linspace(0,len(observations)-1,min(48,len(observations)),dtype=int)):
        view,K,w,h,_ = observations[i]
        # Margin allows small motion and imperfect segmentation.
        m = F.max_pool2d(masks[i].to(xyz.device).float()[None,None],
                         kernel_size=17,stride=1,padding=8)[0,0].bool()
        camera = xyz @ view[0,:3,:3].T + view[0,:3,3]
        z = camera[:,2]
        uv = camera @ K[0].T
        x = (uv[:,0]/z.clamp_min(1e-6)).floor().long()
        y = (uv[:,1]/z.clamp_min(1e-6)).floor().long()
        valid = (z > .01)&(x>=0)&(x<w)&(y>=0)&(y<h)
        seen += valid.int()
        hits += (valid & m[y.clamp(0,h-1),x.clamp(0,w-1)]).int()
    silhouette = (hits>=3)&(hits.float()/seen.clamp_min(1)>=.5)
    scale = base["scales"].exp()
    largest = scale.amax(1)
    aspect = largest / scale.amin(1).clamp_min(1e-10)
    if int(silhouette.sum()) < 1000:
        raise RuntimeError("Too few foreground candidates; inspect masks and camera alignment")
    # Only prune extreme scale outliers, or elongated large splats.
    q = torch.quantile(largest[silhouette], torch.tensor([.95,.995],device=xyz.device))
    good_scale = (largest<=q[1]) & ~((aspect>50)&(largest>q[0]))
    opacity = base["opacities"].reshape(-1).sigmoid()
    keep = silhouette & good_scale & (opacity>=.005)
    stats = {"source":n,"silhouette_candidates":int(silhouette.sum()),
             "retained":int(keep.sum()),"removed":int((~keep).sum()),
             "method":"48-view center projection; dilated masks; no depth occlusion test",
             "opacity_min":.005,"mask_vote_min":.5}
    if stats["retained"] < 1000:
        raise RuntimeError("Foreground pruning retained too few Gaussians")
    return keep, stats
