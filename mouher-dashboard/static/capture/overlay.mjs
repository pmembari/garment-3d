import { selectedIds,drawAISelection } from "./segment-interaction.mjs";
import { $ } from "./configuration.mjs";
import { currentBrushSize } from "./editor-state.mjs";
import { classColor } from "./renderer.mjs";
import { annotationColor } from "./selection.mjs";
import { captureState, semanticEditor, svg } from "./state.mjs";

export function point(e) {
  return window.SemanticAnnotationEngine.normalizedFromRect(
    e.clientX,
    e.clientY,
    svg.getBoundingClientRect(),
  );
}

export function distance(a, b) {
  const r = svg.getBoundingClientRect();
  return Math.hypot((a[0] - b[0]) * r.width, (a[1] - b[1]) * r.height);
}

export function drawPolygons() {
  svg.replaceChildren();
  if(["foreground","subject","binary"].includes(captureState.view))return;
  const rect = svg.getBoundingClientRect();
  const pw = rect.width || 1,
    ph = rect.height || 1;
  const ns = "http://www.w3.org/2000/svg";
  const make = (tag, attrs) => {
    const e = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    svg.append(e);
    return e;
  };
  const vertexShape = (x, y, radius, fill, stroke = null) =>
    make("ellipse", {
      cx: x * 1000,
      cy: y * 1000,
      rx: (radius * 1000) / pw,
      ry: (radius * 1000) / ph,
      fill,
      ...(stroke ? { stroke, "stroke-width": 2 } : {}),
    });
  const selectedId = semanticEditor.selectedAnnotationId;
  for (const annotation of semanticEditor.annotations) {
    const color = annotationColor(annotation);
    const selected = annotation.id === selectedId || selectedIds.has(annotation.id);
    const opacity = annotation.enabled ? (selected ? 0.28 : 0.18) : 0.06;
    const attrs = {
      points: annotation.points
        .map((p) => p.map((v) => v * 1000).join(","))
        .join(" "),
      fill: annotation.type === "polygon" ? color : "none",
      "fill-opacity": String(opacity),
      stroke: color,
      "stroke-width": String(selected ? 4 : 2),
      "stroke-opacity": annotation.enabled ? "0.95" : "0.35",
      "vector-effect": "non-scaling-stroke",
      "data-annotation-id": annotation.id,
    };
    if (!annotation.enabled) attrs["stroke-dasharray"] = "5 5";
    if (annotation.type === "polygon") {
      make("polygon", attrs);
      if (captureState.mode === "vertex" || selected) {
        const points = annotation.points;
        const radius = selected ? 5 : 4;
        for (const [pointIndex, p] of points.entries()) {
          const active =
            captureState.vertex?.id === annotation.id && captureState.vertex?.index === pointIndex;
          vertexShape(
            p[0],
            p[1],
            active ? radius + 3 : radius,
            active ? "#ffffff" : color,
            "#0b1020",
          );
        }
      }
    } else {
      const diameter =
        (annotation.size || 0.02) * Math.min(pw, ph);
      if (annotation.points.length === 1) {
        const p = annotation.points[0];
        vertexShape(
          p[0],
          p[1],
          diameter / 2,
          color,
          null,
        ).setAttribute("fill-opacity", annotation.enabled ? "0.5" : "0.2");
      } else {
        make("polyline", {
          ...attrs,
          "stroke-width": String(Math.max(2, diameter)),
          "stroke-opacity": annotation.enabled
            ? selected
              ? "0.8"
              : "0.55"
            : "0.2",
          "stroke-linecap": "round",
          "stroke-linejoin": "round",
        });
      }
    }
  }
  if (captureState.draft.length) {
    const color = captureState.mode === "exclude" ? "#fb7185" : classColor(semanticEditor.activeClassId);
    const pts = [...captureState.draft,...(captureState.draftCursor?[captureState.draftCursor]:[])].map((p) => p.map((v) => v * 1000).join(",")).join(" ");
    make("polyline", {
      points: pts,
      fill: captureState.draft.length >= 3 ? color : "none",
      "fill-opacity": "0.12",
      stroke: color,
      "stroke-width": 2,
      "stroke-dasharray": "6 4",
      "vector-effect": "non-scaling-stroke",
    });
    for (const p of captureState.draft) vertexShape(p[0], p[1], 4, color, "#ffffff");
    if (captureState.draft.length >= 3) {
      vertexShape(captureState.draft[0][0], captureState.draft[0][1], 7, "none", color);
    }
  }
  drawAISelection(make);
  for (const p of captureState.prompts) {
    const x = p.point[0] * 1000,
      y = p.point[1] * 1000;
    vertexShape(
      p.point[0],
      p.point[1],
      7,
      p.positive ? "#16a34a" : "#dc2626",
      "#ffffff",
    );
    make("path", {
      d: "M" + (x - 4) + " " + y + "h8" + (p.positive ? " M" + x + " " + (y - 4) + "v8" : ""),
      stroke: "#ffffff",
      "stroke-width": 2,
      "vector-effect": "non-scaling-stroke",
    }).dataset.prompt = "1";
  }
  if (captureState.mobileResult && captureState.mode !== "box") {
    const a = captureState.box || [0.06, 0.06, 0.88, 0.88];
    make("rect", {
      x: a[0] * 1000,
      y: a[1] * 1000,
      width: a[2] * 1000,
      height: a[3] * 1000,
      fill: "none",
      stroke: "#4ade80",
      "stroke-width": 2,
      "vector-effect": "non-scaling-stroke",
    });
    const r = captureState.mobileResult.roi;
    make("rect", {
      x: r[0] * 1000,
      y: r[1] * 1000,
      width: r[2] * 1000,
      height: r[3] * 1000,
      fill: "none",
      stroke: "#fbbf24",
      "stroke-width": 2,
      "stroke-dasharray": "7 5",
      "vector-effect": "non-scaling-stroke",
    });
  }
  if (captureState.mode === "box" && captureState.box) {
    make("rect", {
      x: captureState.box[0] * 1000,
      y: captureState.box[1] * 1000,
      width: captureState.box[2] * 1000,
      height: captureState.box[3] * 1000,
      fill: "none",
      stroke: "#facc15",
      "stroke-width": 3,
      "stroke-dasharray": "8 5",
      "vector-effect": "non-scaling-stroke",
    });
  }
  if (captureState.brushCursor && (captureState.mode === "brush" || captureState.mode === "eraser")) {
    const radius = (currentBrushSize() * Math.min(pw, ph)) / 2;
    make("ellipse", {
      cx: captureState.brushCursor[0] * 1000,
      cy: captureState.brushCursor[1] * 1000,
      rx: (radius * 1000) / pw,
      ry: (radius * 1000) / ph,
      fill: "none",
      stroke: captureState.mode === "eraser" ? "#fb7185" : "#ffffff",
      "stroke-width": 2,
    });
  }
  const polygons = semanticEditor.annotations.filter(
    (a) => a.type === "polygon",
  ).length;
  const brushes = semanticEditor.annotations.length - polygons;
  $("studioPolygonCount").textContent =
    polygons +
    " polygons · " +
    brushes +
    " strokes · " +
    captureState.prompts.length +
    " guidance points" +
    (captureState.draft.length ? " · " + captureState.draft.length + " unfinished vertices" : "");
}
