import { $,steps,format } from "./configuration.mjs";
import { captureState,semanticEditor } from "./state.mjs";
import { getBaseLabels } from "./renderer.mjs";
import { invalidate,requestRender } from "./editor-controls.mjs";
import { status } from "./capture-ui.mjs";
import { holePatches,patchRectangles } from "./refinement-core.mjs";

export function refinementOptions(){const n=Number($("refineArea").value);return {maxArea:Number.isFinite(n)?Math.max(1,Math.min(20000,Math.round(n))):300,method:$("refineMethod").value};}
function plan(seed=null,options=refinementOptions()){
 const im=$("studioPhoto"),w=im.naturalWidth,h=im.naturalHeight;if(!w||!h)throw Error("Load a frame first");
 const labels=semanticEditor.compose({width:w,height:h,baseLabels:getBaseLabels(w,h)}).labels;
 // Protect every explicitly excluded pixel, even if the AI mask already had a hole.
 const guard=new window.SemanticAnnotationEngine();guard.importState({...semanticEditor.export(),annotations:semanticEditor.annotations.filter(a=>a.enabled&&a.operation==="exclude").map(a=>({...a,operation:"include",classId:1,objectId:null}))});
 const protectedPixels=guard.compose({width:w,height:h}).labels;
 const patches=holePatches(labels,w,h,{...options,seed:seed?Math.min(h-1,Math.floor(seed[1]*h))*w+Math.min(w-1,Math.floor(seed[0]*w)):null,protectedPixels});
 return {w,h,patches,rects:patchRectangles(patches,w)};
}
export function refineFrame({seed=null,preview=false,quiet=false,options}={}){
 const p=plan(seed,options);const count=p.patches.reduce((n,a)=>n+a.pixels.length,0);
 if(!count){if(!quiet)status("No eligible enclosed holes; intentional exclusions preserved");return 0;}
 if(preview){status(count+" pixels in "+p.rects.length+" correction regions — Apply to commit");return count;}
 const trial=new window.SemanticAnnotationEngine();trial.importState(semanticEditor.export());
 for(const r of p.rects)trial.addPolygon([[r.x0/p.w,r.y0/p.h],[r.x1/p.w,r.y0/p.h],[r.x1/p.w,r.y1/p.h],[r.x0/p.w,r.y1/p.h]],{classId:r.id,objectId:null,record:false,select:false});
 semanticEditor.checkpoint();semanticEditor.annotations=trial.annotations;
 if(!quiet)invalidate(true,"Filled "+count+" pixels — Save keyframe to persist");else requestRender();
 return count;
}
export function bindRefinement(){
 const run=preview=>{if(captureState.busy||!captureState.editBlob||captureState.draft.length)return;try{refineFrame({preview});}catch(e){status(e.message);}};
 $("refinePreview").onclick=()=>run(true);$("refineApply").onclick=()=>run(false);
 $("refineRange").onclick=()=>{if(format!=="video")return;window.mouherRefineSelected?.();};
 $("refineRange").hidden=format!=="video";
 if(format==="video"){
  $("videoRefineSelected").onclick=()=>window.mouherRefineSelected?.();
  $("videoRefineSettings").onclick=()=>{const panel=$("maskRefinementHeading").parentElement;const inspector=panel.closest(".annotation-inspector");if(inspector&&getComputedStyle(inspector).display==="none")$("annotationToggleInspector").click();panel.open=true;panel.scrollIntoView({block:"nearest"});$("refineArea").focus({preventScroll:true});};
 }
}
