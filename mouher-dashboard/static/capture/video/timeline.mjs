import { $,steps } from "../configuration.mjs";
import { captureState } from "../state.mjs";
import { status } from "../capture-ui.mjs";
let selected=new Set(),anchor=null,session=null;
function sync(){
  if(session!==captureState.session){selected.clear();anchor=null;session=captureState.session;}
  const ids=new Set(steps.map(s=>s.id));selected=new Set([...selected].filter(id=>ids.has(id)));
}
export function bindTimeline({run,save}){
  const paint=()=>{sync();for(const b of $("annotationFilmstrip").querySelectorAll("[data-frame-id]")){
    const on=selected.has(b.dataset.frameId);b.style.outline=on?"2px solid #a78bfa":"";b.setAttribute("aria-pressed",String(on));
  }$("videoSelectionStatus").textContent=selected.size+" selected";};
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
  function start(force,pipeline){sync();if(!selected.size){status("Select frames first");return;}run([...selected],force,pipeline);}
  $("videoRunSelected").onclick=()=>start(false,"initial");$("videoRedoSelected").onclick=()=>start(true,"adaptive");$("videoResetSelected").onclick=()=>start(true,"initial");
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
