import { $,token,steps } from "../configuration.mjs";
import { captureState,semanticEditor } from "../state.mjs";
import { status } from "../capture-ui.mjs";
export async function localAI(){
 const r=await fetch("/api/capture/local-ai",{headers:{"X-Control-Token":token}});
 const d=await r.json();if(!r.ok)throw Error(d.error||"Runtime unavailable");return d;
}
export function readiness(d,engine){
 if(!["sam3","hybrid","yolo"].includes(engine))return {ready:true,installed:true,message:"Local lightweight engine"};
 const p=d.dependencies,w=d.weights,v=d.verified;
 if(["installing","restart-required"].includes(d.job.state))return {ready:false,installed:false,message:d.job.state==="installing"?"Installing model runtime":"Restart dashboard after installation"};
 const installed=!!(p.torch&&(engine==="yolo"?p.ultralytics&&w.yolo:p.transformers&&p.bitsandbytes&&p.accelerate&&w.sam3&&(engine!=="hybrid"||w.dino)));
 const ready=installed&&!!(engine==="yolo"?v.yolo:v.sam3&&(engine!=="hybrid"||v.dino));
 return {ready,installed,message:ready?"Verified inference — ready":installed?"Installed — verify on current frame":"Runtime or pretrained weights missing"};
}
export async function requireLocalEngine(config){
 if(!["sam3","hybrid","yolo"].includes(config.engine))return;
 const d=await localAI(),p=d.dependencies,w=d.weights;
 if(d.job.state==="installing"||d.job.state==="restart-required")throw Error("Complete AI setup and restart dashboard first");
 if(!p.torch)throw Error("PyTorch missing — Install AI models in Settings");
 if(config.engine==="yolo"&&(!p.ultralytics||!w.yolo))throw Error("YOLO Small runtime or weights missing");
 if(config.engine!=="yolo"&&(!p.transformers||!p.bitsandbytes||!p.accelerate||!w.sam3))throw Error("SAM 3 runtime or weights missing");
 if(config.engine==="hybrid"&&!w.dino)throw Error("DINOv3 weights missing");
 if(!readiness(d,config.engine).ready)throw Error("Verify the selected model on the current frame before processing");
}
export function bindModelManager(){
 let timer,verifying=false,latest=null;
 const inline=$("inlineAIStatus"),installButton=$("inlineAIInstall"),verifyButton=$("inlineAIVerify");
 function paintInline(d){
  const engine=$("conceptEngine").value,heavy=["sam3","hybrid","yolo"].includes(engine),r=readiness(d,engine);
  inline.textContent=r.message+(heavy?" · "+d.hardware.name+" · "+d.hardware.freeMiB+" MiB free VRAM":"");
  installButton.hidden=!heavy||r.installed||d.job.state==="restart-required";installButton.disabled=d.job.state==="installing"||captureState.busy||verifying;
  verifyButton.hidden=!heavy||!r.installed;verifyButton.disabled=captureState.busy||verifying;
  $("smartRun").disabled=captureState.busy||verifying||(!r.ready&&["initial","guided"].includes($("smartStrategy").value));
  $("inlineAIProgress").textContent=d.job.state?(d.job.stage||"")+" "+(d.job.error||""):"";
 }
 window.mouherRefreshAI=()=>{if(latest)paintInline(latest);};
 $("smartStrategy").addEventListener("change",()=>window.mouherRefreshAI());
 $("conceptEngine").addEventListener("change",()=>window.mouherRefreshAI());
 verifyButton.onclick=async()=>{
  const step=steps[captureState.index],engine=$("conceptEngine").value;if(captureState.busy||verifying)return;if(step?.kind!=="photo"){status("Open a video frame before verifying");return;}
  verifying=true;if(latest)paintInline(latest);$("inlineAIProgress").textContent="Running real inference without saving annotations…";
  try{const classes=semanticEditor.classes.filter(c=>c.id!==0).map(c=>({id:c.id,name:c.name}));const r=await fetch("/api/capture/local-ai/verify",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({session:captureState.session,step:step.id,engine,classes})});const d=await r.json();if(!r.ok)throw Error(d.error);$("videoEngineStatus").textContent="Verified: "+d.seconds.toFixed(2)+"s · "+d.device+" · "+d.detected+" detections/features";}catch(e){$("videoEngineStatus").textContent=e.message;status(e.message);}finally{verifying=false;refresh();}
 };
 async function refresh(install=false){
  try{
   let d;
   if(install){
    const r=await fetch("/api/capture/local-ai",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({licenseAccepted:true})});d=await r.json();if(!r.ok)throw Error(d.error);
   }else d=await localAI();
   latest=d;paintInline(d);
   const root=$("videoModelsList");root.replaceChildren();
   const add=text=>{const p=document.createElement("p");p.textContent=text;root.append(p);};
   add(d.hardware.name+" · "+d.hardware.freeMiB+" MiB free VRAM · "+d.freeGiB+" GiB free disk");
   for(const [key,name] of [["sam3","SAM 3 INT8"],["dino","DINOv3 Small"],["yolo","YOLO11s"]]){
    const v=d.verified[key];add(name+" — "+(v?"Inference tested: "+v.seconds+"s · "+v.device+" · "+v.detected+" detections":d.weights[key]?"Weights present; inference not verified":"Weights missing"));
   }
   add("Missing dependencies: "+(Object.entries(d.dependencies).filter(([,v])=>!v).map(([k])=>k).join(", ")||"none"));
   if(d.job.state)add(d.job.state+" · "+(d.job.stage||"")+" "+(d.job.error||""));
   $("videoModelsInstall").disabled=d.job.state==="installing";
   clearTimeout(timer);timer=setTimeout(()=>refresh(),d.job.state==="installing"?1500:5000);
  }catch(e){inline.textContent="Runtime status unavailable: "+e.message;$("smartRun").disabled=["sam3","hybrid","yolo"].includes($("conceptEngine").value);clearTimeout(timer);timer=setTimeout(()=>refresh(),5000);}
 }
 $("videoModelsInstall").onclick=()=>{if(confirm("Install local AI packages and pretrained weights? Review SAM/DINO and YOLO licenses first. Gated downloads need your Hugging Face login. No dataset files are modified."))refresh(true);};
 installButton.onclick=()=>$("videoModelsInstall").click();
 $("videoModelsRefresh").onclick=()=>refresh();
 refresh();
 $("videoModelManager").ontoggle=()=>{if($("videoModelManager").open)refresh();};
}
