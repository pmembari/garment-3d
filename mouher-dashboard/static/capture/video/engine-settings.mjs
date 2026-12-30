import { $,token } from "../configuration.mjs";
import { captureState } from "../state.mjs";
const engines=["human","selfie","grabcut","yolo","sam3","hybrid"];
export function engineSettings(){
 const engine=$("conceptEngine").value;
 if(!engines.includes(engine))throw Error("Select a supported segmentation engine");
 return {engine,labels:$("conceptLabels").value,confidence:Number($("conceptConfidence").value),roiPadding:Number($("roiPadding").value),yoloSize:$("videoYoloSize").value,yoloConfidence:Number($("videoYoloConfidence").value),yoloDevice:$("videoYoloDevice").value};
}
export function bindEngineSettings(){
 const ids=["conceptEngine","conceptLabels","conceptConfidence","roiPadding","videoYoloSize","videoYoloConfidence","videoYoloDevice"];
 let session=null;
 function paint(){
  const engine=$("conceptEngine").value;
  $("conceptOptions").hidden=!["sam3","hybrid"].includes(engine);
  $("legacyModelOptions").hidden=!["human","selfie","grabcut"].includes(engine);
  $("mobileModel").parentElement.hidden=true;
  $("engineHint").textContent=engine==="hybrid"?"Requires saved reference keyframes and local SAM / DINO weights.":engine==="yolo"?"Uses YOLO size, device and confidence in Settings.":engine==="sam3"?"Requires local SAM 3 weights.": "Runs the selected lightweight engine.";
 }
 window.mouherSyncEngine=()=>{
  if(session===captureState.session)return;
  session=captureState.session;
  try{const x=JSON.parse(localStorage.getItem("mouherEngine-"+session)||"null");if(x&&engines.includes(x.engine)){for(const [id,key] of ids.map((id,i)=>[id,["engine","labels","confidence","roiPadding","yoloSize","yoloConfidence","yoloDevice"][i]]))if(x[key]!=null)$(id).value=x[key];}}catch{}
  paint();
 };
 for(const id of ids)$(id).addEventListener("change",()=>{paint();try{localStorage.setItem("mouherEngine-"+captureState.session,JSON.stringify(engineSettings()));}catch{}});
 const actions=$("segmentationActions");
 for(const id of ["smartStrategy","segmentationScope","smartRun"]){const node=$(id);actions.append(node.tagName==="SELECT"?node.parentElement:node);}
 paint();
}
