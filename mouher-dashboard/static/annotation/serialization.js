(function (root) {
  "use strict";
  const shared = typeof module !== "undefined" && module.exports ? require("./core.js") : root.MouherAnnotationCore;
  const { SCHEMA_VERSION, MAX_CLASSES, MAX_OBJECTS, MAX_ANNOTATIONS, MAX_HISTORY, DEFAULT_CLASSES, clone, uid, isFiniteNumber, validPoint, normalizePoint, validColor, normalizeRole } = shared;
  function MouherAnnotationSerialization(Base) {
    return class extends Base {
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
    };
  }
  if (typeof module !== "undefined" && module.exports) module.exports = MouherAnnotationSerialization;
  else root.MouherAnnotationSerialization = MouherAnnotationSerialization;
})(typeof window !== "undefined" ? window : globalThis);
