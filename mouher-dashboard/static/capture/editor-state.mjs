import { $ } from "./configuration.mjs";
import { setTool, setView } from "./editor-controls.mjs";
import { resetLightState } from "./lighting.mjs";
import { captureState, preview, semanticEditor, svg } from "./state.mjs";

export function baseChanged() {
  captureState.baseRevision++;
  captureState.baseCache = { key: null, labels: null };
}

export function currentBrushSize() {
  return Math.max(
    0.001,
    Math.min(0.2, Number($("annotationBrush").value) / 500),
  );
}

export function resetEditor(preserve = false) {
  captureState.mobileResult = null;
  captureState.autoMobileResult = null;
  captureState.mobileSelected = [];
  captureState.mobileCache.clear();
  $("mobileClasses").replaceChildren();
  $("mobileStatus").textContent = "Models load on demand in this browser.";
  captureState.editBlob = null;
  captureState.editZoom = null;
  resetLightState();
  captureState.draft = [];
  captureState.draftCursor=null;captureState.aiSelection=null;
  captureState.seed = null;
  captureState.manualBase = false;
  captureState.dirty = false;
  captureState.prompts = [];
  captureState.selectedRegions = null;
  captureState.regionPixels = null;
  captureState.gesture = null;
  captureState.vertex = null;
  captureState.brushCursor = null;
  captureState.reopenedBaseLabels = null;
  captureState.serverBaseLabels = null;
  captureState.annotationRevision = 0;
  captureState.qaGeneration++;
  semanticEditor.importState({ version: 2 });
  baseChanged();
  if (preserve) return;
  captureState.view = "overlay";
  setView("overlay");
  setTool("select");
  $("annotationShell").hidden = true;
  $("annotationShell").classList.remove("annotation-expanded");
  if (document.fullscreenElement === $("annotationShell"))
    document.exitFullscreen().catch(() => {});
  $("studioPolygonEditor").hidden = true;
  svg.replaceChildren();
  $("annotationRegions").replaceChildren();
  $("semanticClasses").replaceChildren();
  $("annotationObjects").replaceChildren();
  $("annotationLayers").replaceChildren();
  preview.width = preview.height = 1;
}

export function checkpoint() {
  semanticEditor.checkpoint();
}
