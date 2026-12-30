import { $,token } from "../configuration.mjs";
import { captureState,semanticEditor } from "../state.mjs";
const engines=["human","selfie","grabcut","yolo","sam3","hybrid"];
export function engineSettings(){
 const engine=$("conceptEngine").value;
 if(!engines.includes(engine))throw Error("Select a supported segmentation engine");
 return {engine,labels:semanticEditor.classes.filter(c=>c.id!==0).map(c=>c.name).join(", "),classes:semanticEditor.classes.filter(c=>c.id!==0).map(c=>({...c})),confidence:0.5,roiPadding:Number($("roiPadding").value),yoloSize:"s",yoloConfidence:Number($("videoYoloConfidence").value),yoloDevice:"auto"};
}
export function bindEngineSettings(){
 const ids=["conceptEngine","roiPadding","videoYoloSize","videoYoloConfidence","videoYoloDevice"];
 let session=null;
 function paint(){
  const engine=$("conceptEngine").value;
  $("conceptOptions").hidden=!["sam3","hybrid"].includes(engine);
  $("legacyModelOptions").hidden=!["human","selfie","grabcut"].includes(engine);
  $("mobileModel").parentElement.hidden=true;
  $("conceptClassSummary").textContent=semanticEditor.classes.filter(c=>c.id!==0).map(c=>c.name).join(", ");
  window.mouherRefreshAI?.();
  $("engineHint").hidden=true;
  $("engineHint").textContent=engine==="hybrid"?"Requires saved reference keyframes and local SAM / DINO weights.":engine==="yolo"?"Uses YOLO size, device and confidence in Settings.":engine==="sam3"?"Requires local SAM 3 weights.": "Runs the selected lightweight engine.";
 }
 window.mouherSyncEngine=()=>{
  if(session===captureState.session)return;
  session=captureState.session;
  try{const x=JSON.parse(localStorage.getItem("mouherEngine-"+session)||"null");if(x&&engines.includes(x.engine)){for(const [id,key] of ids.map((id,i)=>[id,["engine","roiPadding","yoloSize","yoloConfidence","yoloDevice"][i]]))if(x[key]!=null)$(id).value=x[key];}}catch{}
  paint();
 };
 for(const id of ids)$(id).addEventListener("change",()=>{paint();try{localStorage.setItem("mouherEngine-"+captureState.session,JSON.stringify(engineSettings()));}catch{}});
 const actions=$("segmentationActions");
 for(const id of ["smartStrategy","segmentationScope","smartRun"]){const node=$(id);actions.append(node.tagName==="SELECT"?node.parentElement:node);}
 paint();
}
