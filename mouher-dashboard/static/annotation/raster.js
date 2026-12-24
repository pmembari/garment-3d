(function (root) {
  "use strict";
  const shared = typeof module !== "undefined" && module.exports ? require("./core.js") : root.MouherAnnotationCore;
  const { SCHEMA_VERSION, MAX_CLASSES, MAX_OBJECTS, MAX_ANNOTATIONS, MAX_HISTORY, DEFAULT_CLASSES, clone, uid, isFiniteNumber, validPoint, normalizePoint, validColor, normalizeRole } = shared;
  function MouherAnnotationRaster(Base) {
    return class extends Base {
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

    };
  }
  if (typeof module !== "undefined" && module.exports) module.exports = MouherAnnotationRaster;
  else root.MouherAnnotationRaster = MouherAnnotationRaster;
})(typeof window !== "undefined" ? window : globalThis);
