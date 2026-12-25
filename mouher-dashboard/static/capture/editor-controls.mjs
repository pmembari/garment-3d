import { buttons, status } from "./capture-ui.mjs";
import { $, steps, format } from "./configuration.mjs";
import { baseChanged } from "./editor-state.mjs";
import { renderSemanticInspector } from "./inspector.mjs";
import { drawPolygons } from "./overlay.mjs";
import { paintAnnotation } from "./renderer.mjs";
import { showQA } from "./review.mjs";
import { renderMobileClasses } from "./segmentation.mjs";
import { navigate } from "./session.mjs";
import { TOOLS, captureState, svg } from "./state.mjs";

export function invalidate(
  refreshInspector = true,
  message = "Mask changed — run quality checks again",
) {
  captureState.dirty = true;
  captureState.annotationRevision++;
  if(format==="video")window.mouherStoreDraft?.();
  captureState.qaGeneration++;
  if (captureState.pending) {
    captureState.pending.passed = false;
    captureState.pending.revision = -1;
  }
  $("studioConfirm").checked = false;
  showQA(null);
  $("studioAutoStatus").textContent = message;
  if (refreshInspector) renderSemanticInspector();
  requestRender();
  buttons();
}

export function requestRender() {
  if (captureState.paintFrame) return;
  captureState.paintFrame = requestAnimationFrame(() => {
    captureState.paintFrame = 0;
    drawPolygons();
    paintAnnotation();
    buttons();
  });
}

export function updateAnnotationSteps() {
  const root = $("annotationFilmstrip");
  root.replaceChildren();
  $("annotationFrame").textContent =
    "Step " + (captureState.index + 1) + " / " + steps.length + " · " + steps[captureState.index].title;
  steps.forEach((s, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent =
      (captureState.records.get(s.id)?.state === "accepted" ? "✓ " : "") + (i + 1);
    b.title = s.title;
    if(format==="video"&&s.kind==="photo"){
      const label=document.createElement("span");label.textContent=String(i+1);b.replaceChildren(label);b.classList.add("studio-frame");
      const image=document.createElement("img");image.alt="";image.loading="lazy";b.prepend(image);window.mouherLoadThumb?.(image,s.id);
    }
    b.setAttribute("aria-current", i === captureState.index ? "step" : "false");
    b.disabled =
      i > captureState.index &&
      steps
        .slice(0, i)
        .some((x) => !x.optional && captureState.records.get(x.id)?.state !== "accepted");
    b.dataset.frameId=s.id;
    b.onclick = e => {if(window.mouherSelectFrame?.(e,i))return;navigate(i);};
    root.append(b);
  });
  window.mouherPaintSelection?.();
  root
    .querySelector("[aria-current=step]")
    ?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

export function setTool(t) {
  if (!TOOLS.has(t)) t = "select";
  if (captureState.draft.length && t !== captureState.mode) {
    status("Close or cancel the current polygon first.");
    return;
  }
  captureState.mode = t;
  $("studioPolygonMode").value = t;
  document
    .querySelectorAll("[data-annotation-tool]")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.annotationTool === t)),
    );
  svg.style.cursor =
    t === "pan"
      ? "grab"
      : t === "select"
        ? "default"
        : t === "vertex"
          ? "move"
          : "crosshair";
  if (t !== "brush" && t !== "eraser") captureState.brushCursor = null;
  requestRender();
}

export function setView(v) {
  captureState.view = v;
  document
    .querySelectorAll("[data-annotation-view]")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.annotationView === v)),
    );
  requestRender();
}

export function bindEditorControls() {
  $("annotationRecapture").onclick = async () => {
    if (captureState.busy) return;
    if (captureState.editBlob && !confirm("Discard current unsaved edits and recapture?"))
      return;
    $("annotationShell").classList.remove("annotation-expanded");
    if (document.fullscreenElement === $("annotationShell"))
      await document.exitFullscreen();
    await $("studioDiscard").onclick();
    $("studioOpen").click();
  };

  $("annotationExit").onclick = async () => {
    if(format==="video"){window.mouherUnifiedMedia?.();return;}
    if (document.fullscreenElement === $("annotationShell"))
      await document.exitFullscreen();
    $("annotationShell").classList.remove("annotation-expanded");
  };

  $("roiPadding").onchange = () => {
    if (captureState.busy || !captureState.editBlob) return;
    captureState.mobileResult = null;
    captureState.mobileSelected = [];
    captureState.serverBaseLabels = null;
    baseChanged();
    renderMobileClasses();
    invalidate();
    $("mobileStatus").textContent =
      "ROI padding changed — run mobile AI again.";
  };
}
