const test=require("node:test");
const assert=require("node:assert/strict");
test("manual annotation IDs and object links survive AI class collisions",async()=>{
 const {mergeManualAnnotations}=await import("../mouher-dashboard/static/capture/video/manual-preservation.mjs");
 const saved={version:2,classes:[{id:0,name:"Background"},{id:8,name:"Chair",color:"#123456"}],annotations:[{id:"p",classId:8,points:[[0,0],[1,0],[1,1]]}],objects:[{id:"o",classId:8}]};
 const fresh={classes:[{id:0,name:"Background"},{id:8,name:"Bag"},{id:9,name:"Chair"}]};
 const result=mergeManualAnnotations(saved,fresh,Uint8Array.from([0,8,9]));
 assert.deepEqual(result.state.annotations,saved.annotations);assert.deepEqual(result.state.objects,saved.objects);
 assert.equal(result.state.classes.find(c=>c.id===8).color,"#123456");
 assert.equal(result.labels[2],8);assert.notEqual(result.labels[1],8);
});
