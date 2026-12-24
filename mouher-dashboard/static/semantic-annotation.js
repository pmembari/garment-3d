/* Public semantic annotation engine entrypoint. */
(function (root) {
  "use strict";
  const node = typeof module !== "undefined" && module.exports;
  const core = node ? require("./annotation/core.js") : root.MouherAnnotationCore;
  const State = node ? require("./annotation/state.js") : root.MouherAnnotationState;
  const editing = node ? require("./annotation/editing.js") : root.MouherAnnotationEditing;
  const raster = node ? require("./annotation/raster.js") : root.MouherAnnotationRaster;
  const serialization = node ? require("./annotation/serialization.js") : root.MouherAnnotationSerialization;
  const SemanticAnnotationEngine = serialization(raster(editing(State)));
  SemanticAnnotationEngine.SCHEMA_VERSION = core.SCHEMA_VERSION;
  SemanticAnnotationEngine.DEFAULT_CLASSES = core.DEFAULT_CLASSES;
  if (node) module.exports = SemanticAnnotationEngine;
  root.SemanticAnnotationEngine = SemanticAnnotationEngine;
})(typeof window !== "undefined" ? window : globalThis);
