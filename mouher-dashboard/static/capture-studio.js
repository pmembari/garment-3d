// Compatibility entry point for the modular capture studio.
import("./capture/bootstrap.mjs?v=video-1")
  .then(({ startCaptureStudio }) => startCaptureStudio())
  .catch((error) => {
    console.error("Capture studio initialization failed", error);
    const status = document.getElementById("studioStatus");
    if (status) status.textContent = "Capture studio failed to load: " + error.message;
  });
