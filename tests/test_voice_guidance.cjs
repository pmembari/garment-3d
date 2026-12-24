const test=require('node:test'),assert=require('node:assert/strict');
const {instruction,gate,lostInstruction}=require('../mouher-dashboard/static/live-pose.js');
const t={yaw:0,pitch:0},q={ok:true};
test('direction guidance',()=>{assert.match(instruction({yaw:-20,pitch:0,roll:0},t,q,false),/left/);assert.match(instruction({yaw:20,pitch:0,roll:0},t,q,false),/right/);assert.equal(instruction({yaw:0,pitch:-15,roll:0},t,q,false),'Chin up');assert.equal(instruction({yaw:0,pitch:15,roll:0},t,q,false),'Chin down');assert.equal(instruction(null,t,q,false),'Face the camera');});

test('lost tracking never requests frontal pose at side angles',()=>{for(const yaw of [-60,-45,-30,-15,15,30,45,60]){assert.doesNotMatch(instruction(null,{yaw,pitch:0},q,false),/Face the camera/i);}});
test('recent matching pose is guidance only',()=>{const t={yaw:45,pitch:0},p={yaw:42,pitch:0,roll:0};assert.match(lostInstruction(t,p),/Hold your current position/);const g=gate();for(const n of [0,200,400,600,800])g.update(p,t,n);assert.equal(g.update(null,t,1000).ready,false);assert.equal(g.update(p,t,1200).ready,false);});
