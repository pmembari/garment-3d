import { close } from "./camera-lifecycle.mjs";
import { cameraReady, status } from "./capture-ui.mjs";
import { $, method, steps, video } from "./configuration.mjs";
import { captureState } from "./state.mjs";

export function startPointer() {
  const engine = window.MouherOrientation,
    s = steps[captureState.index],
    canvas = document.createElement("canvas"),
    ctx = canvas.getContext("2d", { willReadFrequently: true }),
    g = engine.state();
  const target = engine.wrap(-s.angle),
    mode = method === "turntable";
  let countdown = null,
    lastCount = null,
    readyBefore = false,
    lastFrame = -1;
  function tick() {
    if (!captureState.stream || $("orientationSource").value !== "pointer") return;
    if (!mode) {
      $("pointerStatus").textContent =
        "Pointer mode requires a fixed camera and rotating platform.";
      return;
    }
    if (!cameraReady() || video.currentTime === lastFrame) {
      captureState.pointerTimer = setTimeout(tick, 180);
      return;
    }
    lastFrame = video.currentTime;
    const scale = Math.min(
      1,
      640 / Math.max(video.videoWidth, video.videoHeight),
    );
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const now = performance.now(),
      m = captureState.pointerROI
        ? engine.marker(
            ctx.getImageData(0, 0, canvas.width, canvas.height).data,
            canvas.width,
            canvas.height,
            captureState.pointerROI,
          )
        : null;
    captureState.pointerSample = m ? { ...m, at: now } : null;
    const aspect = Number($("pointerAspect").value),
      v = engine.orientation(m, captureState.pointerZero, aspect),
      yaw =
        v === null
          ? null
          : engine.wrap(v * ($("pointerReverse").checked ? -1 : 1)),
      profile = $("livePoseProfile").value,
      tol = profile === "relaxed" ? 10 : profile === "balanced" ? 7 : 4,
      hold =
        profile === "relaxed" ? 500 : profile === "balanced" ? 700 : 1000,
      seconds = profile === "relaxed" ? 1 : profile === "balanced" ? 2 : 3;
    const ready = g.update(yaw, target, tol, now, hold);
    captureState.latestPose = Number.isFinite(yaw)
      ? {
          yaw,
          pitch: null,
          roll: null,
          profile,
          source: "calibrated_turntable_pointer",
          at: now,
        }
      : null;
    const error = yaw === null ? null : engine.wrap(target - yaw);
    let message = !captureState.pointerZero
      ? "Calibrate front first"
      : yaw === null
        ? "Pointer not visible. Hold position."
        : Math.abs(error) > tol
          ? error > 0
            ? "Rotate platform left"
            : "Rotate platform right"
          : "Hold still";
    if (!ready || !$("livePoseAuto").checked) {
      countdown = null;
      lastCount = null;
    }
    if (ready && !readyBefore && $("livePoseSound").checked)
      window.MouherLivePose.speak(
        "Correct platform angle. Hold still.",
        true,
      );
    readyBefore = ready;
    if (ready && $("livePoseAuto").checked && !captureState.busy && !captureState.opening) {
      if (countdown === null) countdown = now;
      const n = Math.max(0, seconds - Math.floor((now - countdown) / 1000));
      message = "Hold still " + n;
      if (n !== lastCount && $("livePoseVoice").checked)
        window.MouherLivePose.speak(String(n || "Capturing"), true);
      lastCount = n;
      if (!n) {
        captureState.triggerPose = captureState.latestPose;
        captureState.soloTriggered = $("livePoseSolo").checked;
        $("studioTake").click();
        return;
      }
    } else if ($("livePoseVoice").checked)
      window.MouherLivePose.speak(message);
    $("livePoseStatus").textContent = message;
    $("livePoseAngles").textContent =
      "Target " +
      target +
      "° · " +
      (yaw === null ? "Not verified" : Math.round(yaw) + "° platform yaw");
    $("livePoseDiagnostics").textContent =
      "Pointer source · elevation and subject alignment not measured";
    captureState.pointerTimer = setTimeout(tick, 180);
  }
  tick();
}

export function bindOrientationGuide() {
  $("pointerSelect").onclick = () => {
    captureState.pointerSelecting = true;
    $("pointerStatus").textContent =
      "Drag a rectangle around both dots and their full rotation path in camera preview.";
  };

  $("pointerZero").onclick = () => {
    if (!captureState.pointerSample || performance.now() - captureState.pointerSample.at > 700) {
      $("pointerStatus").textContent = "Both pointer dots must be visible now.";
      return;
    }
    captureState.pointerZero = { ...captureState.pointerSample };
    $("pointerStatus").textContent = "Front calibrated. Keep camera fixed.";
  };

  $("pointerAspect").onchange = $("pointerReverse").onchange = () => {
    captureState.pointerZero = null;
    $("pointerStatus").textContent = "Calibration changed. Recalibrate front.";
  };

  $("orientationSource").onchange = () => {
    if (captureState.stream) {
      close();
      status("Orientation source changed. Open camera again.");
    }
  };

  $("livePoseSolo").onchange = () => {
    if ($("livePoseSolo").checked) $("livePoseAuto").checked = true;
  };

  $("livePoseMuteTest").onclick = () => {
    window.MouherLivePose.unlock();
    window.MouherLivePose.speak("Voice guidance ready", true);
    $("livePoseStatus").textContent =
      "Sound enabled; waiting for correct pose.";
  };
}
