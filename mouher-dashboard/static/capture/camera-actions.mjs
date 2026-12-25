import { videoCameraError, recordingConstraints } from "./video/resolution.mjs";
import { close } from "./camera-lifecycle.mjs";
import { showBox } from "./camera-roi.mjs";
import { buttons, cameraReady, clearPreview, eco, render, showPreview, status } from "./capture-ui.mjs";
import { $, count, format, method, steps, subject, video } from "./configuration.mjs";
import { resetLightState } from "./lighting.mjs";
import { startPointer } from "./orientation-guide.mjs";
import { drawPolygons } from "./overlay.mjs";
import { analyzeEdit } from "./quality.mjs";
import { showQA } from "./review.mjs";
import { runMobile } from "./segmentation.mjs";
import { captureState } from "./state.mjs";

export function bindCameraActions() {
  $("studioOpen").onclick = async () => {
    if (format !== "video") window.MouherLivePose.unlock();
    captureState.opening = true;
    buttons();
    try {
      if (!navigator.mediaDevices?.getUserMedia)
        throw Error("HTTPS or localhost required");
      captureState.stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: { ideal: "environment" },
          ...(format === "video" ? recordingConstraints(Number($("videoRecordFps").value)) : {
            width: { ideal: 1920, max: 1920 }, height: { ideal: 1080, max: 1080 }, frameRate: { ideal: 10, max: 15 },
          }),
        },
      });
      video.srcObject = captureState.stream;
      await video.play();
      if (!captureState.box) captureState.box = [0.06, 0.06, 0.88, 0.88];
      $("studioCameraArea").classList.add("camera-on");
      if (format !== "video") showBox();
      captureState.stream.getVideoTracks()[0].addEventListener("ended", () => {
        if (captureState.rec?.state === "recording") captureState.rec.stop();
        close();
        status("Camera disconnected.");
      });
      if (format === "video") {
        const error = videoCameraError(video, captureState.stream.getVideoTracks()[0].getSettings(), Number($("videoRecordFps").value));
        if (error) throw Error(error);
        $("videoStatus").textContent = "Full HD camera verified. Ready to record.";
        $("studioBox").hidden = true;
        $("studioMetrics").textContent = `${video.videoWidth}×${video.videoHeight} · ${captureState.stream.getVideoTracks()[0].getSettings().frameRate ?? "unknown"} FPS · live image verification`;
        status("Camera ready. Press Start recording.");
        return;
      }
      status(
        steps[captureState.index].kind === "setup"
          ? "Check your camera framing, then confirm setup."
          : "Frame your entire subject, then tap Take photo.",
      );
      $("studioMetrics").textContent =
        video.videoWidth +
        "×" +
        video.videoHeight +
        " · lightweight pose guidance";
      window.MouherScene.start(video, (rows, error) => {
        $("sceneLiveStatus").textContent = error
          ? "Scene detection unavailable: " + error
          : rows.length
            ? rows
                .map(
                  (r) =>
                    r.label +
                    " · " +
                    r.id +
                    " · " +
                    (r.visible
                      ? Math.round(r.score * 100) + "%"
                      : "temporarily lost"),
                )
                .join(" | ")
            : "No objects detected";
      });
      $("livePosePanel").hidden = format === "video" || steps[captureState.index].kind !== "photo";
      if (subject.value !== "head") $("orientationSource").value = "pointer";
      $("pointerSettings").hidden = $("orientationSource").value !== "pointer";
      $("livePoseAngles").textContent = "";
      $("livePoseAuto").checked =
        $("livePoseSolo").checked || $("livePoseAuto").checked;
      if (
        !$("livePosePanel").hidden &&
        $("orientationSource").value === "pointer"
      )
        startPointer();
      else if (!$("livePosePanel").hidden)
        window.MouherLivePose.start({
          video,
          step: steps[captureState.index],
          subject: subject.value,
          method,
          roi: () => captureState.box,
          profile: () => $("livePoseProfile").value,
          spacing: 360 / count,
          previous:
            steps[captureState.index - 1]?.height === steps[captureState.index].height
              ? captureState.records.get(steps[captureState.index - 1].id)?.estimatedPose
              : null,
          report: (r) => {
            if (!captureState.stream) return;
            captureState.latestPose = r.pose
              ? {
                  ...r.pose,
                  profile: $("livePoseProfile").value,
                  source: "browser_face_landmarker",
                  at: performance.now(),
                }
              : null;
            $("livePoseStatus").textContent = r.message;
            $("livePoseStatus").style.color = r.ready ? "#4ade80" : "#fbbf24";
            $("livePoseDiagnostics").textContent = r.diagnostic
              ? r.diagnostic.mode +
                " · " +
                r.diagnostic.width +
                "×" +
                r.diagnostic.height +
                " · " +
                r.diagnostic.landmarks +
                " landmarks · missed " +
                r.diagnostic.misses
              : "";
            $("livePoseAngles").textContent = r.target
              ? "Target yaw " +
                Math.round(r.target.yaw) +
                "° ±" +
                (r.limits?.yaw ?? 4) +
                "° / pitch " +
                r.target.pitch +
                "° · " +
                (r.pose
                  ? "Detected yaw " +
                    Math.round(r.pose.yaw) +
                    "° / pitch " +
                    Math.round(r.pose.pitch) +
                    "° / roll " +
                    Math.round(r.pose.roll) +
                    "°"
                  : "Not verified")
              : "";
          },
          voice: () => $("livePoseVoice").checked,
          sound: () => $("livePoseSound").checked,
          auto: () =>
            !captureState.opening && !captureState.busy && cameraReady() && $("livePoseAuto").checked,
          capture: (p) => {
            captureState.triggerPose = p;
            captureState.soloTriggered = $("livePoseSolo").checked;
            $("studioTake").click();
          },
        });
    } catch (e) {
      close();
      const message = format === "video" && e.name === "OverconstrainedError" ? "Camera cannot provide 1920×1080 at the selected FPS. Try 30 FPS or a different camera." : e.message;
      if (format === "video") $("videoStatus").textContent = message;
      status(message);
    } finally {
      captureState.opening = false;
      buttons();
    }
  };

  $("studioClose").onclick = close;

  $("studioTake").onclick = async () => {
    if (format === "video") return;
    if (captureState.busy || captureState.opening || !cameraReady()) {
      status("Camera not ready. Open camera first.");
      return;
    }
    const solo = captureState.soloTriggered && $("livePoseSolo").checked;
    captureState.soloTriggered = false;
    const pose =
      captureState.triggerPose ||
      (captureState.latestPose && performance.now() - captureState.latestPose.at < 400
        ? captureState.latestPose
        : null);
    captureState.triggerPose = null;
    captureState.capturedPose = pose
      ? {
          yaw: pose.yaw,
          pitch: pose.pitch,
          roll: pose.roll,
          profile: pose.profile,
          source: pose.source,
        }
      : null;
    let advance = false,
      retry = false,
      deferred = false;
    if (captureState.retryStep !== steps[captureState.index].id) {
      captureState.retries = 0;
      captureState.retryStep = steps[captureState.index].id;
    }
    captureState.busy = true;
    buttons();
    try {
      if (captureState.pending?.attempt)
        await eco("discard", { session: captureState.session, attempt: captureState.pending.attempt });
      clearPreview();
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      const zoom = captureState.stream.getVideoTracks()[0].getSettings().zoom ?? null;
      close();
      const blob = await new Promise((r) =>
        canvas.toBlob(r, "image/jpeg", 0.95),
      );
      canvas.width = canvas.height = 0;
      if (!blob) throw Error("Photo encoding failed");
      showPreview(blob);
      captureState.editBlob = blob;
      resetLightState(blob);
      captureState.editZoom = zoom;
      captureState.capturedScene = [];
      try {
        captureState.capturedScene = await window.MouherScene.photo(blob);
      } catch (e) {
        $("sceneLiveStatus").textContent =
          "Scene detection unavailable: " + e.message;
      }
      $("studioPolygonEditor").hidden = false;
      drawPolygons();
      try {
        await runMobile();
        await analyzeEdit();
        if (
          solo &&
          captureState.pending?.passed &&
          captureState.mobileResult &&
          steps[captureState.index].kind === "photo"
        ) {
          const s = steps[captureState.index];
          const d = await eco("accept", {
            session: captureState.session,
            step: s.id,
            attempt: captureState.pending.attempt,
            manualApproved: false,
            autoApproved: !captureState.pending.warnings.length,
            deferReview: !!captureState.pending.warnings.length,
            targetAngle: s.angle ?? null,
            elevation: s.height ?? null,
            estimatedPose: captureState.capturedPose,
          });
          captureState.records.set(s.id, d.record);
          deferred = d.record.state === "review_pending";
          advance = true;
          captureState.retries = 0;
          clearPreview();
          $("annotationShell").hidden = true;
          if (captureState.index < steps.length - 1) captureState.index++;
          render();
        } else if (solo && !captureState.pending?.passed && captureState.retries < 2) {
          captureState.retries++;
          retry = true;
          clearPreview();
        } else if ($("livePoseVoice").checked)
          window.MouherLivePose.speak("Photo captured. Review required.", true);
      } catch (e) {
        showQA(null);
        $("studioAutoStatus").textContent =
          "Automatic segmentation unavailable — edit manually";
        status(
          "Photo captured. Automatic analysis failed: " +
            e.message +
            ". Choose Start empty mask, draw polygons, then Apply edits & check quality.",
        );
      }
    } catch (e) {
      close();
      status(e.message);
    } finally {
      captureState.busy = false;
      buttons();
      if (retry) {
        $("studioOpen").click();
        if ($("livePoseVoice").checked)
          window.MouherLivePose.speak(
            "Quality failed. Retake this position.",
            true,
          );
      } else if (advance) {
        if (!captureState.records.has(steps[captureState.index].id)) $("studioOpen").click();
        if ($("livePoseVoice").checked)
          window.MouherLivePose.speak(
            deferred
              ? "Saved for later review. Next position."
              : "Photo accepted. Next position.",
            true,
          );
      }
    }
  };
}
