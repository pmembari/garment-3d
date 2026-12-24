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

  const shared = { SCHEMA_VERSION, MAX_CLASSES, MAX_OBJECTS, MAX_ANNOTATIONS, MAX_HISTORY, DEFAULT_CLASSES, clone, uid, isFiniteNumber, validPoint, normalizePoint, validColor, normalizeRole };
  if (typeof module !== "undefined" && module.exports) module.exports = shared;
  else root.MouherAnnotationCore = shared;
})(typeof window !== "undefined" ? window : globalThis);
