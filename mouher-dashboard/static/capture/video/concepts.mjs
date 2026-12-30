import { $,token } from "../configuration.mjs";
import { captureState,semanticEditor } from "../state.mjs";
import { decodeLabelMask } from "../automatic-base.mjs";
import { baseChanged } from "../editor-state.mjs";
export async function runConcepts(step,manualState,config){
 const names=config.labels.split(",").map(x=>x.trim()).filter(Boolean);
 if(!names.length)throw Error("Enter target class names");
 if(manualState)semanticEditor.importState({...manualState,annotations:[],objects:[]});
 const classes=[];
 for(const name of [...new Set(names)]){
  let c=semanticEditor.classes.find(c=>c.id!==0&&c.name.toLowerCase()===name.toLowerCase());
  if(!c){const source=config.classes?.find(x=>x.name===name);semanticEditor.addClass(name,source?.color||"#60a5fa",source?.role||"context");c=semanticEditor.classes.find(c=>c.name===name);}
  if(!c)throw Error("Unable to create class "+name);
  classes.push({id:c.id,name:c.name});
 }
 const response=await fetch("/api/capture/video/concepts",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({session:captureState.session,step,classes,threshold:config.confidence})});
 const data=await response.json();if(!response.ok)throw Error(data.error);
 captureState.reopenedBaseLabels=await decodeLabelMask(data.mask);
 captureState.mobileResult=null;captureState.serverBaseLabels=null;captureState.selectedRegions=null;captureState.manualBase=false;baseChanged();
 $("videoEngineStatus").textContent="SAM 3 · "+data.device+" · "+data.seconds.toFixed(2)+"s · "+data.pixels+" mask pixels · "+(data.found.join(", ")||"no detections");
}
