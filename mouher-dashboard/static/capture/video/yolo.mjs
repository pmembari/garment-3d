import { $,token } from "../configuration.mjs";
import { captureState,semanticEditor } from "../state.mjs";
import { getBaseLabels } from "../renderer.mjs";
import { decodeLabelMask } from "../automatic-base.mjs";
import { baseChanged } from "../editor-state.mjs";

export async function fuseYolo(step,{preserveRegistry=false,config=null}={}){
  if(!config&&!$("videoYolo").checked)return;
  const r=await fetch("/api/capture/video/yolo",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({session:captureState.session,step,size:config?.yoloSize??$("videoYoloSize").value,confidence:config?.yoloConfidence??Number($("videoYoloConfidence").value),device:config?.yoloDevice??$("videoYoloDevice").value})});
  const data=await r.json();if(!r.ok)throw Error(data.error);
  const im=$("studioPhoto");await im.decode();
  const w=im.naturalWidth,h=im.naturalHeight,labels=getBaseLabels(w,h).slice();
  const prior=captureState.records.get(captureState.sourceOrder?.[captureState.sourceOrder.indexOf(step)-1]);
  // Use previous class registry before allocating new IDs.
  if(prior?.classes&&!preserveRegistry){
    const rr=await fetch("/api/capture/eco/review",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({session:captureState.session,step:prior.step})});
    if(rr.ok){const d=await rr.json();if(d.annotationState)semanticEditor.importState({version:2,classes:d.annotationState.classes,annotations:[],objects:[]});}
  }
  const people=new Uint8Array(w*h),contexts=new Uint8Array(w*h);
  const objects=data.objects.sort((a,b)=>a.score-b.score);
  for(const o of objects){
    const m=await decodeLabelMask(o.mask);
    if(m.width!==w||m.height!==h)throw Error("YOLO mask dimensions differ");
    const name=o.name.toLowerCase();
    let cls=semanticEditor.export().classes.find(c=>c.name.toLowerCase()===name);
    if(!cls){semanticEditor.addClass(o.name,"#64748b","context");cls=semanticEditor.export().classes.find(c=>c.name.toLowerCase()===name);}
    if(!cls)continue;
    for(let i=0;i<labels.length;i++)if(m.labels[i]){
      if(name==="person")people[i]=1;else contexts[i]=cls.id;
    }
  }
  for(let i=0;i<labels.length;i++){
    if(people[i]){if(!labels[i]||labels[i]===5||labels[i]===6)labels[i]=7;}
    else if(contexts[i])labels[i]=contexts[i];
  }
  captureState.reopenedBaseLabels={width:w,height:h,labels};
  captureState.mobileResult=null;captureState.serverBaseLabels=null;captureState.manualBase=false;baseChanged();
}
