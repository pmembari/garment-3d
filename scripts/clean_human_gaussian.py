"""CPU-only foreground consistency filter for Nerfstudio Gaussian PLY.
Uses original COLMAP camera distortion and saved dataparser world transform.
Center projection is a heuristic, not occlusion-aware silhouette carving.
"""
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
from plyfile import PlyData, PlyElement

def rotation(q):
    w,x,y,z=np.asarray(q,dtype=float)/np.linalg.norm(q)
    return np.array([[1-2*y*y-2*z*z,2*x*y-2*z*w,2*x*z+2*y*w],
                     [2*x*y+2*z*w,1-2*x*x-2*z*z,2*y*z-2*x*w],
                     [2*x*z-2*y*w,2*y*z+2*x*w,1-2*x*x-2*y*y]])

def cameras(sparse):
    cams={}
    for line in (sparse/"cameras.txt").read_text().splitlines():
        if not line.strip() or line.startswith("#"): continue
        i,model,w,h,*p=line.split()
        if model not in ("SIMPLE_RADIAL","SIMPLE_PINHOLE","PINHOLE"):
            raise ValueError("Unsupported camera model: "+model)
        p=list(map(float,p))
        if model=="PINHOLE": fx,fy,cx,cy=p; k=0
        else: fx,cx,cy=p[:3];fy=fx;k=p[3] if model=="SIMPLE_RADIAL" else 0
        cams[int(i)]=(int(w),int(h),fx,fy,cx,cy,k)
    lines=[x for x in (sparse/"images.txt").read_text().splitlines() if not x.startswith("#")]
    while lines and not lines[0].strip(): lines.pop(0)
    for line in lines[::2]:
        if not line.strip():continue
        p=line.split()
        if len(p)<10:raise ValueError("Malformed COLMAP image row")
        name=Path(p[9]).name
        yield name,rotation(list(map(float,p[1:5]))),np.array(list(map(float,p[5:8]))),cams[int(p[8])]

def project(points,R,t,cam):
    w,h,fx,fy,cx,cy,k=cam
    xyz=points@R.T+t
    z=xyz[:,2]
    with np.errstate(divide="ignore",invalid="ignore",over="ignore"):
        x=xyz[:,0]/z;y=xyz[:,1]/z
        radial=1+k*(x*x+y*y)
        u=fx*x*radial+cx;v=fy*y*radial+cy
    valid=(z>1e-8)&np.isfinite(u)&np.isfinite(v)&(u>=0)&(u<w)&(v>=0)&(v<h)
    ids=np.flatnonzero(valid)
    return ids,u[ids].astype(int),v[ids].astype(int)

def spatial_component(points,multiplier):
    from scipy.spatial import cKDTree
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    tree=cKDTree(points)
    d,idx=tree.query(points,k=min(9,len(points)),workers=1)
    spacing=float(np.median(d[:,-1]))
    if not np.isfinite(spacing) or spacing<=0:
        raise ValueError("Degenerate point spacing")
    rows=np.repeat(np.arange(len(points)),idx.shape[1])
    cols=idx.ravel()
    valid=(d.ravel()<=spacing*multiplier)&(rows!=cols)
    graph=coo_matrix((np.ones(int(valid.sum()),dtype=np.uint8),(rows[valid],cols[valid])),shape=(len(points),len(points))).tocsr()
    count,labels=connected_components(graph,directed=False)
    return labels==np.bincount(labels).argmax(),count,spacing*multiplier

def clean(ply,product,output,ratio=.6,min_views=5,scale_quantile=.99,log=print,*,anisotropy=0,cluster=0):
    if not .1<=ratio<=1 or not 1<=min_views<=100 or not .9<=scale_quantile<=1:
        raise ValueError("Invalid filtering thresholds")
    ply,product,output=map(Path,(ply,product,output))
    if output.exists():raise FileExistsError(output)
    # Match the exact export run, not the most recent unrelated training run.
    run=product/"07_training/runs"/ply.parent.name
    transforms=list(run.rglob("dataparser_transforms.json"))
    if len(transforms)!=1:raise RuntimeError("Expected one saved dataparser transform for this export run; refusing to guess alignment")
    meta=json.loads(transforms[0].read_text())
    T=np.asarray(meta["transform"],dtype=float)
    scale=float(meta["scale"])
    if T.shape!=(3,4) or not np.isfinite(T).all() or not np.isfinite(scale) or scale<=0:raise ValueError("Invalid dataparser transform")
    data=PlyData.read(ply)
    if len(data.elements)!=1 or data.elements[0].name!="vertex":raise ValueError("Expected vertex-only Gaussian PLY")
    v=data["vertex"].data
    required=["x","y","z","opacity","scale_0","scale_1","scale_2","rot_0","f_dc_0"]
    if not set(required).issubset(v.dtype.names):raise ValueError("Not a Gaussian PLY")
    n=len(v)
    xyz=np.column_stack([v[k] for k in ("x","y","z")]).astype(float)
    if not n or not np.isfinite(xyz).all():raise ValueError("Empty or invalid vertices")
    # Invert x_train = scale * (R_world x_colmap + translation).
    points=(xyz/scale-T[:,3])@np.linalg.inv(T[:,:3]).T
    seen=np.zeros(n,dtype=np.int32); hits=seen.copy()
    views=list(cameras(product/"06_geometry/sparse/0"))
    if len(views)<min_views:raise ValueError("Insufficient cameras")
    for i,(name,R,t,cam) in enumerate(views,1):
        mask_path=product/"segmentation/masks"/(Path(name).stem+".png")
        with Image.open(mask_path) as im:
            if im.size!=cam[:2]:raise ValueError("Mask dimensions differ from COLMAP: "+name)
            mask=np.asarray(im.convert("L").filter(ImageFilter.MaxFilter(5)))>127
        if not .02<=mask.mean()<=.9:raise ValueError("Implausible mask: "+name)
        ids,u,vv=project(points,R,t,cam)
        seen[ids]+=1;hits[ids]+=mask[vv,u]
        if i%10==0 or i==len(views):log(f"MASK PROJECTION {i}/{len(views)}")
    keep=(seen>=min_views)&(hits>=min_views)&(hits>=ratio*seen)
    foreground=int(keep.sum())
    if foreground<max(100,int(n*.01)):raise RuntimeError("Too few consistent splats; verify masks, alignment or relax threshold")
    sizes=np.maximum.reduce([v["scale_"+str(i)] for i in range(3)])
    cutoff=float(np.quantile(sizes[keep],scale_quantile))
    keep &= np.isfinite(sizes)&(sizes<=cutoff)
    # Robust spatial outliers relative to mask-supported foreground.
    center=np.median(xyz[keep],axis=0)
    distance=np.linalg.norm(xyz-center,axis=1)
    radius=float(np.quantile(distance[keep],.995))
    keep &= distance<=radius
    anis_removed=cluster_removed=0
    components=graph_radius=None
    if anisotropy:
        if not 2<=anisotropy<=1000:raise ValueError("Anisotropy must be 0 or 2..1000")
        before=int(keep.sum())
        smallest=np.minimum.reduce([v["scale_"+str(i)] for i in range(3)])
        keep &= np.isfinite(smallest)&((sizes-smallest)<=np.log(anisotropy))
        anis_removed=before-int(keep.sum())
        log(f"ANISOTROPY removed={anis_removed}")
    if cluster:
        if not 1<=cluster<=20:raise ValueError("Cluster must be 0 or 1..20")
        ids=np.flatnonzero(keep)
        if len(ids)<100:raise RuntimeError("Too few splats before clustering")
        component,components,graph_radius=spatial_component(xyz[ids],cluster)
        if component.mean()<.35:raise RuntimeError("Largest component below 35%; increase radius or disable clustering")
        keep[ids[~component]]=False
        cluster_removed=int((~component).sum())
        log(f"CLUSTER components={components} removed={cluster_removed}")
    count=int(keep.sum())
    if count<max(100,int(n*.01)):raise RuntimeError("Too few remaining splats")
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("xb") as stream:
        PlyData([PlyElement.describe(v[keep],"vertex")],text=False,byte_order="<",comments=data.comments).write(stream)
    report=dict(input_vertices=n,mask_consistent=foreground,output_vertices=count,removed=n-count,ratio=ratio,min_views=min_views,scale_quantile=scale_quantile,cameras=len(views),method="center projection, no occlusion test")
    report.update(anisotropy=anisotropy,anisotropy_removed=anis_removed,cluster_multiplier=cluster,cluster_removed=cluster_removed,components=components,graph_radius=graph_radius)
    log(json.dumps(report))
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ply",type=Path,required=True)
    p.add_argument("--product",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--ratio",type=float,default=.6)
    p.add_argument("--min-views",type=int,default=5)
    p.add_argument("--scale-quantile",type=float,default=.99)
    p.add_argument("--anisotropy",type=float,default=0)
    p.add_argument("--cluster",type=float,default=0)
    args=p.parse_args()
    clean(args.ply,args.product,args.output,args.ratio,args.min_views,args.scale_quantile,anisotropy=args.anisotropy,cluster=args.cluster)
