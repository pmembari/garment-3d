// Recording feedback follows MediaRecorder events, not button clicks.
export function recordingIndicator(recorder, fps) {
  const overlay = document.getElementById("videoRecOverlay");
  const elapsed = document.getElementById("videoElapsed");
  const preview = document.getElementById("studioVideoWrap");
  const stats = document.getElementById("videoRecordingStats");
  const stopButton = document.getElementById("videoStop");
  let started = 0, bytes = 0, timer = null;
  const previousOutline = preview.style.outline;
  const previousStop = stopButton.style.background;
  function tick() {
    const seconds = Math.floor((performance.now() - started) / 1000);
    elapsed.textContent = String(Math.floor(seconds / 60)).padStart(2, "0") + ":" + String(seconds % 60).padStart(2, "0");
    stats.textContent = "RECORDING · " + (fps ?? "unknown") + " camera FPS · " + (bytes / 1048576).toFixed(1) + " MiB recorded";
  }
  function warn(event) {
    if (recorder.state === "recording") { event.preventDefault(); event.returnValue = ""; }
  }
  return {
    addBytes(value) { bytes += value; },
    start() {
      if (timer !== null) return;
      started = performance.now();
      overlay.hidden = false;
      preview.style.outline = "4px solid #ef4444";
      stopButton.style.background = "#b91c1c";
      window.addEventListener("beforeunload", warn);
      tick();
      timer = setInterval(tick, 250);
    },
    stop() {
      clearInterval(timer); timer = null;
      overlay.hidden = true;
      preview.style.outline = previousOutline;
      stopButton.style.background = previousStop;
      window.removeEventListener("beforeunload", warn);
      stats.textContent = "Recording stopped · " + (bytes / 1048576).toFixed(1) + " MiB";
    }
  };
}
