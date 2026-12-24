const test=require('node:test'),assert=require('node:assert/strict');
const {angles,target,matches,gate}=require('../mouher-dashboard/static/live-pose.js');
test('identity and signed rotation',()=>{const a=30*Math.PI/180,c=Math.cos(a),s=Math.sin(a);const p=angles([c,0,-s,0,0,1,0,0,s,0,c,0,0,0,0,1]);assert.ok(Math.abs(p.yaw-30)<1e-8);assert.ok(Math.abs(p.pitch)<1e-8);});
test('rear views are never certified',()=>{assert.equal(target({kind:'photo',angle:180},'head','orbit'),null);assert.equal(target({kind:'photo',angle:0},'object','orbit'),null);});
test('hold and reset',()=>{const g=gate(),p={yaw:0,pitch:0,roll:0},t={yaw:0,pitch:0};for(const n of [0,200,400,600])assert.equal(g.update(p,t,n).ready,false);assert.equal(g.update(p,t,800).entered,true);assert.equal(g.update(p,t,1000).entered,false);assert.equal(g.update(null,t,1100).ready,false);});
