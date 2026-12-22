"""Numeric-only Nerfstudio 1.1.5 instrumentation (no plots or extra renders)."""
import json
import math
# Initialize Nerfstudio through its normal CLI import path first.
from nerfstudio.scripts.train import entrypoint
from nerfstudio.utils import writer
from nerfstudio.models.splatfacto import SplatfactoModel

PREFIX = "MOUHER_METRICS "
components = {}
original_loss = SplatfactoModel.get_loss_dict
original_scalar = writer.put_scalar
original_dict = writer.put_dict

def emit(group, step, values):
    clean = {}
    for key, value in values.items():
        try:
            number = float(value)
            if math.isfinite(number):
                clean[key] = number
        except (TypeError, ValueError, RuntimeError):
            continue
    print(PREFIX + json.dumps({"group": group, "step": step, "values": clean}), flush=True)

def loss(self, outputs, batch, metrics_dict=None):
    if not self.training or self.step % 100:
        return original_loss(self, outputs, batch, metrics_dict)
    captured = []
    hook = self.ssim.register_forward_hook(lambda m, a, v: captured.append(v.detach()))
    try:
        result = original_loss(self, outputs, batch, metrics_dict)
    finally:
        hook.remove()
    if captured and self.config.ssim_lambda < 1:
        ssim_loss = 1 - captured[-1]
        l1 = (result["main_loss"].detach() - self.config.ssim_lambda * ssim_loss) / (1 - self.config.ssim_lambda)
        components.clear()
        components.update(step=self.step, l1=l1, ssim_loss=ssim_loss)
    return result

def scalar(name, scalar, step):
    original_scalar(name, scalar, step)
    if name == "Train Loss":
        emit(name, step, {"total": scalar})

def dictionary(name, scalar_dict, step):
    original_dict(name, scalar_dict, step)
    if name == "Train Loss Dict":
        values = dict(scalar_dict)
        if components.get("step") == step:
            values.update(l1=components["l1"], ssim_loss=components["ssim_loss"])
        emit(name, step, values)
    elif name in ("Train Metrics Dict", "Eval Images Metrics", "Eval Images Metrics Dict (all images)"):
        emit(name, step, scalar_dict)

def main():
    SplatfactoModel.get_loss_dict = loss
    writer.put_scalar = scalar
    writer.put_dict = dictionary
    # Keep scalar events, skip encoding/writing evaluation images.
    writer.put_image = lambda *a, **kw: None
    entrypoint()

if __name__ == "__main__":
    main()
