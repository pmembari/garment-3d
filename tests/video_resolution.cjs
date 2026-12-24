const { test } = require("node:test");
const assert = require("node:assert/strict");
test("Full HD recording constraints and actual camera verification", async () => {
  const { recordingConstraints, videoCameraError, recordingBitrate } = await import("../mouher-dashboard/static/capture/video/resolution.mjs");
  const v = { videoWidth:1920, videoHeight:1080 };
  const s = { width:1920, height:1080, frameRate:29.97 };
  assert.equal(recordingConstraints(30).width.exact,1920);
  assert.equal(recordingConstraints(60).height.exact,1080);
  assert.equal(videoCameraError(v,s,30),null);
  assert.match(videoCameraError(v,s,60),/FPS/);
  assert.match(videoCameraError({...v,videoHeight:720},s,30),/Full HD/);
  assert.match(videoCameraError(v,{...s,width:1280},30),/Full HD/);
  assert.ok(recordingBitrate(60)>recordingBitrate(30));
});
