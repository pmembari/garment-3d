import { $,steps } from "../configuration.mjs";
import { captureState,semanticEditor } from "../state.mjs";
import { eco,status } from "../capture-ui.mjs";
import { getBaseLabels } from "../renderer.mjs";
import { encodeGrayscalePng } from "../mask-encoding.mjs";
import { decodeLabelMask } from "../automatic-base.mjs";
import { baseChanged } from "../editor-state.mjs";

export async function trackFromPrevious(step) {
  captureState.temporal=null;
  if(!$("videoTemporal").checked)return;
  const source=captureState.sourceOrder||steps.map(s=>s.id);
  const i=source.indexOf(step);
  const parent=source[i-1], row=captureState.records.get(parent);
  if(!row?.semanticMask || row.temporal?.stale)return;
  const im=$("studioPhoto");await im.decode();
  const w=im.naturalWidth,h=im.naturalHeight;
  const png=await encodeGrayscalePng(getBaseLabels(w,h),w,h);
  const fresh=await new Promise((resolve,reject)=>{
    const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(",")[1]);reader.onerror=reject;reader.readAsDataURL(png);
  });
  const result=await eco("temporal",{session:captureState.session,step,parent,fresh,edge:Number($("videoEdge").value)});
  const classes=semanticEditor.export().classes;
  const known=new Map(classes.map(c=>[c.id,c]));
  for(const c of result.classes)known.set(c.id,c);
  semanticEditor.importState({version:2,classes:[...known.values()],annotations:[],objects:[]});
  captureState.reopenedBaseLabels=await decodeLabelMask(result.mask);
  captureState.mobileResult=null;captureState.serverBaseLabels=null;captureState.manualBase=false;
  baseChanged();
  captureState.temporal={parent:result.parent,parentRevision:result.parentRevision,confidence:result.confidence};
  status("Temporal tracking confidence: "+Math.round(result.confidence*100)+"% (flow consistency, not accuracy)");
}
