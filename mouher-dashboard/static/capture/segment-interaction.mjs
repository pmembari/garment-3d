import { $,steps } from "./configuration.mjs";
import { captureState,semanticEditor } from "./state.mjs";
import { invalidate,requestRender } from "./editor-controls.mjs";
import { getBaseLabels } from "./renderer.mjs";
import { status } from "./capture-ui.mjs";

export const selectedIds=new Set();
let clipboard=null,selectionFrame=null;
const clone=x=>JSON.parse(JSON.stringify(x));
function sync(){const frame=captureState.session+":"+steps[captureState.index]?.id;if(frame!==selectionFrame){selectedIds.clear();selectionFrame=frame;}}
export function clearSelection(){selectedIds.clear();semanticEditor.select(null);captureState.aiSelection=null;}
export function selectAllAnnotations(){sync();captureState.aiSelection=null;for(const a of semanticEditor.annotations)selectedIds.add(a.id);semanticEditor.select(semanticEditor.annotations.at(-1)?.id);}
export function beginMove(id,p,multi){
 sync();captureState.aiSelection=null;
 if(multi){if(selectedIds.has(id)){selectedIds.delete(id);semanticEditor.select([...selectedIds].at(-1));return null;}selectedIds.add(id);}
 else if(!selectedIds.has(id)){selectedIds.clear();selectedIds.add(id);}
 semanticEditor.select(id);
 return {kind:"move",start:p,original:[...selectedIds].map(id=>semanticEditor.getAnnotation(id)).filter(Boolean).map(a=>({id:a.id,points:clone(a.points)})),moved:false};
}
export function moveSelection(g,p){
 const all=g.original.flatMap(a=>a.points);if(!all.length)return;
 const dx=Math.max(-Math.min(...all.map(p=>p[0])),Math.min(1-Math.max(...all.map(p=>p[0])),p[0]-g.start[0]));
 const dy=Math.max(-Math.min(...all.map(p=>p[1])),Math.min(1-Math.max(...all.map(p=>p[1])),p[1]-g.start[1]));
 if(!g.moved){if(Math.abs(dx)+Math.abs(dy)<.001)return;semanticEditor.checkpoint();g.moved=true;}
 for(const a of g.original)semanticEditor.updatePoints(a.id,a.points.map(([x,y])=>[x+dx,y+dy]),{record:false});
 invalidate(false);
}
export function cancelMove(g){if(g.moved){semanticEditor.undo();invalidate(false);}}
export function copyAnnotations(){
 sync();const state=semanticEditor.export(),ids=selectedIds.size?selectedIds:new Set([semanticEditor.selectedAnnotationId]);
 const annotations=state.annotations.filter(a=>ids.has(a.id));
 if(!annotations.length){status("Select annotations to copy first");return;}
 clipboard=clone({...state,annotations});status(annotations.length+" annotations copied");
}
export function pasteAnnotations(){
 if(!clipboard){status("No copied annotations");return;}
 sync();const old=semanticEditor.export(),classes=clone(old.classes),objects=clone(old.objects),annotations=clone(old.annotations),mapping=new Map([[0,0]]),objMap=new Map();
 try{
 for(const c of clipboard.classes.filter(c=>clipboard.annotations.some(a=>a.classId===c.id)||clipboard.objects.some(o=>o.classId===c.id&&clipboard.annotations.some(a=>a.objectId===o.id)))){
   if(c.id===0)continue;
   let match=classes.find(x=>x.builtin&&c.builtin&&x.id===c.id)||classes.find(x=>x.name.toLowerCase()===c.name.toLowerCase());
   if(!match){const id=Array.from({length:254},(_,i)=>i+1).find(i=>!classes.some(x=>x.id===i));if(id===undefined)throw Error("Class limit reached");match={...c,id};classes.push(match);}
   mapping.set(c.id,match.id);
 }
 for(const o of clipboard.objects.filter(o=>clipboard.annotations.some(a=>a.objectId===o.id))){
   const classId=o.classId==null?null:mapping.get(o.classId);
   let match=objects.find(x=>x.id===o.id&&x.name===o.name&&x.classId===classId);
   if(!match){match={...o,id:"obj-"+crypto.randomUUID(),classId};objects.push(match);}
   objMap.set(o.id,match.id);
 }
 const added=clipboard.annotations.map(a=>({...a,id:"ann-"+crypto.randomUUID(),classId:mapping.get(a.classId),objectId:objMap.get(a.objectId)||null}));
 const next={...old,classes,objects,annotations:[...annotations,...added]};
 // Validate in an isolated engine before modifying the live editor.
 const trial=new window.SemanticAnnotationEngine();trial.importState(next);
 semanticEditor.checkpoint();semanticEditor.classes=trial.classes;semanticEditor.objects=trial.objects;semanticEditor.annotations=trial.annotations;
 selectedIds.clear();for(const a of added)selectedIds.add(a.id);semanticEditor.select(added.at(-1).id);captureState.aiSelection=null;invalidate(true);status(added.length+" annotations pasted — drag to adjust");
 }catch(e){status(e.message);}
}
// Select a connected component of the composed semantic mask at preview resolution.
export function selectAI(p){
 const im=$("studioPhoto"),w=im.naturalWidth,h=im.naturalHeight;if(!w||!h)return;
 const scale=Math.min(1,768/Math.max(w,h)),width=Math.max(1,Math.round(w*scale)),height=Math.max(1,Math.round(h*scale));
 const labels=semanticEditor.compose({width,height,baseLabels:getBaseLabels(width,height)}).labels;
 const start=Math.min(height-1,Math.floor(p[1]*height))*width+Math.min(width-1,Math.floor(p[0]*width)),id=labels[start];if(!id)return;
 const seen=new Uint8Array(labels.length),queue=new Int32Array(labels.length);let head=0,tail=1;queue[0]=start;seen[start]=1;
 const add=i=>{if(!seen[i]&&labels[i]===id){seen[i]=1;queue[tail++]=i;}};
 while(head<tail){const i=queue[head++],x=i%width,y=Math.floor(i/width);if(x)add(i-1);if(x+1<width)add(i+1);if(y)add(i-width);if(y+1<height)add(i+width);}
 // Exact row runs at preview resolution; preserve holes and disconnected neighbours.
 const runs=[];let minX=width,minY=height,maxX=0,maxY=0;
 for(let y=0;y<height;y++)for(let x=0;x<width;){if(!seen[y*width+x]){x++;continue;}const a=x;while(x<width&&seen[y*width+x])x++;runs.push([a,y,x]);minX=Math.min(minX,a);minY=Math.min(minY,y);maxX=Math.max(maxX,x);maxY=Math.max(maxY,y+1);}
 captureState.aiSelection={id,width,height,runs,bounds:[minX/width,minY/height,maxX/width,maxY/height]};
 status("AI segment selected: "+(semanticEditor.getClass(id)?.name||id)+" — Delete removes selected component; brush edits refine it");
}
export function drawAISelection(make){
 const s=captureState.aiSelection;if(!s)return;
 const [x,y,r,b]=s.bounds;make("rect",{x:x*1000,y:y*1000,width:(r-x)*1000,height:(b-y)*1000,fill:"none",stroke:"#fff","stroke-dasharray":"5 4","vector-effect":"non-scaling-stroke"});
}
export function deleteAI(){
 const s=captureState.aiSelection;if(!s)return false;
 // Merge identical horizontal runs vertically to reduce annotation count.
 const rects=[],active=new Map();
 for(const [a,y,b] of s.runs){const key=a+":"+b,prev=active.get(key);if(prev&&prev[3]===y)prev[3]=y+1;else{const r=[a,y,b,y+1];rects.push(r);active.set(key,r);}}
 const trial=new window.SemanticAnnotationEngine();trial.importState(semanticEditor.export());
 try{for(const [a,y,b,z] of rects)trial.addPolygon([[a/s.width,y/s.height],[b/s.width,y/s.height],[b/s.width,z/s.height],[a/s.width,z/s.height]],{classId:0,operation:"exclude",record:false});
 semanticEditor.checkpoint();semanticEditor.annotations=trial.annotations;clearSelection();invalidate(true);status("AI component removed as manual corrections");
 }catch(e){status("Component too complex for polygon limit — use eraser: "+e.message);}
 return true;
}
