(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  if (params.get("format") !== "photo") params.set("format", "photo");
  for (const [id, key] of [
    ["studioMethod", "method"],
    ["studioFormat", "format"],
    ["studioDetail", "detail"],
  ]) {
    const e = $(id);
    if ([...e.options].some((o) => o.value === params.get(key)))
      e.value = params.get(key);
  }
  const method = $("studioMethod").value,
    format = $("studioFormat").value,
    detail = $("studioDetail").value;
  const subject = $("studioSubject");
  if ([...subject.options].some((o) => o.value === params.get("subject")))
    subject.value = params.get("subject");
  const simple = !params.has("advanced");
  document.body.classList.toggle("simple-capture", simple);
  $("studioStart").onclick = () => {
    $("studioConfigure").click();
  };
  $("studioConfigPanel").hidden = simple && params.has("subject");
  $("studioChange").onclick = () => {
    if (!busy && !opening) {
      close();
      $("studioConfigPanel").hidden = false;
    }
  };

  $("studioConfigure").onclick = () => {
    if (busy || opening || rec?.state === "recording") return;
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
  const configKey = method + "-" + format + "-" + detail + "-" + subject.value;
  const count = detail === "fast" ? 24 : detail === "detailed" ? 72 : 36;
  const heights = detail === "fast" ? ["Middle"] : ["Middle", "Upper", "Lower"];
  const steps = [
    {
      id: "calibration",
      group: "setup",
      title: "Camera calibration",
      tip: "Use 1x, clean lens, no digital zoom. Keep lens and resolution unchanged.",
      kind: "setup",
    },
    {
      id: "environment",
      group: "setup",
      title: "Environment",
      tip:
        method === "turntable"
          ? "Fix camera on tripod, use diffuse even light and matte background. Rotate only the subject, without deformation. Keep chair/platform out of subject masks."
          : "Keep subject rigid and stationary. Use diffuse light and enough room to walk safely.",
      kind: "setup",
    },
  ];
  for (const h of heights) {
    if (format !== "video")
      for (let i = 0; i < count; i++) {
        const angle = (i * 360) / count;
        steps.push({
          id: h.toLowerCase() + "_photo_" + String(i).padStart(3, "0"),
          group: "static_subject",
          title: h + " · " + angle + "° photo",
          angle,
          height: h,
          kind: "photo",
          tip:
            (method === "turntable"
              ? "Keep camera fixed within this ring; rotate subject relative to initial front by "
              : "Keep subject fixed; move camera relative to initial front by ") +
            angle +
            " degrees. Stop movement. Keep entire chosen subject visible with margins. Change camera elevation only between rings.",
        });
      }
    if (format !== "photo")
      for (let i = 0; i < 4; i++)
        steps.push({
          id: h.toLowerCase() + "_clip_" + i,
          group: "static_subject",
          title: h + " · " + i * 90 + "° to " + (i + 1) * 90 + "° video",
          angle: i * 90,
          height: h,
          kind: "video",
          tip:
            (method === "turntable"
              ? "Keep camera fixed and rotate the rigid subject slowly"
              : "Keep subject fixed and walk slowly with camera") +
            " through this 90-degree arc. Maintain framing and overlap; keep expression/shape constant.",
        });
  }
  const video = $("studioVideo");
  let db,
    session,
    index = 0,
    records = new Map(),
    stream,
    rec,
    timer,
    previous,
    quality = null,
    streak = 0,
    busy = false,
    pending = null,
    previewUrl,
    voiceAt = 0,
    lastAdvice = "",
    opening = false;
  let box = null,
    drag = null,
    pointerROI = null,
    pointerSelecting = false,
    pointerZero = null,
    pointerSample = null,
    pointerTimer = null;
  const selector = $("studioSelection");
  function coords(e) {
    const r = video.getBoundingClientRect();
    const scale = Math.min(
        r.width / video.videoWidth,
        r.height / video.videoHeight,
      ),
      w = video.videoWidth * scale,
      h = video.videoHeight * scale;
    return [
      Math.max(0, Math.min(1, (e.clientX - r.left - (r.width - w) / 2) / w)),
      Math.max(0, Math.min(1, (e.clientY - r.top - (r.height - h) / 2) / h)),
    ];
  }
  function showBox() {
    const overlay = $("studioBox");
    overlay.hidden = !box || !stream;
    if (!box || !stream) return;
    const r = video.getBoundingClientRect(),
      scale = Math.min(
        r.width / video.videoWidth,
        r.height / video.videoHeight,
      ),
      w = video.videoWidth * scale,
      h = video.videoHeight * scale;
    Object.assign(overlay.style, {
      left: (r.width - w) / 2 + box[0] * w + "px",
      top: (r.height - h) / 2 + box[1] * h + "px",
      width: box[2] * w + "px",
      height: box[3] * h + "px",
    });
    selector.textContent =
      "Keep the whole subject inside the outline. Drag to adjust if needed.";
  }
  video.addEventListener("pointerdown", (e) => {
    if (busy || !stream || !video.videoWidth) return;
    drag = coords(e);
    video.setPointerCapture(e.pointerId);
  });
  video.addEventListener("pointerup", (e) => {
    if (!drag) return;
    const p = coords(e),
      next = [
        Math.min(p[0], drag[0]),
        Math.min(p[1], drag[1]),
        Math.abs(p[0] - drag[0]),
        Math.abs(p[1] - drag[1]),
      ];
    drag = null;
    if (next[2] < 0.08 || next[3] < 0.08) {
      status(
        "Drag from one corner to the opposite corner; a tap does not select a subject.",
      );
      return;
    }
    if (pointerSelecting) {
      pointerROI = next;
      pointerSelecting = false;
      pointerZero = null;
      $("pointerStatus").textContent =
        "Pointer ROI selected. Calibrate at front.";
      return;
    }
    box = next;
    showBox();
    buttons();
  });
  video.addEventListener("pointercancel", () => {
    drag = null;
  });
  window.addEventListener("resize", showBox);
  function from64(s, type = "image/png") {
    return new Blob([Uint8Array.from(atob(s), (x) => x.charCodeAt(0))], {
      type,
    });
  }
  let capturedScene = [];
  async function capturedQA(blob) {
    const exported = await buildFinalExport();
    const form = new FormData();
    form.append("image", blob, "capture.jpg");
    form.append("scene_objects", JSON.stringify(capturedScene));
    form.append("box", JSON.stringify(box || [0.03, 0.03, 0.94, 0.94]));
    form.append("eco", steps[index].kind === "setup" ? "0" : "1");
    if (steps[index].kind === "setup") form.append("setup_preview", "1");
    form.append("session", session);
    form.append("step", steps[index].id);
    form.append("capture_target", subject.value);
    form.append("annotation_schema_version", String(exported.state.version));
    form.append("semantic_annotations", JSON.stringify(exported.state));
    form.append("annotation_revision", String(annotationRevision));
    form.append("light_adjustments", JSON.stringify(lightAdjust));
    if (
      steps[index].kind !== "setup" &&
      sourceBlob &&
      !window.MouherLightAdjust.isIdentity(lightAdjust)
    ) {
      form.append("source_image", sourceBlob, "source.jpg");
    }
    form.append(
      "final_semantic_mask",
      exported.semanticPng,
      "semantic_mask.png",
    );
    form.append("binary_mask", exported.binaryPng, "binary_mask.png");
    form.append("subject_mask", exported.subjectPng, "subject_mask.png");
    form.append("instance_mask", exported.instancePng, "instance_mask.png");
    form.append("base_semantic_mask", exported.basePng, "base_mask.png");
    const r = await fetch("/api/capture/subject-quality", {
      method: "POST",
      headers: { "X-Control-Token": token },
      body: form,
    });
    const q = await r.json();
    if (!r.ok) throw Error(q.error || "Analysis failed");
    return { mask: from64(q.mask), report: q.report, attempt: q.attempt };
  }
  let maskUrl = null;
  function displayMask(blob) {
    if (maskUrl) URL.revokeObjectURL(maskUrl);
    maskUrl = blob ? URL.createObjectURL(blob) : null;
    $("studioMask").hidden = !blob;
    if (blob) $("studioMask").src = maskUrl;
    else $("studioMask").removeAttribute("src");
    if (blob) $("studioMask").onload = () => paintAnnotation();
    else paintAnnotation();
  }
  const status = (s) => {
    $("studioStatus").textContent = s;
    const n = $("annotationLiveStatus");
    if (n) n.textContent = s;
  };
  async function eco(endpoint, data) {
    const r = await fetch("/api/capture/eco/" + endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Control-Token": token },
      body: JSON.stringify(data),
    });
    const d = await r.json();
    if (!r.ok) throw Error(d.error || "Disk operation failed");
    return d;
  }
  function drawGuide(s) {
    const g = window.MouherCaptureGuide.render(
      s,
      method,
      $("studioSubject").value,
      steps[index - 1],
    );
    $("studioReference").innerHTML = g.ref;
    $("studioDiagram").innerHTML = g.top;
    $("studioElevation").innerHTML = g.side;
    $("studioTip").textContent = g.instruction;
  }
  $("studioSubject").addEventListener("change", () => drawGuide(steps[index]));
  function render() {
    const s = steps[index],
      done = steps.filter((x) => records.has(x.id)).length,
      required = steps.filter((x) => !x.optional),
      accepted = required.filter(
        (x) => records.get(x.id)?.state === "accepted",
      ).length;
    $("studioTitle").textContent =
      index + 1 + " / " + steps.length + " · " + s.title;
    $("studioTip").textContent = s.tip;
    $("studioGroup").textContent =
      s.group + " · " + s.kind + (s.optional ? " · optional" : " · required");
    $("studioProgress").max = required.length;
    $("studioProgress").value = accepted;
    $("studioCount").textContent =
      accepted +
      " / " +
      required.length +
      " accepted · " +
      done +
      " saved · " +
      [...records.values()].filter((r) => r.state === "review_pending").length +
      " need review";
    $("deferredReview").replaceChildren();
    for (const r of records.values()) {
      if (r.state !== "review_pending") continue;
      const b = document.createElement("button");
      b.type = "button";
      b.textContent =
        "Review " + r.step + " · " + (r.quality.warnings || []).join(", ");
      b.onclick = () => navigate(steps.findIndex((s) => s.id === r.step));
      $("deferredReview").append(b);
    }
    $("studioStep").value = String(index);
    $("studioConfirm").checked = false;
    drawGuide(s);
    clearPreview();
    const old = records.get(s.id);
    $("studioSaved").textContent = old ? "Saved: " + old.state : "Not captured";
    $("studioCameraArea").hidden = false;
    $("studioSetupNext").hidden = !simple || s.kind !== "setup";
    $("studioFinish").hidden = !steps.every((x) => records.has(x.id));
    $("studioOpen").hidden = false;
    $("studioSaved").hidden = false;
    showQA(null);
    buttons();
    if (old?.kind === "photo") setTimeout(() => reviewSaved(s.id), 0);
  }
  function cameraReady() {
    return (
      !!stream &&
      stream.getVideoTracks().some((t) => t.readyState === "live") &&
      video.readyState >= 2 &&
      video.videoWidth > 0 &&
      video.videoHeight > 0
    );
  }
  for (const event of ["loadeddata", "canplay", "playing", "resize"])
    video.addEventListener(event, () => buttons());
  function buttons() {
    for (const id of [
      "studioPolygonMode",
      "studioPolygonClose",
      "studioPolygonUndo",
      "studioPolygonRedo",
      "studioPolygonManual",
      "studioPolygonReset",
      "studioPolygonAnalyze",
    ])
      $(id).disabled = busy || !editBlob;
    for (const id of [
      "lightExposure",
      "lightContrast",
      "lightShadows",
      "lightHighlights",
      "annotationLightAuto",
      "annotationLightReset",
    ])
      $(id).disabled = busy || !editBlob || !sourceBlob;
    const s = steps[index],
      active = !!rec && rec.state !== "inactive",
      locked = busy || active || opening;
    $("studioOpen").disabled = locked || !!stream;
    $("studioSetupNext").disabled = locked || !db;
    $("studioClose").disabled = locked || !stream;
    $("studioTake").disabled = locked || !cameraReady();
    $("studioTake").textContent =
      s.kind === "setup" ? "Take test photo" : "Take photo";
    $("studioCaptureHint").textContent = locked
      ? "Camera opening or processing…"
      : !cameraReady()
        ? "Open camera and wait for preview."
        : s.kind === "setup"
          ? "Test photo only — not added to dataset. Ready — continue starts the next step."
          : !db
            ? "Photo capture available; session storage unavailable, saving may fail."
            : "Camera ready. Take photo, then edit the mask.";
    $("studioPolygonControls").hidden = !editBlob;
    $("studioAccept").disabled =
      locked || !db || !$("studioConfirm").checked || !pending?.passed;
    $("studioConfirm").disabled = locked || !pending?.passed;
    $("studioSkip").disabled = locked || !db || !s.optional;
    $("studioPrev").disabled = locked || index === 0;
    $("studioNext").disabled =
      locked || index === steps.length - 1 || !records.has(s.id);
    $("studioStep").disabled = locked;
    $("studioExport").disabled = locked || !records.size;
    $("annotationExtract").disabled = busy || !records.size;
    $("studioNew").disabled = locked || !db;
    $("studioDiscard").disabled = locked || (!pending && !editBlob);
  }
  function clearPreview() {
    capturedScene = [];
    resetEditor();
    reviewGeneration++;
    showQA(null);
    $("studioConfirm").checked = false;
    displayMask(null);
    $("studioQA").textContent = "";
    pending = null;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    for (const id of ["studioPhoto", "studioClip"]) {
      $(id).hidden = true;
      $(id).removeAttribute("src");
    }
  }
  function showPreview(blob) {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = URL.createObjectURL(blob);
    const isVideo = blob.type.startsWith("video/");
    $("studioPhoto").hidden = isVideo;
    $("studioClip").hidden = !isVideo;
    $(isVideo ? "studioClip" : "studioPhoto").src = previewUrl;
    $("annotationShell").hidden = isVideo;
    if (!isVideo) {
      $("annotationShell").classList.add("annotation-expanded");
      updateAnnotationSteps();
    }
  }
  function close() {
    window.MouherScene?.stop();
    clearTimeout(pointerTimer);
    pointerSample = null;
    latestPose = null;
    window.MouherLivePose?.stop();
    $("livePosePanel").hidden = true;
    clearInterval(timer);
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
    video.srcObject = null;
    $("studioBox").hidden = true;
    $("studioCameraArea").classList.remove("camera-on");
    quality = null;
    previous = null;
    streak = 0;
    $("studioMetrics").textContent = "Camera off · no live processing";
    buttons();
  }
  let retries = 0,
    retryStep = null,
    soloTriggered = false,
    triggerPose = null,
    capturedPose = null,
    latestPose = null;
  $("pointerSelect").onclick = () => {
    pointerSelecting = true;
    $("pointerStatus").textContent =
      "Drag a rectangle around both dots and their full rotation path in camera preview.";
  };
  $("pointerZero").onclick = () => {
    if (!pointerSample || performance.now() - pointerSample.at > 700) {
      $("pointerStatus").textContent = "Both pointer dots must be visible now.";
      return;
    }
    pointerZero = { ...pointerSample };
    $("pointerStatus").textContent = "Front calibrated. Keep camera fixed.";
  };
  $("pointerAspect").onchange = $("pointerReverse").onchange = () => {
    pointerZero = null;
    $("pointerStatus").textContent = "Calibration changed. Recalibrate front.";
  };
  $("orientationSource").onchange = () => {
    if (stream) {
      close();
      status("Orientation source changed. Open camera again.");
    }
  };
  function startPointer() {
    const engine = window.MouherOrientation,
      s = steps[index],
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
      if (!stream || $("orientationSource").value !== "pointer") return;
      if (!mode) {
        $("pointerStatus").textContent =
          "Pointer mode requires a fixed camera and rotating platform.";
        return;
      }
      if (!cameraReady() || video.currentTime === lastFrame) {
        pointerTimer = setTimeout(tick, 180);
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
        m = pointerROI
          ? engine.marker(
              ctx.getImageData(0, 0, canvas.width, canvas.height).data,
              canvas.width,
              canvas.height,
              pointerROI,
            )
          : null;
      pointerSample = m ? { ...m, at: now } : null;
      const aspect = Number($("pointerAspect").value),
        v = engine.orientation(m, pointerZero, aspect),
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
      latestPose = Number.isFinite(yaw)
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
      let message = !pointerZero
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
      if (ready && $("livePoseAuto").checked && !busy && !opening) {
        if (countdown === null) countdown = now;
        const n = Math.max(0, seconds - Math.floor((now - countdown) / 1000));
        message = "Hold still " + n;
        if (n !== lastCount && $("livePoseVoice").checked)
          window.MouherLivePose.speak(String(n || "Capturing"), true);
        lastCount = n;
        if (!n) {
          triggerPose = latestPose;
          soloTriggered = $("livePoseSolo").checked;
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
      pointerTimer = setTimeout(tick, 180);
    }
    tick();
  }
  $("livePoseSolo").onchange = () => {
    if ($("livePoseSolo").checked) $("livePoseAuto").checked = true;
  };
  $("livePoseMuteTest").onclick = () => {
    window.MouherLivePose.unlock();
    window.MouherLivePose.speak("Voice guidance ready", true);
    $("livePoseStatus").textContent =
      "Sound enabled; waiting for correct pose.";
  };
  $("studioOpen").onclick = async () => {
    window.MouherLivePose.unlock();
    opening = true;
    buttons();
    try {
      if (!navigator.mediaDevices?.getUserMedia)
        throw Error("HTTPS or localhost required");
      stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: { ideal: "environment" },
          width: { ideal: 1920, max: 1920 },
          height: { ideal: 1080, max: 1080 },
          frameRate: { ideal: 10, max: 15 },
        },
      });
      video.srcObject = stream;
      await video.play();
      if (!box) box = [0.06, 0.06, 0.88, 0.88];
      $("studioCameraArea").classList.add("camera-on");
      showBox();
      stream.getVideoTracks()[0].addEventListener("ended", () => {
        if (rec?.state === "recording") rec.stop();
        close();
        status("Camera disconnected.");
      });
      status(
        steps[index].kind === "setup"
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
      $("livePosePanel").hidden = steps[index].kind !== "photo";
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
          step: steps[index],
          subject: subject.value,
          method,
          roi: () => box,
          profile: () => $("livePoseProfile").value,
          spacing: 360 / count,
          previous:
            steps[index - 1]?.height === steps[index].height
              ? records.get(steps[index - 1].id)?.estimatedPose
              : null,
          report: (r) => {
            if (!stream) return;
            latestPose = r.pose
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
            !opening && !busy && cameraReady() && $("livePoseAuto").checked,
          capture: (p) => {
            triggerPose = p;
            soloTriggered = $("livePoseSolo").checked;
            $("studioTake").click();
          },
        });
    } catch (e) {
      close();
      status(e.message);
    } finally {
      opening = false;
      buttons();
    }
  };
  $("studioClose").onclick = close;
  $("studioTake").onclick = async () => {
    if (busy || opening || !cameraReady()) {
      status("Camera not ready. Open camera first.");
      return;
    }
    const solo = soloTriggered && $("livePoseSolo").checked;
    soloTriggered = false;
    const pose =
      triggerPose ||
      (latestPose && performance.now() - latestPose.at < 400
        ? latestPose
        : null);
    triggerPose = null;
    capturedPose = pose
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
    if (retryStep !== steps[index].id) {
      retries = 0;
      retryStep = steps[index].id;
    }
    busy = true;
    buttons();
    try {
      if (pending?.attempt)
        await eco("discard", { session, attempt: pending.attempt });
      clearPreview();
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      const zoom = stream.getVideoTracks()[0].getSettings().zoom ?? null;
      close();
      const blob = await new Promise((r) =>
        canvas.toBlob(r, "image/jpeg", 0.95),
      );
      canvas.width = canvas.height = 0;
      if (!blob) throw Error("Photo encoding failed");
      showPreview(blob);
      editBlob = blob;
      resetLightState(blob);
      editZoom = zoom;
      capturedScene = [];
      try {
        capturedScene = await window.MouherScene.photo(blob);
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
          pending?.passed &&
          mobileResult &&
          steps[index].kind === "photo"
        ) {
          const s = steps[index];
          const d = await eco("accept", {
            session,
            step: s.id,
            attempt: pending.attempt,
            manualApproved: false,
            autoApproved: !pending.warnings.length,
            deferReview: !!pending.warnings.length,
            targetAngle: s.angle ?? null,
            elevation: s.height ?? null,
            estimatedPose: capturedPose,
          });
          records.set(s.id, d.record);
          deferred = d.record.state === "review_pending";
          advance = true;
          retries = 0;
          clearPreview();
          $("annotationShell").hidden = true;
          if (index < steps.length - 1) index++;
          render();
        } else if (solo && !pending?.passed && retries < 2) {
          retries++;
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
      busy = false;
      buttons();
      if (retry) {
        $("studioOpen").click();
        if ($("livePoseVoice").checked)
          window.MouherLivePose.speak(
            "Quality failed. Retake this position.",
            true,
          );
      } else if (advance) {
        if (!records.has(steps[index].id)) $("studioOpen").click();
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
  let editBlob = null,
    editZoom = null,
    sourceBlob = null,
    lightAdjust = window.MouherLightAdjust.defaults(),
    lightEditSeq = 0,
    lightRenderedSeq = 0,
    lightRenderVersion = 0,
    lightRenderTimer = null,
    lightRenderJob = null,
    draft = [],
    seed = null,
    manualBase = false,
    dirty = false;
  let prompts = [],
    selectedRegions = null,
    regionPixels = null,
    view = "overlay",
    gesture = null,
    vertex = null;
  let mobileResult = null,
    mobileSelected = [],
    mobileCache = new Map(),
    autoMobileResult = null;
  let reopenedBaseLabels = null,
    serverBaseLabels = null;
  let annotationRevision = 0,
    qaGeneration = 0,
    baseRevision = 0;
  let baseCache = { key: null, labels: null };
  let brushCursor = null;
  let paintFrame = 0,
    layoutFrame = 0,
    mode = "select";
  const semanticEditor = new window.SemanticAnnotationEngine();
  const svg = $("studioPolygonOverlay"),
    palette = [
      "#f87171",
      "#fb923c",
      "#facc15",
      "#a3e635",
      "#34d399",
      "#22d3ee",
      "#60a5fa",
      "#a78bfa",
      "#e879f9",
      "#f472b6",
    ];
  const stage = $("annotationStage"),
    surface = $("annotationSurface"),
    preview = $("annotationPreview");
  const TOOLS = new Set([
    "select",
    "vertex",
    "include",
    "exclude",
    "brush",
    "eraser",
    "smart",
    "negative",
    "region",
    "box",
    "pan",
  ]);
  const REGION_BASE_CLASS = 4;

  function baseChanged() {
    baseRevision++;
    baseCache = { key: null, labels: null };
  }

  function currentBrushSize() {
    return Math.max(
      0.001,
      Math.min(0.2, Number($("annotationBrush").value) / 500),
    );
  }

  function resetEditor() {
    mobileResult = null;
    autoMobileResult = null;
    mobileSelected = [];
    mobileCache.clear();
    $("mobileClasses").replaceChildren();
    $("mobileStatus").textContent = "Models load on demand in this browser.";
    editBlob = null;
    editZoom = null;
    resetLightState();
    draft = [];
    seed = null;
    manualBase = false;
    dirty = false;
    prompts = [];
    selectedRegions = null;
    regionPixels = null;
    gesture = null;
    vertex = null;
    brushCursor = null;
    reopenedBaseLabels = null;
    serverBaseLabels = null;
    annotationRevision = 0;
    qaGeneration++;
    semanticEditor.importState({ version: 2 });
    baseChanged();
    view = "overlay";
    setView("overlay");
    setTool("select");
    $("annotationShell").hidden = true;
    $("annotationShell").classList.remove("annotation-expanded");
    if (document.fullscreenElement === $("annotationShell"))
      document.exitFullscreen().catch(() => {});
    $("studioPolygonEditor").hidden = true;
    svg.replaceChildren();
    $("annotationRegions").replaceChildren();
    $("semanticClasses").replaceChildren();
    $("annotationObjects").replaceChildren();
    $("annotationLayers").replaceChildren();
    preview.width = preview.height = 1;
  }

  function checkpoint() {
    semanticEditor.checkpoint();
  }

  function resetLightState(blob = null) {
    sourceBlob = blob;
    lightAdjust = window.MouherLightAdjust.defaults();
    lightEditSeq++;
    lightRenderedSeq = lightEditSeq;
    lightRenderVersion++;
    clearTimeout(lightRenderTimer);
    lightRenderTimer = null;
    lightRenderJob = null;
    syncLightControls();
  }

  function syncLightControls() {
    const adjust = window.MouherLightAdjust.normalize(lightAdjust);
    for (const key of window.MouherLightAdjust.FIELDS) {
      const input = $("light" + key[0].toUpperCase() + key.slice(1));
      const output = input ? $(input.id + "Value") : null;
      if (input) input.value = String(adjust[key]);
      if (output)
        output.textContent = (adjust[key] > 0 ? "+" : "") + adjust[key];
    }
    updateLightStatus();
  }

  function updateLightStatus() {
    const node = $("annotationLightStatus");
    if (!node) return;
    node.textContent = sourceBlob
      ? window.MouherLightAdjust.describe(lightAdjust)
      : "Original capture (no light edits)";
  }

  async function loadBlobImage(blob) {
    const url = URL.createObjectURL(blob);
    const im = new Image();
    im.src = url;
    try {
      if (typeof im.decode === "function") await im.decode();
      else
        await new Promise((resolve, reject) => {
          im.onload = resolve;
          im.onerror = () => reject(Error("Image decode failed"));
        });
    } finally {
      URL.revokeObjectURL(url);
    }
    return im;
  }

  async function waitPhotoLoaded() {
    const im = $("studioPhoto");
    if (typeof im.decode === "function") {
      try {
        await im.decode();
      } catch (_) {
        // The load event still drives the annotation repaint.
      }
      return im;
    }
    if (im.complete && im.naturalWidth) return im;
    await new Promise((resolve) => {
      im.addEventListener("load", resolve, { once: true });
      im.addEventListener("error", resolve, { once: true });
    });
    return im;
  }

  async function renderLightBlob(blob, adjust) {
    if (
      !blob ||
      !window.MouherLightAdjust ||
      window.MouherLightAdjust.isIdentity(adjust)
    )
      return blob;
    const im = await loadBlobImage(blob);
    const canvas = document.createElement("canvas");
    canvas.width = im.naturalWidth;
    canvas.height = im.naturalHeight;
    if (!canvas.width || !canvas.height) throw Error("Invalid image dimensions");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(im, 0, 0);
    const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
    window.MouherLightAdjust.applyInPlace(imageData.data, adjust);
    ctx.putImageData(imageData, 0, 0);
    const out = await new Promise((resolve, reject) =>
      canvas.toBlob(
        (encoded) =>
          encoded ? resolve(encoded) : reject(Error("Photo encoding failed")),
        "image/jpeg",
        0.95,
      ),
    );
    canvas.width = canvas.height = 0;
    return out;
  }

  function clearDerivedForLight() {
    mobileResult = null;
    autoMobileResult = null;
    mobileCache.clear();
    serverBaseLabels = null;
    selectedRegions = null;
    regionPixels = null;
    baseChanged();
    renderMobileClasses();
    renderRegionButtons();
  }

  function scheduleLightRender(delay = 70) {
    if (!sourceBlob) return null;
    clearTimeout(lightRenderTimer);
    lightRenderTimer = null;
    const version = ++lightRenderVersion;
    const run = async () => {
      try {
        const blob = await renderLightBlob(sourceBlob, lightAdjust);
        if (version !== lightRenderVersion) return;
        showPreview(blob);
        editBlob = blob;
        await waitPhotoLoaded();
        if (version !== lightRenderVersion) return;
        lightRenderedSeq = lightEditSeq;
        lightRenderJob = null;
        updateLightStatus();
        paintAnnotation();
      } catch (error) {
        if (version === lightRenderVersion) {
          lightRenderJob = null;
          status("Light preview failed: " + error.message);
        }
      }
    };
    if (delay <= 0) {
      lightRenderJob = run();
      return lightRenderJob;
    }
    lightRenderTimer = setTimeout(() => {
      lightRenderTimer = null;
      lightRenderJob = run();
    }, delay);
    return null;
  }

  async function ensureLightRendered() {
    if (!sourceBlob) return;
    if (lightRenderTimer) {
      clearTimeout(lightRenderTimer);
      lightRenderTimer = null;
      await scheduleLightRender(0);
      return;
    }
    if (lightRenderJob) await lightRenderJob;
    if (lightRenderedSeq !== lightEditSeq) await scheduleLightRender(0);
  }

  function setLightAdjust(value, options = {}) {
    if (!sourceBlob) return;
    const next = window.MouherLightAdjust.normalize(value);
    if (
      window.MouherLightAdjust.FIELDS.every(
        (key) => next[key] === lightAdjust[key],
      )
    ) {
      syncLightControls();
      return;
    }
    lightAdjust = next;
    lightEditSeq++;
    syncLightControls();
    clearDerivedForLight();
    invalidate(
      true,
      options.message || "Lighting changed — run quality checks again",
    );
    scheduleLightRender(options.immediate ? 0 : 70);
  }

  async function autoLightFromSource() {
    const im = await loadBlobImage(sourceBlob);
    const scale = Math.min(1, 512 / Math.max(im.naturalWidth, im.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(im.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(im.naturalHeight * scale));
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(im, 0, 0, canvas.width, canvas.height);
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    const next = window.MouherLightAdjust.autoAdjust(data);
    canvas.width = canvas.height = 0;
    return next;
  }

  document.querySelectorAll("[data-light-adjust]").forEach((input) => {
    input.addEventListener("input", () => {
      if (busy || !sourceBlob) {
        syncLightControls();
        return;
      }
      setLightAdjust({
        ...lightAdjust,
        [input.dataset.lightAdjust]: Number(input.value),
      });
    });
  });
  $("annotationLightAuto").onclick = async () => {
    if (busy || !sourceBlob) return;
    try {
      const next = await autoLightFromSource();
      setLightAdjust(next, {
        immediate: true,
        message: window.MouherLightAdjust.isIdentity(next)
          ? "Auto light kept original exposure — run quality checks again"
          : "Auto light applied — run quality checks again",
      });
      status("Auto light: " + window.MouherLightAdjust.describe(next));
    } catch (error) {
      status("Auto light failed: " + error.message);
    }
  };
  $("annotationLightReset").onclick = () => {
    if (busy || !sourceBlob) return;
    setLightAdjust(window.MouherLightAdjust.defaults(), {
      immediate: true,
      message: "Light edits cleared — run quality checks again",
    });
  };

  function invalidate(
    refreshInspector = true,
    message = "Mask changed — run quality checks again",
  ) {
    dirty = true;
    annotationRevision++;
    qaGeneration++;
    if (pending) {
      pending.passed = false;
      pending.revision = -1;
    }
    $("studioConfirm").checked = false;
    showQA(null);
    $("studioAutoStatus").textContent = message;
    if (refreshInspector) renderSemanticInspector();
    requestRender();
    buttons();
  }

  function requestRender() {
    if (paintFrame) return;
    paintFrame = requestAnimationFrame(() => {
      paintFrame = 0;
      drawPolygons();
      paintAnnotation();
      buttons();
    });
  }

  function updateAnnotationSteps() {
    const root = $("annotationFilmstrip");
    root.replaceChildren();
    $("annotationFrame").textContent =
      "Step " + (index + 1) + " / " + steps.length + " · " + steps[index].title;
    steps.forEach((s, i) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent =
        (records.get(s.id)?.state === "accepted" ? "✓ " : "") + (i + 1);
      b.title = s.title;
      b.setAttribute("aria-current", i === index ? "step" : "false");
      b.disabled =
        i > index &&
        steps
          .slice(0, i)
          .some((x) => !x.optional && records.get(x.id)?.state !== "accepted");
      b.onclick = () => navigate(i);
      root.append(b);
    });
    root
      .querySelector("[aria-current=step]")
      ?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  $("annotationRecapture").onclick = async () => {
    if (busy) return;
    if (editBlob && !confirm("Discard current unsaved edits and recapture?"))
      return;
    $("annotationShell").classList.remove("annotation-expanded");
    if (document.fullscreenElement === $("annotationShell"))
      await document.exitFullscreen();
    await $("studioDiscard").onclick();
    $("studioOpen").click();
  };
  $("annotationExit").onclick = async () => {
    if (document.fullscreenElement === $("annotationShell"))
      await document.exitFullscreen();
    $("annotationShell").classList.remove("annotation-expanded");
  };
  function setTool(t) {
    if (!TOOLS.has(t)) t = "select";
    if (draft.length && t !== mode) {
      status("Close or cancel the current polygon first.");
      return;
    }
    mode = t;
    $("studioPolygonMode").value = t;
    document
      .querySelectorAll("[data-annotation-tool]")
      .forEach((b) =>
        b.setAttribute("aria-pressed", String(b.dataset.annotationTool === t)),
      );
    svg.style.cursor =
      t === "pan"
        ? "grab"
        : t === "select"
          ? "default"
          : t === "vertex"
            ? "move"
            : "crosshair";
    if (t !== "brush" && t !== "eraser") brushCursor = null;
    requestRender();
  }
  function setView(v) {
    view = v;
    document
      .querySelectorAll("[data-annotation-view]")
      .forEach((b) =>
        b.setAttribute("aria-pressed", String(b.dataset.annotationView === v)),
      );
    requestRender();
  }
  $("roiPadding").onchange = () => {
    if (busy || !editBlob) return;
    mobileResult = null;
    mobileSelected = [];
    serverBaseLabels = null;
    baseChanged();
    renderMobileClasses();
    invalidate();
    $("mobileStatus").textContent =
      "ROI padding changed — run mobile AI again.";
  };

  function classColor(value, fallback = "#4ade80") {
    return semanticEditor.getClass(value)?.color || fallback;
  }

  function getBaseLabels(width, height) {
    const key = width + "x" + height + ":" + baseRevision;
    if (baseCache.key === key && baseCache.labels) return baseCache.labels;
    let labels = new Uint8Array(width * height);
    const guide = box || [0.06, 0.06, 0.88, 0.88];
    if (manualBase) {
      // Start from an empty manual mask.
    } else if (mobileResult && selectedRegions === null) {
      const mapped = window.SemanticAnnotationEngine.mapMobileLabels(
        mobileResult,
        mobileSelected,
        guide,
      );
      labels = window.SemanticAnnotationEngine.resampleLabels(
        mapped.labels,
        mapped.width,
        mapped.height,
        width,
        height,
      );
    } else if (selectedRegions && regionPixels) {
      const im = $("studioPhoto");
      const ow = im.naturalWidth || width,
        oh = im.naturalHeight || height;
      const selected = new Set(selectedRegions);
      for (let y = 0; y < height; y++) {
        const sy = Math.min(oh - 1, Math.floor(((y + 0.5) * oh) / height));
        for (let x = 0; x < width; x++) {
          const sx = Math.min(ow - 1, Math.floor(((x + 0.5) * ow) / width));
          if (selected.has(regionPixels[sy * ow + sx])) {
            labels[y * width + x] = REGION_BASE_CLASS;
          }
        }
      }
    } else if (reopenedBaseLabels) {
      labels = window.SemanticAnnotationEngine.resampleLabels(
        reopenedBaseLabels.labels,
        reopenedBaseLabels.width,
        reopenedBaseLabels.height,
        width,
        height,
      );
    } else if (serverBaseLabels) {
      const scaled = window.SemanticAnnotationEngine.resampleLabels(
        serverBaseLabels.labels,
        serverBaseLabels.width,
        serverBaseLabels.height,
        width,
        height,
      );
      for (let i = 0; i < scaled.length; i++) {
        labels[i] = scaled[i] ? REGION_BASE_CLASS : 0;
      }
    }
    baseCache = { key, labels };
    return labels;
  }

  function paintRegions(c, w, h) {
    const out = c.createImageData(w, h);
    if (mobileResult) {
      const m = mobileResult;
      const keep = new Set(mobileSelected);
      const guide = box || [0.06, 0.06, 0.88, 0.88];
      for (let y = 0; y < h; y++) {
        const v = (y + 0.5) / h;
        for (let x = 0; x < w; x++) {
          const u = (x + 0.5) / w;
          const k =
            m.labels[
              Math.min(m.height - 1, Math.floor(v * m.height)) * m.width +
                Math.min(m.width - 1, Math.floor(u * m.width))
            ];
          const outside =
            u < guide[0] ||
            u >= guide[0] + guide[2] ||
            v < guide[1] ||
            v >= guide[1] + guide[3];
          let color;
          if (outside) color = [96, 96, 110, 150];
          else if (k === 0 || k === 255) color = [12, 16, 24, 230];
          else {
            const v2 = parseInt(palette[k % palette.length].slice(1), 16);
            color = [
              v2 >> 16,
              (v2 >> 8) & 255,
              v2 & 255,
              keep.has(k) ? 220 : 65,
            ];
          }
          out.data.set(color, (y * w + x) * 4);
        }
      }
      c.putImageData(out, 0, 0);
      return;
    }
    if (regionPixels) {
      const im = $("studioPhoto");
      const ow = im.naturalWidth || w,
        oh = im.naturalHeight || h;
      const selected = new Set(selectedRegions || []);
      for (let y = 0; y < h; y++) {
        const sy = Math.min(oh - 1, Math.floor(((y + 0.5) * oh) / h));
        for (let x = 0; x < w; x++) {
          const sx = Math.min(ow - 1, Math.floor(((x + 0.5) * ow) / w));
          const k = regionPixels[sy * ow + sx];
          const v = parseInt(palette[k % palette.length].slice(1), 16);
          out.data.set(
            [v >> 16, (v >> 8) & 255, v & 255, selected.has(k) ? 220 : 85],
            (y * w + x) * 4,
          );
        }
      }
      c.putImageData(out, 0, 0);
    }
  }

  function paintAnnotation() {
    const im = $("studioPhoto");
    if (!im.naturalWidth || im.hidden) return;
    const scale = Math.min(
      1,
      768 / Math.max(im.naturalWidth, im.naturalHeight),
    );
    const w = Math.max(1, Math.round(im.naturalWidth * scale));
    const h = Math.max(1, Math.round(im.naturalHeight * scale));
    if (preview.width !== w) preview.width = w;
    if (preview.height !== h) preview.height = h;
    const c = preview.getContext("2d", { willReadFrequently: true });
    c.clearRect(0, 0, w, h);
    $("annotationDimensions").textContent =
      im.naturalWidth + " × " + im.naturalHeight;
    if (view === "original") return;
    if (view === "regions") {
      paintRegions(c, w, h);
      return;
    }
    const base = getBaseLabels(w, h);
    const composed = semanticEditor.compose({
      width: w,
      height: h,
      baseLabels: base,
    });
    const opacity = Number($("annotationOpacity").value) / 100;
    if (view === "overlay" || view === "semantic") {
      const out = c.createImageData(w, h);
      if (view === "semantic") {
        c.fillStyle = "#0b1020";
        c.fillRect(0, 0, w, h);
      }
      for (let i = 0; i < composed.labels.length; i++) {
        const label = composed.labels[i];
        if (!label) continue;
        const cls = semanticEditor.getClass(label);
        if (!cls || cls.visible === false) continue;
        const v = parseInt(cls.color.slice(1), 16);
        out.data.set(
          [
            v >> 16,
            (v >> 8) & 255,
            v & 255,
            Math.round((view === "semantic" ? 0.88 : opacity) * 255),
          ],
          i * 4,
        );
      }
      c.putImageData(out, 0, 0);
      return;
    }
    if (view === "binary") {
      const out = c.createImageData(w, h);
      for (let i = 0; i < composed.binary.length; i++) {
        const v = composed.binary[i] ? 255 : 0;
        out.data.set([v, v, v, 255], i * 4);
      }
      c.putImageData(out, 0, 0);
      return;
    }
    if (view === "foreground" || view === "subject") {
      c.drawImage(im, 0, 0, w, h);
      const img = c.getImageData(0, 0, w, h);
      const keep = view === "subject" ? composed.subject : composed.binary;
      for (let i = 0; i < keep.length; i++) {
        if (keep[i]) continue;
        const x = i % w,
          y = Math.floor(i / w);
        const k = (Math.floor(x / 16) + Math.floor(y / 16)) % 2 ? 42 : 64;
        img.data.set([k, k, k, 255], i * 4);
      }
      c.putImageData(img, 0, 0);
      return;
    }
    if (view === "instances") {
      const out = c.createImageData(w, h);
      for (let i = 0; i < composed.instances.length; i++) {
        if (!composed.binary[i]) {
          out.data.set([11, 15, 25, 255], i * 4);
          continue;
        }
        const idx = composed.instances[i];
        if (!idx || idx === 255) {
          out.data.set([110, 116, 139, 255], i * 4);
          continue;
        }
        const v = parseInt(
          palette[(idx - 1) % palette.length].slice(1),
          16,
        );
        out.data.set([v >> 16, (v >> 8) & 255, v & 255, 255], i * 4);
      }
      c.putImageData(out, 0, 0);
    }
  }
  $("studioPhoto").addEventListener("load", paintAnnotation);
  document.querySelectorAll("[data-annotation-tool]").forEach(
    (b) =>
      (b.onclick = () => {
        if (!busy && editBlob) setTool(b.dataset.annotationTool);
      }),
  );
  document
    .querySelectorAll("[data-annotation-view]")
    .forEach((b) => (b.onclick = () => setView(b.dataset.annotationView)));
  $("annotationOpacity").oninput = paintAnnotation;
  $("annotationBrush").oninput = () => {
    $("annotationBrush").setAttribute(
      "aria-valuetext",
      Math.round(currentBrushSize() * 1000) + " normalized brush diameter",
    );
    requestRender();
  };

  function fitAnnotation(anchor = null) {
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
  function scheduleFit() {
    cancelAnimationFrame(layoutFrame);
    layoutFrame = requestAnimationFrame(() => fitAnnotation());
  }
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

  function annotationColor(annotation) {
    if (annotation.operation === "exclude") return "#fb7185";
    return classColor(annotation.classId, "#4ade80");
  }

  function selectAnnotation(id) {
    semanticEditor.select(id);
    vertex = null;
    renderSemanticInspector();
    requestRender();
  }

  function deleteAnnotation(id) {
    if (busy) return;
    try {
      if (semanticEditor.deleteAnnotation(id)) {
        vertex = null;
        invalidate(true);
      }
    } catch (e) {
      status(e.message);
    }
  }

  function reclassifyAnnotation(id, classId) {
    if (busy) return;
    try {
      semanticEditor.reclassify(id, classId);
      invalidate(true);
    } catch (e) {
      status(e.message);
    }
  }

  function closePolygon() {
    if (busy || draft.length < 3) return;
    try {
      const exclude = mode === "exclude";
      semanticEditor.addAnnotation("polygon", draft.map((p) => [...p]), {
        classId: exclude ? 0 : semanticEditor.activeClassId,
        operation: exclude ? "exclude" : "include",
        objectId: exclude ? null : semanticEditor.activeObjectId,
      });
      draft = [];
      vertex = null;
      invalidate(true);
    } catch (e) {
      status(e.message);
    }
  }

  function makeButton(text, className = "") {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = text;
    if (className) b.className = className;
    return b;
  }

  function populateClassSelect(select, includeBackground = true) {
    for (const cls of semanticEditor.classes) {
      if (!includeBackground && cls.id === 0) continue;
      const option = document.createElement("option");
      option.value = String(cls.id);
      option.textContent = cls.name;
      select.append(option);
    }
  }

  function syncExtractControls() {
    const modeSelect = $("extractMode");
    if (!modeSelect) return;
    const classSelect = $("extractClass");
    const previous = classSelect.value;
    classSelect.replaceChildren();
    for (const cls of semanticEditor.classes) {
      if (cls.id === 0) continue;
      const option = document.createElement("option");
      option.value = String(cls.id);
      option.textContent = cls.name;
      classSelect.append(option);
    }
    if (
      [...classSelect.options].some((option) => option.value === previous)
    )
      classSelect.value = previous;
    const mode = modeSelect.value;
    $("extractClassWrap").hidden = mode !== "class";
    const scopeSelect = $("extractScope");
    if (mode === "selected") scopeSelect.value = "current";
    scopeSelect.disabled = mode === "selected";
  }

  function renderSemanticInspector() {
    const classRoot = $("semanticClasses");
    const objectRoot = $("annotationObjects");
    const layerRoot = $("annotationLayers");
    if (!classRoot || !layerRoot || !objectRoot) return;
    classRoot.replaceChildren();
    objectRoot.replaceChildren();
    layerRoot.replaceChildren();

    for (const cls of semanticEditor.classes) {
      if (cls.id === 0) continue;
      const row = document.createElement("div");
      row.className = "semantic-class-row";
      row.classList.toggle("active", semanticEditor.activeClassId === cls.id);
      row.style.borderLeft = "5px solid " + cls.color;
      const pick = makeButton(
        (semanticEditor.activeClassId === cls.id ? "✓ " : "") + cls.name,
        "semantic-class-item",
      );
      pick.title = "Use this class for new polygons and brush strokes";
      pick.onclick = () => {
        try {
          semanticEditor.setActiveClass(cls.id);
          renderSemanticInspector();
          requestRender();
        } catch (e) {
          status(e.message);
        }
      };
      const visibility = makeButton(cls.visible === false ? "◌" : "◉");
      visibility.title =
        cls.visible === false ? "Show class on canvas" : "Hide class on canvas";
      visibility.setAttribute("aria-pressed", String(cls.visible !== false));
      visibility.onclick = () => {
        semanticEditor.setClassVisibility(cls.id, cls.visible === false);
        renderSemanticInspector();
        requestRender();
      };
      const role = document.createElement("select");
      role.className = "semantic-role-select";
      for (const value of ["subject", "context"]) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = value === "subject" ? "Subject" : "Context";
        role.append(option);
      }
      role.value = cls.role === "subject" ? "subject" : "context";
      role.title = "Subject classes are included in subject-only QA and masks";
      role.onchange = () => {
        try {
          semanticEditor.setClassRole(cls.id, role.value);
          invalidate(true);
        } catch (e) {
          status(e.message);
        }
      };
      const color = document.createElement("input");
      color.type = "color";
      color.value = cls.color;
      color.title = "Class color";
      color.onchange = () => {
        try {
          semanticEditor.setClassColor(cls.id, color.value);
          renderSemanticInspector();
          requestRender();
        } catch (e) {
          status(e.message);
        }
      };
      row.append(pick, visibility, role, color);
      if (!cls.builtin) {
        const rename = makeButton("✎");
        rename.title = "Rename custom class";
        rename.onclick = () => {
          const next = window.prompt("Rename class", cls.name);
          if (next === null) return;
          try {
            semanticEditor.renameClass(cls.id, next);
            renderSemanticInspector();
          } catch (e) {
            status(e.message);
          }
        };
        const remove = makeButton("×");
        remove.title = "Delete custom class and reassign annotations";
        remove.onclick = () => {
          const options = semanticEditor.classes
            .filter((c) => c.id !== cls.id)
            .map((c) => c.id + " = " + c.name)
            .join("\n");
          const answer = window.prompt(
            "Reassign existing annotations to class id:\n" + options,
            "0",
          );
          if (answer === null) return;
          try {
            const changed = semanticEditor.deleteClass(cls.id, Number(answer));
            if (changed) invalidate(true);
            else {
              renderSemanticInspector();
              requestRender();
            }
          } catch (e) {
            status(e.message);
          }
        };
        row.append(rename, remove);
      }
      classRoot.append(row);
    }

    const activeObjectRow = document.createElement("div");
    activeObjectRow.className = "annotation-object-row";
    const noObject = makeButton(
      (semanticEditor.activeObjectId === null ? "✓ " : "") +
        "No active instance",
      "annotation-object-item",
    );
    noObject.onclick = () => {
      semanticEditor.setActiveObject(null);
      renderSemanticInspector();
    };
    activeObjectRow.append(noObject);
    objectRoot.append(activeObjectRow);
    for (const object of semanticEditor.objects) {
      const row = document.createElement("div");
      row.className = "annotation-object-row";
      row.classList.toggle(
        "active",
        semanticEditor.activeObjectId === object.id,
      );
      const pick = makeButton(
        (semanticEditor.activeObjectId === object.id ? "✓ " : "") +
          object.name,
        "annotation-object-item",
      );
      if (object.classId !== null) {
        const cls = semanticEditor.getClass(object.classId);
        if (cls) pick.style.borderLeft = "5px solid " + cls.color;
      }
      pick.onclick = () => {
        semanticEditor.setActiveObject(object.id);
        renderSemanticInspector();
      };
      const classSelect = document.createElement("select");
      const none = document.createElement("option");
      none.value = "";
      none.textContent = "No class";
      classSelect.append(none);
      populateClassSelect(classSelect, false);
      classSelect.value =
        object.classId === null ? "" : String(object.classId);
      classSelect.onchange = () => {
        try {
          semanticEditor.setObjectClass(
            object.id,
            classSelect.value === "" ? null : Number(classSelect.value),
          );
          renderSemanticInspector();
        } catch (e) {
          status(e.message);
        }
      };
      const rename = makeButton("✎");
      rename.title = "Rename object";
      rename.onclick = () => {
        const next = window.prompt("Rename object", object.name);
        if (next === null) return;
        try {
          semanticEditor.renameObject(object.id, next);
          renderSemanticInspector();
        } catch (e) {
          status(e.message);
        }
      };
      const remove = makeButton("×");
      remove.title = "Delete object (annotations become unassigned)";
      remove.onclick = () => {
        if (!confirm("Delete object " + object.name + "?")) return;
        try {
          semanticEditor.deleteObject(object.id, null);
          invalidate(true);
        } catch (e) {
          status(e.message);
        }
      };
      row.append(pick, classSelect, rename, remove);
      objectRoot.append(row);
    }
    const newObjectClass = $("newObjectClass");
    if (newObjectClass) {
      const previous = newObjectClass.value;
      newObjectClass.replaceChildren();
      const none = document.createElement("option");
      none.value = "";
      none.textContent = "Unassigned";
      newObjectClass.append(none);
      populateClassSelect(newObjectClass, false);
      if ([...newObjectClass.options].some((o) => o.value === previous)) {
        newObjectClass.value = previous;
      }
    }

    const annotations = semanticEditor.annotations;
    for (const [position, annotation] of annotations.entries()) {
      const row = document.createElement("div");
      row.className = "annotation-layer-item";
      row.classList.toggle(
        "selected",
        annotation.id === semanticEditor.selectedAnnotationId,
      );
      row.classList.toggle("disabled-layer", !annotation.enabled);
      const selectButton = makeButton(
        annotation.type + " " + (position + 1) +
          (annotation.enabled ? "" : " · off"),
        "annotation-select",
      );
      selectButton.style.borderLeft = "5px solid " + annotationColor(annotation);
      selectButton.onclick = () => selectAnnotation(annotation.id);
      const classSelect = document.createElement("select");
      populateClassSelect(classSelect, true);
      classSelect.value = String(annotation.classId);
      classSelect.onchange = () =>
        reclassifyAnnotation(annotation.id, Number(classSelect.value));
      const objectSelect = document.createElement("select");
      const none = document.createElement("option");
      none.value = "";
      none.textContent = "No object";
      objectSelect.append(none);
      for (const object of semanticEditor.objects) {
        const option = document.createElement("option");
        option.value = object.id;
        option.textContent = object.name;
        objectSelect.append(option);
      }
      objectSelect.value = annotation.objectId || "";
      objectSelect.onchange = () => {
        try {
          semanticEditor.setAnnotationObject(
            annotation.id,
            objectSelect.value || null,
          );
          invalidate(true);
        } catch (e) {
          status(e.message);
        }
      };
      const enabled = document.createElement("input");
      enabled.type = "checkbox";
      enabled.checked = annotation.enabled;
      enabled.title = "Enable annotation";
      enabled.setAttribute("aria-label", "Enable annotation");
      enabled.onchange = () => {
        try {
          semanticEditor.setEnabled(annotation.id, enabled.checked);
          invalidate(true);
        } catch (e) {
          status(e.message);
        }
      };
      const remove = makeButton("Delete", "annotation-layer-delete");
      remove.onclick = () => deleteAnnotation(annotation.id);
      row.append(selectButton, classSelect, objectSelect, enabled, remove);
      layerRoot.append(row);
    }
    if (!annotations.length) {
      const empty = document.createElement("p");
      empty.className = "annotation-region-note";
      empty.textContent =
        "No manual polygons or brush strokes yet. Choose a class and draw.";
      layerRoot.append(empty);
    }
    syncExtractControls();
  }

  function initializeSemanticInspector() {
    const extractMode = $("extractMode");
    if (extractMode) extractMode.onchange = syncExtractControls;
    const extractButton = $("annotationExtract");
    if (extractButton)
      extractButton.onclick = async () => {
        if (busy) return;
        const statusNode = $("annotationExtractStatus");
        const margin = Number($("extractMargin").value) / 100;
        if (!Number.isFinite(margin) || margin < 0 || margin > 0.25) {
          const message = "Crop margin must be between 0 and 25%.";
          status(message);
          if (statusNode) statusNode.textContent = message;
          return;
        }
        const mode = $("extractMode").value;
        const options = {
          session, mode, margin,
          backgroundTreatment: $("extractBackgroundTreatment").value,
          exportForeground: $("extractFullImage").checked,
          exportCrops: $("extractCroppedImage").checked,
          includeOriginalImages: $("extractOriginals").checked,
          exportBackground: $("extractBackground").checked,
          includeMasks: $("extractMasks").checked,
          includeAnnotations: $("extractAnnotations").checked,
        };
        let scope = $("extractScope").value;
        if (mode === "selected") {
          const selectedId = semanticEditor.selectedAnnotationId;
          if (!selectedId) {
            const message =
              "Select a polygon or brush layer in Annotation Layers first.";
            status(message);
            if (statusNode) statusNode.textContent = message;
            return;
          }
          const step = steps[index]?.id;
          if (!step || !records.has(step)) {
            const message =
              "Accept this frame first so the selected annotation is saved.";
            status(message);
            if (statusNode) statusNode.textContent = message;
            return;
          }
          options.mode = "annotations";
          options.annotationIds = [selectedId];
          options.steps = [step];
          scope = "current";
        } else if (mode === "class") {
          const classId = Number($("extractClass").value);
          if (!Number.isInteger(classId) || classId <= 0) {
            const message = "Choose a foreground class to extract.";
            status(message);
            if (statusNode) statusNode.textContent = message;
            return;
          }
          options.classIds = [classId];
        }
        if (scope === "current" && mode !== "selected") {
          const step = steps[index]?.id;
          if (!step || !records.has(step)) {
            const message =
              "Accept this frame first before extracting the current frame.";
            status(message);
            if (statusNode) statusNode.textContent = message;
            return;
          }
          options.steps = [step];
        }
        busy = true;
        buttons();
        status("Extracting selected masks and cropped images locally…");
        if (statusNode)
          statusNode.textContent =
            "Extracting selected masks and cropped images locally…";
        try {
          const result = await eco("extract", options);
          const skipped = result.skipped?.length
            ? " (" + result.skipped.length + " skipped)"
            : "";
          const message =
            "Extracted " +
            result.frames.length +
            " frame" +
            (result.frames.length === 1 ? "" : "s") +
            skipped +
            ": " +
            result.path;
          status(message);
          if (statusNode) statusNode.textContent = message;
        } catch (error) {
          status(error.message);
          if (statusNode) statusNode.textContent = error.message;
        } finally {
          busy = false;
          buttons();
        }
      };
    const addButton = $("addSemanticClass");
    if (addButton) {
      addButton.onclick = () => {
        if (busy) return;
        try {
          semanticEditor.addClass(
            $("newSemanticClass").value,
            $("newSemanticColor").value,
            $("newSemanticRole")?.value || "context",
          );
          $("newSemanticClass").value = "";
          renderSemanticInspector();
        } catch (error) {
          status(error.message);
        }
      };
    }
    const addObject = $("addAnnotationObject");
    if (addObject) {
      addObject.onclick = () => {
        if (busy) return;
        try {
          const classValue = $("newObjectClass")?.value;
          semanticEditor.addObject(
            $("newAnnotationObject").value,
            classValue ? Number(classValue) : null,
          );
          $("newAnnotationObject").value = "";
          renderSemanticInspector();
        } catch (error) {
          status(error.message);
        }
      };
    }
    renderSemanticInspector();
  }

  function renderRegionButtons() {
    const root = $("annotationRegions");
    root.replaceChildren();
    if (!regionPixels) return;
    palette.forEach((color, k) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent =
        (selectedRegions?.includes(k) ? "✓ " : "") + "Region " + (k + 1);
      b.style.borderColor = color;
      b.onclick = () => toggleRegion(k);
      root.append(b);
    });
    requestRender();
  }
  function toggleRegion(k) {
    if (busy || !editBlob) return;
    mobileResult = null;
    mobileSelected = [];
    serverBaseLabels = null;
    renderMobileClasses();
    selectedRegions = selectedRegions || [];
    selectedRegions = selectedRegions.includes(k)
      ? selectedRegions.filter((x) => x !== k)
      : [...selectedRegions, k];
    baseChanged();
    invalidate(true);
    renderRegionButtons();
  }
  $("annotationLoadRegions").onclick = async () => {
    if (busy || !editBlob) return;
    busy = true;
    buttons();
    try {
      if (sourceBlob) {
        await ensureLightRendered();
        if (lightRenderedSeq !== lightEditSeq)
          throw Error("Light preview could not be updated");
      }
      mobileResult = null;
      mobileSelected = [];
      serverBaseLabels = null;
      renderMobileClasses();
      const f = new FormData();
      f.append("image", editBlob, "capture.jpg");
      const r = await fetch("/api/capture/annotation-regions", {
        method: "POST",
        headers: { "X-Control-Token": token },
        body: f,
      });
      const d = await r.json();
      if (!r.ok) throw Error(d.error);
      const im = new Image();
      im.src = "data:image/png;base64," + d.labels;
      await im.decode();
      const c = document.createElement("canvas");
      const photo = $("studioPhoto");
      c.width = photo.naturalWidth || im.naturalWidth;
      c.height = photo.naturalHeight || im.naturalHeight;
      const ctx = c.getContext("2d", { willReadFrequently: true });
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(im, 0, 0, c.width, c.height);
      const data = ctx.getImageData(0, 0, c.width, c.height).data;
      regionPixels = Uint8Array.from(
        { length: c.width * c.height },
        (_, n) => data[n * 4],
      );
      selectedRegions = [];
      baseChanged();
      setView("regions");
      renderRegionButtons();
      invalidate(true);
      status("Select regions to keep. Apply edits to run QA.");
    } catch (e) {
      status(e.message);
    } finally {
      busy = false;
      buttons();
    }
  };
  $("annotationInvert").onclick = () => {
    if (busy || !regionPixels) return;
    selectedRegions = palette
      .map((_, k) => k)
      .filter((k) => !selectedRegions?.includes(k));
    baseChanged();
    invalidate(true);
    renderRegionButtons();
  };

  function point(e) {
    return window.SemanticAnnotationEngine.normalizedFromRect(
      e.clientX,
      e.clientY,
      svg.getBoundingClientRect(),
    );
  }
  function distance(a, b) {
    const r = svg.getBoundingClientRect();
    return Math.hypot((a[0] - b[0]) * r.width, (a[1] - b[1]) * r.height);
  }

  function drawPolygons() {
    svg.replaceChildren();
    const rect = svg.getBoundingClientRect();
    const pw = rect.width || 1,
      ph = rect.height || 1;
    const ns = "http://www.w3.org/2000/svg";
    const make = (tag, attrs) => {
      const e = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
      svg.append(e);
      return e;
    };
    const vertexShape = (x, y, radius, fill, stroke = null) =>
      make("ellipse", {
        cx: x * 1000,
        cy: y * 1000,
        rx: (radius * 1000) / pw,
        ry: (radius * 1000) / ph,
        fill,
        ...(stroke ? { stroke, "stroke-width": 2 } : {}),
      });
    const selectedId = semanticEditor.selectedAnnotationId;
    for (const annotation of semanticEditor.annotations) {
      const color = annotationColor(annotation);
      const selected = annotation.id === selectedId;
      const opacity = annotation.enabled ? (selected ? 0.28 : 0.18) : 0.06;
      const attrs = {
        points: annotation.points
          .map((p) => p.map((v) => v * 1000).join(","))
          .join(" "),
        fill: annotation.type === "polygon" ? color : "none",
        "fill-opacity": String(opacity),
        stroke: color,
        "stroke-width": String(selected ? 4 : 2),
        "stroke-opacity": annotation.enabled ? "0.95" : "0.35",
        "vector-effect": "non-scaling-stroke",
        "data-annotation-id": annotation.id,
      };
      if (!annotation.enabled) attrs["stroke-dasharray"] = "5 5";
      if (annotation.type === "polygon") {
        make("polygon", attrs);
        if (mode === "vertex" || selected) {
          const points = annotation.points;
          const radius = selected ? 5 : 4;
          for (const [pointIndex, p] of points.entries()) {
            const active =
              vertex?.id === annotation.id && vertex?.index === pointIndex;
            vertexShape(
              p[0],
              p[1],
              active ? radius + 3 : radius,
              active ? "#ffffff" : color,
              "#0b1020",
            );
          }
        }
      } else {
        const diameter =
          (annotation.size || 0.02) * Math.min(pw, ph);
        if (annotation.points.length === 1) {
          const p = annotation.points[0];
          vertexShape(
            p[0],
            p[1],
            diameter / 2,
            color,
            null,
          ).setAttribute("fill-opacity", annotation.enabled ? "0.5" : "0.2");
        } else {
          make("polyline", {
            ...attrs,
            "stroke-width": String(Math.max(2, diameter)),
            "stroke-opacity": annotation.enabled
              ? selected
                ? "0.8"
                : "0.55"
              : "0.2",
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
          });
        }
      }
    }
    if (draft.length) {
      const color = mode === "exclude" ? "#fb7185" : classColor(semanticEditor.activeClassId);
      const pts = draft.map((p) => p.map((v) => v * 1000).join(",")).join(" ");
      make("polyline", {
        points: pts,
        fill: draft.length >= 3 ? color : "none",
        "fill-opacity": "0.12",
        stroke: color,
        "stroke-width": 2,
        "stroke-dasharray": "6 4",
        "vector-effect": "non-scaling-stroke",
      });
      for (const p of draft) vertexShape(p[0], p[1], 4, color, "#ffffff");
      if (draft.length >= 3) {
        vertexShape(draft[0][0], draft[0][1], 7, "none", color);
      }
    }
    for (const p of prompts) {
      const x = p.point[0] * 1000,
        y = p.point[1] * 1000;
      vertexShape(
        p.point[0],
        p.point[1],
        7,
        p.positive ? "#16a34a" : "#dc2626",
        "#ffffff",
      );
      make("path", {
        d: "M" + (x - 4) + " " + y + "h8" + (p.positive ? " M" + x + " " + (y - 4) + "v8" : ""),
        stroke: "#ffffff",
        "stroke-width": 2,
        "vector-effect": "non-scaling-stroke",
      }).dataset.prompt = "1";
    }
    if (mobileResult && mode !== "box") {
      const a = box || [0.06, 0.06, 0.88, 0.88];
      make("rect", {
        x: a[0] * 1000,
        y: a[1] * 1000,
        width: a[2] * 1000,
        height: a[3] * 1000,
        fill: "none",
        stroke: "#4ade80",
        "stroke-width": 2,
        "vector-effect": "non-scaling-stroke",
      });
      const r = mobileResult.roi;
      make("rect", {
        x: r[0] * 1000,
        y: r[1] * 1000,
        width: r[2] * 1000,
        height: r[3] * 1000,
        fill: "none",
        stroke: "#fbbf24",
        "stroke-width": 2,
        "stroke-dasharray": "7 5",
        "vector-effect": "non-scaling-stroke",
      });
    }
    if (mode === "box" && box) {
      make("rect", {
        x: box[0] * 1000,
        y: box[1] * 1000,
        width: box[2] * 1000,
        height: box[3] * 1000,
        fill: "none",
        stroke: "#facc15",
        "stroke-width": 3,
        "stroke-dasharray": "8 5",
        "vector-effect": "non-scaling-stroke",
      });
    }
    if (brushCursor && (mode === "brush" || mode === "eraser")) {
      const radius = (currentBrushSize() * Math.min(pw, ph)) / 2;
      make("ellipse", {
        cx: brushCursor[0] * 1000,
        cy: brushCursor[1] * 1000,
        rx: (radius * 1000) / pw,
        ry: (radius * 1000) / ph,
        fill: "none",
        stroke: mode === "eraser" ? "#fb7185" : "#ffffff",
        "stroke-width": 2,
      });
    }
    const polygons = semanticEditor.annotations.filter(
      (a) => a.type === "polygon",
    ).length;
    const brushes = semanticEditor.annotations.length - polygons;
    $("studioPolygonCount").textContent =
      polygons +
      " polygons · " +
      brushes +
      " strokes · " +
      prompts.length +
      " guidance points" +
      (draft.length ? " · " + draft.length + " unfinished vertices" : "");
  }

  svg.addEventListener("pointerleave", () => {
    if (brushCursor) {
      brushCursor = null;
      requestRender();
    }
  });
  svg.addEventListener("pointerdown", (e) => {
    if (busy || !editBlob) return;
    const p = point(e);
    e.preventDefault();
    if (mode === "pan") {
      gesture = {
        kind: "pan",
        x: e.clientX,
        y: e.clientY,
        left: stage.scrollLeft,
        top: stage.scrollTop,
      };
      svg.setPointerCapture(e.pointerId);
      return;
    }
    if (mode === "select") {
      const rect = svg.getBoundingClientRect();
      const hit = semanticEditor.hitTest(
        p,
        rect.width,
        rect.height,
        10,
        true,
      );
      semanticEditor.select(hit);
      vertex = null;
      renderSemanticInspector();
      requestRender();
      return;
    }
    if (mode === "region") {
      if (mobileResult) {
        const m = mobileResult,
          k =
            m.labels[
              Math.min(m.height - 1, Math.floor(p[1] * m.height)) * m.width +
                Math.min(m.width - 1, Math.floor(p[0] * m.width))
            ];
        toggleMobile(k);
        return;
      }
      if (!regionPixels) {
        $("annotationLoadRegions").click();
        return;
      }
      const im = $("studioPhoto"),
        x = Math.min(im.naturalWidth - 1, Math.floor(p[0] * im.naturalWidth)),
        y = Math.min(im.naturalHeight - 1, Math.floor(p[1] * im.naturalHeight));
      const k = regionPixels[y * im.naturalWidth + x];
      const selected = new Set(selectedRegions || []);
      if (selected.has(k)) selected.delete(k);
      else selected.add(k);
      selectedRegions = [...selected];
      baseChanged();
      invalidate(true);
      renderRegionButtons();
      return;
    }
    if (mode === "vertex") {
      let best = 16,
        hit = null;
      for (const annotation of semanticEditor.annotations) {
        if (annotation.type !== "polygon") continue;
        for (const [index, v] of annotation.points.entries()) {
          const d = distance(p, v);
          if (d < best) {
            best = d;
            hit = { id: annotation.id, index };
          }
        }
      }
      if (hit) {
        semanticEditor.select(hit.id);
        vertex = hit;
        gesture = { kind: "vertex", id: hit.id, index: hit.index, moved: false };
        svg.setPointerCapture(e.pointerId);
        renderSemanticInspector();
        requestRender();
        return;
      }
      const rect = svg.getBoundingClientRect();
      const annotationId = semanticEditor.hitTest(
        p,
        rect.width,
        rect.height,
        10,
        true,
      );
      if (annotationId) {
        semanticEditor.select(annotationId);
        renderSemanticInspector();
        requestRender();
      }
      return;
    }
    if (mode === "smart" || mode === "negative") {
      if (prompts.length >= 128) return;
      prompts.push({ point: p, positive: mode === "smart" });
      mobileResult = null;
      serverBaseLabels = null;
      selectedRegions = null;
      manualBase = false;
      baseChanged();
      renderMobileClasses();
      $("mobileStatus").textContent =
        "Point guidance uses explicit GrabCut fallback on Apply.";
      invalidate(true);
      return;
    }
    if (mode === "brush" || mode === "eraser") {
      try {
        const exclude = mode === "eraser";
        const annotation = semanticEditor.addAnnotation("brush", [p], {
          classId: exclude ? 0 : semanticEditor.activeClassId,
          operation: exclude ? "exclude" : "include",
          objectId: exclude ? null : semanticEditor.activeObjectId,
          size: currentBrushSize(),
        });
        gesture = {
          kind: "stroke",
          id: annotation.id,
          last: p,
        };
        svg.setPointerCapture(e.pointerId);
        invalidate(true);
      } catch (err) {
        status(err.message);
      }
      return;
    }
    if (mode === "box") {
      gesture = { kind: "box", start: p, oldBox: box ? [...box] : null };
      svg.setPointerCapture(e.pointerId);
      return;
    }
    if (mode === "include" || mode === "exclude") {
      if (draft.length >= 3 && distance(p, draft[0]) <= 14) {
        closePolygon();
        return;
      }
      if (draft.length >= 256) return;
      draft.push(p);
      requestRender();
    }
  });
  svg.addEventListener("pointermove", (e) => {
    if (busy || !editBlob) return;
    const p = point(e);
    if (mode === "brush" || mode === "eraser") {
      brushCursor = p;
      if (!gesture) requestRender();
    }
    if (!gesture) return;
    if (gesture.kind === "pan") {
      stage.scrollLeft = gesture.left + gesture.x - e.clientX;
      stage.scrollTop = gesture.top + gesture.y - e.clientY;
      return;
    }
    if (gesture.kind === "vertex") {
      try {
        if (!gesture.moved) {
          checkpoint();
          gesture.moved = true;
        }
        semanticEditor.moveVertex(gesture.id, gesture.index, p, {
          record: false,
        });
        invalidate(false);
      } catch (err) {
        status(err.message);
        gesture = null;
      }
      return;
    }
    if (gesture.kind === "stroke") {
      const annotation = semanticEditor.getAnnotation(gesture.id);
      if (!annotation) return;
      const last = gesture.last;
      const rect = svg.getBoundingClientRect();
      const pixelDistance = Math.hypot(
        (p[0] - last[0]) * rect.width,
        (p[1] - last[1]) * rect.height,
      );
      const remaining = 512 - annotation.points.length;
      if (remaining > 0 && pixelDistance > 0) {
        const steps = Math.min(remaining, Math.max(1, Math.ceil(pixelDistance / 2)));
        for (let i = 1; i <= steps; i++) {
          const t = i / steps;
          annotation.points.push([
            last[0] + (p[0] - last[0]) * t,
            last[1] + (p[1] - last[1]) * t,
          ]);
        }
        gesture.last = p;
        invalidate(false);
      }
      return;
    }
    if (gesture.kind === "box") {
      const a = gesture.start;
      box = [
        Math.min(a[0], p[0]),
        Math.min(a[1], p[1]),
        Math.abs(a[0] - p[0]),
        Math.abs(a[1] - p[1]),
      ];
      drawPolygons();
    }
  });
  function endGesture() {
    if (!gesture) return;
    if (gesture.kind === "box") {
      if (!box || box[2] < 0.03 || box[3] < 0.03) {
        box = gesture.oldBox;
        status("Draw a larger subject box.");
        requestRender();
      } else {
        mobileResult = null;
        mobileSelected = [];
        reopenedBaseLabels = null;
        serverBaseLabels = null;
        baseChanged();
        renderMobileClasses();
        invalidate(true);
        $("mobileStatus").textContent = "ROI changed — run mobile AI again.";
      }
    }
    gesture = null;
  }
  svg.addEventListener("pointerup", endGesture);
  svg.addEventListener("pointercancel", endGesture);
  svg.addEventListener("dblclick", (e) => {
    e.preventDefault();
    if (busy || !editBlob) return;
    if (mode === "include" || mode === "exclude") {
      closePolygon();
      return;
    }
    if (mode !== "vertex") return;
    const p = point(e);
    const rect = svg.getBoundingClientRect();
    let hit = null,
      best = 16;
    for (const annotation of semanticEditor.annotations) {
      if (annotation.type !== "polygon") continue;
      const points = annotation.points;
      for (let index = 0; index < points.length; index++) {
        const a = points[index];
        const b = points[(index + 1) % points.length];
        const ax = a[0] * rect.width,
          ay = a[1] * rect.height,
          bx = b[0] * rect.width,
          by = b[1] * rect.height,
          px = p[0] * rect.width,
          py = p[1] * rect.height;
        const dx = bx - ax,
          dy = by - ay;
        const t = Math.max(
          0,
          Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1)),
        );
        const q = [ax + t * dx, ay + t * dy];
        const d = Math.hypot(px - q[0], py - q[1]);
        if (d < best) {
          best = d;
          hit = { id: annotation.id, index: index + 1 };
        }
      }
    }
    if (!hit) return;
    try {
      semanticEditor.insertVertex(hit.id, hit.index, p);
      semanticEditor.select(hit.id);
      vertex = hit;
      invalidate(true);
    } catch (err) {
      status(err.message);
    }
  });

  $("annotationDelete").onclick = () => {
    if (busy) return;
    if (vertex) {
      try {
        semanticEditor.deleteVertex(vertex.id, vertex.index);
        vertex = null;
        invalidate(true);
      } catch (e) {
        status(e.message);
      }
      return;
    }
    if (semanticEditor.selectedAnnotationId) {
      deleteAnnotation(semanticEditor.selectedAnnotationId);
    }
  };

  window.addEventListener("keydown", (e) => {
    if (
      busy ||
      !editBlob ||
      ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)
    )
      return;
    const key = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && key === "z") {
      e.preventDefault();
      $(e.shiftKey ? "studioPolygonRedo" : "studioPolygonUndo").click();
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (key === "enter" && draft.length >= 3) {
      e.preventDefault();
      closePolygon();
    } else if (key === "escape" && draft.length) {
      draft = [];
      vertex = null;
      requestRender();
    } else if (key === "delete" || key === "backspace") {
      e.preventDefault();
      $("annotationDelete").click();
    } else {
      const t = {
        q: "select",
        v: "vertex",
        a: "smart",
        s: "negative",
        p: "include",
        x: "exclude",
        b: "brush",
        e: "eraser",
        r: "region",
        m: "box",
        h: "pan",
      }[key];
      if (t) setTool(t);
    }
  });
  $("studioPolygonMode").onchange = (e) => setTool(e.target.value);
  $("studioPolygonClose").onclick = closePolygon;
  $("studioPolygonUndo").onclick = () => {
    if (busy) return;
    if (semanticEditor.undo()) {
      vertex = null;
      draft = [];
      invalidate(true);
    }
  };
  $("studioPolygonRedo").onclick = () => {
    if (busy) return;
    if (semanticEditor.redo()) {
      vertex = null;
      draft = [];
      invalidate(true);
    }
  };
  function resetMask(manual) {
    if (busy) return;
    checkpoint();
    semanticEditor.clearAnnotations({ record: false });
    selectedRegions = null;
    draft = [];
    prompts = [];
    seed = null;
    vertex = null;
    manualBase = Boolean(manual);
    if (manual) {
      mobileResult = null;
      serverBaseLabels = null;
    } else {
      mobileResult = autoMobileResult;
      serverBaseLabels = null;
    }
    baseChanged();
    renderMobileClasses();
    renderRegionButtons();
    invalidate(true);
  }
  $("studioPolygonManual").onclick = () => resetMask(true);
  $("studioPolygonReset").onclick = () => resetMask(false);

  function renderMobileClasses() {
    const root = $("mobileClasses");
    root.replaceChildren();
    if (!mobileResult) return;
    mobileResult.names.forEach((name, k) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = (mobileSelected.includes(k) ? "✓ " : "") + name;
      b.style.borderColor = palette[k % palette.length];
      b.style.boxShadow = "inset 4px 0 " + palette[k % palette.length];
      b.disabled = k === 0;
      b.title =
        k === 0 ? "Background is always excluded" : "Toggle foreground class";
      b.onclick = () => toggleMobile(k);
      root.append(b);
    });
  }
  function toggleMobile(k) {
    if (
      busy ||
      !editBlob ||
      !mobileResult ||
      k === 0 ||
      k >= mobileResult.names.length
    )
      return;
    mobileSelected = mobileSelected.includes(k)
      ? mobileSelected.filter((x) => x !== k)
      : [...mobileSelected, k];
    baseChanged();
    invalidate(true);
    renderMobileClasses();
    requestRender();
  }
  async function runMobile() {
    if (sourceBlob) {
      await ensureLightRendered();
      if (lightRenderedSeq !== lightEditSeq)
        throw Error("Light preview could not be updated");
    }
    const choice = $("mobileModel").value,
      t = subject.value;
    const model =
      choice === "auto"
        ? ["head", "human", "body", "fullbody", "person", "full_body"].includes(
            t,
          )
          ? "human"
          : null
        : choice === "legacy"
          ? null
          : choice;
    if (!model) {
      mobileResult = null;
      autoMobileResult = null;
      mobileSelected = [];
      baseChanged();
      renderMobileClasses();
      $("mobileStatus").textContent =
        "Manual / GrabCut fallback selected; no neural object model installed.";
      return false;
    }
    $("mobileStatus").textContent =
      "Loading " + model + " model in this browser…";
    const guide = box || [0.06, 0.06, 0.88, 0.88],
      padding = Number($("roiPadding").value) / 100;
    const cacheKey = JSON.stringify([model, guide, padding]);
    mobileResult =
      mobileCache.get(cacheKey) ||
      (await window.MouherMobileSegmentation.segment(
        editBlob,
        model,
        guide,
        padding,
      ));
    mobileResult.cacheKey = cacheKey;
    mobileCache.set(cacheKey, mobileResult);
    if (mobileCache.size > 8)
      mobileCache.delete(mobileCache.keys().next().value);
    mobileSelected = [1, 2, 3, 4, 5];
    autoMobileResult = mobileResult;
    manualBase = false;
    reopenedBaseLabels = null;
    serverBaseLabels = null;
    selectedRegions = null;
    seed = null;
    prompts = [];
    baseChanged();
    renderMobileClasses();
    $("mobileStatus").textContent =
      "MediaPipe " +
      model +
      " · cropped ROI · local inference. Class " +
      (model === "selfie" ? "Person" : "Other") +
      " may include accessories; review manually.";
    return true;
  }
  $("mobileRun").onclick = async () => {
    if (busy || !editBlob) return;
    busy = true;
    buttons();
    try {
      await runMobile();
      invalidate(true);
      setView("overlay");
      await analyzeEdit();
    } catch (e) {
      invalidate(true);
      $("mobileStatus").textContent =
        "Model unavailable: " + e.message + " — choose manual fallback.";
      status(e.message);
    } finally {
      busy = false;
      buttons();
    }
  };

  function crc32(bytes) {
    let table = crc32.table;
    if (!table) {
      table = crc32.table = new Uint32Array(256);
      for (let n = 0; n < 256; n++) {
        let c = n;
        for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        table[n] = c >>> 0;
      }
    }
    let crc = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) {
      crc = table[(crc ^ bytes[i]) & 255] ^ (crc >>> 8);
    }
    return (crc ^ 0xffffffff) >>> 0;
  }

  function pngChunk(type, data) {
    const out = new Uint8Array(12 + data.length);
    const view = new DataView(out.buffer);
    view.setUint32(0, data.length, false);
    for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
    out.set(data, 8);
    view.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)), false);
    return out;
  }

  async function encodeGrayscalePng(labels, width, height) {
    if (labels.length !== width * height) throw Error("Invalid mask dimensions");
    if (typeof CompressionStream !== "function") {
      throw Error("This browser cannot encode lossless label masks");
    }
    const stride = width + 1;
    const raw = new Uint8Array(stride * height);
    for (let y = 0; y < height; y++) {
      raw[y * stride] = 0;
      raw.set(labels.subarray(y * width, (y + 1) * width), y * stride + 1);
    }
    const compressed = new Uint8Array(
      await new Response(
        new Blob([raw]).stream().pipeThrough(new CompressionStream("deflate")),
      ).arrayBuffer(),
    );
    const ihdr = new Uint8Array(13);
    const hv = new DataView(ihdr.buffer);
    hv.setUint32(0, width, false);
    hv.setUint32(4, height, false);
    ihdr[8] = 8;
    ihdr[9] = 0;
    ihdr[10] = 0;
    ihdr[11] = 0;
    ihdr[12] = 0;
    const signature = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
    return new Blob(
      [
        signature,
        pngChunk("IHDR", ihdr),
        pngChunk("IDAT", compressed),
        pngChunk("IEND", new Uint8Array()),
      ],
      { type: "image/png" },
    );
  }

  async function buildFinalExport() {
    const im = $("studioPhoto");
    const width = im.naturalWidth,
      height = im.naturalHeight;
    if (!width || !height) throw Error("Photo is not loaded");
    const baseLabels = getBaseLabels(width, height);
    const composed = semanticEditor.compose({
      width,
      height,
      baseLabels,
    });
    const state = semanticEditor.export();
    const semanticPng = await encodeGrayscalePng(
      composed.labels,
      width,
      height,
    );
    const binaryPng = await encodeGrayscalePng(
      composed.binary,
      width,
      height,
    );
    const subjectPng = await encodeGrayscalePng(
      composed.subject,
      width,
      height,
    );
    const instancePng = await encodeGrayscalePng(
      composed.instances,
      width,
      height,
    );
    const basePng = await encodeGrayscalePng(baseLabels, width, height);
    return {
      state,
      composed,
      semanticPng,
      binaryPng,
      subjectPng,
      instancePng,
      basePng,
    };
  }

  async function ensureAutomaticBase() {
    if (manualBase || reopenedBaseLabels || mobileResult || serverBaseLabels) {
      return;
    }
    if (selectedRegions && regionPixels) return;
    const form = new FormData();
    form.append("image", editBlob, "capture.jpg");
    form.append("box", JSON.stringify(box || [0.03, 0.03, 0.94, 0.94]));
    form.append("eco", "0");
    form.append("setup_preview", "1");
    form.append("regions", "[]");
    form.append("manual", "0");
    form.append("seed", JSON.stringify(seed));
    form.append("prompts", JSON.stringify(prompts));
    form.append("strokes", "[]");
    form.append("selected", "null");
    const r = await fetch("/api/capture/subject-quality", {
      method: "POST",
      headers: { "X-Control-Token": token },
      body: form,
    });
    const d = await r.json();
    if (!r.ok) throw Error(d.error || "Automatic segmentation failed");
    const im = new Image();
    im.src = "data:image/png;base64," + d.mask;
    await im.decode();
    const canvas = document.createElement("canvas");
    canvas.width = im.naturalWidth;
    canvas.height = im.naturalHeight;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(im, 0, 0);
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    const labels = new Uint8Array(canvas.width * canvas.height);
    for (let i = 0; i < labels.length; i++) {
      labels[i] = data[i * 4] >= 128 ? REGION_BASE_CLASS : 0;
    }
    serverBaseLabels = {
      width: canvas.width,
      height: canvas.height,
      labels,
    };
    baseChanged();
  }

  async function decodeLabelMask(base64) {
    const im = new Image();
    im.src = "data:image/png;base64," + base64;
    await im.decode();
    const canvas = document.createElement("canvas");
    canvas.width = im.naturalWidth;
    canvas.height = im.naturalHeight;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(im, 0, 0);
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    const labels = new Uint8Array(canvas.width * canvas.height);
    for (let i = 0; i < labels.length; i++) labels[i] = data[i * 4];
    return { width: canvas.width, height: canvas.height, labels };
  }

  async function restoreSavedFrame(d) {
    if (!d || !d.annotationState) return false;
    try {
      semanticEditor.importState(d.annotationState);
    } catch (e) {
      status("Saved annotations could not be restored: " + e.message);
      return false;
    }
    const savedImage = from64(d.image, "image/jpeg");
    const savedAdjust = window.MouherLightAdjust.normalize(
      d.lightAdjustments ?? d.record?.quality?.lightAdjustments,
    );
    const hasSource =
      typeof d.sourceImage === "string" && d.sourceImage.length > 0;
    sourceBlob = hasSource ? from64(d.sourceImage, "image/jpeg") : savedImage;
    lightAdjust = hasSource
      ? savedAdjust
      : window.MouherLightAdjust.defaults();
    editBlob = savedImage;
    lightEditSeq++;
    lightRenderedSeq = lightEditSeq;
    lightRenderVersion++;
    clearTimeout(lightRenderTimer);
    lightRenderTimer = null;
    lightRenderJob = null;
    syncLightControls();
    editZoom = null;
    manualBase = false;
    mobileResult = null;
    autoMobileResult = null;
    mobileSelected = [];
    serverBaseLabels = null;
    reopenedBaseLabels = null;
    $("mobileClasses").replaceChildren();
    if (d.baseMask) {
      try {
        reopenedBaseLabels = await decodeLabelMask(d.baseMask);
      } catch (e) {
        status("Saved base mask could not be restored: " + e.message);
      }
    }
    draft = [];
    prompts = [];
    selectedRegions = null;
    regionPixels = null;
    vertex = null;
    gesture = null;
    brushCursor = null;
    dirty = false;
    annotationRevision = 0;
    qaGeneration++;
    baseChanged();
    $("studioPolygonEditor").hidden = false;
    $("annotationShell").hidden = false;
    setTool("select");
    setView("overlay");
    renderMobileClasses();
    renderRegionButtons();
    renderSemanticInspector();
    drawPolygons();
    paintAnnotation();
    buttons();
    return true;
  }

  async function analyzeEdit() {
    if (!editBlob || draft.length)
      throw Error("Finish the polygon before checking quality");
    if (sourceBlob) {
      await ensureLightRendered();
      if (lightRenderedSeq !== lightEditSeq)
        throw Error("Light preview could not be updated");
    }
    if (
      !manualBase &&
      selectedRegions === null &&
      !mobileResult &&
      !reopenedBaseLabels &&
      !serverBaseLabels &&
      !prompts.length &&
      $("mobileModel").value !== "legacy"
    )
      await runMobile();
    if (pending?.attempt) {
      try {
        await eco("discard", { session, attempt: pending.attempt });
      } catch (_) {
        // The attempt may already have been promoted or removed.
      }
    }
    pending = null;
    $("studioConfirm").checked = false;
    showQA(null);
    status("Checking edited foreground and geometry…");
    const generation = ++qaGeneration;
    const revision = annotationRevision;
    await ensureAutomaticBase();
    const result = await capturedQA(editBlob);
    if (
      window.SemanticAnnotationEngine.isStaleQa(
        { generation, revision },
        { generation: qaGeneration, revision: annotationRevision },
      )
    ) {
      if (result.attempt) {
        eco("discard", { session, attempt: result.attempt }).catch(() => {});
      }
      status("Annotations changed while QA was running — check quality again.");
      return;
    }
    pending = {
      warnings: result.report.warnings || [],
      attempt: result.attempt,
      mask: result.mask,
      revision,
      generation,
      passed:
        result.report.passed &&
        (editZoom === null || Math.abs(editZoom - 1) < 0.05),
    };
    dirty = false;
    showQA(result.report, editZoom, pending.passed);
    showSceneRows(result.report.sceneObjects);
    displayMask(result.mask);
    $("studioQA").textContent = JSON.stringify(
      { ...result.report, reportedZoom: editZoom },
      null,
      2,
    );
    status(
      pending.passed
        ? steps[index].kind === "setup"
          ? "Test photo passed. Ready — continue to the next step."
          : "Photo passed. Review the mask and approve."
        : friendlyFailure(result.report, editZoom),
    );
    renderSemanticInspector();
    requestRender();
  }
  $("studioPolygonAnalyze").onclick = async () => {
    if (busy || !editBlob) return;
    busy = true;
    buttons();
    try {
      await analyzeEdit();
    } catch (e) {
      status(e.message);
    } finally {
      busy = false;
      buttons();
    }
  };
  let reviewGeneration = 0;
  function showQA(q, zoom = null, passed = null, saved = false) {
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
  async function reviewSaved(step) {
    const gen = ++reviewGeneration;
    try {
      const d = await eco("review", { session, step });
      if (
        gen !== reviewGeneration ||
        steps[index].id !== step ||
        pending ||
        stream ||
        busy
      )
        return;
      showPreview(from64(d.image, "image/jpeg"));
      displayMask(from64(d.mask));
      capturedScene = Array.isArray(d.record?.quality?.sceneObjects)
        ? d.record.quality.sceneObjects
        : [];
      const savedBox = d.record?.quality?.accept_roi;
      if (
        Array.isArray(savedBox) &&
        savedBox.length === 4 &&
        savedBox.every((value) => typeof value === "number" && Number.isFinite(value))
      ) {
        box = savedBox;
      }
      if (d.record?.estimatedPose && typeof d.record.estimatedPose === "object") {
        capturedPose = d.record.estimatedPose;
      }
      const restored = await restoreSavedFrame(d);
      if (gen !== reviewGeneration) return;
      if (restored) {
        pending = null;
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
        b.textContent = "Approve saved warnings";
        b.onclick = async () => {
          if (!confirm("Approve this saved frame and its warnings?")) return;
          try {
            const x = await eco("approve-review", {
              session,
              step,
              manualApproved: true,
              warningsApproved: true,
            });
            records.set(step, x.record);
            render();
          } catch (e) {
            status(e.message);
          }
        };
        $("studioQualityList").append(b);
      }
      $("studioQA").textContent = JSON.stringify(d.record.quality, null, 2);
    } catch (e) {
      if (gen === reviewGeneration && steps[index].id === step)
        status("Saved photo review: " + e.message);
    }
  }
  function friendlyFailure(q, zoom) {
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
  $("studioSetupNext").onclick = () => {
    $("studioConfirm").checked = true;
    save("accepted");
  };
  async function save(state) {
    const s = steps[index];
    if (
      busy ||
      state !== "accepted" ||
      !$("studioConfirm").checked ||
      (s.kind === "photo" &&
        (!pending?.passed ||
          window.SemanticAnnotationEngine.isStaleQa(
            { generation: pending.generation, revision: pending.revision },
            { generation: qaGeneration, revision: annotationRevision },
          )))
    )
      return;
    if (
      pending?.warnings?.length &&
      !confirm(
        "Accept this photo with recorded quality warnings: " +
          pending.warnings.join(", ") +
          "? Reconstruction quality may be reduced.",
      )
    )
      return;
    busy = true;
    close();
    buttons();
    try {
      const payload = {
        session,
        step: s.id,
        attempt: pending?.attempt,
        manualApproved: true,
        warningsApproved: !!pending?.warnings?.length,
        targetAngle: s.angle ?? null,
        elevation: s.height ?? null,
        estimatedPose: capturedPose,
      };
      if (s.kind === "photo" && pending?.attempt) {
        payload.annotationState = semanticEditor.export();
        payload.annotationRevision = annotationRevision;
      }
      const d = await eco("accept", payload);
      records.set(s.id, d.record);
      const refreshed = await eco("session", { session });
      records = new Map(refreshed.records.map((r) => [r.step, r]));
      if (simple && index < steps.length - 1) index++;
      render();
      status(
        steps.every((x) => records.has(x.id))
          ? "All planned views saved. Finish dataset below."
          : "Saved! Follow the next picture.",
      );
    } catch (e) {
      status(e.message);
    } finally {
      busy = false;
      buttons();
    }
  }
  $("studioAccept").onclick = () => {
    if (!$("studioAccept").disabled) save("accepted");
  };
  $("studioFinish").onclick = () => $("studioExport").click();
  $("studioSkip").onclick = () => {
    if (
      steps[index].optional &&
      (!records.has(steps[index].id) ||
        confirm("Replace existing optional capture with skipped?"))
    )
      save("skipped");
  };
  $("studioDiscard").onclick = async () => {
    if (busy) return;
    busy = true;
    buttons();
    try {
      if (pending?.attempt)
        await eco("discard", { session, attempt: pending.attempt });
      clearPreview();
      status("Unsaved attempt discarded. Open camera to recapture.");
      if (records.get(steps[index].id)?.kind === "photo")
        reviewSaved(steps[index].id);
    } catch (e) {
      status(e.message);
    } finally {
      busy = false;
      buttons();
    }
  };
  async function navigate(i) {
    if (busy) return;
    if (
      i > index &&
      steps.slice(0, i).some((s) => !s.optional && !records.has(s.id))
    ) {
      status("Complete the current required step first.");
      $("studioStep").value = String(index);
      return;
    }
    if ((pending || editBlob) && !confirm("Discard unsaved attempt?")) {
      $("studioStep").value = String(index);
      return;
    }
    if (pending?.attempt) {
      try {
        await eco("discard", { session, attempt: pending.attempt });
      } catch (e) {
        status(e.message);
        return;
      }
    }
    close();
    box = null;
    index = i;
    render();
  }
  $("studioPrev").onclick = () => navigate(index - 1);
  $("studioNext").onclick = () => navigate(index + 1);
  $("studioStep").onchange = (e) => navigate(Number(e.target.value));
  $("studioConfirm").onchange = buttons;
  function download(blob, name) {
    const a = document.createElement("a"),
      u = URL.createObjectURL(blob);
    a.href = u;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(u), 60000);
  }
  function filename(r) {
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
  $("studioExport").onclick = async () => {
    try {
      const d = await eco("manifest", {
        version: 1,
        session,
        staticGroup: "static_subject",
        captureMethod: method,
        captureFormat: format,
        detail,
        maskRequired: true,
        anglesAreTargets: true,
        missingRequired: steps
          .filter((s) => !records.has(s.id))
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
      const d = await eco("session", { session });
      $("studioFiles").textContent = d.path;
    } catch (e) {
      status(e.message);
    }
  };
  $("studioNew").onclick = async () => {
    window.MouherScene.reset();
    pointerZero = null;
    pointerROI = null;
    if (!confirm("Start a new session? Existing captures remain on disk."))
      return;
    session = crypto.randomUUID();
    localStorage.setItem("mouherGeometrySession-" + configKey, session);
    records.clear();
    box = null;
    close();
    index = 0;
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
      session =
        localStorage.getItem("mouherGeometrySession-" + configKey) ||
        crypto.randomUUID();
      localStorage.setItem("mouherGeometrySession-" + configKey, session);
      const d = await eco("session", { session });
      for (const r of d.records) records.set(r.step, r);
      db = true;
      index = steps.findIndex((s) => !records.has(s.id));
      if (index < 0) index = steps.length - 1;
      render();
      status("Ready. Follow the picture and instructions.");
    } catch (e) {
      status("Local storage unavailable: " + e.message);
      buttons();
    }
  })();
})();

function showSceneRows(rows) {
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
