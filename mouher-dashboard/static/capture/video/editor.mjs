import { $ } from "../configuration.mjs";
import { captureState } from "../state.mjs";
import { buttons } from "../capture-ui.mjs";

let clip, filename, url, segments=[], undo=[], redo=[], apply;
const el = id => $(id);
const player = () => el("editVideoPreview");
const fields = ["editX","editY","editW","editH","editRotation","editFlipH","editFlipV"];
function snapshot() {
  return {segments:segments.map(s=>s.slice()),crop:["editX","editY","editW","editH"].map(id=>Number(el(id).value)),
    rotation:Number(el("editRotation").value),flipH:el("editFlipH").checked,flipV:el("editFlipV").checked};
}
let last;
function checkpoint() { if(last)undo.push(last); redo=[]; last=snapshot(); refresh(); }
function restore(p) {
  segments=p.segments.map(s=>s.slice());
  fields.slice(0,4).forEach((id,i)=>el(id).value=p.crop[i]);
  el("editRotation").value=p.rotation;el("editFlipH").checked=p.flipH;el("editFlipV").checked=p.flipV;
  last=snapshot();refresh();
}
function refresh() {
  const select=el("editSegments"), index=select.selectedIndex;
  select.replaceChildren();
  segments.forEach((s,i)=>{const o=document.createElement("option");o.textContent=(i+1)+": "+s[0].toFixed(2)+" – "+s[1].toFixed(2)+" s";select.append(o);});
  select.selectedIndex=Math.max(0,Math.min(index,segments.length-1));
  el("editUndo").disabled=!undo.length;el("editRedo").disabled=!redo.length;
  draw();
}
function validCrop(p) {
  const [x,y,w,h]=p.crop, v=player();
  return p.crop.every(n=>Number.isInteger(n)&&n%2===0)&&x>=0&&y>=0&&w>=2&&h>=2&&x+w<=v.videoWidth&&y+h<=v.videoHeight;
}
function draw() {
  const v=player(),p=snapshot(),c=el("editCropPreview");
  el("editVideoClock").textContent=v.currentTime.toFixed(2)+" / "+(Number.isFinite(v.duration)?v.duration.toFixed(2):"…")+" s";
  el("editVideoTime").value=v.currentTime;
  if(v.readyState<2||!validCrop(p))return;
  const [x,y,w,h]=p.crop,swap=p.rotation%180!==0;
  c.width=swap?h:w;c.height=swap?w:h;
  const g=c.getContext("2d");g.translate(c.width/2,c.height/2);g.rotate(p.rotation*Math.PI/180);
  g.scale(p.flipH?-1:1,p.flipV?-1:1);g.drawImage(v,x,y,w,h,-w/2,-h/2,w,h);
}
function closeDialog() { player().pause();el("videoEditor").hidden=true;window.mouherUnifiedMedia?.(); }
export function releaseClip() {
  closeDialog();player().removeAttribute("src");player().load();
  if(url)URL.revokeObjectURL(url);url=null;clip=null;captureState.videoEditorOpen=false;
  segments=[];undo=[];redo=[];last=null;filename=null;
  el("videoReopenEditor").hidden=true;buttons();
}
export function openEditor(blob,name) {
  if(url)URL.revokeObjectURL(url);
  clip=blob;filename=name;url=URL.createObjectURL(blob);segments=[];undo=[];redo=[];last=null;
  captureState.videoEditorOpen=true;el("videoReopenEditor").hidden=false;
  player().src=url;el("editVideoStatus").textContent="Loading video metadata…";
  el("editApply").disabled=true;
  (el("videoEditor").hidden=false,window.mouherUnifiedMedia?.());buttons();
}
export function bindEditor(handler) {
  apply=handler;const v=player();
  v.onloadedmetadata=()=>{
    if(!Number.isFinite(v.duration)){v.currentTime=1e10;return;}
    segments=[[0,v.duration]];el("editVideoTime").max=v.duration;
    el("editX").value=0;el("editY").value=0;el("editW").value=v.videoWidth;el("editH").value=v.videoHeight;
    el("editRotation").value=0;el("editFlipH").checked=false;el("editFlipV").checked=false;
    v.currentTime=0;last=snapshot();refresh();el("editApply").disabled=false;
    el("editVideoStatus").textContent=v.videoWidth+" × "+v.videoHeight;
  };
  v.ondurationchange=()=>{if(!segments.length&&Number.isFinite(v.duration)&&v.duration>0&&v.videoWidth)v.onloadedmetadata();};
  v.ontimeupdate=draw;v.onseeked=draw;v.onloadeddata=draw;
  el("editVideoTime").oninput=()=>{v.currentTime=Number(el("editVideoTime").value);};
  el("editSegments").onchange=()=>{const s=segments[el("editSegments").selectedIndex];if(s)v.currentTime=s[0];};
  fields.forEach(id=>el(id).onchange=checkpoint);
  function alter(fn) {
    const i=el("editSegments").selectedIndex,s=segments[i];if(!s)return;
    if(fn(i,s,v.currentTime))checkpoint();
  }
  el("editSetIn").onclick=()=>alter((i,s,t)=>{if(t<s[0]||t>=s[1])return false;s[0]=t;return true;});
  el("editSetOut").onclick=()=>alter((i,s,t)=>{if(t<=s[0]||t>s[1])return false;s[1]=t;return true;});
  el("editSplit").onclick=()=>alter((i,s,t)=>{if(t<=s[0]||t>=s[1])return false;segments.splice(i,1,[s[0],t],[t,s[1]]);return true;});
  el("editDelete").onclick=()=>alter(i=>{if(segments.length<=1)return false;segments.splice(i,1);return true;});
  el("editUndo").onclick=()=>{if(undo.length){redo.push(snapshot());restore(undo.pop());}};
  el("editRedo").onclick=()=>{if(redo.length){undo.push(snapshot());restore(redo.pop());}};
  el("editCancel").onclick=closeDialog;
  el("videoReopenEditor").onclick=()=>{if(clip&&!captureState.busy)(el("videoEditor").hidden=false,window.mouherUnifiedMedia?.());};
  el("videoEditor").oncancel=()=>v.pause();
  el("editDownload").onclick=()=>{const a=document.createElement("a");a.href=url;a.download=filename;a.click();};
  async function submit(project) {
    const b=clip,n=filename;if(!b)return;
    closeDialog();captureState.videoEditorOpen=false;
    const ok=await apply(b,n,project);
    if(ok)releaseClip();
    else {captureState.videoEditorOpen=true;el("videoEditor").hidden=false;window.mouherUnifiedMedia?.();buttons();}
  }
  el("editSkip").onclick=()=>submit(null);
  el("editApply").onclick=()=>{
    const p=snapshot();
    if(!validCrop(p)||!segments.length){el("editVideoStatus").textContent="Enter a valid even-pixel crop and keep at least one segment.";return;}
    submit(p);
  };
}
