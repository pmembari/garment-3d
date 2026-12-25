import { analyzeEdit } from "./quality.mjs";
import { save } from "./session.mjs";
import { setView } from "./editor-controls.mjs";
import { buttons, eco, status } from "./capture-ui.mjs";
import { $, format, steps } from "./configuration.mjs";
import { renderSemanticInspector, syncExtractControls } from "./inspector.mjs";
import { captureState, semanticEditor } from "./state.mjs";

export function initializeSemanticInspector() {
  const extractMode = $("extractMode");
  if (extractMode) extractMode.onchange = syncExtractControls;
  const effectiveMode=()=>$("extractMode").value==="view"?(captureState.view==="subject"?"subject":"foreground"):$("extractMode").value;
  $("previewExportMask").onclick=async()=>{if(captureState.busy)return;const mode=effectiveMode();if(!["foreground","subject"].includes(mode)){status("Choose Foreground or Subject for exact mask preview");return;}if(captureState.dirty||captureState.draft.length){status("Save keyframe before verifying the disk export");return;}try{const d=await eco("export-preview",{session:captureState.session,steps:[steps[captureState.index].id],mode,backgroundTreatment:$("extractGaussian").checked?"black":$("extractBackgroundTreatment").value});const im=$("actualExportPreview");im.src="data:image/png;base64,"+d.png;im.hidden=false;setView(mode);$("annotationExtractStatus").textContent="Actual backend PNG: "+d.width+" × "+d.height+" · "+d.foregroundPixels+" foreground pixels · "+(d.changedPixels??"unknown")+" pixels differ from stored mask";}catch(e){status(e.message);}};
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
      const mode = effectiveMode();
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
      if(scope==="range"){options.steps=window.mouherSelectedFrames?.()||[];if(!options.steps.length){status("Select timeline frames first");return;}}
      if(format==="video"&&(captureState.dirty||captureState.draft.length)){
        if(captureState.draft.length){status("Finish or cancel the unfinished polygon before export");return;}
        if(!confirm("Save current annotation changes before export?"))return;
        captureState.busy=true;buttons();
        try{await analyzeEdit({autoAccept:false,saveOnly:true});if(!captureState.pending?.attempt)throw Error("No saved mask");}catch(e){status(e.message);return;}finally{captureState.busy=false;buttons();}
        if(!await save("accepted",false,true,true)){status("Save failed; export cancelled");return;}
      }
      if(format==="video"){const ids=options.steps||(scope==="current"||mode==="selected"?[steps[captureState.index]?.id]:steps.filter(s=>s.kind==="photo").map(s=>s.id));const drafts=ids.filter(id=>window.mouherHasDraft?.(id));if(drafts.length){status("Save remaining drafts before export: "+drafts.join(", "));if(statusNode)statusNode.textContent="Unsaved drafts: "+drafts.join(", ");return;}}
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
        const diag=await eco("diagnostics",{session:options.session});if(!diag.exists)throw Error("Session missing: "+diag.path+" — use Open project to reconnect");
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
        if (statusNode) statusNode.textContent = message + (result.trainingPath ? " | Gaussian input: " + result.trainingPath : "") + (result.skipped?.length?" | "+result.skipped.map(x=>x.step+": "+x.reason).join("; "):"");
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
