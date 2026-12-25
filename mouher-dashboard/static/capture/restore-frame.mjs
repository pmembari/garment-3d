import { from64 } from "./api.mjs";
import { decodeLabelMask } from "./automatic-base.mjs";
import { buttons, status } from "./capture-ui.mjs";
import { $, format } from "./configuration.mjs";
import { setTool, setView } from "./editor-controls.mjs";
import { baseChanged } from "./editor-state.mjs";
import { renderSemanticInspector } from "./inspector.mjs";
import { syncLightControls } from "./lighting.mjs";
import { drawPolygons } from "./overlay.mjs";
import { renderRegionButtons } from "./regions.mjs";
import { paintAnnotation } from "./renderer.mjs";
import { renderMobileClasses } from "./segmentation.mjs";
import { captureState, semanticEditor } from "./state.mjs";

export async function restoreSavedFrame(d) {
  if (!d || !d.annotationState) return false;
  try {
    const active=semanticEditor.activeClassId;
    semanticEditor.importState(d.annotationState);
    if(format==="video" && semanticEditor.getClass(active))semanticEditor.setActiveClass(active);
  } catch (e) {
    status("Saved annotations could not be restored: " + e.message);
    return false;
  }
  const savedImage = from64(d.image, "image/jpeg");
  const savedAdjust = window.MouherLightAdjust.normalize(
    d.lightAdjustments ?? d.record?.quality?.lightAdjustments,
  );
  const hasSource =
    typeof d.sourceImage === "string" && d.sourceImage.length > 0;
  captureState.sourceBlob = hasSource ? from64(d.sourceImage, "image/jpeg") : savedImage;
  captureState.lightAdjust = hasSource
    ? savedAdjust
    : window.MouherLightAdjust.defaults();
  captureState.editBlob = savedImage;
  captureState.lightEditSeq++;
  captureState.lightRenderedSeq = captureState.lightEditSeq;
  captureState.lightRenderVersion++;
  clearTimeout(captureState.lightRenderTimer);
  captureState.lightRenderTimer = null;
  captureState.lightRenderJob = null;
  syncLightControls();
  captureState.editZoom = null;
  captureState.manualBase = false;
  captureState.mobileResult = null;
  captureState.autoMobileResult = null;
  captureState.mobileSelected = [];
  captureState.serverBaseLabels = null;
  captureState.reopenedBaseLabels = null;
  $("mobileClasses").replaceChildren();
  if (d.baseMask) {
    try {
      captureState.reopenedBaseLabels = await decodeLabelMask(d.baseMask);
    } catch (e) {
      status("Saved base mask could not be restored: " + e.message);
    }
  }
  captureState.draft = [];
  captureState.prompts = [];
  captureState.selectedRegions = null;
  captureState.regionPixels = null;
  captureState.vertex = null;
  captureState.gesture = null;
  captureState.brushCursor = null;
  captureState.dirty = false;
  captureState.annotationRevision = 0;
  captureState.qaGeneration++;
  baseChanged();
  $("studioPolygonEditor").hidden = false;
  $("annotationShell").hidden = false;
  if(format!=="video"){setTool("select");setView("overlay");}
  captureState.temporal=d.record?.temporal || null;
  renderMobileClasses();
  renderRegionButtons();
  renderSemanticInspector();
  drawPolygons();
  paintAnnotation();
  if(format==="video")window.mouherRestoreDraft?.(d.record?.step);
  buttons();
  return true;
}
