import { buttons, eco, status } from "./capture-ui.mjs";
import { $, format, steps } from "./configuration.mjs";
import { renderSemanticInspector, syncExtractControls } from "./inspector.mjs";
import { captureState, semanticEditor } from "./state.mjs";

export function initializeSemanticInspector() {
  const extractMode = $("extractMode");
  if (extractMode) extractMode.onchange = syncExtractControls;
  const extractButton = $("annotationExtract");
  if (extractButton)
    extractButton.onclick = async () => {
      if (captureState.busy) return;
      const statusNode = $("annotationExtractStatus");
      const margin = Number($("extractMargin").value) / 100;
      if (!Number.isFinite(margin) || margin < 0 || margin > 0.25) {
        const message = "Crop margin must be between 0 and 25%.";
        status(message);
        if (statusNode) statusNode.textContent = message;
        return;
      }
      const mode = $("extractMode").value;
      const options = {
        session: captureState.session, mode, margin,
        frameFilter: format === "video" ? $("extractFrameFilter").value : "approved",
        prepareGaussian: $("extractGaussian").checked,
        backgroundTreatment: $("extractBackgroundTreatment").value,
        exportForeground: $("extractFullImage").checked,
        exportCrops: $("extractCroppedImage").checked,
        includeOriginalImages: $("extractOriginals").checked,
        exportBackground: $("extractBackground").checked,
        includeMasks: $("extractMasks").checked,
        includeAnnotations: $("extractAnnotations").checked,
      };
      let scope = $("extractScope").value;
      if (mode === "selected") {
        const selectedId = semanticEditor.selectedAnnotationId;
        if (!selectedId) {
          const message =
            "Select a polygon or brush layer in Annotation Layers first.";
          status(message);
          if (statusNode) statusNode.textContent = message;
          return;
        }
        const step = steps[captureState.index]?.id;
        if (!step || !captureState.records.has(step)) {
          const message =
            "Save this frame first so the selected annotation is saved.";
          status(message);
          if (statusNode) statusNode.textContent = message;
          return;
        }
        options.mode = "annotations";
        options.annotationIds = [selectedId];
        options.steps = [step];
        scope = "current";
      } else if (mode === "class") {
        const classId = Number($("extractClass").value);
        if (!Number.isInteger(classId) || classId <= 0) {
          const message = "Choose a foreground class to extract.";
          status(message);
          if (statusNode) statusNode.textContent = message;
          return;
        }
        options.classIds = [classId];
      }
      if (scope === "current" && mode !== "selected") {
        const step = steps[captureState.index]?.id;
        if (!step || !captureState.records.has(step)) {
          const message =
            "Save this frame first before extracting the current frame.";
          status(message);
          if (statusNode) statusNode.textContent = message;
          return;
        }
        options.steps = [step];
      }
      captureState.busy = true;
      buttons();
      status("Extracting selected masks and cropped images locally…");
      if (statusNode)
        statusNode.textContent =
          "Extracting selected masks and cropped images locally…";
      try {
        const result = await eco("extract", options);
        const skipped = result.skipped?.length
          ? " (" + result.skipped.length + " skipped)"
          : "";
        const message =
          "Extracted " +
          result.frames.length +
          " frame" +
          (result.frames.length === 1 ? "" : "s") +
          skipped +
          ": " +
          result.path;
        status(message);
        if (statusNode) statusNode.textContent = message + (result.trainingPath ? " | Gaussian input: " + result.trainingPath : "");
      } catch (error) {
        status(error.message);
        if (statusNode) statusNode.textContent = error.message;
      } finally {
        captureState.busy = false;
        buttons();
      }
    };
  const addButton = $("addSemanticClass");
  if (addButton) {
    addButton.onclick = () => {
      if (captureState.busy) return;
      try {
        semanticEditor.addClass(
          $("newSemanticClass").value,
          $("newSemanticColor").value,
          $("newSemanticRole")?.value || "context",
        );
        $("newSemanticClass").value = "";
        renderSemanticInspector();
      } catch (error) {
        status(error.message);
      }
    };
  }
  const addObject = $("addAnnotationObject");
  if (addObject) {
    addObject.onclick = () => {
      if (captureState.busy) return;
      try {
        const classValue = $("newObjectClass")?.value;
        semanticEditor.addObject(
          $("newAnnotationObject").value,
          classValue ? Number(classValue) : null,
        );
        $("newAnnotationObject").value = "";
        renderSemanticInspector();
      } catch (error) {
        status(error.message);
      }
    };
  }
  renderSemanticInspector();
}
