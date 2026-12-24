import { buttons } from "./capture-ui.mjs";
import { $, video } from "./configuration.mjs";
import { captureState } from "./state.mjs";

export function close() {
  window.MouherScene?.stop();
  clearTimeout(captureState.pointerTimer);
  captureState.pointerSample = null;
  captureState.latestPose = null;
  window.MouherLivePose?.stop();
  $("livePosePanel").hidden = true;
  clearInterval(captureState.timer);
  captureState.stream?.getTracks().forEach((t) => t.stop());
  captureState.stream = null;
  video.srcObject = null;
  $("studioBox").hidden = true;
  $("studioCameraArea").classList.remove("camera-on");
  captureState.quality = null;
  captureState.previous = null;
  captureState.streak = 0;
  $("studioMetrics").textContent = "Camera off · no live processing";
  buttons();
}
