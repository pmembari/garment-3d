import { buttons, status } from "./capture-ui.mjs";
import { $, token } from "./configuration.mjs";
import { invalidate, requestRender, setView } from "./editor-controls.mjs";
import { baseChanged } from "./editor-state.mjs";
import { ensureLightRendered } from "./lighting.mjs";
import { renderMobileClasses } from "./segmentation.mjs";
import { captureState, palette } from "./state.mjs";

export function renderRegionButtons() {
  const root = $("annotationRegions");
  root.replaceChildren();
  if (!captureState.regionPixels) return;
  palette.forEach((color, k) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent =
      (captureState.selectedRegions?.includes(k) ? "✓ " : "") + "Region " + (k + 1);
    b.style.borderColor = color;
    b.onclick = () => toggleRegion(k);
    root.append(b);
  });
  requestRender();
}

export function toggleRegion(k) {
  if (captureState.busy || !captureState.editBlob) return;
  captureState.mobileResult = null;
  captureState.mobileSelected = [];
  captureState.serverBaseLabels = null;
  renderMobileClasses();
  captureState.selectedRegions = captureState.selectedRegions || [];
  captureState.selectedRegions = captureState.selectedRegions.includes(k)
    ? captureState.selectedRegions.filter((x) => x !== k)
    : [...captureState.selectedRegions, k];
  baseChanged();
  invalidate(true);
  renderRegionButtons();
}

export function bindRegions() {
  $("annotationLoadRegions").onclick = async () => {
    if (captureState.busy || !captureState.editBlob) return;
    captureState.busy = true;
    buttons();
    try {
      if (captureState.sourceBlob) {
        await ensureLightRendered();
        if (captureState.lightRenderedSeq !== captureState.lightEditSeq)
          throw Error("Light preview could not be updated");
      }
      captureState.mobileResult = null;
      captureState.mobileSelected = [];
      captureState.serverBaseLabels = null;
      renderMobileClasses();
      const f = new FormData();
      f.append("image", captureState.editBlob, "capture.jpg");
      const r = await fetch("/api/capture/annotation-regions", {
        method: "POST",
        headers: { "X-Control-Token": token },
        body: f,
      });
      const d = await r.json();
      if (!r.ok) throw Error(d.error);
      const im = new Image();
      im.src = "data:image/png;base64," + d.labels;
      await im.decode();
      const c = document.createElement("canvas");
      const photo = $("studioPhoto");
      c.width = photo.naturalWidth || im.naturalWidth;
      c.height = photo.naturalHeight || im.naturalHeight;
      const ctx = c.getContext("2d", { willReadFrequently: true });
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(im, 0, 0, c.width, c.height);
      const data = ctx.getImageData(0, 0, c.width, c.height).data;
      captureState.regionPixels = Uint8Array.from(
        { length: c.width * c.height },
        (_, n) => data[n * 4],
      );
      captureState.selectedRegions = [];
      baseChanged();
      setView("regions");
      renderRegionButtons();
      invalidate(true);
      status("Select regions to keep. Apply edits to run QA.");
    } catch (e) {
      status(e.message);
    } finally {
      captureState.busy = false;
      buttons();
    }
  };

  $("annotationInvert").onclick = () => {
    if (captureState.busy || !captureState.regionPixels) return;
    captureState.selectedRegions = palette
      .map((_, k) => k)
      .filter((k) => !captureState.selectedRegions?.includes(k));
    baseChanged();
    invalidate(true);
    renderRegionButtons();
  };
}
