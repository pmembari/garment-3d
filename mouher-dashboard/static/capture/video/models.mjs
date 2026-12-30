import { $,token } from "../configuration.mjs";
import { captureState } from "../state.mjs";
import { status } from "../capture-ui.mjs";
export async function localAI(){
 const r=await fetch("/api/capture/local-ai",{headers:{"X-Control-Token":token}});
 const d=await r.json();if(!r.ok)throw Error(d.error||"Runtime unavailable");return d;
}
export async function requireLocalEngine(config){
 if(!["sam3","hybrid","yolo"].includes(config.engine))return;
 const d=await localAI(),p=d.dependencies,w=d.weights;
 if(d.job.state==="installing"||d.job.state==="restart-required")throw Error("Complete AI setup and restart dashboard first");
 if(!p.torch)throw Error("PyTorch missing — Install AI models in Settings");
 if(config.engine==="yolo"&&(!p.ultralytics||!w.yolo))throw Error("YOLO Small runtime or weights missing");
 if(config.engine!=="yolo"&&(!p.transformers||!p.bitsandbytes||!p.accelerate||!w.sam3))throw Error("SAM 3 runtime or weights missing");
 if(config.engine==="hybrid"&&!w.dino)throw Error("DINOv3 weights missing");
}
export function bindModelManager(){
 let timer;
 async function refresh(install=false){
  try{
   let d;
   if(install){
    const r=await fetch("/api/capture/local-ai",{method:"POST",headers:{"Content-Type":"application/json","X-Control-Token":token},body:JSON.stringify({licenseAccepted:true})});d=await r.json();if(!r.ok)throw Error(d.error);
   }else d=await localAI();
   const root=$("videoModelsList");root.replaceChildren();
   const add=text=>{const p=document.createElement("p");p.textContent=text;root.append(p);};
   add(d.hardware.name+" · "+d.hardware.freeMiB+" MiB free VRAM · "+d.freeGiB+" GiB free disk");
   for(const [key,name] of [["sam3","SAM 3 INT8"],["dino","DINOv3 Small"],["yolo","YOLO11s"]]){
    const v=d.verified[key];add(name+" — "+(v?"Inference tested: "+v.seconds+"s · "+v.device+" · "+v.detected+" detections":d.weights[key]?"Weights present; inference not verified":"Weights missing"));
   }
   add("Missing dependencies: "+(Object.entries(d.dependencies).filter(([,v])=>!v).map(([k])=>k).join(", ")||"none"));
   if(d.job.state)add(d.job.state+" · "+(d.job.stage||"")+" "+(d.job.error||""));
   $("videoModelsInstall").disabled=d.job.state==="installing";
   clearTimeout(timer);if(d.job.state==="installing")timer=setTimeout(()=>refresh(),1500);
  }catch(e){status(e.message);}
 }
 $("videoModelsInstall").onclick=()=>{if(confirm("Install local AI packages and pretrained weights? Review SAM/DINO and YOLO licenses first. Gated downloads need your Hugging Face login. No dataset files are modified."))refresh(true);};
 $("videoModelsRefresh").onclick=()=>refresh();
 $("videoModelManager").ontoggle=()=>{if($("videoModelManager").open)refresh();};
}
