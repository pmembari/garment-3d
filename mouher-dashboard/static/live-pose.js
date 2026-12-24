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
const profiles={relaxed:{yaw:10,pitch:15,roll:15,hold:500,countdown:1},balanced:{yaw:7,pitch:10,roll:10,hold:700,countdown:2},precision:{yaw:4,pitch:7,roll:8,hold:1000,countdown:3}};
function limits(name){return profiles[name]||profiles.precision;}
function coverage(p,t,previous,spacing){
 if(!p||!previous||!Number.isFinite(previous.yaw)||!Number.isFinite(spacing))return true;
 const gap=wrap(previous.yaw-p.yaw);
 return gap>=Math.max(3,spacing*.4)&&gap<=spacing*1.8;
}
function matches(p,t,c=profiles.precision){return !!p&&!!t&&Math.abs(wrap(p.yaw-t.yaw))<=c.yaw&&Math.abs(p.pitch-t.pitch)<=c.pitch&&Math.abs(p.roll)<=c.roll;}
// All crop coordinates are normalized to the original video, not the model input.
function headCrop(points,box,w,h){
 const b=box||[0,0,1,1];
 if(!points?.length)return b;
 const valid=points.filter(p=>Number.isFinite(p.x)&&Number.isFinite(p.y));
 if(!valid.length)return b;
 const xs=valid.map(p=>p.x),ys=valid.map(p=>p.y);
 const x=Math.min(...xs),y=Math.min(...ys),dx=Math.max(...xs)-x,dy=Math.max(...ys)-y;
 if(dx<.02||dy<.02)return b;
 const size=Math.max(dx*w,dy*h)*2.1;
 const cw=Math.min(b[2],size/w),ch=Math.min(b[3],size/h);
 return [Math.max(b[0],Math.min(b[0]+b[2]-cw,x+dx/2-cw/2)),Math.max(b[1],Math.min(b[1]+b[3]-ch,y+dy/2-ch*.53)),cw,ch];
}
function mapPoints(points,crop){return (points||[]).map(p=>({...p,x:crop[0]+p.x*crop[2],y:crop[1]+p.y*crop[3]}));}
// Sparse patch matching (optical-flow proxy). Translation only; never estimates yaw.
function trackShift(a,b,w,h,points){
 const shifts=[];
 for(const point of points||[]){
  const x=Math.round(point.x*w),y=Math.round(point.y*h);
  if(x<12||y<12||x>=w-12||y>=h-12)continue;
  let mean=0,varSum=0;
  for(let v=-2;v<=2;v++)for(let u=-2;u<=2;u++)mean+=a[(y+v)*w+x+u]/25;
  for(let v=-2;v<=2;v++)for(let u=-2;u<=2;u++)varSum+=(a[(y+v)*w+x+u]-mean)**2;
  if(varSum<400)continue;
  let best=Infinity,second=Infinity,ox=0,oy=0;
  for(let dy=-6;dy<=6;dy++)for(let dx=-6;dx<=6;dx++){
   let cost=0;
   for(let v=-2;v<=2;v++)for(let u=-2;u<=2;u++)cost+=Math.abs(a[(y+v)*w+x+u]-b[(y+v+dy)*w+x+u+dx]);
   if(cost<best){second=best;best=cost;ox=dx;oy=dy;}else if(cost<second)second=cost;
  }
  if(best<250&&best<second*.8)shifts.push([ox,oy]);
 }
 if(shifts.length<4)return null;
 const median=arr=>arr.sort((a,b)=>a-b)[Math.floor(arr.length/2)];
 const dx=median(shifts.map(s=>s[0])),dy=median(shifts.map(s=>s[1]));
 if(shifts.filter(s=>Math.abs(s[0]-dx)<=2&&Math.abs(s[1]-dy)<=2).length<Math.ceil(shifts.length*.6))return null;
 return {dx:dx/w,dy:dy/h};
}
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
function lostInstruction(t,last=null){
 if(!t)return 'Follow the requested view. Angle not verified.';
 if(Math.abs(t.yaw)<=4)return 'Face the camera';
 if(last&&Math.abs(wrap(last.yaw-t.yaw))<=8)return 'Hold your current position. Tracking lost.';
 return Math.abs(t.yaw)>=40?'Maintain the requested side angle. Tracking lost.':'Keep your head turned. Tracking lost.';
}
function instruction(p,t,q,ready,last=null,c=profiles.precision,previous=null,spacing=15){
 if(!p)return lostInstruction(t,last);
 if(!q.ok)return q.message;
 const yaw=wrap(t.yaw-p.yaw),pitch=t.pitch-p.pitch;
 if(Math.abs(yaw)>c.yaw)return (yaw>0?'Turn left':'Turn right')+(Math.abs(yaw)<12?', a little more':'');
 if(!coverage(p,t,previous,spacing))return wrap(previous.yaw-p.yaw)<spacing*.4?'Continue turning to the next view':'Turn slightly back toward the previous view';
 if(Math.abs(pitch)>c.pitch)return pitch>0?'Chin up':'Chin down';
 if(Math.abs(p.roll)>c.roll)return 'Straighten your head';
 return ready?'Perfect. Hold still.':'Hold still';
}
function gate(){let since=null,last=null,ready=false;return {reset(){since=last=null;ready=false;},update(p,t,now,c={...profiles.precision,hold:700},previous=null,spacing=15){
 const stable=matches(p,t,c)&&coverage(p,t,previous,spacing)&&(!last||now-last.time<=400&&Math.abs(wrap(p.yaw-last.pose.yaw))<=3&&Math.abs(p.pitch-last.pose.pitch)<=3);
 if(!stable){since=null;ready=false;}else if(since===null)since=now;
 last=p?{pose:p,time:now}:null;
 const next=since!==null&&now-since>=c.hold,entered=next&&!ready;ready=next;return {ready,entered};
 }};}
if(typeof module!=='undefined'&&module.exports){module.exports={angles,target,matches,gate,instruction,lostInstruction,limits,coverage,headCrop,mapPoints,trackShift};return;}
const local='/static/vendor/mediapipe-0.10.21';
let generation=0,timer=null,model=null,audio=null,loading=null;
function unlock(){try{const A=root.AudioContext||root.webkitAudioContext;if(A){audio=audio||new A();audio.resume().catch(()=>{});}}catch{}}
function beep(){if(!audio||audio.state!=='running')return;for(const [i,hz] of [660,880].entries()){const o=audio.createOscillator(),g=audio.createGain(),t=audio.currentTime+i*.14;o.frequency.value=hz;g.gain.setValueAtTime(.0001,t);g.gain.exponentialRampToValueAtTime(.10,t+.015);g.gain.exponentialRampToValueAtTime(.0001,t+.11);o.connect(g);g.connect(audio.destination);o.start(t);o.stop(t+.12);}}
let spoken='',spokenAt=-Infinity;
function speak(message,force=false){if(!root.speechSynthesis||!root.SpeechSynthesisUtterance)return;const now=performance.now();if(!force&&(now-spokenAt<1700||(spoken===message&&now-spokenAt<3500)))return;root.speechSynthesis.cancel();const u=new root.SpeechSynthesisUtterance(message);u.lang='en-US';u.rate=.95;root.speechSynthesis.speak(u);spoken=message;spokenAt=now;}
function stop(){root.speechSynthesis?.cancel();spoken='';spokenAt=-Infinity;generation++;clearTimeout(timer);timer=null;if(model){model.close();model=null;}}
async function start({video,step,subject,method,report,sound,auto,capture,roi,voice=()=>false,profile=()=> 'relaxed',previous=null,spacing=15}){
 stop();const id=generation,t=target(step,subject,method);
 if(!t){const a=Math.abs(wrap(Number(step.angle)));const message=(a>=150?'Keep facing away from the camera.':a>=65?'Maintain the requested side or rear angle.':'Follow the requested view.')+' Automatic angle verification unavailable. Manual capture required.';report({message});if(voice())speak(message,true);return;}
 report({message:'Loading local face pose model…',target:t});
 let detector;
 try{
 const vision=await import(local+'/vision_bundle.mjs');
 const files=await vision.FilesetResolver.forVisionTasks(local+'/wasm');
 detector=await vision.FaceLandmarker.createFromOptions(files,{baseOptions:{modelAssetPath:local+'/face_landmarker.task',delegate:'CPU'},runningMode:'VIDEO',numFaces:1,minFaceDetectionConfidence:.45,minFacePresenceConfidence:.45,minTrackingConfidence:.5,outputFacialTransformationMatrixes:true});
 if(id!==generation){detector.close();return;}model=detector;
 }catch(e){if(id===generation)report({message:'Pose model unavailable: '+e.message+' — manual capture available.'});return;}
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d',{willReadFrequently:true}),input=document.createElement('canvas'),ic=input.getContext('2d'),flow=document.createElement('canvas'),fc=flow.getContext('2d',{willReadFrequently:true}),g=gate();flow.width=160;flow.height=120;let tracked=null,priorGray=null,misses=0,trackedAt=-Infinity;let lastFrame=-1,fired=false,countStart=null,lastCount=null,lastValid=null,lastValidAt=-Infinity,lastProfile=null;
 function tick(){
  if(id!==generation)return;
  if(!video.srcObject||video.paused||video.readyState<2||document.hidden){g.reset();countStart=null;lastCount=null;lastValid=null;timer=setTimeout(tick,160);return;}
  if(video.currentTime===lastFrame){timer=setTimeout(tick,160);return;}lastFrame=video.currentTime;
  try{
   const vw=video.videoWidth,vh=video.videoHeight,now=performance.now(),box=roi?.()||[0,0,1,1];
   if(!vw||!vh){timer=setTimeout(tick,160);return;}
   const scale=Math.min(1,640/Math.max(vw,vh));canvas.width=Math.max(1,Math.round(vw*scale));canvas.height=Math.max(1,Math.round(vh*scale));ctx.drawImage(video,0,0,canvas.width,canvas.height);
   fc.drawImage(video,0,0,160,120);
   const rgba=fc.getImageData(0,0,160,120).data,gray=new Uint8Array(160*120);
   for(let i=0;i<gray.length;i++)gray[i]=(.299*rgba[i*4]+.587*rgba[i*4+1]+.114*rgba[i*4+2]);
   if(tracked&&priorGray&&now-trackedAt<2000){const s=trackShift(priorGray,gray,160,120,tracked.filter((_,i)=>i%17===0));if(s)tracked=tracked.map(p=>({...p,x:p.x+s.dx,y:p.y+s.dy}));}
   else tracked=null;
   priorGray=gray;
   // Alternate wider recovery and tracked crops after a miss. One inference per tick.
   const crop=misses%3===2?[0,0,1,1]:headCrop(tracked,box,vw,vh);
   const maxSide=misses||!tracked||Math.abs(t.yaw)>=30?640:480;
   const cw=crop[2]*vw,ch=crop[3]*vh,ratio=Math.min(1,maxSide/Math.max(cw,ch));
   input.width=Math.max(1,Math.round(cw*ratio));input.height=Math.max(1,Math.round(ch*ratio));
   ic.drawImage(video,crop[0]*vw,crop[1]*vh,cw,ch,0,0,input.width,input.height);
   const r=detector.detectForVideo(input,now);
   const points=mapPoints(r.faceLandmarks?.[0],crop),p=points.length?angles(r.facialTransformationMatrixes?.[0]?.data):null;
   if(p){tracked=points;trackedAt=now;misses=0;}else misses++;
   const name=profile(),c=limits(name);if(name!==lastProfile){g.reset();countStart=null;lastCount=null;lastProfile=name;}
   const quality=sampleQuality(ctx,canvas.width,canvas.height,points,box);const state=g.update(quality.ok?p:null,t,now,c,previous,spacing);
   if(p){lastValid=p;lastValidAt=now;}
   const remembered=now-lastValidAt<=2500?lastValid:null;
   let message=instruction(p,t,quality,state.ready,remembered,c,previous,spacing);
   if(!state.ready||!auto()){if(countStart!==null&&voice())speak('Countdown cancelled. '+message,true);countStart=null;lastCount=null;}
   if(state.entered&&sound())beep();
   if(state.ready&&auto()&&!fired){
    if(countStart===null)countStart=now;
    const remaining=Math.max(0,c.countdown-Math.floor((now-countStart)/1000));
    if(remaining!==lastCount){lastCount=remaining;if(voice())speak(remaining?String(remaining):'Capturing',true);}
    message=remaining?'Hold still · '+remaining:'Capturing';
    if(remaining===0){fired=true;capture({...p,profile:name,source:'browser_face_landmarker'});return;}
   }else if(voice())speak(message,state.entered);
   report({pose:p,lastPose:p?null:remembered,target:t,limits:c,ready:state.ready,message,diagnostic:{mode:misses?'Recovery':tracked?'Head ROI':'Wide',width:input.width,height:input.height,landmarks:points.length,misses}});
  }catch(e){report({message:'Pose tracking stopped: '+e.message+' — manual capture available.'});stop();return;}
  timer=setTimeout(tick,160);
 }
 tick();
}
root.MouherLivePose={start,stop,unlock,speak};
})(typeof window==='undefined'?globalThis:window);
