/* Local, low-rate face pose guidance. Never certifies an unseen rear view. */
(function(root){
'use strict';
const wrap=a=>((a+180)%360+360)%360-180;
function angles(m){
 if(!m||m.length!==16||!Array.from(m).every(Number.isFinite))return null;
 // MediaPipe facial transformation matrix: column-major, camera coordinates.
 const n=Math.hypot(m[8],m[9],m[10]);if(n<1e-6)return null;
 const d=180/Math.PI;
 return {yaw:Math.atan2(m[8],m[10])*d,pitch:Math.asin(Math.max(-1,Math.min(1,-m[9]/n)))*d,roll:Math.atan2(m[1],m[5])*d};
}
function target(step,subject,method){
 if(subject!=='head'||step.kind!=='photo')return null;
 const yaw=wrap(-Number(step.angle)); // guide depicts subject front rotating by negative orbit angle
 if(Math.abs(yaw)>65)return null;
 return {yaw,pitch:step.height==='Upper'?-20:step.height==='Lower'?20:0};
}
function matches(p,t){return !!p&&!!t&&Math.abs(wrap(p.yaw-t.yaw))<=4&&Math.abs(p.pitch-t.pitch)<=7&&Math.abs(p.roll)<=8;}
function sampleQuality(ctx,w,h,landmarks,roi){
 if(!landmarks?.length)return {ok:false,message:'Face not visible'};
 const valid=landmarks.filter(p=>Number.isFinite(p.x)&&Number.isFinite(p.y));
 if(!valid.length)return {ok:false,message:'Face not visible'};
 const xs=valid.map(p=>p.x),ys=valid.map(p=>p.y);
 const b=roi||[.04,.04,.92,.92],l=Math.min(...xs),r=Math.max(...xs),t=Math.min(...ys),bottom=Math.max(...ys);
 if(l<b[0]||r>b[0]+b[2]||t<b[1]||bottom>b[1]+b[3])return {ok:false,message:'Keep face inside capture guide'};
 const samples=[];
 for(const id of [50,101,118,123,205,280,330,347,352,425,9,151]){
  const p=landmarks[id];if(!p)continue;
  const x=Math.max(1,Math.min(w-2,Math.round(p.x*w))),y=Math.max(1,Math.min(h-2,Math.round(p.y*h)));
  const d=ctx.getImageData(x-1,y-1,3,3).data;
  for(let i=0;i<d.length;i+=4)samples.push(.299*d[i]+.587*d[i+1]+.114*d[i+2]);
 }
 if(samples.length<30)return {ok:false,message:'Exposure not verified'};
 samples.sort((a,b)=>a-b);const median=samples[Math.floor(samples.length/2)],shadow=samples.filter(v=>v<=12).length/samples.length,highlight=samples.filter(v=>v>=250).length/samples.length;
 if(median<25||median>245||shadow>.55||highlight>.55)return {ok:false,message:'Adjust face lighting before capture'};
 return {ok:true,message:median<55||median>205?'Lighting review recommended':'Lighting acceptable'};
}
function gate(){let since=null,last=null,ready=false;return {reset(){since=last=null;ready=false;},update(p,t,now){
 const stable=matches(p,t)&&(!last||now-last.time<=400&&Math.abs(wrap(p.yaw-last.pose.yaw))<=3&&Math.abs(p.pitch-last.pose.pitch)<=3);
 if(!stable){since=null;ready=false;}else if(since===null)since=now;
 last=p?{pose:p,time:now}:null;
 const next=since!==null&&now-since>=700,entered=next&&!ready;ready=next;return {ready,entered};
 }};}
if(typeof module!=='undefined'&&module.exports){module.exports={angles,target,matches,gate};return;}
const local='/static/vendor/mediapipe-0.10.21';
let generation=0,timer=null,model=null,audio=null,loading=null;
function unlock(){try{const A=root.AudioContext||root.webkitAudioContext;if(A){audio=audio||new A();audio.resume().catch(()=>{});}}catch{}}
function beep(){if(!audio||audio.state!=='running')return;for(const [i,hz] of [660,880].entries()){const o=audio.createOscillator(),g=audio.createGain(),t=audio.currentTime+i*.14;o.frequency.value=hz;g.gain.setValueAtTime(.0001,t);g.gain.exponentialRampToValueAtTime(.10,t+.015);g.gain.exponentialRampToValueAtTime(.0001,t+.11);o.connect(g);g.connect(audio.destination);o.start(t);o.stop(t+.12);}}
function stop(){generation++;clearTimeout(timer);timer=null;if(model){model.close();model=null;}}
async function start({video,step,subject,method,report,sound,auto,capture,roi}){
 stop();const id=generation,t=target(step,subject,method);
 if(!t){report({message:step.kind==='photo'?'Live angle unavailable for this view; follow the guide manually.':'Pose guidance is available on head photo steps.'});return;}
 report({message:'Loading local face pose model…',target:t});
 let detector;
 try{
 const vision=await import(local+'/vision_bundle.mjs');
 const files=await vision.FilesetResolver.forVisionTasks(local+'/wasm');
 detector=await vision.FaceLandmarker.createFromOptions(files,{baseOptions:{modelAssetPath:local+'/face_landmarker.task',delegate:'CPU'},runningMode:'VIDEO',numFaces:1,minFaceDetectionConfidence:.6,minFacePresenceConfidence:.6,minTrackingConfidence:.6,outputFacialTransformationMatrixes:true});
 if(id!==generation){detector.close();return;}model=detector;
 }catch(e){if(id===generation)report({message:'Pose model unavailable: '+e.message+' — manual capture available.'});return;}
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d'),g=gate();let lastFrame=-1,fired=false;
 function tick(){
  if(id!==generation)return;
  if(!video.srcObject||video.paused||video.readyState<2||document.hidden){g.reset();timer=setTimeout(tick,160);return;}
  if(video.currentTime===lastFrame){timer=setTimeout(tick,160);return;}lastFrame=video.currentTime;
  try{
   const scale=Math.min(1,480/Math.max(video.videoWidth,video.videoHeight));canvas.width=Math.max(1,Math.round(video.videoWidth*scale));canvas.height=Math.max(1,Math.round(video.videoHeight*scale));ctx.drawImage(video,0,0,canvas.width,canvas.height);
   const now=performance.now(),r=detector.detectForVideo(canvas,now),p=angles(r.facialTransformationMatrixes?.[0]?.data);
   const quality=sampleQuality(ctx,canvas.width,canvas.height,r.faceLandmarks?.[0],roi?.());const state=g.update(quality.ok?p:null,t,now);
   report({pose:p,target:t,ready:state.ready,message:!p?'Face not visible — no angle verified.':!quality.ok?quality.message:state.ready?'Correct pose — hold still and capture. '+quality.message:matches(p,t)?'Hold still…': 'Adjust rotation and elevation to target.'});
   if(state.entered&&sound())beep();
   if(state.ready&&auto()&&!fired){fired=true;capture();return;}
  }catch(e){report({message:'Pose tracking stopped: '+e.message+' — manual capture available.'});stop();return;}
  timer=setTimeout(tick,160);
 }
 tick();
}
root.MouherLivePose={start,stop,unlock};
})(typeof window==='undefined'?globalThis:window);
