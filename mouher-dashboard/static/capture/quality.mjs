import { capturedQA } from "./api.mjs";
import { ensureAutomaticBase } from "./automatic-base.mjs";
import { buttons, displayMask, eco, status } from "./capture-ui.mjs";
import { $, format, steps } from "./configuration.mjs";
import { save } from "./session.mjs";
import { requestRender } from "./editor-controls.mjs";
import { renderSemanticInspector } from "./inspector.mjs";
import { ensureLightRendered } from "./lighting.mjs";
import { friendlyFailure, showQA, showSceneRows } from "./review.mjs";
import { runMobile } from "./segmentation.mjs";
import { captureState } from "./state.mjs";

export async function analyzeEdit({ autoAccept = true, saveOnly = false } = {}) {
  if (!captureState.editBlob || captureState.draft.length)
    throw Error("Finish the polygon before checking quality");
  if (captureState.sourceBlob) {
    await ensureLightRendered();
    if (captureState.lightRenderedSeq !== captureState.lightEditSeq)
      throw Error("Light preview could not be updated");
  }
  if (!saveOnly && (
    !captureState.manualBase &&
    captureState.selectedRegions === null &&
    !captureState.mobileResult &&
    !captureState.reopenedBaseLabels &&
    !captureState.serverBaseLabels &&
    !captureState.prompts.length &&
    $("mobileModel").value !== "legacy"
  ))
    await runMobile();
  if (captureState.pending?.attempt) {
    try {
      await eco("discard", { session: captureState.session, attempt: captureState.pending.attempt });
    } catch (_) {
      // The attempt may already have been promoted or removed.
    }
  }
  captureState.pending = null;
  $("studioConfirm").checked = false;
  showQA(null);
  status("Checking edited foreground and geometry…");
  const generation = ++captureState.qaGeneration;
  const revision = captureState.annotationRevision;
  if (!saveOnly) await ensureAutomaticBase();
  const result = await capturedQA(captureState.editBlob);
  if (
    window.SemanticAnnotationEngine.isStaleQa(
      { generation, revision },
      { generation: captureState.qaGeneration, revision: captureState.annotationRevision },
    )
  ) {
    if (result.attempt) {
      eco("discard", { session: captureState.session, attempt: result.attempt }).catch(() => {});
    }
    status("Annotations changed while QA was running — check quality again.");
    return;
  }
  captureState.pending = {
    warnings: (result.report.warnings || []).filter(w => !(format === "video" && result.report.geometry?.stage === "video_annotation" && w === "geometry")),
    attempt: result.attempt,
    mask: result.mask,
    revision,
    generation,
    passed:
      result.report.passed &&
      (captureState.editZoom === null || Math.abs(captureState.editZoom - 1) < 0.05),
  };
  const corrected = captureState.dirty && format === "video";
  if(format!=="video")captureState.dirty = false;
  showQA(result.report, captureState.editZoom, captureState.pending.passed);
  showSceneRows(result.report.sceneObjects);
  displayMask(result.mask);
  $("studioQA").textContent = JSON.stringify(
    { ...result.report, reportedZoom: captureState.editZoom },
    null,
    2,
  );
  status(
    captureState.pending.passed
      ? steps[captureState.index].kind === "setup"
        ? "Test photo passed. Ready — continue to the next step."
        : "Photo passed. Review the mask and approve."
      : friendlyFailure(result.report, captureState.editZoom),
  );
  renderSemanticInspector();
  requestRender();
  if (autoAccept && format === "video" && captureState.pending.attempt) {
    const attempt = captureState.pending.attempt;
    const acceptWhenIdle = () => {
      if (captureState.pending?.attempt !== attempt) return;
      if (captureState.busy) { setTimeout(acceptWhenIdle, 100); return; }
      save("accepted", !corrected && $("videoApproval").value !== "manual" && captureState.pending.passed && !captureState.pending.warnings.length, true, corrected);
    };
    setTimeout(acceptWhenIdle, 0);
  }
}

export function bindQuality() {
  $("studioPolygonAnalyze").onclick = async () => {
    if (captureState.busy || !captureState.editBlob) return;
    captureState.busy = true;
    buttons();
    try {
      if (format === "video") await analyzeEdit({autoAccept:false,saveOnly:true});
      else await analyzeEdit();
    } catch (e) {
      status(e.message);
    } finally {
      captureState.busy = false;
      buttons();
    }
    if (format === "video" && captureState.pending?.attempt) {
      await save("accepted", false, true, true);
    }
  };
}
