"""Local CUDA Gaussian capacity probe; no data or model downloads."""
import argparse
import json
import time
import torch
from gsplat import rasterization

def probe(n, size, steps):
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    free_before, total = torch.cuda.mem_get_info()
    torch.manual_seed(42)
    xyz = torch.randn(n,3,device="cuda") * .5
    xyz[:,2] += 3
    xyz.requires_grad_()
    q = torch.zeros(n,4,device="cuda")
    q[:,0] = 1
    s = torch.full((n,3),.015,device="cuda")
    o = torch.full((n,),.8,device="cuda")
    c = torch.rand(n,3,device="cuda")
    v = torch.eye(4,device="cuda")[None]
    f = size*.88
    k = torch.tensor([[[f,0.,size/2],[0.,f,size/2],[0.,0.,1.]]],device="cuda")
    times = []
    for i in range(steps+1):
        xyz.grad = None
        torch.cuda.synchronize()
        start = time.perf_counter()
        image, alpha, meta = rasterization(xyz,q,s,o,c,v,k,size,size,packed=True)
        image.mean().backward()
        torch.cuda.synchronize()
        elapsed = time.perf_counter()-start
        assert torch.isfinite(image).all() and torch.isfinite(xyz.grad).all()
        if i:
            times.append(elapsed)
        del image,alpha,meta
        print(f"STEP {i}/{steps} gaussians={n} time={elapsed:.3f}s",flush=True)
    return dict(gaussians=n,resolution=size,steps=steps,mean_seconds=sum(times)/len(times),
                allocated_mib=round(torch.cuda.max_memory_allocated()/2**20,2),
                reserved_mib=round(torch.cuda.max_memory_reserved()/2**20,2),
                free_before_mib=round(free_before/2**20,2),total_mib=round(total/2**20,2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--counts",type=int,nargs="+",default=[10000,160000,640000])
    p.add_argument("--size",type=int,default=640)
    p.add_argument("--steps",type=int,default=3)
    a=p.parse_args()
    if min(a.counts)<=0 or a.size<=0 or a.steps<=0:
        p.error("Counts, size and steps must be positive")
    assert torch.cuda.is_available()
    print("GPU:",torch.cuda.get_device_name(0),flush=True)
    for n in a.counts:
        try:
            print("RESULT",json.dumps(probe(n,a.size,a.steps)),flush=True)
        except torch.cuda.OutOfMemoryError:
            print(f"OOM: {n} Gaussians at {a.size}; stopping probe",flush=True)
            raise SystemExit(2)
    print("LOCAL GAUSSIAN CAPACITY PROBE COMPLETE",flush=True)

if __name__=="__main__":
    main()
