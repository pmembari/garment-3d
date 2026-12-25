import { $ } from "./configuration.mjs";
import { requestRender, setTool, setView } from "./editor-controls.mjs";
import { currentBrushSize } from "./editor-state.mjs";
import { REGION_BASE_CLASS, captureState, palette, preview, semanticEditor } from "./state.mjs";

export function classColor(value, fallback = "#4ade80") {
  return semanticEditor.getClass(value)?.color || fallback;
}

export function getBaseLabels(width, height) {
  const key = width + "x" + height + ":" + captureState.baseRevision;
  if (captureState.baseCache.key === key && captureState.baseCache.labels) return captureState.baseCache.labels;
  let labels = new Uint8Array(width * height);
  const guide = captureState.box || [0.06, 0.06, 0.88, 0.88];
  if (captureState.manualBase) {
    // Start from an empty manual mask.
  } else if (captureState.mobileResult && captureState.selectedRegions === null) {
    const mapped = window.SemanticAnnotationEngine.mapMobileLabels(
      captureState.mobileResult,
      captureState.mobileSelected,
      guide,
    );
    labels = window.SemanticAnnotationEngine.resampleLabels(
      mapped.labels,
      mapped.width,
      mapped.height,
      width,
      height,
    );
  } else if (captureState.selectedRegions && captureState.regionPixels) {
    const im = $("studioPhoto");
    const ow = im.naturalWidth || width,
      oh = im.naturalHeight || height;
    const selected = new Set(captureState.selectedRegions);
    for (let y = 0; y < height; y++) {
      const sy = Math.min(oh - 1, Math.floor(((y + 0.5) * oh) / height));
      for (let x = 0; x < width; x++) {
        const sx = Math.min(ow - 1, Math.floor(((x + 0.5) * ow) / width));
        if (selected.has(captureState.regionPixels[sy * ow + sx])) {
          labels[y * width + x] = REGION_BASE_CLASS;
        }
      }
    }
  } else if (captureState.reopenedBaseLabels) {
    labels = window.SemanticAnnotationEngine.resampleLabels(
      captureState.reopenedBaseLabels.labels,
      captureState.reopenedBaseLabels.width,
      captureState.reopenedBaseLabels.height,
      width,
      height,
    );
  } else if (captureState.serverBaseLabels) {
    const scaled = window.SemanticAnnotationEngine.resampleLabels(
      captureState.serverBaseLabels.labels,
      captureState.serverBaseLabels.width,
      captureState.serverBaseLabels.height,
      width,
      height,
    );
    for (let i = 0; i < scaled.length; i++) {
      labels[i] = scaled[i] ? REGION_BASE_CLASS : 0;
    }
  }
  captureState.baseCache = { key, labels };
  return labels;
}

export function paintRegions(c, w, h) {
  const out = c.createImageData(w, h);
  if (captureState.mobileResult) {
    const m = captureState.mobileResult;
    const keep = new Set(captureState.mobileSelected);
    const guide = captureState.box || [0.06, 0.06, 0.88, 0.88];
    for (let y = 0; y < h; y++) {
      const v = (y + 0.5) / h;
      for (let x = 0; x < w; x++) {
        const u = (x + 0.5) / w;
        const k =
          m.labels[
            Math.min(m.height - 1, Math.floor(v * m.height)) * m.width +
              Math.min(m.width - 1, Math.floor(u * m.width))
          ];
        const outside =
          u < guide[0] ||
          u >= guide[0] + guide[2] ||
          v < guide[1] ||
          v >= guide[1] + guide[3];
        let color;
        if (outside) color = [96, 96, 110, 150];
        else if (k === 0 || k === 255) color = [12, 16, 24, 230];
        else {
          const v2 = parseInt(palette[k % palette.length].slice(1), 16);
          color = [
            v2 >> 16,
            (v2 >> 8) & 255,
            v2 & 255,
            keep.has(k) ? 220 : 65,
          ];
        }
        out.data.set(color, (y * w + x) * 4);
      }
    }
    c.putImageData(out, 0, 0);
    return;
  }
  if (captureState.regionPixels) {
    const im = $("studioPhoto");
    const ow = im.naturalWidth || w,
      oh = im.naturalHeight || h;
    const selected = new Set(captureState.selectedRegions || []);
    for (let y = 0; y < h; y++) {
      const sy = Math.min(oh - 1, Math.floor(((y + 0.5) * oh) / h));
      for (let x = 0; x < w; x++) {
        const sx = Math.min(ow - 1, Math.floor(((x + 0.5) * ow) / w));
        const k = captureState.regionPixels[sy * ow + sx];
        const v = parseInt(palette[k % palette.length].slice(1), 16);
        out.data.set(
          [v >> 16, (v >> 8) & 255, v & 255, selected.has(k) ? 220 : 85],
          (y * w + x) * 4,
        );
      }
    }
    c.putImageData(out, 0, 0);
  }
}

export function paintAnnotation() {
  const im = $("studioPhoto");
  if (!im.naturalWidth || im.hidden) return;
  const scale = Math.min(
    1,
    (["foreground","subject","binary","semantic"].includes(captureState.view)?Math.max(im.naturalWidth,im.naturalHeight):768) / Math.max(im.naturalWidth, im.naturalHeight),
  );
  const w = Math.max(1, Math.round(im.naturalWidth * scale));
  const h = Math.max(1, Math.round(im.naturalHeight * scale));
  if (preview.width !== w) preview.width = w;
  if (preview.height !== h) preview.height = h;
  const c = preview.getContext("2d", { willReadFrequently: true });
  c.clearRect(0, 0, w, h);
  $("annotationDimensions").textContent =
    im.naturalWidth + " × " + im.naturalHeight;
  if (captureState.view === "original") return;
  if (captureState.view === "regions") {
    paintRegions(c, w, h);
    return;
  }
  const base = getBaseLabels(w, h);
  const composed = semanticEditor.compose({
    width: w,
    height: h,
    baseLabels: base,
  });
  const opacity = Number($("annotationOpacity").value) / 100;
  if (captureState.view === "overlay" || captureState.view === "semantic") {
    const out = c.createImageData(w, h);
    if (captureState.view === "semantic") {
      c.fillStyle = "#0b1020";
      c.fillRect(0, 0, w, h);
    }
    for (let i = 0; i < composed.labels.length; i++) {
      const label = composed.labels[i];
      if (!label) continue;
      const cls = semanticEditor.getClass(label);
      if (!cls || cls.visible === false) continue;
      const v = parseInt(cls.color.slice(1), 16);
      out.data.set(
        [
          v >> 16,
          (v >> 8) & 255,
          v & 255,
          Math.round((captureState.view === "semantic" ? 0.88 : opacity) * 255),
        ],
        i * 4,
      );
    }
    c.putImageData(out, 0, 0);
    return;
  }
  if (captureState.view === "binary") {
    const out = c.createImageData(w, h);
    for (let i = 0; i < composed.binary.length; i++) {
      const v = composed.binary[i] ? 255 : 0;
      out.data.set([v, v, v, 255], i * 4);
    }
    c.putImageData(out, 0, 0);
    return;
  }
  if (captureState.view === "foreground" || captureState.view === "subject") {
    c.drawImage(im, 0, 0, w, h);
    const img = c.getImageData(0, 0, w, h);
    const keep = captureState.view === "subject" ? composed.subject : composed.binary;
    for (let i = 0; i < keep.length; i++) {
      if (keep[i]) continue;
      const x = i % w,
        y = Math.floor(i / w);
      const k = (Math.floor(x / 16) + Math.floor(y / 16)) % 2 ? 42 : 64;
      img.data.set([k, k, k, 255], i * 4);
    }
    c.putImageData(img, 0, 0);
    return;
  }
  if (captureState.view === "instances") {
    const out = c.createImageData(w, h);
    for (let i = 0; i < composed.instances.length; i++) {
      if (!composed.binary[i]) {
        out.data.set([11, 15, 25, 255], i * 4);
        continue;
      }
      const idx = composed.instances[i];
      if (!idx || idx === 255) {
        out.data.set([110, 116, 139, 255], i * 4);
        continue;
      }
      const v = parseInt(
        palette[(idx - 1) % palette.length].slice(1),
        16,
      );
      out.data.set([v >> 16, (v >> 8) & 255, v & 255, 255], i * 4);
    }
    c.putImageData(out, 0, 0);
  }
}

export function bindRenderer() {
  $("studioPhoto").addEventListener("load", paintAnnotation);

  document.querySelectorAll("[data-annotation-tool]").forEach(
    (b) =>
      (b.onclick = () => {
        if (!captureState.busy && captureState.editBlob) setTool(b.dataset.annotationTool);
      }),
  );

  document
    .querySelectorAll("[data-annotation-view]")
    .forEach((b) => (b.onclick = () => setView(b.dataset.annotationView)));

  $("annotationOpacity").oninput = paintAnnotation;

  $("annotationBrush").oninput = () => {
    $("annotationBrush").setAttribute(
      "aria-valuetext",
      Math.round(currentBrushSize() * 1000) + " normalized brush diameter",
    );
    requestRender();
  };
}
