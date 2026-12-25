import { close } from "./camera-lifecycle.mjs";
import { buttons, clearPreview, eco, render, status } from "./capture-ui.mjs";
import { $, configKey, detail, format, method, simple, steps } from "./configuration.mjs";
import { initializeSemanticInspector } from "./inspector-actions.mjs";
import { reviewSaved, invalidateFrameCache } from "./review.mjs";
import { captureState, semanticEditor } from "./state.mjs";

export async function save(state, automatic = false, optional = false, corrected = false) {
  const deferred = optional && format === "video" && !automatic;
  const s = steps[captureState.index];
  if (
    captureState.busy ||
    state !== "accepted" ||
    (!automatic && !deferred && !$("studioConfirm").checked) ||
    (automatic && (format !== "video" || captureState.pending?.warnings?.length)) ||
    (s.kind === "photo" &&
      ((!captureState.pending?.passed && !deferred) || !captureState.pending?.attempt ||
        window.SemanticAnnotationEngine.isStaleQa(
          { generation: captureState.pending.generation, revision: captureState.pending.revision },
          { generation: captureState.qaGeneration, revision: captureState.annotationRevision },
        )))
  )
    return;
  if (
    !deferred && captureState.pending?.warnings?.length &&
    !confirm(
      "Accept this photo with recorded quality warnings: " +
        captureState.pending.warnings.join(", ") +
        "? Reconstruction quality may be reduced.",
    )
  )
    return;
  captureState.busy = true;
  close();
  buttons();
  try {
    const payload = {
      session: captureState.session,
      step: s.id,
      attempt: captureState.pending?.attempt,
      manualApproved: !automatic && !deferred,
      deferReview: deferred,
      temporal: corrected ? {keyframe:true} : captureState.temporal,
      autoApproved: automatic,
      warningsApproved: !deferred && !!captureState.pending?.warnings?.length,
      targetAngle: s.angle ?? null,
      elevation: s.height ?? null,
      estimatedPose: captureState.capturedPose,
    };
    if (s.kind === "photo" && captureState.pending?.attempt) {
      payload.annotationState = semanticEditor.export();
      payload.annotationRevision = captureState.annotationRevision;
    }
    const d = await eco("accept", payload);
    captureState.records.set(s.id, d.record);
    const refreshed = await eco("session", { session: captureState.session });
    captureState.records = new Map(refreshed.records.map((r) => [r.step, r]));
    captureState.pending=null;
    if(format==="video")window.mouherClearDraft?.(s.id);
    invalidateFrameCache();
    if (format !== "video" && simple && captureState.index < steps.length - 1) captureState.index++;
    if(format === "video") {
      captureState.dirty=false;
      captureState.temporal=d.record.temporal || null;
      $("studioSaved").textContent="Saved: "+d.record.state;
      $("studioAutoStatus").textContent="Saved locally — inference not started";
      window.mouherRefreshBatch?.();
      status("Annotation saved. Select frames and run guided reprocessing when ready.");
      return true;
    }
    render();
    status(
      steps.every((x) => captureState.records.has(x.id))
        ? "All planned views saved. Finish dataset below."
        : "Saved! Follow the next picture.",
    );
  } catch (e) {
    status(e.message);
  } finally {
    captureState.busy = false;
    buttons();
  }

}

export async function navigate(i) {
  if (captureState.busy || i < 0 || i >= steps.length || captureState.rec?.state === "recording") return;
  if (
    format !== "video" && i > captureState.index &&
    steps.slice(0, i).some((s) => !s.optional && !captureState.records.has(s.id))
  ) {
    status("Complete the current required step first.");
    $("studioStep").value = String(captureState.index);
    return;
  }
  if(format==="video"&&captureState.dirty&&captureState.editBlob){
    if(!window.mouherStoreDraft?.()){status("Draft could not be saved; navigation cancelled.");return;}
    captureState.dirty=false;
  }
  if ((captureState.pending || captureState.dirty || (format !== "video" && captureState.editBlob)) && !confirm("Discard unsaved attempt?")) {
    $("studioStep").value = String(captureState.index);
    return;
  }
  if (captureState.pending?.attempt) {
    try {
      await eco("discard", { session: captureState.session, attempt: captureState.pending.attempt });
    } catch (e) {
      status(e.message);
      return;
    }
  }
  close();
  captureState.box = null;
  captureState.index = i;
  if(format==="video"){try{localStorage.setItem("mouherLastFrame-"+captureState.session,steps[i].id);}catch{}}
  render(format === "video");
  if (format === "video") window.dispatchEvent(new Event("mouher-video-step"));
}

export function download(blob, name) {
  const a = document.createElement("a"),
    u = URL.createObjectURL(blob);
  a.href = u;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(u), 60000);
}

export function filename(r) {
  return (
    r.group +
    "/" +
    r.step +
    (r.blob.type.startsWith("image/")
      ? ".jpg"
      : r.blob.type.includes("mp4")
        ? ".mp4"
        : ".webm")
  );
}

export function bindSession() {
  $("studioSetupNext").onclick = () => {
    $("studioConfirm").checked = true;
    save("accepted");
  };

  $("studioAccept").onclick = () => {
    if ($("studioAccept").disabled) return;
    if (format === "video") {
      const panel = $("annotationExtract").closest("details");
      if (panel) panel.open = true;
      $("annotationExtract").scrollIntoView({block:"center"});
      $("annotationExtract").focus();
    } else save("accepted");
  };

  $("studioFinish").onclick = () => $("studioExport").click();

  $("studioSkip").onclick = () => {
    if (
      steps[captureState.index].optional &&
      (!captureState.records.has(steps[captureState.index].id) ||
        confirm("Replace existing optional capture with skipped?"))
    )
      save("skipped");
  };

  $("studioDiscard").onclick = async () => {
    if (captureState.busy) return;
    captureState.busy = true;
    buttons();
    try {
      if (captureState.pending?.attempt)
        await eco("discard", { session: captureState.session, attempt: captureState.pending.attempt });
      if(format==="video")window.mouherClearDraft?.(steps[captureState.index].id);
      clearPreview();
      status("Unsaved attempt discarded. Open camera to recapture.");
      if (captureState.records.get(steps[captureState.index].id)?.kind === "photo")
        reviewSaved(steps[captureState.index].id);
    } catch (e) {
      status(e.message);
    } finally {
      captureState.busy = false;
      buttons();
    }
  };

  $("studioPrev").onclick = () => navigate(captureState.index - 1);

  $("studioNext").onclick = () => navigate(captureState.index + 1);

  $("studioStep").onchange = (e) => navigate(Number(e.target.value));

  $("studioConfirm").onchange = buttons;

  $("studioExport").onclick = async () => {
    try {
      const d = await eco("manifest", {
        version: 1,
        session: captureState.session,
        staticGroup: "static_subject",
        captureMethod: method,
        captureFormat: format,
        detail,
        maskRequired: true,
        anglesAreTargets: format !== "video",
        missingRequired: steps
          .filter((s) => !captureState.records.has(s.id))
          .map((s) => s.id),
      });
      status(
        "Dataset manifest saved: " +
          d.path +
          " — full 3D coverage still needs reconstruction validation.",
      );
    } catch (e) {
      status(e.message);
    }
  };

  $("studioList").onclick = async () => {
    try {
      const d = await eco("session", { session: captureState.session });
      $("studioFiles").textContent = d.path;
    } catch (e) {
      status(e.message);
    }
  };

  $("studioNew").onclick = async () => {
    window.MouherScene.reset();
    captureState.pointerZero = null;
    captureState.pointerROI = null;
    if (!confirm("Start a new session? Existing captures remain on disk."))
      return;
    captureState.session = crypto.randomUUID();
    localStorage.setItem("mouherGeometrySession-" + configKey, captureState.session);
    captureState.records.clear();
    if (format === "video") await window.mouherRestoreVideo();
    captureState.box = null;
    close();
    captureState.index = 0;
    render();
  };

  window.addEventListener("pagehide", close);

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) close();
  });

  for (const [i, s] of steps.entries()) {
    const o = document.createElement("option");
    o.value = i;
    o.textContent = i + 1 + ". " + s.title;
    $("studioStep").append(o);
  }

  initializeSemanticInspector();

  (async () => {
    try {
      captureState.session =
        localStorage.getItem("mouherGeometrySession-" + configKey) ||
        crypto.randomUUID();
      localStorage.setItem("mouherGeometrySession-" + configKey, captureState.session);
      const d = await eco("session", { session: captureState.session });
      for (const r of d.records) captureState.records.set(r.step, r);
      captureState.db = true;
      if (format === "video") await window.mouherRestoreVideo();
      captureState.index = steps.findIndex((s) => !captureState.records.has(s.id));
      if (captureState.index < 0) captureState.index = steps.length - 1;
      if(format==="video"){const last=localStorage.getItem("mouherLastFrame-"+captureState.session);const i=steps.findIndex(s=>s.id===last);if(i>=0)captureState.index=i;}
      render();
      if(format==="video"&&steps[captureState.index].kind==="photo"&&!captureState.records.has(steps[captureState.index].id))await window.mouherLoadCurrentVideoFrame?.();
      status(format === "video" ? "Ready. Record or import video, then select frames." : "Ready. Follow the picture and instructions.");
    } catch (e) {
      status("Local storage unavailable: " + e.message);
      buttons();
    }
  })();
}
