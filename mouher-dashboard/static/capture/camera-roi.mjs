import { buttons, status } from "./capture-ui.mjs";
import { $, selector, video } from "./configuration.mjs";
import { captureState } from "./state.mjs";

export function coords(e) {
  const r = video.getBoundingClientRect();
  const scale = Math.min(
      r.width / video.videoWidth,
      r.height / video.videoHeight,
    ),
    w = video.videoWidth * scale,
    h = video.videoHeight * scale;
  return [
    Math.max(0, Math.min(1, (e.clientX - r.left - (r.width - w) / 2) / w)),
    Math.max(0, Math.min(1, (e.clientY - r.top - (r.height - h) / 2) / h)),
  ];
}

export function showBox() {
  const overlay = $("studioBox");
  overlay.hidden = !captureState.box || !captureState.stream;
  if (!captureState.box || !captureState.stream) return;
  const r = video.getBoundingClientRect(),
    scale = Math.min(
      r.width / video.videoWidth,
      r.height / video.videoHeight,
    ),
    w = video.videoWidth * scale,
    h = video.videoHeight * scale;
  Object.assign(overlay.style, {
    left: (r.width - w) / 2 + captureState.box[0] * w + "px",
    top: (r.height - h) / 2 + captureState.box[1] * h + "px",
    width: captureState.box[2] * w + "px",
    height: captureState.box[3] * h + "px",
  });
  selector.textContent =
    "Keep the whole subject inside the outline. Drag to adjust if needed.";
}

export function bindCameraRoi() {
  video.addEventListener("pointerdown", (e) => {
    if (captureState.busy || !captureState.stream || !video.videoWidth) return;
    captureState.drag = coords(e);
    video.setPointerCapture(e.pointerId);
  });

  video.addEventListener("pointerup", (e) => {
    if (!captureState.drag) return;
    const p = coords(e),
      next = [
        Math.min(p[0], captureState.drag[0]),
        Math.min(p[1], captureState.drag[1]),
        Math.abs(p[0] - captureState.drag[0]),
        Math.abs(p[1] - captureState.drag[1]),
      ];
    captureState.drag = null;
    if (next[2] < 0.08 || next[3] < 0.08) {
      status(
        "Drag from one corner to the opposite corner; a tap does not select a subject.",
      );
      return;
    }
    if (captureState.pointerSelecting) {
      captureState.pointerROI = next;
      captureState.pointerSelecting = false;
      captureState.pointerZero = null;
      $("pointerStatus").textContent =
        "Pointer ROI selected. Calibrate at front.";
      return;
    }
    captureState.box = next;
    showBox();
    buttons();
  });

  video.addEventListener("pointercancel", () => {
    captureState.drag = null;
  });

  window.addEventListener("resize", showBox);
}
