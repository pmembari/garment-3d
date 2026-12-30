import { buttons, status } from "./capture-ui.mjs";
import { $, format, subject } from "./configuration.mjs";
import { invalidate, requestRender, setView } from "./editor-controls.mjs";
import { baseChanged } from "./editor-state.mjs";
import { ensureLightRendered } from "./lighting.mjs";
import { analyzeEdit } from "./quality.mjs";
import { captureState, palette } from "./state.mjs";

export function renderMobileClasses() {
  const root = $("mobileClasses");
  root.replaceChildren();
  if (!captureState.mobileResult) return;
  captureState.mobileResult.names.forEach((name, k) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = (captureState.mobileSelected.includes(k) ? "✓ " : "") + name;
    b.style.borderColor = palette[k % palette.length];
    b.style.boxShadow = "inset 4px 0 " + palette[k % palette.length];
    b.disabled = k === 0;
    b.title =
      k === 0 ? "Background is always excluded" : "Toggle foreground class";
    b.onclick = () => toggleMobile(k);
    root.append(b);
  });
}

export function toggleMobile(k) {
  if (
    captureState.busy ||
    !captureState.editBlob ||
    !captureState.mobileResult ||
    k === 0 ||
    k >= captureState.mobileResult.names.length
  )
    return;
  captureState.mobileSelected = captureState.mobileSelected.includes(k)
    ? captureState.mobileSelected.filter((x) => x !== k)
    : [...captureState.mobileSelected, k];
  baseChanged();
  invalidate(true);
  renderMobileClasses();
  requestRender();
}

export async function runMobile(options={}) {
  if (captureState.sourceBlob) {
    await ensureLightRendered();
    if (captureState.lightRenderedSeq !== captureState.lightEditSeq)
      throw Error("Light preview could not be updated");
  }
  const choice = options.choice ?? $("mobileModel").value,
    t = subject.value;
  const model =
    choice === "auto"
      ? ["head", "human", "body", "fullbody", "person", "full_body"].includes(
          t,
        )
        ? "human"
        : null
      : choice === "legacy"
        ? null
        : choice;
  if (!model) {
    captureState.mobileResult = null;
    captureState.autoMobileResult = null;
    captureState.mobileSelected = [];
    baseChanged();
    renderMobileClasses();
    $("mobileStatus").textContent =
      "Manual / GrabCut fallback selected; no neural object model installed.";
    return false;
  }
  $("mobileStatus").textContent =
    "Loading " + model + " model in this browser…";
  const guide = captureState.box || [0.06, 0.06, 0.88, 0.88],
    padding = Number(options.padding ?? $("roiPadding").value) / 100;
  const cacheKey = JSON.stringify([model, guide, padding]);
  captureState.mobileResult =
    captureState.mobileCache.get(cacheKey) ||
    (await window.MouherMobileSegmentation.segment(
      captureState.editBlob,
      model,
      guide,
      padding,
    ));
  captureState.mobileResult.cacheKey = cacheKey;
  captureState.mobileCache.set(cacheKey, captureState.mobileResult);
  if (captureState.mobileCache.size > 8)
    captureState.mobileCache.delete(captureState.mobileCache.keys().next().value);
  captureState.mobileSelected = [1, 2, 3, 4, 5];
  captureState.autoMobileResult = captureState.mobileResult;
  captureState.manualBase = false;
  captureState.reopenedBaseLabels = null;
  captureState.serverBaseLabels = null;
  captureState.selectedRegions = null;
  captureState.seed = null;
  captureState.prompts = [];
  baseChanged();
  renderMobileClasses();
  $("mobileStatus").textContent =
    "MediaPipe " +
    model +
    " · cropped ROI · local inference. Class " +
    (model === "selfie" ? "Person" : "Other") +
    " may include accessories; review manually.";
  return true;
}

export function bindSegmentation() {
  $("mobileRun").onclick = async () => {
    if (captureState.busy || !captureState.editBlob) return;
    captureState.busy = true;
    buttons();
    try {
      await runMobile();
      invalidate(true);
      setView("overlay");
      if(format === "video") {requestRender();status("Segmentation ready. Save & Apply to keep the current mask.");}
      else await analyzeEdit();
    } catch (e) {
      invalidate(true);
      $("mobileStatus").textContent =
        "Model unavailable: " + e.message + " — choose manual fallback.";
      status(e.message);
    } finally {
      captureState.busy = false;
      buttons();
    }
  };
}
