/* Independent turntable orientation from a rigid red-to-blue pointer.
 * Requires fixed camera above the pointer plane; no inference from missing face.
 */
(function(root){
'use strict';
const wrap=a=>((a+180)%360+360)%360-180;
function marker(data,w,h,roi=[0,0,1,1]){
 const groups=[[],[]],x0=Math.max(0,Math.floor(roi[0]*w)),y0=Math.max(0,Math.floor(roi[1]*h)),x1=Math.min(w,Math.ceil((roi[0]+roi[2])*w)),y1=Math.min(h,Math.ceil((roi[1]+roi[3])*h));
 for(let y=y0;y<y1;y++)for(let x=x0;x<x1;x++){const i=(y*w+x)*4,r=data[i],g=data[i+1],b=data[i+2];const k=r>120&&r>g*1.65&&r>b*1.65?0:b>105&&b>r*1.65&&b>g*1.35?1:-1;if(k>=0)groups[k].push([x,y]);}
 const centers=groups.map(ps=>{if(ps.length<12||ps.length>w*h*.04)return null;const x=ps.reduce((s,p)=>s+p[0],0)/ps.length,y=ps.reduce((s,p)=>s+p[1],0)/ps.length;const spread=Math.sqrt(ps.reduce((s,p)=>s+(p[0]-x)**2+(p[1]-y)**2,0)/ps.length);return spread<Math.max(4,Math.sqrt(ps.length)*1.3)?{x,y,n:ps.length}:null;});
 if(centers.some(c=>!c))return null;
 const [r,b]=centers,dx=b.x-r.x,dy=b.y-r.y;
 if(Math.hypot(dx,dy)<20)return null;
 return {angle:Math.atan2(dy,dx)*180/Math.PI,dx,dy};
}
function orientation(m,zero,aspect=1){if(!m||!zero||!Number.isFinite(aspect)||aspect<.1||aspect>1)return null;const angle=v=>Math.atan2(v.dy/aspect,v.dx)*180/Math.PI;return wrap(angle(m)-angle(zero));}
function state(){let since=null,last=null;return {update(yaw,target,tol,now,hold){if(!Number.isFinite(yaw)||Math.abs(wrap(yaw-target))>tol||(last&& (now-last.now>500||Math.abs(wrap(yaw-last.yaw))>4))){since=null;last=Number.isFinite(yaw)?{yaw,now}:null;return false;}if(since===null)since=now;last={yaw,now};return now-since>=hold;}};}
if(typeof module!=='undefined'&&module.exports){module.exports={marker,orientation,state,wrap};return;}
root.MouherOrientation={marker,orientation,state,wrap};
})(typeof window==='undefined'?globalThis:window);
