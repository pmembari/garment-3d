import { close } from "./camera-lifecycle.mjs";
import { $, params, simple, format } from "./configuration.mjs";
import { captureState } from "./state.mjs";

export function bindConfigurationEvents() {
  $("studioStart").onclick = () => {
    $("studioConfigure").click();
  };

  $("studioConfigPanel").hidden = format === "video" || (simple && params.has("subject"));

  $("studioChange").onclick = () => {
    if (!captureState.busy && !captureState.opening) {
      close();
      $("studioConfigPanel").hidden = false;
    }
  };

  $("studioConfigure").onclick = () => {
    if (captureState.busy || captureState.opening || captureState.rec?.state === "recording") return;
    if (
      !confirm(
        "Switch capture configuration? Saved sessions are preserved; unsaved attempts are discarded.",
      )
    )
      return;
    location.search = new URLSearchParams({
      method: $("studioMethod").value,
      format: $("studioFormat").value,
      detail: $("studioDetail").value,
      subject: $("studioSubject").value,
      ...(!simple ? { advanced: "1" } : {}),
    }).toString();
  };
}
