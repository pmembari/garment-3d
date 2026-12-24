const test=require('node:test'),assert=require('node:assert/strict');
const {instruction}=require('../mouher-dashboard/static/live-pose.js');
const t={yaw:0,pitch:0},q={ok:true};
test('direction guidance',()=>{assert.match(instruction({yaw:-20,pitch:0,roll:0},t,q,false),/left/);assert.match(instruction({yaw:20,pitch:0,roll:0},t,q,false),/right/);assert.equal(instruction({yaw:0,pitch:-15,roll:0},t,q,false),'Chin up');assert.equal(instruction({yaw:0,pitch:15,roll:0},t,q,false),'Chin down');assert.equal(instruction(null,t,q,false),'Face the camera');});
