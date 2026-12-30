const {test}=require("node:test");const assert=require("node:assert/strict");
test("scope never silently expands selected frames",async()=>{const {resolveTargets}=await import("../mouher-dashboard/static/capture/video/segmentation-scope.mjs");const steps=["a","b","c","d"].map(id=>({id,kind:"photo"}));const records=new Map([["a",{}]]);
assert.deepEqual(resolveTargets("selected",steps,0,new Set(["b","d"]),records),["b","d"]);
assert.deepEqual(resolveTargets("selected",steps,0,new Set(),records),[]);
assert.deepEqual(resolveTargets("current",steps,2,new Set(),records),["c"]);
assert.deepEqual(resolveTargets("range",steps,0,new Set(),records,2,3),["b","c"]);
assert.deepEqual(resolveTargets("unprocessed",steps,0,new Set(),records),["b","c","d"]);
assert.throws(()=>resolveTargets("range",steps,0,new Set(),records,0,9));});
