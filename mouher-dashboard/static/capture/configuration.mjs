export const $ = (id) => document.getElementById(id);

export const params = new URLSearchParams(location.search);

if (!["photo", "video"].includes(params.get("format"))) params.set("format", "photo");

for (const [id, key] of [
  ["studioMethod", "method"],
  ["studioFormat", "format"],
  ["studioDetail", "detail"],
]) {
  const e = $(id);
  if ([...e.options].some((o) => o.value === params.get(key)))
    e.value = params.get(key);
}

export const method = $("studioMethod").value,
  format = $("studioFormat").value,
  detail = $("studioDetail").value;

export const subject = $("studioSubject");

if ([...subject.options].some((o) => o.value === params.get("subject")))
  subject.value = params.get("subject");

export const simple = !params.has("advanced");

document.body.classList.toggle("simple-capture", simple);

export const configKey = method + "-" + format + "-" + detail + "-" + subject.value;

export const count = detail === "fast" ? 24 : detail === "detailed" ? 72 : 36;

export const heights = detail === "fast" ? ["Middle"] : ["Middle", "Upper", "Lower"];

export const steps = [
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

if (format === "video") steps.splice(0, steps.length, {id:"video_capture", kind:"video", group:"static_subject", title:"Record or import video", tip:"Record a rigid subject, then review sampled frames.", optional:true});
for (const h of (format === "photo" ? heights : [])) {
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

export const video = $("studioVideo");

export const selector = $("studioSelection");

export const token = document.querySelector('meta[name="mouher-control-token"]').content;
