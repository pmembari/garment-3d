import { token } from "./configuration.mjs";
import { baseChanged } from "./editor-state.mjs";
import { REGION_BASE_CLASS, captureState } from "./state.mjs";

export async function ensureAutomaticBase() {
  if (captureState.manualBase || captureState.reopenedBaseLabels || captureState.mobileResult || captureState.serverBaseLabels) {
    return;
  }
  if (captureState.selectedRegions && captureState.regionPixels) return;
  const form = new FormData();
  form.append("image", captureState.editBlob, "capture.jpg");
  form.append("box", JSON.stringify(captureState.box || [0.03, 0.03, 0.94, 0.94]));
  form.append("eco", "0");
  form.append("setup_preview", "1");
  form.append("regions", "[]");
  form.append("manual", "0");
  form.append("seed", JSON.stringify(captureState.seed));
  form.append("prompts", JSON.stringify(captureState.prompts));
  form.append("strokes", "[]");
  form.append("selected", "null");
  const r = await fetch("/api/capture/subject-quality", {
    method: "POST",
    headers: { "X-Control-Token": token },
    body: form,
  });
  const d = await r.json();
  if (!r.ok) throw Error(d.error || "Automatic segmentation failed");
  const im = new Image();
  im.src = "data:image/png;base64," + d.mask;
  await im.decode();
  const canvas = document.createElement("canvas");
  canvas.width = im.naturalWidth;
  canvas.height = im.naturalHeight;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(im, 0, 0);
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const labels = new Uint8Array(canvas.width * canvas.height);
  for (let i = 0; i < labels.length; i++) {
    labels[i] = data[i * 4] >= 128 ? REGION_BASE_CLASS : 0;
  }
  captureState.serverBaseLabels = {
    width: canvas.width,
    height: canvas.height,
    labels,
  };
  baseChanged();
}

export async function decodeLabelMask(base64) {
  const im = new Image();
  im.src = "data:image/png;base64," + base64;
  await im.decode();
  const canvas = document.createElement("canvas");
  canvas.width = im.naturalWidth;
  canvas.height = im.naturalHeight;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(im, 0, 0);
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const labels = new Uint8Array(canvas.width * canvas.height);
  for (let i = 0; i < labels.length; i++) labels[i] = data[i * 4];
  return { width: canvas.width, height: canvas.height, labels };
}
