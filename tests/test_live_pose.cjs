const test=require('node:test'),assert=require('node:assert/strict');
const {angles,target,matches,gate,limits,coverage,instruction,headCrop,mapPoints,trackShift}=require('../mouher-dashboard/static/live-pose.js');
test('identity and signed rotation',()=>{const a=30*Math.PI/180,c=Math.cos(a),s=Math.sin(a);const p=angles([c,0,-s,0,0,1,0,0,s,0,c,0,0,0,0,1]);assert.ok(Math.abs(p.yaw-30)<1e-8);assert.ok(Math.abs(p.pitch)<1e-8);});
test('rear views are never certified',()=>{assert.equal(target({kind:'photo',angle:180},'head','orbit'),null);assert.equal(target({kind:'photo',angle:0},'object','orbit'),null);});
test('hold and reset',()=>{const g=gate(),p={yaw:0,pitch:0,roll:0},t={yaw:0,pitch:0};for(const n of [0,200,400,600])assert.equal(g.update(p,t,n).ready,false);assert.equal(g.update(p,t,800).entered,true);assert.equal(g.update(p,t,1000).entered,false);assert.equal(g.update(null,t,1100).ready,false);});

test('relaxed accepts useful off-target pose',()=>{const p={yaw:-39,pitch:10,roll:9},t={yaw:-45,pitch:0};assert.ok(matches(p,t,limits('relaxed')));assert.ok(!matches(p,t,limits('precision')));assert.equal(instruction(p,t,{ok:true},true,null,limits('relaxed')),'Perfect. Hold still.');});
test('coverage rejects near duplicate and excessive gap',()=>{const t={yaw:-45},prev={yaw:-30};assert.equal(coverage({yaw:-32},t,prev,15),false);assert.equal(coverage({yaw:-39},t,prev,15),true);assert.equal(coverage({yaw:-60},t,prev,15),false);});
test('relaxed stability and tracking loss',()=>{const g=gate(),p={yaw:-39,pitch:0,roll:0},t={yaw:-45,pitch:0},c=limits('relaxed');for(const n of [0,200,400])assert.equal(g.update(p,t,n,c).ready,false);assert.equal(g.update(p,t,600,c).ready,true);assert.equal(g.update(null,t,700,c).ready,false);});

test('crop preserves original coordinates and stays inside ROI',()=>{const b=[.1,.1,.8,.8],p=[{x:.4,y:.3},{x:.55,y:.6}],c=headCrop(p,b,1920,1080);assert.ok(c[0]>=b[0]&&c[1]>=b[1]);assert.ok(c[0]+c[2]<=.900001&&c[1]+c[3]<=.900001);assert.deepEqual(mapPoints([{x:0,y:0}],c)[0],{x:c[0],y:c[1]});});
test('flat patches cannot recover tracking',()=>{const a=new Uint8Array(160*120);assert.equal(trackShift(a,a,160,120,Array.from({length:10},(_,i)=>({x:.3+i*.03,y:.5}))),null);});
