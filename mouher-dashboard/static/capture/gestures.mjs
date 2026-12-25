import { refineFrame } from "./refinement.mjs";
import { copyAnnotations,pasteAnnotations,selectAllAnnotations,clearSelection,beginMove,moveSelection,cancelMove,selectAI,deleteAI } from "./segment-interaction.mjs";
import { navigate } from "./session.mjs";
import { format,steps } from "./configuration.mjs";
import { status } from "./capture-ui.mjs";
import { $ } from "./configuration.mjs";
import { invalidate, requestRender, setTool } from "./editor-controls.mjs";
import { baseChanged, checkpoint, currentBrushSize } from "./editor-state.mjs";
import { renderSemanticInspector } from "./inspector.mjs";
import { distance, drawPolygons, point } from "./overlay.mjs";
import { renderRegionButtons } from "./regions.mjs";
import { renderMobileClasses, toggleMobile } from "./segmentation.mjs";
import { closePolygon, deleteAnnotation } from "./selection.mjs";
import { captureState, semanticEditor, stage, svg } from "./state.mjs";

export function endGesture() {
  if (!captureState.gesture) return;
  if (captureState.gesture.kind === "box") {
    if (!captureState.box || captureState.box[2] < 0.03 || captureState.box[3] < 0.03) {
      captureState.box = captureState.gesture.oldBox;
      status("Draw a larger subject box.");
      requestRender();
    } else {
      captureState.mobileResult = null;
      captureState.mobileSelected = [];
      captureState.reopenedBaseLabels = null;
      captureState.serverBaseLabels = null;
      baseChanged();
      renderMobileClasses();
      invalidate(true);
      $("mobileStatus").textContent = "ROI changed — run mobile AI again.";
    }
  }
  captureState.gesture = null;
}

export function resetMask(manual) {
  if (captureState.busy) return;
  checkpoint();
  semanticEditor.clearAnnotations({ record: false });
  captureState.selectedRegions = null;
  captureState.draft = [];
  captureState.prompts = [];
  captureState.seed = null;
  captureState.vertex = null;
  captureState.manualBase = Boolean(manual);
  if (manual) {
    captureState.mobileResult = null;
    captureState.serverBaseLabels = null;
  } else {
    captureState.mobileResult = captureState.autoMobileResult;
    captureState.serverBaseLabels = null;
  }
  baseChanged();
  renderMobileClasses();
  renderRegionButtons();
  invalidate(true);
}

export function bindGestures() {
  svg.addEventListener("pointerleave", () => {
    if (captureState.brushCursor) {
      captureState.brushCursor = null;
      requestRender();
    }
  });

  function cancel(){
    if(captureState.busy)return;
    if(captureState.draft.length){captureState.draft=[];captureState.draftCursor=null;window.mouherStoreDraft?.();}
    else if(captureState.gesture?.kind==="move"){cancelMove(captureState.gesture);captureState.gesture=null;}
    else if(captureState.gesture?.kind==="vertex"&&captureState.gesture.moved){semanticEditor.undo();captureState.gesture=null;invalidate(false);}
    else {clearSelection();captureState.vertex=null;}
    renderSemanticInspector();requestRender();
  }
  svg.addEventListener("contextmenu",e=>{e.preventDefault();cancel();});
  svg.addEventListener("pointerdown", (e) => {
    if (captureState.busy || !captureState.editBlob) return;
    if(e.button!==0){e.preventDefault();return;}
    const p = point(e);
    e.preventDefault();
    if(captureState.mode==="fillhole"){try{refineFrame({seed:p});}catch(err){status(err.message);}return;}
    if (captureState.mode === "pan") {
      captureState.gesture = {
        kind: "pan",
        x: e.clientX,
        y: e.clientY,
        left: stage.scrollLeft,
        top: stage.scrollTop,
      };
      svg.setPointerCapture(e.pointerId);
      return;
    }
    if (captureState.mode === "select") {
      const rect = svg.getBoundingClientRect();
      const hit = semanticEditor.hitTest(
        p,
        rect.width,
        rect.height,
        10,
        true,
      );
      if(hit){captureState.gesture=beginMove(hit,p,e.shiftKey);if(captureState.gesture)svg.setPointerCapture(e.pointerId);}
      else{clearSelection();selectAI(p);}
      captureState.vertex = null;
      renderSemanticInspector();
      requestRender();
      return;
    }
    if (captureState.mode === "region") {
      if (captureState.mobileResult) {
        const m = captureState.mobileResult,
          k =
            m.labels[
              Math.min(m.height - 1, Math.floor(p[1] * m.height)) * m.width +
                Math.min(m.width - 1, Math.floor(p[0] * m.width))
            ];
        toggleMobile(k);
        return;
      }
      if (!captureState.regionPixels) {
        $("annotationLoadRegions").click();
        return;
      }
      const im = $("studioPhoto"),
        x = Math.min(im.naturalWidth - 1, Math.floor(p[0] * im.naturalWidth)),
        y = Math.min(im.naturalHeight - 1, Math.floor(p[1] * im.naturalHeight));
      const k = captureState.regionPixels[y * im.naturalWidth + x];
      const selected = new Set(captureState.selectedRegions || []);
      if (selected.has(k)) selected.delete(k);
      else selected.add(k);
      captureState.selectedRegions = [...selected];
      baseChanged();
      invalidate(true);
      renderRegionButtons();
      return;
    }
    if (captureState.mode === "vertex") {
      let best = 16,
        hit = null;
      for (const annotation of semanticEditor.annotations) {
        if (annotation.type !== "polygon") continue;
        for (const [index, v] of annotation.points.entries()) {
          const d = distance(p, v);
          if (d < best) {
            best = d;
            hit = { id: annotation.id, index };
          }
        }
      }
      if (hit) {
        semanticEditor.select(hit.id);
        captureState.vertex = hit;
        captureState.gesture = { kind: "vertex", id: hit.id, index: hit.index, moved: false };
        svg.setPointerCapture(e.pointerId);
        renderSemanticInspector();
        requestRender();
        return;
      }
      const rect = svg.getBoundingClientRect();
      const annotationId = semanticEditor.hitTest(
        p,
        rect.width,
        rect.height,
        10,
        true,
      );
      if (annotationId) {
        semanticEditor.select(annotationId);
        renderSemanticInspector();
        requestRender();
      }
      return;
    }
    if (captureState.mode === "smart" || captureState.mode === "negative") {
      if (captureState.prompts.length >= 128) return;
      captureState.prompts.push({ point: p, positive: captureState.mode === "smart" });
      captureState.mobileResult = null;
      captureState.serverBaseLabels = null;
      captureState.selectedRegions = null;
      captureState.manualBase = false;
      baseChanged();
      renderMobileClasses();
      $("mobileStatus").textContent =
        "Point guidance uses explicit GrabCut fallback on Apply.";
      invalidate(true);
      return;
    }
    if (captureState.mode === "brush" || captureState.mode === "eraser") {
      try {
        const exclude = captureState.mode === "eraser";
        const annotation = semanticEditor.addAnnotation("brush", [p], {
          classId: exclude ? 0 : semanticEditor.activeClassId,
          operation: exclude ? "exclude" : "include",
          objectId: exclude ? null : semanticEditor.activeObjectId,
          size: currentBrushSize(),
        });
        captureState.gesture = {
          kind: "stroke",
          id: annotation.id,
          last: p,
        };
        svg.setPointerCapture(e.pointerId);
        invalidate(true);
      } catch (err) {
        status(err.message);
      }
      return;
    }
    if (captureState.mode === "box") {
      captureState.gesture = { kind: "box", start: p, oldBox: captureState.box ? [...captureState.box] : null };
      svg.setPointerCapture(e.pointerId);
      return;
    }
    if (captureState.mode === "include" || captureState.mode === "exclude") {
      if (captureState.draft.length >= 3 && distance(p, captureState.draft[0]) <= 14) {
        closePolygon();
        return;
      }
      if (captureState.draft.length >= 256) return;
      captureState.draft.push(p);
      captureState.draftCursor=p;
      requestRender();
    }
  });

  svg.addEventListener("pointermove", (e) => {
    if (captureState.busy || !captureState.editBlob) return;
    const p = point(e);
    if (captureState.mode === "brush" || captureState.mode === "eraser") {
      captureState.brushCursor = p;
      if (!captureState.gesture) requestRender();
    }
    if(captureState.draft.length){captureState.draftCursor=p;requestRender();}
    if (!captureState.gesture) return;
    if(captureState.gesture.kind==="move"){moveSelection(captureState.gesture,p);return;}
    if (captureState.gesture.kind === "pan") {
      stage.scrollLeft = captureState.gesture.left + captureState.gesture.x - e.clientX;
      stage.scrollTop = captureState.gesture.top + captureState.gesture.y - e.clientY;
      return;
    }
    if (captureState.gesture.kind === "vertex") {
      try {
        if (!captureState.gesture.moved) {
          checkpoint();
          captureState.gesture.moved = true;
        }
        semanticEditor.moveVertex(captureState.gesture.id, captureState.gesture.index, p, {
          record: false,
        });
        invalidate(false);
      } catch (err) {
        status(err.message);
        captureState.gesture = null;
      }
      return;
    }
    if (captureState.gesture.kind === "stroke") {
      const annotation = semanticEditor.getAnnotation(captureState.gesture.id);
      if (!annotation) return;
      const last = captureState.gesture.last;
      const rect = svg.getBoundingClientRect();
      const pixelDistance = Math.hypot(
        (p[0] - last[0]) * rect.width,
        (p[1] - last[1]) * rect.height,
      );
      const remaining = 512 - annotation.points.length;
      if (remaining > 0 && pixelDistance > 0) {
        const steps = Math.min(remaining, Math.max(1, Math.ceil(pixelDistance / 2)));
        for (let i = 1; i <= steps; i++) {
          const t = i / steps;
          annotation.points.push([
            last[0] + (p[0] - last[0]) * t,
            last[1] + (p[1] - last[1]) * t,
          ]);
        }
        captureState.gesture.last = p;
        invalidate(false);
      }
      return;
    }
    if (captureState.gesture.kind === "box") {
      const a = captureState.gesture.start;
      captureState.box = [
        Math.min(a[0], p[0]),
        Math.min(a[1], p[1]),
        Math.abs(a[0] - p[0]),
        Math.abs(a[1] - p[1]),
      ];
      drawPolygons();
    }
  });

  svg.addEventListener("pointerup", endGesture);

  svg.addEventListener("pointercancel", endGesture);

  svg.addEventListener("dblclick", (e) => {
    e.preventDefault();
    if (captureState.busy || !captureState.editBlob) return;
    if (captureState.mode === "include" || captureState.mode === "exclude") {
      closePolygon();
      return;
    }
    if (captureState.mode !== "vertex") return;
    const p = point(e);
    const rect = svg.getBoundingClientRect();
    let hit = null,
      best = 16;
    for (const annotation of semanticEditor.annotations) {
      if (annotation.type !== "polygon") continue;
      const points = annotation.points;
      for (let index = 0; index < points.length; index++) {
        const a = points[index];
        const b = points[(index + 1) % points.length];
        const ax = a[0] * rect.width,
          ay = a[1] * rect.height,
          bx = b[0] * rect.width,
          by = b[1] * rect.height,
          px = p[0] * rect.width,
          py = p[1] * rect.height;
        const dx = bx - ax,
          dy = by - ay;
        const t = Math.max(
          0,
          Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1)),
        );
        const q = [ax + t * dx, ay + t * dy];
        const d = Math.hypot(px - q[0], py - q[1]);
        if (d < best) {
          best = d;
          hit = { id: annotation.id, index: index + 1 };
        }
      }
    }
    if (!hit) return;
    try {
      semanticEditor.insertVertex(hit.id, hit.index, p);
      semanticEditor.select(hit.id);
      captureState.vertex = hit;
      invalidate(true);
    } catch (err) {
      status(err.message);
    }
  });

  $("annotationDelete").onclick = () => {
    if (captureState.busy) return;
    if (captureState.vertex) {
      try {
        semanticEditor.deleteVertex(captureState.vertex.id, captureState.vertex.index);
        captureState.vertex = null;
        invalidate(true);
      } catch (e) {
        status(e.message);
      }
      return;
    }
    if(deleteAI())return;
    if (semanticEditor.selectedAnnotationId) {
      deleteAnnotation(semanticEditor.selectedAnnotationId);
    }
  };

  window.addEventListener("keydown", (e) => {
    if(format==="video"&&!e.defaultPrevented&&!e.isComposing&&!document.activeElement?.isContentEditable&&!["INPUT","SELECT","TEXTAREA"].includes(document.activeElement?.tagName)&&!captureState.busy&&!captureState.opening&&!captureState.stream&&!captureState.videoEditorOpen){
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"&&captureState.editBlob){e.preventDefault();$("studioPolygonAnalyze").click();return;}
      if(!e.ctrlKey&&!e.metaKey&&!e.altKey&&["ArrowLeft","ArrowRight"].includes(e.key)&&!captureState.draft.length&&!captureState.gesture&&!captureState.vertex){e.preventDefault();if(!e.repeat)navigate(Math.max(0,Math.min(steps.length-1,captureState.index+(e.key==="ArrowRight"?1:-1)*(e.shiftKey?10:1))));return;}
    }
    if (
      captureState.busy ||
      !captureState.editBlob ||
      ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)
    )
      return;
    const key = e.key.toLowerCase();
    if(document.activeElement?.isContentEditable)return;
    if(e.ctrlKey||e.metaKey){
      if(key==="c"){e.preventDefault();copyAnnotations();return;}
      if(key==="v"&&!e.shiftKey){e.preventDefault();pasteAnnotations();return;}
      if(key==="a"){e.preventDefault();selectAllAnnotations();requestRender();return;}
      if(key==="d"){e.preventDefault();copyAnnotations();pasteAnnotations();return;}
    }
    if ((e.ctrlKey || e.metaKey) && key === "z") {
      e.preventDefault();
      $(e.shiftKey ? "studioPolygonRedo" : "studioPolygonUndo").click();
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (key === "enter" && captureState.draft.length >= 3) {
      e.preventDefault();
      closePolygon();
    } else if (key === "escape") {
      e.preventDefault();cancel();
    } else if (key === "delete" || key === "backspace") {
      e.preventDefault();
      $("annotationDelete").click();
    } else {
      const t = {
        q: "select",
        v: "vertex",
        a: "smart",
        s: "negative",
        p: "include",
        x: "exclude",
        b: "brush",
        e: "eraser",
        r: "region",
        m: "box",
        h: "pan",
      }[key];
      if (t) setTool(t);
    }
  });

  $("studioPolygonMode").onchange = (e) => setTool(e.target.value);

  $("studioPolygonClose").onclick = closePolygon;

  $("studioPolygonUndo").onclick = () => {
    if (captureState.busy) return;
    if (semanticEditor.undo()) {
      captureState.vertex = null;
      captureState.draft = [];
      invalidate(true);
    }
  };

  $("studioPolygonRedo").onclick = () => {
    if (captureState.busy) return;
    if (semanticEditor.redo()) {
      captureState.vertex = null;
      captureState.draft = [];
      invalidate(true);
    }
  };

  $("studioPolygonManual").onclick = () => resetMask(true);

  $("studioPolygonReset").onclick = () => resetMask(false);
}
