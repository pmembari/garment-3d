/*
 * Authoritative semantic annotation model.
 *
 * All manual edits are stored in a single ordered collection.  Geometry is
 * normalized to [0, 1], class/object references are explicit, and mask
 * composition is deterministic: base labels are overwritten in annotation
 * order and the latest enabled operation wins.
 */
(function (root) {
  "use strict";

  const SCHEMA_VERSION = 2;
  const MAX_CLASSES = 255;
  const MAX_OBJECTS = 254;
  const MAX_ANNOTATIONS = 512;
  const MAX_HISTORY = 100;
  const DEFAULT_CLASSES = [
    { id: 0, name: "Background", color: "#000000", role: "background" },
    { id: 1, name: "Hair", color: "#a855f7", role: "subject" },
    { id: 2, name: "Body skin", color: "#eab308", role: "subject" },
    { id: 3, name: "Face skin", color: "#84cc16", role: "subject" },
    { id: 4, name: "Clothes", color: "#14b8a6", role: "subject" },
    { id: 5, name: "Other", color: "#94a3b8", role: "context" },
    { id: 6, name: "Chair", color: "#3b82f6", role: "context" },
    { id: 7, name: "Person", color: "#f472b6", role: "subject" },
  ];

  const clone = (value) =>
    typeof structuredClone === "function"
      ? structuredClone(value)
      : JSON.parse(JSON.stringify(value));

  function uid(prefix = "ann") {
    const c = root.crypto || globalThis.crypto;
    const value =
      c && typeof c.randomUUID === "function"
        ? c.randomUUID()
        : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    return prefix + "-" + value;
  }

  function isFiniteNumber(value) {
    return typeof value === "number" && Number.isFinite(value);
  }

  function validPoint(point) {
    return (
      Array.isArray(point) &&
      point.length === 2 &&
      isFiniteNumber(point[0]) &&
      isFiniteNumber(point[1]) &&
      point[0] >= 0 &&
      point[0] <= 1 &&
      point[1] >= 0 &&
      point[1] <= 1
    );
  }

  function normalizePoint(point) {
    if (!validPoint(point)) throw new Error("Invalid normalized point");
    return [Number(point[0]), Number(point[1])];
  }

  function validColor(color) {
    return typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color);
  }

  function normalizeRole(role, classId) {
    if (["background", "subject", "context"].includes(role)) return role;
    if (classId === 0) return "background";
    return DEFAULT_CLASSES.some((c) => c.id === classId && c.role === "subject")
      ? "subject"
      : "context";
  }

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

    select(id) {
      this.selectedAnnotationId =
        id && this.annotations.some((a) => a.id === id) ? id : null;
      return this.selectedAnnotationId;
    }

    _validateGeometry(type, points) {
      if (!["polygon", "brush"].includes(type)) {
        throw new Error("Unsupported annotation type");
      }
      if (!Array.isArray(points)) throw new Error("Points are required");
      const minimum = type === "polygon" ? 3 : 1;
      const maximum = type === "polygon" ? 256 : 512;
      if (points.length < minimum || points.length > maximum) {
        throw new Error("Invalid number of points");
      }
      return points.map(normalizePoint);
    }

    addAnnotation(type, points, options = {}) {
      const cleanPoints = this._validateGeometry(type, points);
      let classId =
        options.classId !== undefined
          ? Number(options.classId)
          : this.activeClassId;
      let operation = options.operation || (classId === 0 ? "exclude" : "include");
      if (!["include", "exclude"].includes(operation)) {
        throw new Error("Invalid annotation operation");
      }
      if (operation === "exclude") classId = 0;
      if (!this.getClass(classId)) throw new Error("Unknown class");
      if (classId === 0) operation = "exclude";
      else operation = "include";
      if (this.annotations.length >= MAX_ANNOTATIONS) {
        throw new Error("Annotation limit reached");
      }
      let objectId =
        options.objectId !== undefined ? options.objectId : this.activeObjectId;
      if (objectId !== null && objectId !== undefined) {
        if (!this.getObject(objectId)) throw new Error("Unknown object");
      } else {
        objectId = null;
      }
      if (classId === 0) objectId = null;
      let size = null;
      if (type === "brush") {
        size =
          options.size !== undefined
            ? Number(options.size)
            : type === "brush"
              ? 0.02
              : null;
        if (!isFiniteNumber(size) || size < 0.001 || size > 0.2) {
          throw new Error("Invalid brush diameter");
        }
      }
      let id = options.id ? String(options.id) : uid("ann");
      if (!/^[A-Za-z0-9_.:-]{1,100}$/.test(id) || this.getAnnotation(id)) {
        id = uid("ann");
      }
      if (options.record !== false) this.checkpoint();
      const annotation = {
        id,
        type,
        operation,
        classId,
        objectId,
        points: cleanPoints,
        enabled: options.enabled !== false,
      };
      if (size !== null) annotation.size = size;
      this.annotations.push(annotation);
      if (options.select !== false) this.selectedAnnotationId = id;
      return annotation;
    }

    addPolygon(points, options = {}) {
      return this.addAnnotation("polygon", points, options);
    }

    addBrush(points, options = {}) {
      return this.addAnnotation(
        "brush",
        points.length ? points : [[0, 0]],
        options,
      );
    }

    updatePoints(id, points, options = {}) {
      const annotation = this.getAnnotation(id);
      if (!annotation) throw new Error("Unknown annotation");
      const cleanPoints = this._validateGeometry(annotation.type, points);
      if (options.record !== false) this.checkpoint();
      annotation.points = cleanPoints;
      return annotation;
    }

    moveVertex(id, index, point, options = {}) {
      const annotation = this.getAnnotation(id);
      if (!annotation || annotation.type !== "polygon") {
        throw new Error("Unknown polygon");
      }
      if (!Number.isInteger(index) || index < 0 || index >= annotation.points.length) {
        throw new Error("Invalid vertex");
      }
      const clean = normalizePoint(point);
      if (options.record !== false) this.checkpoint();
      annotation.points[index] = clean;
      return annotation;
    }

    insertVertex(id, index, point, options = {}) {
      const annotation = this.getAnnotation(id);
      if (!annotation || annotation.type !== "polygon") {
        throw new Error("Unknown polygon");
      }
      if (annotation.points.length >= 256) throw new Error("Polygon limit reached");
      if (
        !Number.isInteger(index) ||
        index < 0 ||
        index > annotation.points.length
      ) {
        throw new Error("Invalid vertex insertion index");
      }
      const at = index;
      const clean = normalizePoint(point);
      if (options.record !== false) this.checkpoint();
      annotation.points.splice(at, 0, clean);
      return annotation;
    }

    deleteVertex(id, index, options = {}) {
      const annotation = this.getAnnotation(id);
      if (!annotation || annotation.type !== "polygon") {
        throw new Error("Unknown polygon");
      }
      if (!Number.isInteger(index) || index < 0 || index >= annotation.points.length) {
        throw new Error("Invalid vertex");
      }
      if (annotation.points.length <= 3) {
        return this.deleteAnnotation(id, options);
      }
      if (options.record !== false) this.checkpoint();
      annotation.points.splice(index, 1);
      return annotation;
    }

    reclassify(id, classId, options = {}) {
      const annotation = this.getAnnotation(id);
      const cls = this.getClass(classId);
      if (!annotation) throw new Error("Unknown annotation");
      if (!cls) throw new Error("Unknown class");
      if (annotation.classId === classId) return annotation;
      if (options.record !== false) this.checkpoint();
      annotation.classId = classId;
      annotation.operation = classId === 0 ? "exclude" : "include";
      if (classId === 0) annotation.objectId = null;
      return annotation;
    }

    setAnnotationObject(id, objectId, options = {}) {
      const annotation = this.getAnnotation(id);
      if (!annotation) throw new Error("Unknown annotation");
      if (objectId !== null && !this.getObject(objectId)) {
        throw new Error("Unknown object");
      }
      if (annotation.objectId === objectId) return annotation;
      if (options.record !== false) this.checkpoint();
      annotation.objectId = annotation.classId === 0 ? null : objectId;
      return annotation;
    }

    setEnabled(id, enabled, options = {}) {
      const annotation = this.getAnnotation(id);
      if (!annotation) throw new Error("Unknown annotation");
      if (annotation.enabled === Boolean(enabled)) return annotation;
      if (options.record !== false) this.checkpoint();
      annotation.enabled = Boolean(enabled);
      return annotation;
    }

    deleteAnnotation(id = this.selectedAnnotationId, options = {}) {
      const annotation = this.getAnnotation(id);
      if (!annotation) return false;
      if (options.record !== false) this.checkpoint();
      this.annotations = this.annotations.filter((a) => a.id !== id);
      if (this.selectedAnnotationId === id) this.selectedAnnotationId = null;
      return true;
    }

    clearAnnotations(options = {}) {
      if (!this.annotations.length) return;
      if (options.record !== false) this.checkpoint();
      this.annotations = [];
      this.selectedAnnotationId = null;
    }

    annotationBounds(annotation) {
      const xs = annotation.points.map((p) => p[0]);
      const ys = annotation.points.map((p) => p[1]);
      const pad =
        annotation.type === "brush" ? (annotation.size || 0.02) / 2 : 0;
      return {
        minX: Math.max(0, Math.min(...xs) - pad),
        minY: Math.max(0, Math.min(...ys) - pad),
        maxX: Math.min(1, Math.max(...xs) + pad),
        maxY: Math.min(1, Math.max(...ys) + pad),
      };
    }

    _pointInPolygon(px, py, points, width, height) {
      let inside = false;
      for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
        const xi = points[i][0] * width;
        const yi = points[i][1] * height;
        const xj = points[j][0] * width;
        const yj = points[j][1] * height;
        if (
          yi > py !== yj > py &&
          px < ((xj - xi) * (py - yi)) / (yj - yi || 1e-12) + xi
        ) {
          inside = !inside;
        }
      }
      return inside;
    }

    _distanceToSegment(px, py, ax, ay, bx, by) {
      const dx = bx - ax;
      const dy = by - ay;
      const t = Math.max(
        0,
        Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1)),
      );
      return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
    }

    hitTest(point, width, height, tolerance = 8, includeDisabled = true) {
      const px = point[0] * width;
      const py = point[1] * height;
      for (let i = this.annotations.length - 1; i >= 0; i--) {
        const annotation = this.annotations[i];
        if (!includeDisabled && !annotation.enabled) continue;
        const pts = annotation.points.map((p) => [p[0] * width, p[1] * height]);
        if (annotation.type === "brush") {
          const radius = ((annotation.size || 0.02) * Math.min(width, height)) / 2;
          if (pts.length === 1) {
            if (Math.hypot(px - pts[0][0], py - pts[0][1]) <= radius + tolerance) {
              return annotation.id;
            }
          } else {
            for (let j = 1; j < pts.length; j++) {
              if (
                this._distanceToSegment(
                  px,
                  py,
                  pts[j - 1][0],
                  pts[j - 1][1],
                  pts[j][0],
                  pts[j][1],
                ) <=
                radius + tolerance
              ) {
                return annotation.id;
              }
            }
          }
          continue;
        }
        if (this._pointInPolygon(px, py, annotation.points, width, height)) {
          return annotation.id;
        }
        for (let j = 0; j < pts.length; j++) {
          const a = pts[j];
          const b = pts[(j + 1) % pts.length];
          if (
            this._distanceToSegment(px, py, a[0], a[1], b[0], b[1]) <= tolerance
          ) {
            return annotation.id;
          }
        }
      }
      return null;
    }

    _drawAnnotation(ctx, annotation, width, height, ox = 0, oy = 0) {
      const points = annotation.points.map(([x, y]) => [
        x * width - ox,
        y * height - oy,
      ]);
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = "#ffffff";
      ctx.beginPath();
      if (annotation.type === "polygon") {
        ctx.moveTo(points[0][0], points[0][1]);
        for (let i = 1; i < points.length; i++) {
          ctx.lineTo(points[i][0], points[i][1]);
        }
        ctx.closePath();
        ctx.fill();
        return;
      }
      const lineWidth = Math.max(
        1,
        (annotation.size || 0.02) * Math.min(width, height),
      );
      ctx.lineWidth = lineWidth;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      if (points.length === 1) {
        ctx.arc(points[0][0], points[0][1], lineWidth / 2, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.moveTo(points[0][0], points[0][1]);
        for (let i = 1; i < points.length; i++) {
          ctx.lineTo(points[i][0], points[i][1]);
        }
        ctx.stroke();
      }
    }

    /**
     * Compose final masks from a base label map and ordered manual operations.
     * Returns Uint8Array masks and never mutates the base labels.  Pixels are
     * rasterized deterministically from normalized geometry, so composition
     * works identically in browsers and in isolated model tests.
     */
    compose({ width, height, baseLabels = null }) {
      if (
        !Number.isInteger(width) ||
        !Number.isInteger(height) ||
        width < 1 ||
        height < 1 ||
        width * height > 20_000_000
      ) {
        throw new Error("Invalid mask dimensions");
      }
      if (baseLabels && baseLabels.length !== width * height) {
        throw new Error("Invalid base mask dimensions");
      }
      const labels = baseLabels
        ? new Uint8Array(baseLabels)
        : new Uint8Array(width * height);
      const objectIndex = new Map();
      this.objects.forEach((object, index) => {
        if (index < MAX_OBJECTS) objectIndex.set(object.id, index + 1);
      });
      const instances = new Uint8Array(width * height);
      for (let i = 0; i < labels.length; i++) {
        if (labels[i] !== 0) instances[i] = 255;
      }
      const minDimension = Math.min(width, height);
      for (const annotation of this.annotations) {
        if (!annotation.enabled || !annotation.points.length) continue;
        if (
          annotation.operation === "include" &&
          !this.getClass(annotation.classId)
        ) {
          continue;
        }
        const bounds = this.annotationBounds(annotation);
        const x0 = Math.max(0, Math.floor(bounds.minX * width) - 1);
        const y0 = Math.max(0, Math.floor(bounds.minY * height) - 1);
        const x1 = Math.min(width, Math.ceil(bounds.maxX * width) + 1);
        const y1 = Math.min(height, Math.ceil(bounds.maxY * height) + 1);
        if (x1 <= x0 || y1 <= y0) continue;
        const label =
          annotation.operation === "exclude" || annotation.classId === 0
            ? 0
            : annotation.classId;
        const instance =
          label === 0 ? 0 : objectIndex.get(annotation.objectId) || 255;
        if (annotation.type === "polygon") {
          for (let y = y0; y < y1; y++) {
            const py = y + 0.5;
            for (let x = x0; x < x1; x++) {
              if (
                !this._pointInPolygon(
                  x + 0.5,
                  py,
                  annotation.points,
                  width,
                  height,
                )
              ) {
                continue;
              }
              const index = y * width + x;
              labels[index] = label;
              instances[index] = instance;
            }
          }
          continue;
        }
        const radius = ((annotation.size || 0.02) * minDimension) / 2;
        const points = annotation.points.map((p) => [
          p[0] * width,
          p[1] * height,
        ]);
        for (let y = y0; y < y1; y++) {
          const py = y + 0.5;
          for (let x = x0; x < x1; x++) {
            const px = x + 0.5;
            let covered;
            if (points.length === 1) {
              covered =
                Math.hypot(px - points[0][0], py - points[0][1]) <= radius;
            } else {
              covered = false;
              for (let i = 1; i < points.length; i++) {
                if (
                  this._distanceToSegment(
                    px,
                    py,
                    points[i - 1][0],
                    points[i - 1][1],
                    points[i][0],
                    points[i][1],
                  ) <= radius
                ) {
                  covered = true;
                  break;
                }
              }
            }
            if (!covered) continue;
            const index = y * width + x;
            labels[index] = label;
            instances[index] = instance;
          }
        }
      }
      const binary = new Uint8Array(width * height);
      const subject = new Uint8Array(width * height);
      const subjectIds = new Set(
        this.classes.filter((c) => c.role === "subject").map((c) => c.id),
      );
      for (let i = 0; i < labels.length; i++) {
        const value = labels[i];
        if (value !== 0) {
          binary[i] = 255;
          if (subjectIds.has(value)) subject[i] = 255;
        }
      }
      return { width, height, labels, binary, subject, instances };
    }

    rasterize(width, height, baseLabels = null) {
      return this.compose({ width, height, baseLabels }).labels;
    }

    getManualAnnotations() {
      return clone(this.annotations);
    }

    export() {
      return {
        version: SCHEMA_VERSION,
        coordinateSystem: "normalized",
        classes: clone(this.classes),
        objects: clone(this.objects),
        annotations: clone(this.annotations),
        activeClassId: this.activeClassId,
        activeObjectId: this.activeObjectId,
      };
    }

    toJSON() {
      return this.export();
    }

    importState(input) {
      let data =
        typeof input === "string" ? JSON.parse(input) : clone(input || {});
      if (Array.isArray(data)) {
        data = { version: 1, annotations: data };
      }
      if (data && Array.isArray(data.polygons) && !Array.isArray(data.annotations)) {
        data.annotations = data.polygons;
      }
      if (data.version !== undefined) {
        const version = Number(data.version);
        if (!Number.isInteger(version) || version < 1 || version > SCHEMA_VERSION) {
          throw new Error("Unsupported annotation schema version");
        }
      }
      const importedClasses = Array.isArray(data.classes) ? data.classes : [];
      const classes = new Map();
      for (const cls of importedClasses) {
        if (!cls || !Number.isInteger(cls.id) || cls.id < 0 || cls.id >= MAX_CLASSES) {
          continue;
        }
        const fallback = DEFAULT_CLASSES.find((c) => c.id === cls.id);
        classes.set(cls.id, {
          id: cls.id,
          name: String(cls.name || fallback?.name || "Class " + cls.id).slice(0, 64),
          color: validColor(cls.color) ? cls.color : fallback?.color || "#94a3b8",
          role: cls.id === 0 ? "background" : normalizeRole(cls.role ?? fallback?.role, cls.id),
          visible: cls.visible !== false,
          builtin: Boolean(fallback || cls.builtin),
        });
      }
      for (const fallback of DEFAULT_CLASSES) {
        if (!classes.has(fallback.id)) {
          classes.set(fallback.id, { ...fallback, visible: true, builtin: true });
        }
      }
      this.classes = [...classes.values()].sort((a, b) => a.id - b.id);
      this.objects = [];
      for (const object of Array.isArray(data.objects) ? data.objects : []) {
        if (
          !object ||
          typeof object.id !== "string" ||
          !/^[A-Za-z0-9_.:-]{1,80}$/.test(object.id) ||
          this.objects.some((o) => o.id === object.id) ||
          this.objects.length >= MAX_OBJECTS
        ) {
          continue;
        }
        const classId =
          object.classId !== null &&
          object.classId !== undefined &&
          this.getClass(Number(object.classId))
            ? Number(object.classId)
            : null;
        this.objects.push({
          id: object.id,
          name: String(object.name || "Object").slice(0, 64),
          classId,
        });
      }
      this.annotations = [];
      const usedIds = new Set();
      for (const raw of Array.isArray(data.annotations) ? data.annotations : []) {
        if (!raw || this.annotations.length >= MAX_ANNOTATIONS) continue;
        let type = raw.type;
        if (!["polygon", "brush"].includes(type)) {
          type = raw.size !== undefined ? "brush" : "polygon";
        }
        let points;
        try {
          points = this._validateGeometry(type, raw.points);
        } catch (_) {
          continue;
        }
        let operation = raw.operation || (Number(raw.classId) === 0 ? "exclude" : "include");
        let classId = Number(raw.classId);
        if (operation === "exclude") classId = 0;
        else if (classId === 0) operation = "exclude";
        if (!this.getClass(classId)) continue;
        let id = raw.id ? String(raw.id) : uid("ann");
        if (!/^[A-Za-z0-9_.:-]{1,100}$/.test(id) || usedIds.has(id)) {
          id = uid("ann");
        }
        usedIds.add(id);
        let objectId = raw.objectId ?? null;
        if (objectId !== null && !this.getObject(objectId)) objectId = null;
        if (classId === 0) objectId = null;
        const annotation = {
          id,
          type,
          operation,
          classId,
          objectId,
          points,
          enabled: raw.enabled !== undefined ? Boolean(raw.enabled) : raw.visible !== false,
        };
        if (type === "brush") {
          const size = Number(raw.size);
          annotation.size =
            isFiniteNumber(size) && size >= 0.001 && size <= 0.2 ? size : 0.02;
        }
        this.annotations.push(annotation);
      }
      this.activeClassId = this.getClass(Number(data.activeClassId))
        ? Number(data.activeClassId)
        : 3;
      this.activeObjectId =
        data.activeObjectId && this.getObject(data.activeObjectId)
          ? data.activeObjectId
          : null;
      this.selectedAnnotationId = null;
      this.clearHistory();
      return this;
    }

    static mapMobileLabels(mobile, selected, box = null) {
      if (
        !mobile ||
        !(mobile.labels instanceof Uint8Array) ||
        !Number.isInteger(mobile.width) ||
        !Number.isInteger(mobile.height) ||
        mobile.width < 1 ||
        mobile.height < 1 ||
        mobile.labels.length !== mobile.width * mobile.height
      ) {
        throw new Error("Invalid mobile segmentation result");
      }
      const width = mobile.width;
      const height = mobile.height;
      const labels = new Uint8Array(width * height);
      const keep = new Set((selected || []).map(Number));
      const isPerson = mobile.model === "selfie";
      const a = box || [0, 0, 1, 1];
      for (let y = 0; y < height; y++) {
        const v = (y + 0.5) / height;
        for (let x = 0; x < width; x++) {
          const u = (x + 0.5) / width;
          if (u < a[0] || u >= a[0] + a[2] || v < a[1] || v >= a[1] + a[3]) {
            continue;
          }
          const raw = mobile.labels[y * width + x];
          if (raw === 0 || raw === 255 || !keep.has(raw)) continue;
          labels[y * width + x] = isPerson ? 7 : raw;
        }
      }
      return { width, height, labels };
    }

    static resampleLabels(labels, sw, sh, dw, dh) {
      if (sw === dw && sh === dh) return new Uint8Array(labels);
      const out = new Uint8Array(dw * dh);
      for (let y = 0; y < dh; y++) {
        const sy = Math.min(sh - 1, Math.floor(((y + 0.5) * sh) / dh));
        for (let x = 0; x < dw; x++) {
          const sx = Math.min(sw - 1, Math.floor(((x + 0.5) * sw) / dw));
          out[y * dw + x] = labels[sy * sw + sx];
        }
      }
      return out;
    }

    static normalizePoint(point) {
      return normalizePoint(point);
    }

    static normalizedFromRect(clientX, clientY, rect) {
      const width = rect?.width || 0;
      const height = rect?.height || 0;
      if (!(width > 0) || !(height > 0)) return [0, 0];
      return [
        Math.max(0, Math.min(1, (clientX - rect.left) / width)),
        Math.max(0, Math.min(1, (clientY - rect.top) / height)),
      ];
    }

    static fitSurface(stageWidth, stageHeight, naturalWidth, naturalHeight, zoom = 1) {
      if (
        !(stageWidth > 0) ||
        !(stageHeight > 0) ||
        !(naturalWidth > 0) ||
        !(naturalHeight > 0) ||
        !isFiniteNumber(zoom) ||
        zoom <= 0
      ) {
        return null;
      }
      const scale =
        Math.min(stageWidth / naturalWidth, stageHeight / naturalHeight) * zoom;
      return {
        width: naturalWidth * scale,
        height: naturalHeight * scale,
        scale,
        zoomed: zoom > 1,
      };
    }

    static anchoredScroll(
      scrollLeft,
      scrollTop,
      rect,
      anchorU,
      anchorV,
      anchorX,
      anchorY,
    ) {
      const width = rect?.width || 0;
      const height = rect?.height || 0;
      if (!(width > 0) || !(height > 0)) {
        return { scrollLeft, scrollTop };
      }
      return {
        scrollLeft:
          scrollLeft + (rect.left || 0) + width * anchorU - anchorX,
        scrollTop: scrollTop + (rect.top || 0) + height * anchorV - anchorY,
      };
    }

    static isStaleQa(run, current) {
      if (
        !run ||
        !current ||
        !Number.isInteger(run.generation) ||
        !Number.isInteger(run.revision) ||
        !Number.isInteger(current.generation) ||
        !Number.isInteger(current.revision)
      ) {
        return true;
      }
      return (
        run.generation !== current.generation ||
        run.revision !== current.revision
      );
    }
  }

  SemanticAnnotationEngine.SCHEMA_VERSION = SCHEMA_VERSION;
  SemanticAnnotationEngine.DEFAULT_CLASSES = DEFAULT_CLASSES;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = SemanticAnnotationEngine;
  }
  if (root) root.SemanticAnnotationEngine = SemanticAnnotationEngine;
})(typeof window !== "undefined" ? window : globalThis);
