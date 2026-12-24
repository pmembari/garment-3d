(function (root) {
  "use strict";
  const shared = typeof module !== "undefined" && module.exports ? require("./core.js") : root.MouherAnnotationCore;
  const { SCHEMA_VERSION, MAX_CLASSES, MAX_OBJECTS, MAX_ANNOTATIONS, MAX_HISTORY, DEFAULT_CLASSES, clone, uid, isFiniteNumber, validPoint, normalizePoint, validColor, normalizeRole } = shared;
  function MouherAnnotationEditing(Base) {
    return class extends Base {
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
    };
  }
  if (typeof module !== "undefined" && module.exports) module.exports = MouherAnnotationEditing;
  else root.MouherAnnotationEditing = MouherAnnotationEditing;
})(typeof window !== "undefined" ? window : globalThis);
