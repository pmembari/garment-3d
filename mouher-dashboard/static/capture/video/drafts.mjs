import { captureState,semanticEditor } from "../state.mjs";
import { $,steps } from "../configuration.mjs";
import { renderSemanticInspector } from "../inspector.mjs";
import { drawPolygons } from "../overlay.mjs";
import { paintAnnotation } from "../renderer.mjs";

const key=step=>"mouherDraft-"+captureState.session+"-"+step;
export function storeDraft(){
  if(!captureState.dirty||!captureState.editBlob)return true;
  const step=steps[captureState.index]?.id;
  if(!step||!captureState.session)return false;
  try{
    const baseRevision=captureState.records.get(step)?.temporal?.revision??null;
    localStorage.setItem(key(step),JSON.stringify({state:semanticEditor.export(),draft:captureState.draft,manualBase:captureState.manualBase,baseRevision}));
    return true;
  }catch{return false;}
}
export function clearDraft(step){try{localStorage.removeItem(key(step));}catch{}}
export function restoreDraft(step){
  try{
    const d=JSON.parse(localStorage.getItem(key(step))||"null");
    if(!d)return false;
    if(d.baseRevision!==(captureState.records.get(step)?.temporal?.revision??null))return false;
    semanticEditor.importState(d.state);
    captureState.draft=d.draft||[];
    captureState.manualBase=!!d.manualBase;
    captureState.dirty=true;
    captureState.annotationRevision++;
    captureState.qaGeneration++;
    renderSemanticInspector();drawPolygons();paintAnnotation();
    $("studioAutoStatus").textContent="Unsaved annotation draft restored";
    return true;
  }catch{return false;}
}
export function bindDrafts(){
  window.mouherHasDraft=step=>{try{return localStorage.getItem(key(step))!==null;}catch{return true;}};
  window.mouherStoreDraft=storeDraft;window.mouherClearDraft=clearDraft;window.mouherRestoreDraft=restoreDraft;
  window.addEventListener("pagehide",storeDraft);
  document.addEventListener("visibilitychange",()=>{if(document.hidden)storeDraft();});
}
