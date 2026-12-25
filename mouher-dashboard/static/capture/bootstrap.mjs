import { bindCameraActions } from "./camera-actions.mjs";
import { bindCameraRoi } from "./camera-roi.mjs";
import { bindCaptureUi } from "./capture-ui.mjs";
import { bindConfigurationEvents } from "./configuration-events.mjs";
import { bindEditorControls } from "./editor-controls.mjs";
import { bindRefinement } from "./refinement.mjs";
import { bindGestures } from "./gestures.mjs";
import { bindLighting } from "./lighting.mjs";
import { bindOrientationGuide } from "./orientation-guide.mjs";
import { bindQuality } from "./quality.mjs";
import { bindRegions } from "./regions.mjs";
import { bindRenderer } from "./renderer.mjs";
import { showSceneRows } from "./review.mjs";
import { bindSegmentation } from "./segmentation.mjs";
import { bindSession } from "./session.mjs";
import { bindViewport } from "./viewport.mjs";

import { bindVideoReview } from "./video/review.mjs";

// Register handlers in the same order as the original capture studio.
export function startCaptureStudio() {
  window.showSceneRows = showSceneRows;
  bindConfigurationEvents();
  bindCameraRoi();
  bindCaptureUi();
  bindOrientationGuide();
  bindCameraActions();
  bindLighting();
  bindEditorControls();
  bindRenderer();
  bindViewport();
  bindRegions();
  bindGestures();
  bindRefinement();
  bindSegmentation();
  bindQuality();
  bindVideoReview();
  bindSession();
}
