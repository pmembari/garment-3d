import { status } from "./capture-ui.mjs";
import { invalidate, requestRender } from "./editor-controls.mjs";
import { renderSemanticInspector } from "./inspector.mjs";
import { classColor } from "./renderer.mjs";
import { captureState, semanticEditor } from "./state.mjs";

export function annotationColor(annotation) {
  if (annotation.operation === "exclude") return "#fb7185";
  return classColor(annotation.classId, "#4ade80");
}

export function selectAnnotation(id) {
  semanticEditor.select(id);
  captureState.vertex = null;
  renderSemanticInspector();
  requestRender();
}

export function deleteAnnotation(id) {
  if (captureState.busy) return;
  try {
    if (semanticEditor.deleteAnnotation(id)) {
      captureState.vertex = null;
      invalidate(true);
    }
  } catch (e) {
    status(e.message);
  }
}

export function reclassifyAnnotation(id, classId) {
  if (captureState.busy) return;
  try {
    semanticEditor.reclassify(id, classId);
    invalidate(true);
  } catch (e) {
    status(e.message);
  }
}

export function closePolygon() {
  if (captureState.busy || captureState.draft.length < 3) return;
  try {
    const exclude = captureState.mode === "exclude";
    semanticEditor.addAnnotation("polygon", captureState.draft.map((p) => [...p]), {
      classId: exclude ? 0 : semanticEditor.activeClassId,
      operation: exclude ? "exclude" : "include",
      objectId: exclude ? null : semanticEditor.activeObjectId,
    });
    captureState.draft = [];
    captureState.vertex = null;
    invalidate(true);
  } catch (e) {
    status(e.message);
  }
}
