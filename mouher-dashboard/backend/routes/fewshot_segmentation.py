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
                if mode not in ("one","few","hybrid","interpolate","appearance"): raise ValueError("Invalid learning mode")
                maximum=int(d.get("samples",5))
                similarity=float(d.get("similarity",.8))
                edge=int(d.get("edge",8))
                if not 1<=maximum<=20 or not .4<=similarity<=.99 or not 0<=edge<=30:
                    raise ValueError("Invalid learning settings")
                rows=[r for r in dataset_records(root) if r.get("step") in rank and r["step"]!=step and r.get("temporal",{}).get("keyframe") and not r["temporal"].get("stale") and r.get("semanticMask") and r.get("classes")]
                rows.sort(key=lambda r:abs(rank[r["step"]]-rank[step]))
                if mode!="interpolate" and d.get("referenceKeys") is not None:
                    keys=d["referenceKeys"]
                    if not isinstance(keys,list) or not keys or any(not isinstance(k,str) or k not in rank for k in keys):raise ValueError("Invalid selected references")
                    rows=[r for r in rows if r["step"] in keys]
                if mode=="one" and d.get("reference") and not d.get("referenceKeys"):
                    rows=[r for r in rows if r["step"]==d["reference"]]
                if mode=="interpolate":
                    active=set(manifest.get("timelineOrder",rank))
                    keys=d.get("referenceKeys")
                    if not isinstance(keys,list) or len(keys)<2 or any(not isinstance(k,str) or k not in active for k in keys):raise ValueError("Select valid manual reference keyframes")
                    valid=[row for row in rows if row["step"] in keys]
                    if len(valid)!=len(set(keys)):raise ValueError("Selected reference no longer available")
                    rows=bracket(valid,rank,step)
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
                if mode=="appearance":
                    out,coverage=match(current,fresh,refs,similarity,edge,deep=True)
                    ok,png=cv2.imencode(".png",out)
                    if not ok:raise ValueError("Cannot encode mask")
                    return jsonify(mask=base64.b64encode(png.tobytes()).decode("ascii"),classes=list(classes.values()),references=used,coverage=coverage,changedPixels=int(np.count_nonzero(out!=fresh)),correctionPixels=0,warnings=[])
                # Local corrections only: never replace unrelated semantic pixels.
                out=fresh.copy();coverage=0.0
                if not corrections:raise ValueError("No saved manual correction delta; save a corrected reference with its base mask first")
                protected=np.zeros(fresh.shape,bool)
                uncertainty=None
                fraction=None
                if mode=="interpolate":
                    if len(refs)!=2:raise ValueError("Two usable bounding references required")
                    l,r=(rank[row["step"]] for row in rows)
                    fraction=(rank[step]-l)/(r-l)
                    # Only explicit edit deltas are propagated; full masks remain untouched.
                    # Explicit edits use the same two-sided fusion policy.
                    if len(corrections)==2:
                        left,lv=transfer(corrections[0][0],current,corrections[0][1],out)
                        right,rv=transfer(corrections[1][0],current,corrections[1][1],out)
                        out,_=fuse(out,left,right,lv,rv,fraction)
                        protected=lv|rv
                        uncertainty=float((lv&rv&(left!=right)).sum()/max(1,protected.sum()))
                        corrections=[]
                # Single usable correction or non-interpolation mode.
                for source,delta,ref_step in corrections:
                    try:
                        candidate,use=transfer(source,current,delta,out)
                        use &= ~protected
                        out[use]=candidate[use];protected |= use
                    except (ValueError,cv2.error) as exc:
                        warnings.append(ref_step+": "+str(exc))
                # Add foreground only into background, remove only subject pixels; never reclassify another foreground class.
                subject_ids=[i for i,c in classes.items() if c.get("role")=="subject"]
                allowed=((fresh==0)&np.isin(out,subject_ids)) | (np.isin(fresh,subject_ids)&(out==0))
                out=np.where(allowed,out,fresh).astype(np.uint8)
                changed=int(np.count_nonzero(out!=fresh))
                coverage=float(changed/max(1,np.count_nonzero(protected)))
                ok,png=cv2.imencode(".png",out)
                if not ok:raise ValueError("Cannot encode mask")
                return jsonify(mask=base64.b64encode(png.tobytes()).decode("ascii"),classes=list(classes.values()),references=used,coverage=coverage,changedPixels=changed,correctionPixels=int(protected.sum()),warnings=warnings,uncertainty=uncertainty,fraction=fraction)
        except Exception as e:
            return jsonify(error=str(e)),400
