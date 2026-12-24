(function (root) {
  "use strict";
  const shared = typeof module !== "undefined" && module.exports ? require("./core.js") : root.MouherAnnotationCore;
  const { SCHEMA_VERSION, MAX_CLASSES, MAX_OBJECTS, MAX_ANNOTATIONS, MAX_HISTORY, DEFAULT_CLASSES, clone, uid, isFiniteNumber, validPoint, normalizePoint, validColor, normalizeRole } = shared;
  class SemanticAnnotationEngine {
    constructor() {
      this.version = SCHEMA_VERSION;
      this.classes = DEFAULT_CLASSES.map((c) => ({
        ...c,
        visible: true,
        builtin: true,
      }));
      this.objects = [];
      this.annotations = [];
      this.activeClassId = 3;
      this.activeObjectId = null;
      this.selectedAnnotationId = null;
      this.undoStack = [];
      this.redoStack = [];
    }

    _stateSnapshot() {
      return JSON.stringify({
        version: SCHEMA_VERSION,
        classes: this.classes,
        objects: this.objects,
        annotations: this.annotations,
        activeClassId: this.activeClassId,
        activeObjectId: this.activeObjectId,
      });
    }

    _applySnapshot(snapshot) {
      const state = JSON.parse(snapshot);
      this.classes = state.classes;
      this.objects = state.objects;
      this.annotations = state.annotations;
      this.activeClassId = state.activeClassId;
      this.activeObjectId = state.activeObjectId;
      if (
        !this.annotations.some((a) => a.id === this.selectedAnnotationId)
      ) {
        this.selectedAnnotationId = null;
      }
    }

    checkpoint() {
      this.undoStack.push(this._stateSnapshot());
      if (this.undoStack.length > MAX_HISTORY) this.undoStack.shift();
      this.redoStack = [];
    }

    undo() {
      if (!this.undoStack.length) return false;
      this.redoStack.push(this._stateSnapshot());
      if (this.redoStack.length > MAX_HISTORY) this.redoStack.shift();
      this._applySnapshot(this.undoStack.pop());
      return true;
    }

    redo() {
      if (!this.redoStack.length) return false;
      this.undoStack.push(this._stateSnapshot());
      if (this.undoStack.length > MAX_HISTORY) this.undoStack.shift();
      this._applySnapshot(this.redoStack.pop());
      return true;
    }

    canUndo() {
      return this.undoStack.length > 0;
    }

    canRedo() {
      return this.redoStack.length > 0;
    }

    clearHistory() {
      this.undoStack = [];
      this.redoStack = [];
    }

    getClass(id) {
      return this.classes.find((c) => c.id === id) || null;
    }

    getObject(id) {
      return this.objects.find((o) => o.id === id) || null;
    }

    getAnnotation(id) {
      return this.annotations.find((a) => a.id === id) || null;
    }

    classRole(id) {
      return this.getClass(id)?.role || "background";
    }

    isSubjectClass(id) {
      return id !== 0 && this.classRole(id) === "subject";
    }

    addClass(name, color = "#ec4899", role = "context") {
      const clean = String(name || "").trim();
      if (!clean) throw new Error("Class name is required");
      if (clean.length > 64) throw new Error("Class name is too long");
      if (
        this.classes.some((c) => c.name.toLowerCase() === clean.toLowerCase())
      ) {
        throw new Error("Class already exists");
      }
      if (!validColor(color)) throw new Error("Invalid class color");
      if (!["subject", "context"].includes(role)) {
        throw new Error("Invalid class role");
      }
      const id = Math.max(...this.classes.map((c) => c.id)) + 1;
      if (id >= MAX_CLASSES) throw new Error("Class limit reached");
      this.checkpoint();
      this.classes.push({
        id,
        name: clean,
        color,
        role,
        visible: true,
        builtin: false,
      });
      this.activeClassId = id;
      return id;
    }

    renameClass(id, name) {
      const cls = this.getClass(id);
      const clean = String(name || "").trim();
      if (!cls) throw new Error("Unknown class");
      if (!clean || clean.length > 64) throw new Error("Invalid class name");
      if (
        this.classes.some(
          (c) => c.id !== id && c.name.toLowerCase() === clean.toLowerCase(),
        )
      ) {
        throw new Error("Class already exists");
      }
      if (cls.name === clean) return;
      this.checkpoint();
      cls.name = clean;
    }

    setClassColor(id, color) {
      const cls = this.getClass(id);
      if (!cls) throw new Error("Unknown class");
      if (!validColor(color)) throw new Error("Invalid class color");
      if (cls.color === color) return;
      this.checkpoint();
      cls.color = color;
    }

    setClassRole(id, role) {
      const cls = this.getClass(id);
      if (!cls) throw new Error("Unknown class");
      if (id === 0) throw new Error("Background role is fixed");
      if (!["subject", "context"].includes(role)) {
        throw new Error("Invalid class role");
      }
      if (cls.role === role) return;
      this.checkpoint();
      cls.role = role;
    }

    setClassVisibility(id, visible) {
      const cls = this.getClass(id);
      if (!cls) throw new Error("Unknown class");
      cls.visible = Boolean(visible);
    }

    setActiveClass(id) {
      if (!this.getClass(id)) throw new Error("Unknown class");
      this.activeClassId = id;
    }

    deleteClass(id, reassignTo = 0) {
      const cls = this.getClass(id);
      if (!cls) throw new Error("Unknown class");
      if (cls.builtin || id === 0) {
        throw new Error("Built-in classes cannot be deleted");
      }
      const target = this.getClass(reassignTo);
      if (!target || target.id === id) {
        throw new Error("Choose another class for existing annotations");
      }
      this.checkpoint();
      let changed = 0;
      for (const annotation of this.annotations) {
        if (annotation.classId !== id) continue;
        annotation.classId = target.id;
        annotation.operation = target.id === 0 ? "exclude" : "include";
        if (target.id === 0) annotation.objectId = null;
        changed++;
      }
      for (const object of this.objects) {
        if (object.classId === id) {
          object.classId = target.id === 0 ? null : target.id;
        }
      }
      this.classes = this.classes.filter((c) => c.id !== id);
      if (this.activeClassId === id) this.activeClassId = target.id;
      return changed;
    }

    addObject(name, classId = null, id = null) {
      const clean = String(name || "").trim();
      if (!clean || clean.length > 64) throw new Error("Invalid object name");
      if (this.objects.length >= MAX_OBJECTS) {
        throw new Error("Object limit reached");
      }
      if (classId !== null && !this.getClass(classId)) {
        throw new Error("Unknown class");
      }
      let objectId = id ? String(id) : uid("obj");
      if (!/^[A-Za-z0-9_.:-]{1,80}$/.test(objectId)) {
        throw new Error("Invalid object id");
      }
      if (this.getObject(objectId)) objectId = uid("obj");
      this.checkpoint();
      const object = { id: objectId, name: clean, classId };
      this.objects.push(object);
      this.activeObjectId = objectId;
      return object;
    }

    renameObject(id, name) {
      const object = this.getObject(id);
      const clean = String(name || "").trim();
      if (!object) throw new Error("Unknown object");
      if (!clean || clean.length > 64) throw new Error("Invalid object name");
      if (object.name === clean) return;
      this.checkpoint();
      object.name = clean;
    }

    setObjectClass(id, classId) {
      const object = this.getObject(id);
      if (!object) throw new Error("Unknown object");
      if (classId !== null && !this.getClass(classId)) {
        throw new Error("Unknown class");
      }
      if (object.classId === classId) return;
      this.checkpoint();
      object.classId = classId;
    }

    setActiveObject(id) {
      if (id !== null && !this.getObject(id)) {
        throw new Error("Unknown object");
      }
      this.activeObjectId = id;
    }

    deleteObject(id, reassignTo = null) {
      if (!this.getObject(id)) throw new Error("Unknown object");
      if (reassignTo === id) reassignTo = null;
      if (reassignTo !== null && !this.getObject(reassignTo)) {
        throw new Error("Unknown reassignment object");
      }
      this.checkpoint();
      for (const annotation of this.annotations) {
        if (annotation.objectId === id) annotation.objectId = reassignTo;
      }
      this.objects = this.objects.filter((o) => o.id !== id);
      if (this.activeObjectId === id) this.activeObjectId = reassignTo;
    }
  }
  if (typeof module !== "undefined" && module.exports) module.exports = SemanticAnnotationEngine;
  else root.MouherAnnotationState = SemanticAnnotationEngine;
})(typeof window !== "undefined" ? window : globalThis);
