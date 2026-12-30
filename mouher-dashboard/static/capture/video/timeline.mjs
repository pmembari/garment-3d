import { $,steps,token } from "../configuration.mjs";
import { resolveTargets } from "./segmentation-scope.mjs";
import { captureState } from "../state.mjs";
import { status } from "../capture-ui.mjs";
let selected=new Set(),anchor=null,session=null,referenceKeys=[];
function sync(){
  if(session!==captureState.session){selected.clear();anchor=null;referenceKeys=[];session=captureState.session;try{selected=new Set(JSON.parse(localStorage.getItem("mouherSelection-"+session)||"[]"));referenceKeys=JSON.parse(localStorage.getItem("mouherReferences-"+session)||"[]");if(!Array.isArray(referenceKeys))referenceKeys=[];}catch{}}
  const ids=new Set(steps.map(s=>s.id));selected=new Set([...selected].filter(id=>ids.has(id)));
}
export function bindTimeline({run,save}){
  let thumbSession=null;
  const thumbs=new Map();
  const observer=new IntersectionObserver(entries=>{
    for(const entry of entries){
      if(!entry.isIntersecting)continue;
      const image=entry.target;observer.unobserve(image);
      const id=image.dataset.step, current=captureState.session;
      if(thumbSession!==current){thumbs.clear();thumbSession=current;}
      if(!thumbs.has(id)){
        const promise=fetch("/api/capture/video/frame",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({session:current,step:id})})
          .then(async r=>{if(!r.ok)throw Error("Frame unavailable");const bitmap=await createImageBitmap(await r.blob());const canvas=document.createElement("canvas");canvas.width=112;canvas.height=63;const ctx=canvas.getContext("2d");ctx.drawImage(bitmap,0,0,112,63);bitmap.close();return canvas.toDataURL("image/jpeg",.7);});
        thumbs.set(id,promise);promise.catch(()=>{if(thumbs.get(id)===promise)thumbs.delete(id);});
      }
      thumbs.get(id).then(url=>{if(image.isConnected&&captureState.session===current)image.src=url;}).catch(()=>{});
    }
  },{root:$("annotationFilmstrip"),rootMargin:"120px"});
  window.mouherLoadThumb=(image,id)=>{image.dataset.step=id;observer.observe(image);};
  const paint=()=>{sync();try{localStorage.setItem("mouherSelection-"+session,JSON.stringify([...selected]));}catch{}for(const b of $("annotationFilmstrip").querySelectorAll("[data-frame-id]")){
    const on=selected.has(b.dataset.frameId);b.style.outline=on?"2px solid #a78bfa":"";b.setAttribute("aria-pressed",String(on));
    const record=captureState.records.get(b.dataset.frameId);b.style.boxShadow=record?.temporal?.keyframe?"inset 0 -4px #eab308":record?.temporal?.learningMode==="interpolate"&&!record.temporal.stale?"inset 0 -4px #22c55e":"";
  }$("videoSelectionStatus").textContent=selected.size+" selected";$("smartReferenceStatus").textContent=referenceKeys.filter(id=>captureState.records.get(id)?.temporal?.keyframe&&!captureState.records.get(id)?.temporal?.stale).length+" reference keys";};
  window.mouherPaintSelection=paint;
  window.mouherSelectFrame=(e,i)=>{
    if(!$("videoSelectMode").checked&&!e.shiftKey&&!e.ctrlKey&&!e.metaKey)return false;
    sync();const id=steps[i].id;
    if(e.shiftKey&&anchor!==null){const a=steps.findIndex(s=>s.id===anchor);if(a>=0)selected=new Set(steps.slice(Math.min(a,i),Math.max(a,i)+1).map(s=>s.id));}
    else{if(selected.has(id))selected.delete(id);else selected.add(id);anchor=id;}
    paint();return true;
  };
  $("videoSelectRange").onclick=()=>{const a=Number($("videoRangeStart").value),b=Number($("videoRangeEnd").value);
    if(!Number.isInteger(a)||!Number.isInteger(b)||a<1||b<a||b>steps.length){status("Invalid frame range");return;}
    selected=new Set(steps.slice(a-1,b).map(s=>s.id));paint();};
  $("videoSelectAll").onclick=()=>{selected=new Set(steps.filter(s=>s.kind==="photo").map(s=>s.id));paint();};
  $("videoSelectNone").onclick=()=>{selected.clear();anchor=null;paint();};
  $("smartReferences").onclick=()=>{sync();referenceKeys=[...selected].filter(id=>captureState.records.get(id)?.temporal?.keyframe&&!captureState.records.get(id)?.temporal?.stale);try{localStorage.setItem("mouherReferences-"+session,JSON.stringify(referenceKeys));}catch{}$("smartReferenceStatus").textContent=referenceKeys.length+" reference keys";status(referenceKeys.length?"Reference keys stored; now select target frames":"Select saved manual keyframes first");};
  $("suggestReferenceKeys").onclick=()=>{sync();const frames=steps.filter(s=>s.kind==="photo");const count=Math.min(frames.length,Number($("referenceCount").value));if(!count)return;selected=new Set(Array.from({length:count},(_,i)=>frames[Math.round(i*(frames.length-1)/Math.max(1,count-1))].id));paint();status("Suggested evenly spaced frames; correct and save each before setting references. Angles are not measured.");};
  $("smartRun").onclick=()=>{sync();if(captureState.busy)return;let pipeline=$("smartStrategy").value;
    if(pipeline==="initial"&&$("conceptEngine").value==="hybrid")pipeline="guided";
    let ids;try{ids=resolveTargets($("segmentationScope").value,steps,captureState.index,selected,captureState.records,Number($("videoRangeStart").value),Number($("videoRangeEnd").value));}catch(e){status(e.message);return;}
    const keys=referenceKeys.filter(id=>captureState.records.get(id)?.temporal?.keyframe&&!captureState.records.get(id)?.temporal?.stale);
    if(!ids.length){status("Select target frames");return;}
    if(["guided","adaptive","interpolate"].includes(pipeline)&&!keys.length){status("Select saved manual keyframes and click Set reference keys first");return;}
    if(pipeline==="interpolate"&&keys.length<2){status("Two reference keys required");return;}
    const order=captureState.sourceOrder||steps.map(s=>s.id);
    const targets=pipeline==="interpolate"?ids.filter(id=>!keys.includes(id)&&order.indexOf(id)>Math.min(...keys.map(k=>order.indexOf(k)))&&order.indexOf(id)<Math.max(...keys.map(k=>order.indexOf(k)))):ids;
    if(!targets.length){status("No target frames in range");return;}
    if(confirm("Process "+targets.length+" target frames · "+(["initial","guided"].includes(pipeline)?$("conceptEngine").selectedOptions[0].textContent:pipeline)+" · "+keys.length+" selected references? Manual keyframes are protected."))run(targets,true,pipeline,keys);
  };
  function start(force,pipeline){sync();const ids=selected.size?[...selected]:pipeline==="initial"&&steps[captureState.index]?.kind==="photo"?[steps[captureState.index].id]:[];if(!ids.length){status("Select frames first");return;}status("Initial request: "+ids.length+" frame(s) — "+pipeline);run(ids,force,pipeline);}
  $("videoRunSelected").onclick=()=>start(true,"initial");$("videoRedoSelected").onclick=()=>start(true,"adaptive");$("videoResetSelected").onclick=()=>start(true,"initial");
  window.mouherSelectedFrames=()=>{sync();return [...selected];};
  window.mouherRefineSelected=()=>{sync();if(captureState.busy)return;if(!selected.size){status("Select frames first");return;}if(confirm("Refine enclosed holes in "+selected.size+" selected frames?"))run([...selected],true,"refine");};
  function interpolate(selectedOnly){
    sync();
    const order=captureState.sourceOrder||steps.map(s=>s.id);
    const active=new Set(steps.map(s=>s.id));
    const keys=order.filter(id=>selected.has(id)&&active.has(id)&&captureState.records.get(id)?.temporal?.keyframe&&!captureState.records.get(id)?.temporal?.stale);
    if(keys.length<2){status("Select at least two saved manual keyframes within the target range.");return;}
    if(selectedOnly&&!selected.size){status("Select a target range first.");return;}
    const ids=order.slice(order.indexOf(keys[0])+1,order.indexOf(keys[keys.length-1])).filter(id=>active.has(id)&&!keys.includes(id)&&selected.has(id));
    if(!ids.length){status("No target frames between keyframes.");return;}
    if(confirm("Interpolate "+ids.length+" frames between "+keys.length+" manual keyframes? References remain unchanged."))run(ids,true,"interpolate",keys);
  }
  $("videoInterpolateAll").onclick=()=>interpolate(true);
  $("videoInterpolateSelected").onclick=()=>interpolate(true);
  async function mutate(payload){
    if(captureState.busy||!captureState.videoManifest?.frames.length)return;
    if(captureState.dirty&&!confirm("Discard unsaved edits before modifying timeline?"))return;
    captureState.busy=true;
    try{await save(payload);paint();}catch(e){status(e.message);}
    finally{captureState.busy=false;const {buttons}=await import("../capture-ui.mjs");buttons();}
  }
  function move(direction){sync();const order=steps.map(s=>s.id);
    if(direction<0){for(let i=1;i<order.length;i++)if(selected.has(order[i])&&!selected.has(order[i-1]))[order[i-1],order[i]]=[order[i],order[i-1]];}
    else{for(let i=order.length-2;i>=0;i--)if(selected.has(order[i])&&!selected.has(order[i+1]))[order[i],order[i+1]]=[order[i+1],order[i]];}
    mutate({order});}
  $("videoMoveLeft").onclick=()=>move(-1);$("videoMoveRight").onclick=()=>move(1);
  $("videoRemoveFrames").onclick=()=>{sync();if(selected.size&&confirm("Remove selected frames from timeline? Files and annotations remain."))mutate({order:steps.map(s=>s.id).filter(id=>!selected.has(id))});};
  $("videoRestoreFrames").onclick=()=>{const order=steps.map(s=>s.id);mutate({order:[...order,...(captureState.sourceOrder||[]).filter(id=>!order.includes(id))]});};
  $("videoAddFrame").onclick=()=>mutate({addTime:Number($("videoAddTime").value),position:captureState.index+1});
}
