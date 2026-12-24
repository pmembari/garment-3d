import { status } from "./capture-ui.mjs";
import { $ } from "./configuration.mjs";
import { invalidate, requestRender } from "./editor-controls.mjs";
import { annotationColor, deleteAnnotation, reclassifyAnnotation, selectAnnotation } from "./selection.mjs";
import { semanticEditor } from "./state.mjs";

export function makeButton(text, className = "") {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = text;
  if (className) b.className = className;
  return b;
}

export function populateClassSelect(select, includeBackground = true) {
  for (const cls of semanticEditor.classes) {
    if (!includeBackground && cls.id === 0) continue;
    const option = document.createElement("option");
    option.value = String(cls.id);
    option.textContent = cls.name;
    select.append(option);
  }
}

export function syncExtractControls() {
  const modeSelect = $("extractMode");
  if (!modeSelect) return;
  const classSelect = $("extractClass");
  const previous = classSelect.value;
  classSelect.replaceChildren();
  for (const cls of semanticEditor.classes) {
    if (cls.id === 0) continue;
    const option = document.createElement("option");
    option.value = String(cls.id);
    option.textContent = cls.name;
    classSelect.append(option);
  }
  if (
    [...classSelect.options].some((option) => option.value === previous)
  )
    classSelect.value = previous;
  const mode = modeSelect.value;
  $("extractClassWrap").hidden = mode !== "class";
  const scopeSelect = $("extractScope");
  if (mode === "selected") scopeSelect.value = "current";
  scopeSelect.disabled = mode === "selected";
}

export function renderSemanticInspector() {
  const classRoot = $("semanticClasses");
  const objectRoot = $("annotationObjects");
  const layerRoot = $("annotationLayers");
  if (!classRoot || !layerRoot || !objectRoot) return;
  classRoot.replaceChildren();
  objectRoot.replaceChildren();
  layerRoot.replaceChildren();

  for (const cls of semanticEditor.classes) {
    if (cls.id === 0) continue;
    const row = document.createElement("div");
    row.className = "semantic-class-row";
    row.classList.toggle("active", semanticEditor.activeClassId === cls.id);
    row.style.borderLeft = "5px solid " + cls.color;
    const pick = makeButton(
      (semanticEditor.activeClassId === cls.id ? "✓ " : "") + cls.name,
      "semantic-class-item",
    );
    pick.title = "Use this class for new polygons and brush strokes";
    pick.onclick = () => {
      try {
        semanticEditor.setActiveClass(cls.id);
        renderSemanticInspector();
        requestRender();
      } catch (e) {
        status(e.message);
      }
    };
    const visibility = makeButton(cls.visible === false ? "◌" : "◉");
    visibility.title =
      cls.visible === false ? "Show class on canvas" : "Hide class on canvas";
    visibility.setAttribute("aria-pressed", String(cls.visible !== false));
    visibility.onclick = () => {
      semanticEditor.setClassVisibility(cls.id, cls.visible === false);
      renderSemanticInspector();
      requestRender();
    };
    const role = document.createElement("select");
    role.className = "semantic-role-select";
    for (const value of ["subject", "context"]) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = value === "subject" ? "Subject" : "Context";
      role.append(option);
    }
    role.value = cls.role === "subject" ? "subject" : "context";
    role.title = "Subject classes are included in subject-only QA and masks";
    role.onchange = () => {
      try {
        semanticEditor.setClassRole(cls.id, role.value);
        invalidate(true);
      } catch (e) {
        status(e.message);
      }
    };
    const color = document.createElement("input");
    color.type = "color";
    color.value = cls.color;
    color.title = "Class color";
    color.onchange = () => {
      try {
        semanticEditor.setClassColor(cls.id, color.value);
        renderSemanticInspector();
        requestRender();
      } catch (e) {
        status(e.message);
      }
    };
    row.append(pick, visibility, role, color);
    if (!cls.builtin) {
      const rename = makeButton("✎");
      rename.title = "Rename custom class";
      rename.onclick = () => {
        const next = window.prompt("Rename class", cls.name);
        if (next === null) return;
        try {
          semanticEditor.renameClass(cls.id, next);
          renderSemanticInspector();
        } catch (e) {
          status(e.message);
        }
      };
      const remove = makeButton("×");
      remove.title = "Delete custom class and reassign annotations";
      remove.onclick = () => {
        const options = semanticEditor.classes
          .filter((c) => c.id !== cls.id)
          .map((c) => c.id + " = " + c.name)
          .join("\n");
        const answer = window.prompt(
          "Reassign existing annotations to class id:\n" + options,
          "0",
        );
        if (answer === null) return;
        try {
          const changed = semanticEditor.deleteClass(cls.id, Number(answer));
          if (changed) invalidate(true);
          else {
            renderSemanticInspector();
            requestRender();
          }
        } catch (e) {
          status(e.message);
        }
      };
      row.append(rename, remove);
    }
    classRoot.append(row);
  }

  const activeObjectRow = document.createElement("div");
  activeObjectRow.className = "annotation-object-row";
  const noObject = makeButton(
    (semanticEditor.activeObjectId === null ? "✓ " : "") +
      "No active instance",
    "annotation-object-item",
  );
  noObject.onclick = () => {
    semanticEditor.setActiveObject(null);
    renderSemanticInspector();
  };
  activeObjectRow.append(noObject);
  objectRoot.append(activeObjectRow);
  for (const object of semanticEditor.objects) {
    const row = document.createElement("div");
    row.className = "annotation-object-row";
    row.classList.toggle(
      "active",
      semanticEditor.activeObjectId === object.id,
    );
    const pick = makeButton(
      (semanticEditor.activeObjectId === object.id ? "✓ " : "") +
        object.name,
      "annotation-object-item",
    );
    if (object.classId !== null) {
      const cls = semanticEditor.getClass(object.classId);
      if (cls) pick.style.borderLeft = "5px solid " + cls.color;
    }
    pick.onclick = () => {
      semanticEditor.setActiveObject(object.id);
      renderSemanticInspector();
    };
    const classSelect = document.createElement("select");
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "No class";
    classSelect.append(none);
    populateClassSelect(classSelect, false);
    classSelect.value =
      object.classId === null ? "" : String(object.classId);
    classSelect.onchange = () => {
      try {
        semanticEditor.setObjectClass(
          object.id,
          classSelect.value === "" ? null : Number(classSelect.value),
        );
        renderSemanticInspector();
      } catch (e) {
        status(e.message);
      }
    };
    const rename = makeButton("✎");
    rename.title = "Rename object";
    rename.onclick = () => {
      const next = window.prompt("Rename object", object.name);
      if (next === null) return;
      try {
        semanticEditor.renameObject(object.id, next);
        renderSemanticInspector();
      } catch (e) {
        status(e.message);
      }
    };
    const remove = makeButton("×");
    remove.title = "Delete object (annotations become unassigned)";
    remove.onclick = () => {
      if (!confirm("Delete object " + object.name + "?")) return;
      try {
        semanticEditor.deleteObject(object.id, null);
        invalidate(true);
      } catch (e) {
        status(e.message);
      }
    };
    row.append(pick, classSelect, rename, remove);
    objectRoot.append(row);
  }
  const newObjectClass = $("newObjectClass");
  if (newObjectClass) {
    const previous = newObjectClass.value;
    newObjectClass.replaceChildren();
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "Unassigned";
    newObjectClass.append(none);
    populateClassSelect(newObjectClass, false);
    if ([...newObjectClass.options].some((o) => o.value === previous)) {
      newObjectClass.value = previous;
    }
  }

  const annotations = semanticEditor.annotations;
  for (const [position, annotation] of annotations.entries()) {
    const row = document.createElement("div");
    row.className = "annotation-layer-item";
    row.classList.toggle(
      "selected",
      annotation.id === semanticEditor.selectedAnnotationId,
    );
    row.classList.toggle("disabled-layer", !annotation.enabled);
    const selectButton = makeButton(
      annotation.type + " " + (position + 1) +
        (annotation.enabled ? "" : " · off"),
      "annotation-select",
    );
    selectButton.style.borderLeft = "5px solid " + annotationColor(annotation);
    selectButton.onclick = () => selectAnnotation(annotation.id);
    const classSelect = document.createElement("select");
    populateClassSelect(classSelect, true);
    classSelect.value = String(annotation.classId);
    classSelect.onchange = () =>
      reclassifyAnnotation(annotation.id, Number(classSelect.value));
    const objectSelect = document.createElement("select");
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "No object";
    objectSelect.append(none);
    for (const object of semanticEditor.objects) {
      const option = document.createElement("option");
      option.value = object.id;
      option.textContent = object.name;
      objectSelect.append(option);
    }
    objectSelect.value = annotation.objectId || "";
    objectSelect.onchange = () => {
      try {
        semanticEditor.setAnnotationObject(
          annotation.id,
          objectSelect.value || null,
        );
        invalidate(true);
      } catch (e) {
        status(e.message);
      }
    };
    const enabled = document.createElement("input");
    enabled.type = "checkbox";
    enabled.checked = annotation.enabled;
    enabled.title = "Enable annotation";
    enabled.setAttribute("aria-label", "Enable annotation");
    enabled.onchange = () => {
      try {
        semanticEditor.setEnabled(annotation.id, enabled.checked);
        invalidate(true);
      } catch (e) {
        status(e.message);
      }
    };
    const remove = makeButton("Delete", "annotation-layer-delete");
    remove.onclick = () => deleteAnnotation(annotation.id);
    row.append(selectButton, classSelect, objectSelect, enabled, remove);
    layerRoot.append(row);
  }
  if (!annotations.length) {
    const empty = document.createElement("p");
    empty.className = "annotation-region-note";
    empty.textContent =
      "No manual polygons or brush strokes yet. Choose a class and draw.";
    layerRoot.append(empty);
  }
  syncExtractControls();
}
