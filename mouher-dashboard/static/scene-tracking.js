/* Independent scene detections; boxes are not segmentation masks or orientation measurements. */
(function(root){
'use strict';
function iou(a,b){const x=Math.max(a[0],b[0]),y=Math.max(a[1],b[1]),w=Math.max(0,Math.min(a[0]+a[2],b[0]+b[2])-x),h=Math.max(0,Math.min(a[1]+a[3],b[1]+b[3])-y);return w*h/Math.max(1e-9,a[2]*a[3]+b[2]*b[3]-w*h);}
function tracker(){let seq=0,tracks=[];return {update(detections,now){
 tracks=tracks.filter(t=>now-t.lastSeen<=4000);const used=new Set(),out=[];
 for(const d of [...detections].sort((a,b)=>b.score-a.score)){
 const candidates=tracks.filter(t=>t.label===d.label&&!used.has(t.id)).map(t=>({t,score:iou(t.box,d.box)})).sort((a,b)=>b.score-a.score);
 let t=candidates[0]?.score>=.2?candidates[0].t:null;
 if(!t){t={id:'scene-'+(++seq),label:d.label};tracks.push(t);}
 Object.assign(t,d,{lastSeen:now});used.add(t.id);out.push({...t,visible:true});
 }return out.concat(tracks.filter(t=>!used.has(t.id)).map(t=>({...t,visible:false})));
 }};}
if(typeof module!=='undefined'&&module.exports){module.exports={iou,tracker};return;}
const local='/static/vendor/mediapipe-0.10.21';
let detectorPromise=null,epoch=0,timer=null,tracking=tracker();
async function detector(){if(!detectorPromise)detectorPromise=(async()=>{const v=await import(local+'/vision_bundle.mjs'),f=await v.FilesetResolver.forVisionTasks(local+'/wasm');return v.ObjectDetector.createFromOptions(f,{baseOptions:{modelAssetPath:local+'/efficientdet_lite0.tflite',delegate:'CPU'},runningMode:'IMAGE',scoreThreshold:.35,maxResults:15});})().catch(e=>{detectorPromise=null;throw e;});return detectorPromise;}
function detect(model,source){const w=source.videoWidth||source.width,h=source.videoHeight||source.height,c=document.createElement('canvas'),s=Math.min(1,640/Math.max(w,h));c.width=Math.round(w*s);c.height=Math.round(h*s);c.getContext('2d').drawImage(source,0,0,c.width,c.height);return model.detect(c).detections.flatMap(d=>{const k=d.categories[0],b=d.boundingBox;if(!k||!b)return [];return [{label:k.categoryName,score:k.score,box:[b.originX/c.width,b.originY/c.height,b.width/c.width,b.height/c.height].map(v=>Math.max(0,Math.min(1,v)))}];});}
function stop(){epoch++;clearTimeout(timer);}
function reset(){stop();tracking=tracker();}
async function start(video,report){stop();const id=epoch;try{const model=await detector();function tick(){if(id!==epoch)return;try{if(video.readyState>=2&&!document.hidden)report(tracking.update(detect(model,video),performance.now()));}catch(e){report([],e.message);}timer=setTimeout(tick,650);}tick();}catch(e){if(id===epoch)report([],e.message);}}
async function photo(blob){const model=await detector(),im=await createImageBitmap(blob);try{return tracking.update(detect(model,im),performance.now()).filter(t=>t.visible);}finally{im.close();}}
root.MouherScene={start,stop,reset,photo};
})(typeof window==='undefined'?globalThis:window);
