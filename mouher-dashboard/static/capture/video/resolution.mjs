export function recordingConstraints(fps) {
  return { width: { exact: 1920 }, height: { exact: 1080 },
    ...(fps>0?{frameRate: { min: fps * 0.99, ideal: fps, max: fps }}:{}), resizeMode: { ideal: "none" } };
}
export function videoCameraError(video, settings, fps) {
  if (video.videoWidth !== 1920 || video.videoHeight !== 1080 ||
      settings.width !== 1920 || settings.height !== 1080)
    return "Full HD required (1920×1080). Camera reports " + video.videoWidth + "×" + video.videoHeight + ".";
  if (!Number.isFinite(settings.frameRate) || settings.frameRate <= 0 || (fps>0 && settings.frameRate < fps * 0.99))
    return "Selected " + fps + " FPS is not supported at 1080p. Camera reports " + (settings.frameRate ?? "unknown") + " FPS. Select Auto / native, a lower rate, or another camera.";
  return null;
}
export function recordingBitrate(fps) {
  return fps === 60 ? 20000000 : 12000000;
}
