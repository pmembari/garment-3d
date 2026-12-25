import { from64 } from "./api.mjs";
import { displayMask, eco, render, showPreview, status } from "./capture-ui.mjs";
import { $, format, steps } from "./configuration.mjs";
import { restoreSavedFrame } from "./restore-frame.mjs";
import { captureState } from "./state.mjs";

export function showQA(q, zoom = null, passed = null, saved = false) {
  const chips = $("annotationQABadges");
  chips.replaceChildren();
  $("studioAutoStatus").dataset.state = !q
    ? "unknown"
    : passed
      ? "pass"
      : "fail";
  const panel = $("studioQualityList");
  panel.replaceChildren();
  $("studioAutoStatus").textContent = !q
    ? "No photo analyzed yet"
    : saved
      ? "Saved · manually accepted"
      : passed
        ? "Automatic QA passed — manual approval required"
        : "Automatic QA failed — refine mask or recapture";
  if (!q) return;
  const k = q.checks || {},
    g = q.geometry || {},
    refs = g.references || [],
    warnings = q.warnings || [];
  if (warnings.length && passed && !saved)
    $("studioAutoStatus").textContent =
      "Review required — " + warnings.join(", ") + " warning";
  const entries = [
    ["Foreground area valid", k.subject],
    ["Framing / mask margins", k.framing],
    ...(k.roi_clearance === undefined
      ? []
      : [["ROI boundary clearance", k.roi_clearance]]),
    ["Lighting", k.lighting],
    ["Sharpness", k.sharpness],
    ["Noise", k.noise],
    ["Resolution", k.resolution],
    ["Previous view geometry", refs.at(-1)?.passed],
    ["Two views back", refs.length === 2 ? refs[0].passed : null],
    [
      "Three-view tracks",
      g.three_view_tracks == null ? null : g.three_view_tracks >= 6,
    ],
    [
      "Duplicate check",
      g.duplicate_suspected == null ? null : !g.duplicate_suspected,
    ],
    ["Reported zoom", zoom == null ? null : Math.abs(zoom - 1) < 0.05],
    ["Correct angle / subject identity", null],
  ];
  for (const [name, value] of entries) {
    const row = document.createElement("li");
    const warn =
      (name === "Lighting" && warnings.includes("lighting")) ||
      ([
        "Previous view geometry",
        "Two views back",
        "Three-view tracks",
      ].includes(name) &&
        value === false &&
        warnings.includes("geometry"));
    row.textContent =
      name +
      " — " +
      (warn
        ? "WARNING"
        : value === true
          ? "PASS"
          : value === false
            ? "FAIL"
            : "Not verified / manual");
    row.dataset.state = warn
      ? "warning"
      : value === true
        ? "pass"
        : value === false
          ? "fail"
          : "unknown";
    if (warn) row.style.color = "#fbbf24";
    panel.append(row);
    if (
      value !== null &&
      value !== undefined &&
      [
        "Foreground area valid",
        "Framing / mask margins",
        "ROI boundary clearance",
        "Lighting",
        "Sharpness",
        "Noise",
        "Resolution",
      ].includes(name)
    ) {
      const chip = document.createElement("span");
      chip.dataset.state = row.dataset.state;
      chip.textContent = (warn ? "! " : value ? "✓ " : "! ") + name;
      if (warn) chip.style.color = "#fbbf24";
      chips.append(chip);
    }
  }
  if (q.exposure) {
    const e = q.exposure,
      row = document.createElement("li");
    row.textContent =
      "Exposure (" +
      e.source +
      "): median " +
      (e.median ?? "N/A") +
      " / 255; shadow " +
      (e.shadow == null ? "N/A" : Math.round(e.shadow * 100) + "%") +
      "; highlight " +
      (e.highlight == null ? "N/A" : Math.round(e.highlight * 100) + "%") +
      " — " +
      e.reason;
    panel.append(row);
  }
  if (
    q.lightAdjustments &&
    window.MouherLightAdjust &&
    !window.MouherLightAdjust.isIdentity(q.lightAdjustments)
  ) {
    const row = document.createElement("li");
    row.textContent =
      "Light edits — " +
      window.MouherLightAdjust.describe(q.lightAdjustments);
    panel.append(row);
  }
}

const cache=new Map();
function readFrame(session,step){
  const key=session+":"+step;
  if(!cache.has(key)){
    const task=eco("review",{session,step}).catch(e=>{cache.delete(key);throw e;});
    cache.set(key,task);
    while(cache.size>5)cache.delete(cache.keys().next().value);
  }
  return cache.get(key);
}
export function invalidateFrameCache(){cache.clear();}
export async function reviewSaved(step) {
  const gen = ++captureState.reviewGeneration;
  try {
    const d = format==="video" ? await readFrame(captureState.session,step) : await eco("review", { session: captureState.session, step });
    if (
      gen !== captureState.reviewGeneration ||
      steps[captureState.index].id !== step ||
      captureState.pending ||
      captureState.stream ||
      captureState.busy
    )
      return;
    const blob=from64(d.image,"image/jpeg");
    if(format==="video"){
      const image=new Image(),url=URL.createObjectURL(blob);image.src=url;
      try{await image.decode();}finally{URL.revokeObjectURL(url);}
      if(gen!==captureState.reviewGeneration)return;
    }
    showPreview(blob);
    await $("studioPhoto").decode();
    displayMask(from64(d.mask));
    captureState.capturedScene = Array.isArray(d.record?.quality?.sceneObjects)
      ? d.record.quality.sceneObjects
      : [];
    const savedBox = d.record?.quality?.accept_roi;
    if (
      Array.isArray(savedBox) &&
      savedBox.length === 4 &&
      savedBox.every((value) => typeof value === "number" && Number.isFinite(value))
    ) {
      captureState.box = savedBox;
    }
    if (d.record?.estimatedPose && typeof d.record.estimatedPose === "object") {
      captureState.capturedPose = d.record.estimatedPose;
    }
    const restored = await restoreSavedFrame(d);
    if (gen !== captureState.reviewGeneration) return;
    if (restored) {
      captureState.pending = null;
      showQA(
        d.record.quality,
        null,
        true,
        d.record.state === "accepted",
      );
      showSceneRows(d.record.quality.sceneObjects);
    } else {
      showQA(d.record.quality, null, true, d.record.state === "accepted");
      showSceneRows(d.record.quality.sceneObjects);
    }
    if (d.record.state === "review_pending") {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "Approve saved frame";
      b.onclick = async () => {
        if (!confirm("Approve this saved frame and its warnings?")) return;
        try {
          const x = await eco("approve-review", {
            session: captureState.session,
            step,
            manualApproved: true,
            warningsApproved: true,
          });
          captureState.records.set(step, x.record);
          render();
        } catch (e) {
          status(e.message);
        }
      };
      $("studioQualityList").append(b);
    }
    if(format==="video"&&d.baseMask&&restored&&!captureState.reopenedBaseLabels)status("Saved AI base mask could not be decoded");
    $("studioQA").textContent = JSON.stringify(d.record.quality, null, 2);
    if(format==="video") for(const i of [captureState.index-1,captureState.index+1]){
      const s=steps[i];if(s && captureState.records.has(s.id))readFrame(captureState.session,s.id).catch(()=>{});
    }
  } catch (e) {
    if (gen === captureState.reviewGeneration && steps[captureState.index].id === step)
      status("Saved photo review: " + e.message);
  }
}

export function friendlyFailure(q, zoom) {
  if (zoom !== null && Math.abs(zoom - 1) >= 0.05)
    return "Set your lens to 1× and try again.";
  const k = q.checks || {};
  if (k.roi_clearance === false)
    return (
      "Required foreground touches ROI: " +
      (q.roi_edges || []).join(", ") +
      ". Enlarge the subject box or padding and rerun AI."
    );
  if (k.subject === false || k.framing === false)
    return "Keep the entire subject inside the outline with space around it. Adjust the outline or move back.";
  if (k.lighting === false)
    return (
      "Exposure failed: " +
      (q.exposure?.reason || "Use softer, brighter light") +
      ". Median " +
      (q.exposure?.median ?? "unknown") +
      " / 255. Try Light & luminance (Auto light, Shadows, Highlights) or retake."
    );
  if (k.sharpness === false) return "Hold still and focus on the subject.";
  if (k.noise === false) return "Add light and try again.";
  if (k.resolution === false)
    return "Use a camera with at least 1080p resolution.";
  return q.geometry?.guidance || "Try another photo of the same view.";
}

export function showSceneRows(rows) {
  if (!Array.isArray(rows)) return;
  const panel = document.getElementById("studioQualityList");
  for (const r of rows) {
    const li = document.createElement("li");
    li.textContent =
      "Scene: " +
      r.label +
      " · " +
      r.id +
      " · " +
      Math.round(r.score * 100) +
      "% (box only; not excluded)";
    panel.append(li);
  }
}
