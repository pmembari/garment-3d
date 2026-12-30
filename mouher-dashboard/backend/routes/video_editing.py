"""Non-destructive local video edits, rendered before frame sampling."""
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from flask import request, jsonify
import cv2


def validate_project(data, width, height, duration):
    crop = data.get("crop")
    if not isinstance(crop, list) or len(crop) != 4 or any(type(n) is not int or n % 2 for n in crop):
        raise ValueError("Crop requires four even integer pixel coordinates")
    x, y, w, h = crop
    if min(x,y) < 0 or min(w,h) < 2 or x+w > width or y+h > height:
        raise ValueError("Crop outside source frame")
    rotation = data.get("rotation")
    if type(rotation) is not int or rotation not in (0,90,180,270):
        raise ValueError("Invalid rotation")
    segments = data.get("segments")
    if not isinstance(segments,list) or not 1 <= len(segments) <= 100:
        raise ValueError("Keep 1–100 segments")
    previous = 0
    for s in segments:
        if not isinstance(s,list) or len(s)!=2 or any(type(n) not in (int,float) or not math.isfinite(n) for n in s):
            raise ValueError("Invalid segment")
        if s[0]<previous or s[1]<=s[0] or s[1]>duration+0.25:
            raise ValueError("Segments must be ordered and within source duration")
        previous=s[1]
    if any(type(data.get(k)) is not bool for k in ("flipH","flipV")):
        raise ValueError("Invalid flip")
    return (h,w) if rotation in (90,270) else (w,h)


def render_video(source, destination, project):
    if not shutil.which("ffmpeg"):
        raise ValueError("Install FFmpeg before editing video")
    cap=cv2.VideoCapture(str(source))
    try:
        width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps=cap.get(cv2.CAP_PROP_FPS)
        count=cap.get(cv2.CAP_PROP_FRAME_COUNT)
        if not cap.isOpened() or not math.isfinite(fps) or fps<=0 or (width,height)!=(1920,1080):
            raise ValueError("Source must be a decodable Full HD video")
        duration=count/fps
        if not math.isfinite(duration) or duration<=0 or duration>1e6:
            # WebM recordings may omit frame count; scan only when needed.
            count=0
            while cap.grab():
                count+=1
            duration=count/fps
    finally:
        cap.release()
    size=validate_project(project,width,height,duration)
    x,y,w,h=project["crop"]
    filters=[f"crop={w}:{h}:{x}:{y}"]
    if project["flipH"]: filters.append("hflip")
    if project["flipV"]: filters.append("vflip")
    rotation=project["rotation"]
    if rotation==90: filters.append("transpose=clock")
    if rotation==180: filters.extend(["hflip","vflip"])
    if rotation==270: filters.append("transpose=cclock")
    segments=project["segments"]
    graph=[]
    if len(segments)>1:
        graph.append("[0:v]split="+str(len(segments))+"".join(f"[s{i}]" for i in range(len(segments))))
    for i,(start,end) in enumerate(segments):
        label=f"[s{i}]" if len(segments)>1 else "[0:v]"
        graph.append(label+f"trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS,"+",".join(filters)+f"[v{i}]")
    output="[v0]"
    if len(segments)>1:
        graph.append("".join(f"[v{i}]" for i in range(len(segments)))+f"concat=n={len(segments)}:v=1:a=0[out]")
        output="[out]"
    proc=subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-i",str(source),
        "-filter_complex",";".join(graph),"-map",output,"-an","-c:v","libx264","-crf","17",
        "-preset","fast","-fps_mode","passthrough","-pix_fmt","yuv420p","-movflags","+faststart",str(destination)],
        capture_output=True,text=True,timeout=900)
    if proc.returncode:
        raise ValueError("Video render failed: "+proc.stderr[-1200:])
    return size


def register_editor(app, eco_path, extract_video, parse_sampling):
    @app.post("/api/capture/video/edit-upload")
    def edit_upload():
        try:
            if request.content_length is None or request.content_length>250*1024*1024:
                raise ValueError("Video exceeds 250 MiB request limit")
            root=eco_path(request.form.get("session"))
            sampling=parse_sampling(request.form.get("sampling"))
            project=json.loads(request.form["project"])
            if not isinstance(project,dict):
                raise ValueError("Invalid edit project")
            item=request.files["video"]
            suffix=Path(item.filename or "").suffix.lower()
            if suffix not in (".webm",".mp4",".mov",".m4v",".avi"):
                raise ValueError("Unsupported video extension")
            root.mkdir(parents=True,exist_ok=True)
            if (root/"video").exists() or (root/"metadata").exists():
                raise ValueError("Start a new session before editing another clip")
            with tempfile.TemporaryDirectory(dir=root) as temp:
                staging=Path(temp)/"video"
                staging.mkdir()
                source=staging/("source"+suffix)
                item.save(source)
                edited=staging/"original.mp4"
                size=render_video(source,edited,project)
                manifest=extract_video(edited,staging/"frames",sampling,size)
                manifest.update(original=edited.name,unmodifiedSource=source.name,editProject=project)
                (staging/"edit-project.json").write_text(json.dumps(project,indent=2))
                (staging/"manifest.json").write_text(json.dumps(manifest,indent=2))
                staging.rename(root/"video")
            return jsonify(manifest)
        except (ValueError,OSError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
            return jsonify(error=str(exc)),400
