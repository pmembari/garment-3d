"""Read corrected keyframes on demand; never learn from AI-only predictions."""
import base64
import json
import cv2
import numpy as np
from flask import request,jsonify
from backend.capture.fewshot import match
from backend.capture.interpolation import bracket,interpolate,fuse
from backend.capture.correction_transfer import correction_delta,transfer


def register_fewshot(app,eco_path):
    @app.post("/api/capture/video/fewshot")
    def fewshot():
        try:
            d=request.get_json() or {}
            root=eco_path(d.get("session"))
            from app import capture_qa_lock,dataset_records
            with capture_qa_lock:
                manifest=json.loads((root/"video/manifest.json").read_text())
                rank={r["step"]:r["sourceIndex"] for r in manifest["frames"]}
                step=d.get("step")
                if step not in rank: raise ValueError("Unknown frame")
                mode=d.get("mode")
                if mode not in ("one","few","hybrid","interpolate"): raise ValueError("Invalid learning mode")
                maximum=int(d.get("samples",5))
                similarity=float(d.get("similarity",.8))
                edge=int(d.get("edge",8))
                if not 1<=maximum<=20 or not .4<=similarity<=.99 or not 0<=edge<=30:
                    raise ValueError("Invalid learning settings")
                rows=[r for r in dataset_records(root) if r.get("step") in rank and r["step"]!=step and r.get("temporal",{}).get("keyframe") and not r["temporal"].get("stale") and r.get("semanticMask") and r.get("classes")]
                rows.sort(key=lambda r:abs(rank[r["step"]]-rank[step]))
                if mode=="one" and d.get("reference"):
                    rows=[r for r in rows if r["step"]==d["reference"]]
                if mode=="interpolate":
                    active=set(manifest.get("timelineOrder",rank))
                    rows=bracket([row for row in rows if row["step"] in active],rank,step)
                else:
                    rows=rows[:1 if mode=="one" else maximum]
                if not rows:return jsonify(references=[],classes=[])
                current=cv2.imread(str(root/"video/frames"/(step+".jpg")))
                fresh=cv2.imdecode(np.frombuffer(base64.b64decode(d["fresh"],validate=True),np.uint8),cv2.IMREAD_GRAYSCALE)
                if current is None or fresh is None or current.shape[:2]!=fresh.shape:
                    raise ValueError("Invalid target image or mask")
                # Canonical IDs from nearest reference; remap by name across keyframes.
                classes={c["id"]:c for c in d.get("classes",[])}
                names={c["name"].casefold():i for i,c in classes.items()}
                refs=[];used=[];corrections=[];warnings=[]
                for row in rows:
                    source=cv2.imread(str(root/row["file"]))
                    mask=cv2.imread(str(root/row["semanticMask"]),cv2.IMREAD_GRAYSCALE)
                    if source is None or mask is None:
                        if mode=="interpolate":raise ValueError("Missing bounding keyframe image or mask")
                        continue
                    lut=np.zeros(256,np.uint8)
                    for c in json.loads((root/row["classes"]).read_text())["classes"]:
                        name=c["name"].casefold()
                        if name not in names:
                            ident=next((i for i in range(1,255) if i not in classes),None)
                            if ident is None:raise ValueError("Class limit reached")
                            names[name]=ident
                        ident=names[name];classes[ident]={**c,"id":ident};lut[c["id"]]=ident
                    mapped=lut[mask]
                    base=cv2.imread(str(root/row["baseMask"]),cv2.IMREAD_GRAYSCALE) if row.get("baseMask") else None
                    delta=correction_delta(mapped,lut[base]) if base is not None and base.shape==mask.shape else None
                    refs.append((source,mapped))
                    if delta is not None:corrections.append((source,delta,row["step"]))
                    used.append({"step":row["step"],"revision":row["temporal"].get("revision",0)})
                if not refs:return jsonify(references=[],classes=[])
                out,coverage=match(current,fresh,refs,similarity,edge,d.get("deep") is True)
                protected=np.zeros(fresh.shape,bool)
                uncertainty=None
                fraction=None
                if mode=="interpolate":
                    if len(refs)!=2:raise ValueError("Two usable bounding references required")
                    l,r=(rank[row["step"]] for row in rows)
                    fraction=(rank[step]-l)/(r-l)
                    out,uncertainty=interpolate(current,out,refs[0],refs[1],fraction)
                    # Explicit edits use the same two-sided fusion policy.
                    if len(corrections)==2:
                        left,lv=transfer(corrections[0][0],current,corrections[0][1],out)
                        right,rv=transfer(corrections[1][0],current,corrections[1][1],out)
                        out,_=fuse(out,left,right,lv,rv,fraction)
                        protected=lv|rv
                        corrections=[]
                # Single usable correction or non-interpolation mode.
                for source,delta,ref_step in corrections:
                    try:
                        candidate,use=transfer(source,current,delta,out)
                        use &= ~protected
                        out[use]=candidate[use];protected |= use
                    except (ValueError,cv2.error) as exc:
                        warnings.append(ref_step+": "+str(exc))
                changed=int(np.count_nonzero(out!=fresh))
                ok,png=cv2.imencode(".png",out)
                if not ok:raise ValueError("Cannot encode mask")
                return jsonify(mask=base64.b64encode(png.tobytes()).decode("ascii"),classes=list(classes.values()),references=used,coverage=coverage,changedPixels=changed,correctionPixels=int(protected.sum()),warnings=warnings,uncertainty=uncertainty,fraction=fraction)
        except Exception as e:
            return jsonify(error=str(e)),400
