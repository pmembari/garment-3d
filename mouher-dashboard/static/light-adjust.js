/*
 * Capture light and luminance adjustments.
 *
 * Adjustments are a small normalized recipe (exposure, contrast, shadows,
 * highlights in [-100, 100]) applied to an image before quality assurance.
 * The math is deterministic and shared between the browser editor and tests.
 */
(function (root) {
  "use strict";

  const FIELDS = ["exposure", "contrast", "shadows", "highlights"];
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const clamp01 = (value) => clamp(value, 0, 1);

  function defaults() {
    return { exposure: 0, contrast: 0, shadows: 0, highlights: 0 };
  }

  function normalize(value) {
    const out = defaults();
    if (!value || typeof value !== "object") return out;
    for (const key of FIELDS) {
      const raw = Number(value[key]);
      if (!Number.isFinite(raw)) continue;
      out[key] = Math.round(clamp(raw, -100, 100));
    }
    return out;
  }

  function isIdentity(value) {
    const adjust = normalize(value);
    return FIELDS.every((key) => adjust[key] === 0);
  }

  function buildLut(value) {
    const adjust = normalize(value);
    const lut = new Uint8ClampedArray(256);
    const gain = Math.pow(2, adjust.exposure / 100);
    const contrast = 1 + (adjust.contrast / 100) * 0.6;
    const shadows = adjust.shadows / 100;
    const highlights = adjust.highlights / 100;
    for (let x = 0; x < 256; x++) {
      let v = (x / 255) * gain;
      v = clamp01(0.5 + (v - 0.5) * contrast);
      const shadowWeight = clamp01(1 - v / 0.65);
      if (shadows > 0) {
        v = clamp01(v + shadows * 0.4 * shadowWeight * (1 - v));
      } else if (shadows < 0) {
        v = clamp01(v + shadows * 0.4 * shadowWeight * v);
      }
      const highlightWeight = clamp01((v - 0.35) / 0.65);
      if (highlights > 0) {
        v = clamp01(v + highlights * 0.4 * highlightWeight * (1 - v));
      } else if (highlights < 0) {
        v = clamp01(v + highlights * 0.4 * highlightWeight * v);
      }
      lut[x] = Math.round(clamp01(v) * 255);
    }
    return lut;
  }

  function applyInPlace(rgba, value) {
    if (!rgba || !rgba.length || isIdentity(value)) return rgba;
    const lut = buildLut(value);
    for (let i = 0; i < rgba.length; i += 4) {
      rgba[i] = lut[rgba[i]];
      rgba[i + 1] = lut[rgba[i + 1]];
      rgba[i + 2] = lut[rgba[i + 2]];
    }
    return rgba;
  }

  function apply(rgba, value) {
    const copy = new Uint8ClampedArray(rgba);
    return applyInPlace(copy, value);
  }

  function autoAdjust(rgba) {
    const result = defaults();
    if (!rgba || rgba.length < 4) return result;
    const histogram = new Uint32Array(256);
    let count = 0;
    const pixels = Math.floor(rgba.length / 4);
    const stride = Math.max(1, Math.floor(pixels / 200000));
    for (let index = 0; index < pixels; index += stride) {
      const i = index * 4;
      const luma = Math.round(
        0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2],
      );
      histogram[luma]++;
      count++;
    }
    if (!count) return result;
    const percentile = (fraction) => {
      const target = Math.max(1, Math.ceil(count * fraction));
      let seen = 0;
      for (let value = 0; value < 256; value++) {
        seen += histogram[value];
        if (seen >= target) return value;
      }
      return 255;
    };
    const median = percentile(0.5);
    const low = percentile(0.05);
    const high = percentile(0.95);
    const shadowPixels =
      histogram.slice(0, 13).reduce((sum, n) => sum + n, 0) / count;
    const highlightPixels =
      histogram.slice(250).reduce((sum, n) => sum + n, 0) / count;
    const range = high - low;

    let target = null;
    if (median < 85) target = 115;
    else if (median > 175) target = 150;
    result.exposure =
      target === null
        ? 0
        : Math.round(clamp(Math.log2(target / Math.max(median, 4)) * 100, -85, 85));

    if (range >= 8 && range < 80) result.contrast = 12;
    else if (range > 210) result.contrast = -8;

    if (shadowPixels > 0.06 || median < 90) {
      result.shadows = clamp(
        Math.round(
          Math.max(shadowPixels * 70, (90 - median) * 0.45),
        ),
        0,
        45,
      );
    }

    if (highlightPixels > 0.03 || median > 190) {
      result.highlights = clamp(
        -Math.round(
          Math.max(highlightPixels * 90, (median - 190) * 0.6),
        ),
        -45,
        0,
      );
    }
    return normalize(result);
  }

  function describe(value) {
    const adjust = normalize(value);
    if (isIdentity(adjust)) return "Original capture (no light edits)";
    const labels = {
      exposure: "Exposure",
      contrast: "Contrast",
      shadows: "Shadows",
      highlights: "Highlights",
    };
    return FIELDS.filter((key) => adjust[key] !== 0)
      .map(
        (key) =>
          labels[key] + (adjust[key] > 0 ? " +" : " ") + adjust[key],
      )
      .join(", ");
  }

  const api = {
    FIELDS,
    defaults,
    normalize,
    isIdentity,
    buildLut,
    applyInPlace,
    apply,
    autoAdjust,
    describe,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) root.MouherLightAdjust = api;
})(typeof window !== "undefined" ? window : globalThis);
