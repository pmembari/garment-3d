import { videoCameraError } from "./video/resolution.mjs";
import { $, format, method, simple, steps, token, video } from "./configuration.mjs";
import { updateAnnotationSteps } from "./editor-controls.mjs";
import { resetEditor } from "./editor-state.mjs";
import { paintAnnotation } from "./renderer.mjs";
import { reviewSaved, showQA } from "./review.mjs";
import { navigate } from "./session.mjs";
import { captureState } from "./state.mjs";

export function displayMask(blob) {
  if (captureState.maskUrl) URL.revokeObjectURL(captureState.maskUrl);
  captureState.maskUrl = blob ? URL.createObjectURL(blob) : null;
  $("studioMask").hidden = !blob;
  if (blob) $("studioMask").src = captureState.maskUrl;
  else $("studioMask").removeAttribute("src");
  if (blob) $("studioMask").onload = () => paintAnnotation();
  else paintAnnotation();
}

export const status = (s) => {
  $("studioStatus").textContent = s;
  const n = $("annotationLiveStatus");
  if (n) n.textContent = s;
};

export async function eco(endpoint, data) {
  const r = await fetch("/api/capture/eco/" + endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Control-Token": token },
    body: JSON.stringify(data),
  });
  const d = await r.json();
  if (!r.ok) throw Error(d.error || "Disk operation failed");
  return d;
}

export function drawGuide(s) {
  if (format === "video") return;
  const g = window.MouherCaptureGuide.render(
    s,
    method,
    $("studioSubject").value,
    steps[captureState.index - 1],
  );
  $("studioReference").innerHTML = g.ref;
  $("studioDiagram").innerHTML = g.top;
  $("studioElevation").innerHTML = g.side;
  $("studioTip").textContent = g.instruction;
}

export function render(preserve = false) {
  const s = steps[captureState.index],
    done = steps.filter((x) => captureState.records.has(x.id)).length,
    required = steps.filter((x) => format === "video" ? x.kind === "photo" : !x.optional),
    accepted = required.filter(
      (x) => captureState.records.get(x.id)?.state === "accepted",
    ).length;
  $("studioTitle").textContent =
    captureState.index + 1 + " / " + steps.length + " · " + s.title;
  $("studioTip").textContent = s.tip;
  $("studioGroup").textContent =
    s.group + " · " + s.kind + (s.optional ? " · optional" : " · required");
  $("studioProgress").max = Math.max(1, required.length);
  $("studioProgress").value = accepted;
  $("studioCount").textContent =
    accepted +
    " / " +
    required.length +
    " accepted · " +
    done +
    " saved · " +
    [...captureState.records.values()].filter((r) => r.state === "review_pending").length +
    " need review";
  $("deferredReview").replaceChildren();
  for (const r of captureState.records.values()) {
    if (r.state !== "review_pending") continue;
    const b = document.createElement("button");
    b.type = "button";
    b.textContent =
      "Review " + r.step + " · " + (r.quality.warnings || []).join(", ");
    b.onclick = () => navigate(steps.findIndex((s) => s.id === r.step));
    $("deferredReview").append(b);
  }
  $("studioStep").value = String(captureState.index);
  $("studioConfirm").checked = false;
  drawGuide(s);
  if (!preserve) clearPreview();
  else {captureState.pending=null;captureState.reviewGeneration++;}
  const old = captureState.records.get(s.id);
  $("studioSaved").textContent = old ? "Saved: " + old.state : "Not captured";
  $("studioCameraArea").hidden = false;
  $("studioSetupNext").hidden = !simple || s.kind !== "setup";
  $("studioFinish").hidden = !steps.every((x) => captureState.records.has(x.id));
  $("studioOpen").hidden = false;
  $("studioSaved").hidden = false;
  showQA(null);
  buttons();
  if(format==="video")updateAnnotationSteps();
  if (old?.kind === "photo") setTimeout(() => reviewSaved(s.id), 0);
}

export function cameraReady() {
  return (
    !!captureState.stream &&
    captureState.stream.getVideoTracks().some((t) => t.readyState === "live") &&
    video.readyState >= 2 &&
    video.videoWidth > 0 &&
    video.videoHeight > 0 &&
    (format !== "video" || !videoCameraError(video, captureState.stream.getVideoTracks()[0].getSettings(), Number($("videoRecordFps").value)))
  );
}

export function buttons() {
  for (const id of [
    "studioPolygonMode",
    "studioPolygonClose",
    "studioPolygonUndo",
    "studioPolygonRedo",
    "studioPolygonManual",
    "studioPolygonReset",
    "studioPolygonAnalyze",
  ])
    $(id).disabled = captureState.busy || !captureState.editBlob;
  for (const id of [
    "lightExposure",
    "lightContrast",
    "lightShadows",
    "lightHighlights",
    "annotationLightAuto",
    "annotationLightReset",
  ])
    $(id).disabled = captureState.busy || !captureState.editBlob || !captureState.sourceBlob;
  const s = steps[captureState.index],
    active = !!captureState.rec && captureState.rec.state !== "inactive",
    locked = captureState.busy || active || captureState.opening;
  $("studioOpen").disabled = locked || !!captureState.stream;
  $("studioSetupNext").disabled = locked || !captureState.db;
  $("studioClose").disabled = locked || !captureState.stream;
  $("studioTake").hidden = format === "video";
  $("studioTake").disabled = locked || !cameraReady();
  if (format === "video") {
    $("videoStart").disabled = locked || captureState.videoEditorOpen || !cameraReady() || !captureState.db || s.kind !== "video";
    $("videoStop").disabled = !active;
    $("videoRecordFps").disabled = locked;
    $("videoSampleFps").disabled = locked;
    $("videoCustomFps").disabled = locked;
    $("videoResample").disabled = locked || !captureState.db || s.kind !== "photo";
    $("videoApproval").disabled = locked;
    $("videoAutoBatch").disabled = locked;
    $("videoBatchStart").disabled = locked || !captureState.db || s.kind !== "photo";
    $("videoBatchStop").disabled = !captureState.videoBatchRunning || captureState.inferenceStopping;
    $("videoTimelineStop").disabled = $("videoBatchStop").disabled;
    $("videoImport").disabled = locked || captureState.videoEditorOpen || !captureState.db || s.kind !== "video";
    $("studioNew").disabled = locked || captureState.videoEditorOpen || !captureState.db;
    $("videoLoadFrame").disabled = locked || s.kind !== "photo";
    $("studioNext").disabled = locked;
  }
  $("studioTake").textContent =
    s.kind === "setup" ? "Take test photo" : "Take photo";
  $("studioCaptureHint").textContent = locked
    ? "Camera opening or processing…"
    : !cameraReady()
      ? "Open camera and wait for preview."
      : s.kind === "setup"
        ? "Test photo only — not added to dataset. Ready — continue starts the next step."
        : !captureState.db
          ? "Photo capture available; session storage unavailable, saving may fail."
          : "Camera ready. Take photo, then edit the mask.";
  if (format === "video") $("studioCaptureHint").textContent = active ? "Recording in progress — press Stop recording to finish." : captureState.busy ? "Processing video or selected frame…" : cameraReady() ? "Camera ready — press Start recording." : "Open camera or import video.";
  $("studioPolygonControls").hidden = !captureState.editBlob;
  $("studioAccept").disabled =
    locked || !captureState.db || !$("studioConfirm").checked || !captureState.pending?.passed;
  if (format === "video") $("studioAccept").disabled = locked || !captureState.db || !captureState.records.size;
  $("studioConfirm").disabled = locked || !captureState.pending?.passed;
  $("studioSkip").disabled = locked || !captureState.db || !s.optional;
  $("studioPrev").disabled = locked || captureState.index === 0;
  $("studioNext").disabled =
    locked || captureState.index === steps.length - 1 || !captureState.records.has(s.id);
  $("studioStep").disabled = locked;
  $("studioExport").disabled = locked || !captureState.records.size;
  $("annotationExtract").disabled = captureState.busy || !captureState.records.size;
  if (format === "video") $("studioNext").disabled = locked || captureState.index === steps.length - 1;
  $("studioNew").disabled = locked || captureState.videoEditorOpen || !captureState.db;
  $("studioDiscard").disabled = locked || (!captureState.pending && !captureState.editBlob);

  if(format==="video")window.mouherUnifiedMedia?.();
}

export function clearPreview(preserve = false) {
  captureState.capturedScene = [];
  resetEditor(preserve);
  captureState.reviewGeneration++;
  showQA(null);
  $("studioConfirm").checked = false;
  if (!preserve) displayMask(null);
  $("studioQA").textContent = "";
  captureState.pending = null;
  if (preserve) return;
  if (captureState.previewUrl) URL.revokeObjectURL(captureState.previewUrl);
  captureState.previewUrl = null;
  for (const id of ["studioPhoto", "studioClip"]) {
    $(id).hidden = true;
    $(id).removeAttribute("src");
  }
}

export function showPreview(blob) {
  if (captureState.previewUrl) URL.revokeObjectURL(captureState.previewUrl);
  captureState.previewUrl = URL.createObjectURL(blob);
  const isVideo = blob.type.startsWith("video/");
  $("studioPhoto").hidden = isVideo;
  $("studioClip").hidden = !isVideo;
  $(isVideo ? "studioClip" : "studioPhoto").src = captureState.previewUrl;
  $("annotationShell").hidden = format === "video" ? false : isVideo;
  if (!isVideo) {
    $("annotationShell").classList.add("annotation-expanded");
    updateAnnotationSteps();
  }
}

export function bindCaptureUi() {
  $("studioSubject").addEventListener("change", () => drawGuide(steps[captureState.index]));

  for (const event of ["loadeddata", "canplay", "playing", "resize"])
    video.addEventListener(event, () => buttons());
}
