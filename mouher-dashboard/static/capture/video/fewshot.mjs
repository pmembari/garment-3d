import { $,token } from "../configuration.mjs";
import { captureState,semanticEditor } from "../state.mjs";
import { getBaseLabels } from "../renderer.mjs";
import { encodeGrayscalePng } from "../mask-encoding.mjs";
import { decodeLabelMask } from "../automatic-base.mjs";
import { baseChanged } from "../editor-state.mjs";
import { status } from "../capture-ui.mjs";

export async function learnFromKeyframes(step){
  const mode=$("videoLearning").value;
  if(mode==="zero")return;
  const im=$("studioPhoto");await im.decode();
  const w=im.naturalWidth,h=im.naturalHeight;
  const png=await encodeGrayscalePng(getBaseLabels(w,h),w,h);
  const fresh=await new Promise((resolve,reject)=>{
    const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(",")[1]);reader.onerror=reject;reader.readAsDataURL(png);
  });
  const r=await fetch("/api/capture/video/fewshot",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({
    session:captureState.session,step,mode,fresh,classes:semanticEditor.export().classes,
    reference:captureState.learningReference,samples:Number($("videoLearningSamples").value),
    similarity:Number($("videoLearningSimilarity").value),edge:Number($("videoEdge").value),deep:$("videoDino").checked
  })});
  const d=await r.json();if(!r.ok)throw Error(d.error);
  if(!d.references.length){status("No corrected reference available; using initial segmentation.");return;}
  semanticEditor.importState({version:2,classes:d.classes,annotations:[],objects:[]});
  captureState.reopenedBaseLabels=await decodeLabelMask(d.mask);
  captureState.mobileResult=null;captureState.serverBaseLabels=null;captureState.manualBase=false;baseChanged();
  captureState.temporal={...captureState.temporal,references:d.references,learningMode:mode,featureCoverage:d.coverage};
  status("Guided segmentation: "+d.references.length+" corrected references · "+Math.round(d.coverage*100)+"% feature coverage");
}
