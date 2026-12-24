import { $ } from "./configuration.mjs";
import { requestRender } from "./editor-controls.mjs";
import { captureState, stage, surface } from "./state.mjs";

export function fitAnnotation(anchor = null) {
  const im = $("studioPhoto"),
    z = Number($("annotationZoom").value) / 100;
  if (
    !im.naturalWidth ||
    !stage.clientWidth ||
    !stage.clientHeight ||
    $("annotationShell").hidden
  )
    return;
  const fitted = window.SemanticAnnotationEngine.fitSurface(
    stage.clientWidth,
    stage.clientHeight,
    im.naturalWidth,
    im.naturalHeight,
    z,
  );
  if (!fitted) return;
  surface.style.width = fitted.width + "px";
  surface.style.height = fitted.height + "px";
  stage.classList.toggle("annotation-zoomed", fitted.zoomed);
  if (anchor && z !== 1) {
    const shifted = window.SemanticAnnotationEngine.anchoredScroll(
      stage.scrollLeft,
      stage.scrollTop,
      surface.getBoundingClientRect(),
      anchor.u,
      anchor.v,
      anchor.x,
      anchor.y,
    );
    stage.scrollLeft = shifted.scrollLeft;
    stage.scrollTop = shifted.scrollTop;
  }
  if (z === 1) {
    stage.scrollLeft = 0;
    stage.scrollTop = 0;
  }
  requestRender();
}

export function scheduleFit() {
  cancelAnimationFrame(captureState.layoutFrame);
  captureState.layoutFrame = requestAnimationFrame(() => fitAnnotation());
}

export function bindViewport() {
  new ResizeObserver(scheduleFit).observe(stage);

  $("studioPhoto").addEventListener("load", () => {
    $("annotationZoom").value = 100;
    scheduleFit();
  });

  $("annotationZoom").oninput = () => fitAnnotation();

  $("annotationFit").onclick = () => {
    $("annotationZoom").value = 100;
    fitAnnotation();
  };

  stage.addEventListener(
    "wheel",
    (e) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const r = surface.getBoundingClientRect();
      if (!r.width || !r.height) return;
      const anchor = {
        u: (e.clientX - r.left) / r.width,
        v: (e.clientY - r.top) / r.height,
        x: e.clientX,
        y: e.clientY,
      };
      $("annotationZoom").value = Math.max(
        100,
        Math.min(
          300,
          Number($("annotationZoom").value) * Math.exp(-e.deltaY * 0.002),
        ),
      );
      fitAnnotation(anchor);
    },
    { passive: false },
  );

  document.addEventListener("fullscreenchange", scheduleFit);

  $("annotationFullscreen").onclick = async () => {
    const shell = $("annotationShell");
    if (document.fullscreenElement === shell) {
      await document.exitFullscreen();
      return;
    }
    if (shell.requestFullscreen) {
      try {
        await shell.requestFullscreen();
        return;
      } catch {
        // Fall back to the in-page expanded workspace.
      }
    }
    shell.classList.toggle("annotation-expanded");
    scheduleFit();
  };
}
