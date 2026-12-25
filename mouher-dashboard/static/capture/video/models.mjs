import { $,token } from "../configuration.mjs";
import { status } from "../capture-ui.mjs";
export function bindModelManager(){
  let timer;
  async function refresh(action=null){
    try{
      const options={headers:{"X-Control-Token":token}};
      if(action){options.method="POST";options.headers["Content-Type"]="application/json";options.body=JSON.stringify(action);}
      const r=await fetch("/api/capture/models",options),d=await r.json();
      if(!r.ok)throw Error(d.error);
      const root=$("videoModelsList");root.replaceChildren();
      for(const model of d.models){
        const row=document.createElement("div"),p=document.createElement("p");
        p.textContent=model.id+" — "+(model.installed?"weights present":"not downloaded")+(model.missingDependencies.length?" · missing Python packages: "+model.missingDependencies.join(", "):"")+(model.job.state?" · "+model.job.state+" · "+Math.round((model.job.bytes||0)/1048576)+" MiB":"")+(model.job.error?" · "+model.job.error:"");
        row.append(p);
        const b=document.createElement("button");b.type="button";
        const active=model.job.state==="downloading";b.textContent=active?"Stop download":"Download pretrained weights";
        b.onclick=()=>{if(active)refresh({model:model.id,action:"stop"});else if(confirm("Download upstream model weights? Confirm you have reviewed the model license."))refresh({model:model.id,action:"download",licenseAccepted:true});};
        row.append(b);root.append(row);
      }
      clearTimeout(timer);
      if(d.models.some(m=>m.job.state==="downloading"))timer=setTimeout(refresh,1000);
    }catch(e){status("Model manager: "+e.message);}
  }
  $("videoModelsRefresh").onclick=()=>refresh();
  $("videoModelManager").ontoggle=()=>{if($("videoModelManager").open)refresh();};
}
