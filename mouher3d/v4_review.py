"""Review new V4 masked COLMAP geometry before authorizing any GPU training.

The render is an interactive sparse diagnostic, not a photorealistic model.
Approval requires a deliberate separate command and never follows just from
the numeric reconstruction gate.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

from .core import atomic_json, read_json


def review(root, product, approve=False, confirm=""):
    from PIL import Image, ImageOps, ImageDraw
    folder = Path(root) / product
    report_path = folder / "06_geometry/validation.json"
    report = read_json(report_path, {})
    if not report.get("key"):
        raise RuntimeError("No new V4 geometry validation report")
    if not report.get("passes_numeric_gate"):
        raise RuntimeError("V4 geometry numeric gate failed; cannot approve")
    points_path = folder/"06_geometry/sparse/0/points3D.txt"
    if not points_path.is_file():
        raise FileNotFoundError(points_path)
    points, colors = [], []
    for line in points_path.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields=line.split()
        if len(fields) >= 8:
            xyz = [float(v) for v in fields[1:4]]
            rgb = [int(v) for v in fields[4:7]]
            if all(math.isfinite(v) for v in xyz):
                points.append(xyz)
                colors.append(f"rgb({rgb[0]},{rgb[1]},{rgb[2]})")
    if not points:
        raise RuntimeError("No finite sparse 3D points to review")
    selection = read_json(folder/"04_selection/selected.json",{}).get("selected",[])
    print(f"V4 REVIEW: registered {report['registered']}/{report['expected']} "
          f"points={len(points)} reprojection={report.get('mean_point_reprojection_error_px')}px",
          flush=True)
    sheet_path=folder/"previews/v4_selected_sheet.jpg"
    sheet_path.parent.mkdir(parents=True,exist_ok=True)
    if selection and not sheet_path.is_file():
        selected=[selection[min(len(selection)-1,i*len(selection)//24)] for i in range(24)]
        canvas=Image.new("RGB",(6*170,4*250),(33,33,33))
        drawer=ImageDraw.Draw(canvas)
        for i,name in enumerate(selected):
            image_path=folder/"05_export/input"/name
            if not image_path.is_file():
                raise FileNotFoundError(image_path)
            with Image.open(image_path) as source:
                tile=ImageOps.contain(source.convert("RGB"),(165,222))
            x,y=i%6*170,i//6*250
            canvas.paste(tile,(x,y))
            drawer.text((x+4,y+223),name,fill="white")
        canvas.save(sheet_path,quality=88)
    print(f"SELECTION PREVIEW: {sheet_path}",flush=True)

    plot_path=folder/"previews/v4_sparse_3d.html"
    if not plot_path.is_file():
        try:
            import plotly.graph_objects as go
        except ImportError:
            print("Plotly not installed in this runtime. Install: python -m pip install plotly",flush=True)
        else:
            stride=max(1,len(points)//12000)
            fig=go.Figure(go.Scatter3d(
                x=[p[0] for p in points[::stride]],
                y=[p[1] for p in points[::stride]],
                z=[p[2] for p in points[::stride]],
                mode="markers",
                marker={"size":1.5,"color":colors[::stride],"opacity":0.8}))
            fig.update_layout(
                title="V4 sparse COLMAP — inspect camera/body geometry, not a rendered Gaussian",
                scene={"aspectmode":"data"},margin={"l":0,"r":0,"t":35,"b":0})
            fig.write_html(str(plot_path),include_plotlyjs=True)
    if plot_path.is_file():
        print(f"INTERACTIVE 3D: {plot_path}",flush=True)

    if approve:
        if confirm!="I_REVIEWED_THE_NEW_V4_GEOMETRY":
            raise ValueError("Approval requires --confirm I_REVIEWED_THE_NEW_V4_GEOMETRY")
        approval_file=folder/"06_geometry/approval.json"
        existing=read_json(approval_file,{})
        if existing and existing.get("geometry_key")!=report["key"]:
            raise RuntimeError("Existing approval belongs to different camera reconstruction")
        atomic_json(approval_file,{
            "approved":True,
            "geometry_key":report["key"],
            "review_note":"Manual approval: sparse points and selected real images visually inspected.",
            "source":"explicit V4 review command"})
        print("V4 APPROVED: new real-camera geometry accepted; rerun the same V4 runner",flush=True)
    else:
        print("NOT APPROVED: inspect both previews and verify body completeness/360-degree "
              "coverage before approving. To approve explicitly run:",flush=True)
        print("python -m mouher3d.v4_review --approve --confirm I_REVIEWED_THE_NEW_V4_GEOMETRY",
              flush=True)
    return report


def main():
    parser=argparse.ArgumentParser(description="Review and optionally approve V4 real-camera COLMAP model")
    parser.add_argument("--root",type=Path,default=Path("/content/drive/MyDrive/3Ds"))
    parser.add_argument("--product",default="mouher-shirt-001-test-v4-dense")
    parser.add_argument("--approve",action="store_true")
    parser.add_argument("--confirm",default="")
    args=parser.parse_args()
    review(args.root,args.product,args.approve,args.confirm)


if __name__=="__main__":
    main()
