const test=require('node:test'),assert=require('node:assert/strict');
const {angles,target,matches,gate,limits,coverage,instruction}=require('../mouher-dashboard/static/live-pose.js');
test('identity and signed rotation',()=>{const a=30*Math.PI/180,c=Math.cos(a),s=Math.sin(a);const p=angles([c,0,-s,0,0,1,0,0,s,0,c,0,0,0,0,1]);assert.ok(Math.abs(p.yaw-30)<1e-8);assert.ok(Math.abs(p.pitch)<1e-8);});
test('rear views are never certified',()=>{assert.equal(target({kind:'photo',angle:180},'head','orbit'),null);assert.equal(target({kind:'photo',angle:0},'object','orbit'),null);});
test('hold and reset',()=>{const g=gate(),p={yaw:0,pitch:0,roll:0},t={yaw:0,pitch:0};for(const n of [0,200,400,600])assert.equal(g.update(p,t,n).ready,false);assert.equal(g.update(p,t,800).entered,true);assert.equal(g.update(p,t,1000).entered,false);assert.equal(g.update(null,t,1100).ready,false);});

test('relaxed accepts useful off-target pose',()=>{const p={yaw:-39,pitch:10,roll:9},t={yaw:-45,pitch:0};assert.ok(matches(p,t,limits('relaxed')));assert.ok(!matches(p,t,limits('precision')));assert.equal(instruction(p,t,{ok:true},true,null,limits('relaxed')),'Perfect. Hold still.');});
test('coverage rejects near duplicate and excessive gap',()=>{const t={yaw:-45},prev={yaw:-30};assert.equal(coverage({yaw:-32},t,prev,15),false);assert.equal(coverage({yaw:-39},t,prev,15),true);assert.equal(coverage({yaw:-60},t,prev,15),false);});
test('relaxed stability and tracking loss',()=>{const g=gate(),p={yaw:-39,pitch:0,roll:0},t={yaw:-45,pitch:0},c=limits('relaxed');for(const n of [0,200,400])assert.equal(g.update(p,t,n,c).ready,false);assert.equal(g.update(p,t,600,c).ready,true);assert.equal(g.update(null,t,700,c).ready,false);});
