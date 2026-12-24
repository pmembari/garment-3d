import { showPreview, status } from "./capture-ui.mjs";
import { $ } from "./configuration.mjs";
import { invalidate } from "./editor-controls.mjs";
import { baseChanged } from "./editor-state.mjs";
import { renderRegionButtons } from "./regions.mjs";
import { paintAnnotation } from "./renderer.mjs";
import { renderMobileClasses } from "./segmentation.mjs";
import { captureState } from "./state.mjs";

export function resetLightState(blob = null) {
  captureState.sourceBlob = blob;
  captureState.lightAdjust = window.MouherLightAdjust.defaults();
  captureState.lightEditSeq++;
  captureState.lightRenderedSeq = captureState.lightEditSeq;
  captureState.lightRenderVersion++;
  clearTimeout(captureState.lightRenderTimer);
  captureState.lightRenderTimer = null;
  captureState.lightRenderJob = null;
  syncLightControls();
}

export function syncLightControls() {
  const adjust = window.MouherLightAdjust.normalize(captureState.lightAdjust);
  for (const key of window.MouherLightAdjust.FIELDS) {
    const input = $("light" + key[0].toUpperCase() + key.slice(1));
    const output = input ? $(input.id + "Value") : null;
    if (input) input.value = String(adjust[key]);
    if (output)
      output.textContent = (adjust[key] > 0 ? "+" : "") + adjust[key];
  }
  updateLightStatus();
}

export function updateLightStatus() {
  const node = $("annotationLightStatus");
  if (!node) return;
  node.textContent = captureState.sourceBlob
    ? window.MouherLightAdjust.describe(captureState.lightAdjust)
    : "Original capture (no light edits)";
}

export async function loadBlobImage(blob) {
  const url = URL.createObjectURL(blob);
  const im = new Image();
  im.src = url;
  try {
    if (typeof im.decode === "function") await im.decode();
    else
      await new Promise((resolve, reject) => {
        im.onload = resolve;
        im.onerror = () => reject(Error("Image decode failed"));
      });
  } finally {
    URL.revokeObjectURL(url);
  }
  return im;
}

export async function waitPhotoLoaded() {
  const im = $("studioPhoto");
  if (typeof im.decode === "function") {
    try {
      await im.decode();
    } catch (_) {
      // The load event still drives the annotation repaint.
    }
    return im;
  }
  if (im.complete && im.naturalWidth) return im;
  await new Promise((resolve) => {
    im.addEventListener("load", resolve, { once: true });
    im.addEventListener("error", resolve, { once: true });
  });
  return im;
}

export async function renderLightBlob(blob, adjust) {
  if (
    !blob ||
    !window.MouherLightAdjust ||
    window.MouherLightAdjust.isIdentity(adjust)
  )
    return blob;
  const im = await loadBlobImage(blob);
  const canvas = document.createElement("canvas");
  canvas.width = im.naturalWidth;
  canvas.height = im.naturalHeight;
  if (!canvas.width || !canvas.height) throw Error("Invalid image dimensions");
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(im, 0, 0);
  const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
  window.MouherLightAdjust.applyInPlace(imageData.data, adjust);
  ctx.putImageData(imageData, 0, 0);
  const out = await new Promise((resolve, reject) =>
    canvas.toBlob(
      (encoded) =>
        encoded ? resolve(encoded) : reject(Error("Photo encoding failed")),
      "image/jpeg",
      0.95,
    ),
  );
  canvas.width = canvas.height = 0;
  return out;
}

export function clearDerivedForLight() {
  captureState.mobileResult = null;
  captureState.autoMobileResult = null;
  captureState.mobileCache.clear();
  captureState.serverBaseLabels = null;
  captureState.selectedRegions = null;
  captureState.regionPixels = null;
  baseChanged();
  renderMobileClasses();
  renderRegionButtons();
}

export function scheduleLightRender(delay = 70) {
  if (!captureState.sourceBlob) return null;
  clearTimeout(captureState.lightRenderTimer);
  captureState.lightRenderTimer = null;
  const version = ++captureState.lightRenderVersion;
  const run = async () => {
    try {
      const blob = await renderLightBlob(captureState.sourceBlob, captureState.lightAdjust);
      if (version !== captureState.lightRenderVersion) return;
      showPreview(blob);
      captureState.editBlob = blob;
      await waitPhotoLoaded();
      if (version !== captureState.lightRenderVersion) return;
      captureState.lightRenderedSeq = captureState.lightEditSeq;
      captureState.lightRenderJob = null;
      updateLightStatus();
      paintAnnotation();
    } catch (error) {
      if (version === captureState.lightRenderVersion) {
        captureState.lightRenderJob = null;
        status("Light preview failed: " + error.message);
      }
    }
  };
  if (delay <= 0) {
    captureState.lightRenderJob = run();
    return captureState.lightRenderJob;
  }
  captureState.lightRenderTimer = setTimeout(() => {
    captureState.lightRenderTimer = null;
    captureState.lightRenderJob = run();
  }, delay);
  return null;
}

export async function ensureLightRendered() {
  if (!captureState.sourceBlob) return;
  if (captureState.lightRenderTimer) {
    clearTimeout(captureState.lightRenderTimer);
    captureState.lightRenderTimer = null;
    await scheduleLightRender(0);
    return;
  }
  if (captureState.lightRenderJob) await captureState.lightRenderJob;
  if (captureState.lightRenderedSeq !== captureState.lightEditSeq) await scheduleLightRender(0);
}

export function setLightAdjust(value, options = {}) {
  if (!captureState.sourceBlob) return;
  const next = window.MouherLightAdjust.normalize(value);
  if (
    window.MouherLightAdjust.FIELDS.every(
      (key) => next[key] === captureState.lightAdjust[key],
    )
  ) {
    syncLightControls();
    return;
  }
  captureState.lightAdjust = next;
  captureState.lightEditSeq++;
  syncLightControls();
  clearDerivedForLight();
  invalidate(
    true,
    options.message || "Lighting changed — run quality checks again",
  );
  scheduleLightRender(options.immediate ? 0 : 70);
}

export async function autoLightFromSource() {
  const im = await loadBlobImage(captureState.sourceBlob);
  const scale = Math.min(1, 512 / Math.max(im.naturalWidth, im.naturalHeight));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(im.naturalWidth * scale));
  canvas.height = Math.max(1, Math.round(im.naturalHeight * scale));
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(im, 0, 0, canvas.width, canvas.height);
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const next = window.MouherLightAdjust.autoAdjust(data);
  canvas.width = canvas.height = 0;
  return next;
}

export function bindLighting() {
  document.querySelectorAll("[data-light-adjust]").forEach((input) => {
    input.addEventListener("input", () => {
      if (captureState.busy || !captureState.sourceBlob) {
        syncLightControls();
        return;
      }
      setLightAdjust({
        ...captureState.lightAdjust,
        [input.dataset.lightAdjust]: Number(input.value),
      });
    });
  });

  $("annotationLightAuto").onclick = async () => {
    if (captureState.busy || !captureState.sourceBlob) return;
    try {
      const next = await autoLightFromSource();
      setLightAdjust(next, {
        immediate: true,
        message: window.MouherLightAdjust.isIdentity(next)
          ? "Auto light kept original exposure — run quality checks again"
          : "Auto light applied — run quality checks again",
      });
      status("Auto light: " + window.MouherLightAdjust.describe(next));
    } catch (error) {
      status("Auto light failed: " + error.message);
    }
  };

  $("annotationLightReset").onclick = () => {
    if (captureState.busy || !captureState.sourceBlob) return;
    setLightAdjust(window.MouherLightAdjust.defaults(), {
      immediate: true,
      message: "Light edits cleared — run quality checks again",
    });
  };
}
