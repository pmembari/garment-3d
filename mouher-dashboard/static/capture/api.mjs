import { steps, subject, token } from "./configuration.mjs";
import { buildFinalExport } from "./mask-encoding.mjs";
import { captureState } from "./state.mjs";

export function from64(s, type = "image/png") {
  return new Blob([Uint8Array.from(atob(s), (x) => x.charCodeAt(0))], {
    type,
  });
}

export async function capturedQA(blob) {
  const exported = await buildFinalExport();
  const form = new FormData();
  form.append("image", blob, "capture.jpg");
  form.append("scene_objects", JSON.stringify(captureState.capturedScene));
  form.append("box", JSON.stringify(captureState.box || [0.03, 0.03, 0.94, 0.94]));
  form.append("eco", steps[captureState.index].kind === "setup" ? "0" : "1");
  if (steps[captureState.index].kind === "setup") form.append("setup_preview", "1");
  form.append("session", captureState.session);
  form.append("step", steps[captureState.index].id);
  form.append("capture_target", subject.value);
  form.append("annotation_schema_version", String(exported.state.version));
  form.append("semantic_annotations", JSON.stringify(exported.state));
  form.append("annotation_revision", String(captureState.annotationRevision));
  form.append("light_adjustments", JSON.stringify(captureState.lightAdjust));
  if (
    steps[captureState.index].kind !== "setup" &&
    captureState.sourceBlob &&
    !window.MouherLightAdjust.isIdentity(captureState.lightAdjust)
  ) {
    form.append("source_image", captureState.sourceBlob, "source.jpg");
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
