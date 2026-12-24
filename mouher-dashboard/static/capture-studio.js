// Initialize the capture studio and report module failures visibly.
const build = document.querySelector("#captureBuild");
const revision = new URL(document.currentScript.src).searchParams.get("v") || "unknown";
const indicator = document.getElementById("captureInitialization");
import("./capture/bootstrap.mjs?v=" + encodeURIComponent(revision))
  .then(({ startCaptureStudio }) => {
    startCaptureStudio();
    if (indicator) indicator.textContent = "Capture controls initialized.";
  })
  .catch((error) => {
    console.error("Capture studio initialization failed", error);
    if (indicator) indicator.textContent = "Capture initialization failed: " + error.message;
    const status = document.getElementById("studioStatus");
    if (status) status.textContent = "Capture studio failed to load: " + error.message;
  });
