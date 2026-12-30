import { $ } from "../configuration.mjs";
export function bindWorkspaceMenus(shell){
 const bar=shell.querySelector(".annotation-views");
 function menu(name,items){
  const wrapper=document.createElement("details");wrapper.className="workspace-menu";
  const summary=document.createElement("summary");summary.textContent=name;wrapper.append(summary);
  const panel=document.createElement("div");panel.className="workspace-menu-panel";
  for(const node of items.filter(Boolean)){panel.append(node);node.addEventListener("click",()=>{wrapper.open=false;});}
  wrapper.append(panel);bar.prepend(wrapper);
  wrapper.addEventListener("toggle",()=>{if(wrapper.open)for(const other of bar.querySelectorAll(".workspace-menu"))if(other!==wrapper)other.open=false;});
 }
 menu("View",[...bar.querySelectorAll("[data-annotation-view]"),$("annotationFit"),$("unifiedTimeline")]);
 menu("Edit",[$("unifiedDiscard")]);
 menu("File",["unifiedNew","unifiedProjects","unifiedImport","unifiedCamera","unifiedClose"].map($));
 document.addEventListener("pointerdown",e=>{for(const menu of bar.querySelectorAll(".workspace-menu[open]"))if(!menu.contains(e.target))menu.open=false;});
 document.addEventListener("keydown",e=>{if(e.key==="Escape")for(const menu of bar.querySelectorAll(".workspace-menu[open]"))menu.open=false;});
 const inspector=shell.querySelector(".annotation-inspector");
 const tabs=document.createElement("div");tabs.className="workspace-tabs";tabs.setAttribute("role","group");tabs.setAttribute("aria-label","Inspector sections");
 const groups={Objects:["Object Instances","Annotation Layers"],Labels:["Classes","AI Segmentation Classes"],AI:["AI Segmentation","Mask Refinement","Appearance regions"],Project:["Image verification","Project diagnostics","Light & luminance","Extract foreground + crops","Quality assurance details"]};
 const panels=[...inspector.querySelectorAll(":scope > details, :scope > section > details")];
 const entries=Object.entries(groups);
 const show=name=>{for(const p of panels){const title=p.querySelector("summary")?.textContent.trim();const group=entries.find(([,titles])=>titles.includes(title));if(group)p.classList.toggle("workspace-tab-hidden",group[0]!==name);}
 for(const b of tabs.children)b.setAttribute("aria-pressed",String(b.textContent===name));};
 for(const [name] of entries){const b=document.createElement("button");b.type="button";b.textContent=name;b.onclick=()=>show(name);tabs.append(b);}
 inspector.prepend(tabs);show("Labels");
 for(const [id,tab] of [["unifiedProjects","Project"],["unifiedSettings","AI"],["videoRefineSettings","AI"]])$(id)?.addEventListener("click",()=>show(tab));
}
