const test=require("node:test");const assert=require("node:assert/strict");
test("closed holes fill but exterior and manual exclusions remain",async()=>{
 const {holePatches,patchRectangles}=await import("../mouher-dashboard/static/capture/refinement-core.mjs");
 const labels=Uint8Array.from([0,0,0,0,0,0,2,2,2,0,0,2,0,2,0,0,2,2,2,0,0,0,0,0,0]);
 const p=holePatches(labels,5,5,{maxArea:1});assert.deepEqual(p,[{pixels:[12],id:2}]);assert.equal(patchRectangles(p,5).length,1);const guard=new Uint8Array(25);guard[12]=1;assert.deepEqual(holePatches(labels,5,5,{protectedPixels:guard}),[]);assert.equal(labels[12],0);
});
