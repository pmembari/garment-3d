import { requireLocalEngine } from "./models.mjs";
import { engineSettings } from "./engine-settings.mjs";
import { $, steps } from "../configuration.mjs";
import { captureState, semanticEditor } from "../state.mjs";
import { buttons, clearPreview, eco, render, status } from "../capture-ui.mjs";
import { close } from "../camera-lifecycle.mjs";
import { invalidateFrameCache } from "../review.mjs";
import { refinementOptions } from "../refinement.mjs";
import { analyzeEdit } from "../quality.mjs";

let stopRequested = false;
let resumeJob = null;
async function checkpoint(){
  await new Promise(resolve=>setTimeout(resolve,0));
  if(stopRequested)throw new DOMException("Inference stopped","AbortError");
}
let currentSession = null;
const failures = new Map();

export function updateBatchControls() {
  if (currentSession !== captureState.session) {
    currentSession = captureState.session;
    failures.clear();
  }
  const frames = steps.filter(s => s.kind === "photo");
  const saved = frames.filter(s => captureState.records.has(s.id));
  const approved = saved.filter(s => captureState.records.get(s.id).state === "accepted").length;
  const progress = $("videoBatchProgress");
  progress.max = Math.max(1, frames.length);
  progress.value = saved.length + frames.filter(s => !captureState.records.has(s.id) && failures.has(s.id)).length;
  $("videoBatchStatus").textContent = progress.value + " / " + frames.length + " processed · " + approved + " approved · " + (saved.length-approved) + " to review · " + failures.size + " failed";
  const diagnostic=$("videoTimelineDiagnostics");
  if(diagnostic){diagnostic.replaceChildren();for(const s of frames){const record=captureState.records.get(s.id);if(!failures.has(s.id)&&!record?.temporal?.keyframe&&record?.temporal?.changedPixels==null)continue;const line=document.createElement("div");line.textContent=s.title+" — "+(failures.get(s.id)||(record.temporal.keyframe?"Manual reference":record.temporal.changedPixels+" changed pixels; "+(record.temporal.correctionPixels||0)+" correction pixels; "+(record.temporal.references||[]).length+" references"+(record.temporal.uncertainty!=null?"; "+Math.round(record.temporal.uncertainty*100)+"% uncertain; "+record.temporal.references.map(r=>r.step).join(" ↔ "):"")));diagnostic.append(line);}}
  const list = $("videoBatchResults");
  list.replaceChildren();
  for (const s of frames) {
    const record = captureState.records.get(s.id);
    const item = document.createElement("li");
    item.textContent = s.title + " — " + (failures.get(s.id) || (record?.temporal?.keyframe ? "Manual keyframe" : record?.temporal?.stale ? "Stale" : record?.state === "accepted" ? "Approved" : record ? "Needs review" : "Not processed"));
    list.append(item);
  }
}

export function bindBatch(prepareFrame) {
  $("videoBatchStart").onclick = () => {
    let job=resumeJob?.session===captureState.session?resumeJob:null;
    if(!job){try{job=JSON.parse(localStorage.getItem("mouherInference-"+captureState.session)||"null");}catch{}}
    if(job&&!job.ids?.length)job=null;
    return job?processBatch(prepareFrame,0,job.ids,job.force,job.pipeline,job.keys,job.engineConfig):processBatch(prepareFrame);
  };
  $("videoTimelineStop").onclick = () => $("videoBatchStop").click();
  $("videoBatchStop").onclick = () => {
    stopRequested = true;
    $("videoBatchStop").disabled = true;
    $("videoTimelineStop").disabled=true;
    captureState.inferenceStopping=true;
    status("Stop requested — finishing active model call; no new stage will start.");
  };
}

export async function processBatch(prepareFrame, start=0, selected=null, force=false, pipeline="initial", keys=null, engineConfig=null) {
  if (captureState.busy || captureState.rec?.state === "recording" || !captureState.db) return;
  const order=captureState.sourceOrder||steps.map(s=>s.id);
  const frames = steps.slice(start).filter(s => s.kind === "photo" && (!selected||selected.includes(s.id))).sort((a,b)=>order.indexOf(a.id)-order.indexOf(b.id));
  if (!frames.length) return;
  if(captureState.editBlob&&captureState.dirty){if(!["initial","guided"].includes(pipeline)){status("Save guided annotations before adaptation.");return;}if(!window.mouherStoreDraft?.()){status("Cannot preserve current draft; inference cancelled.");return;}}
  if(pipeline==="adaptive"){
    if($("videoLearning").value==="zero"){status("Choose One-shot, Few-shot or Hybrid for adaptation.");return;}
    if(![...captureState.records.values()].some(r=>r.temporal?.keyframe)){status("No corrected keyframes found. Save & Apply a manual correction first.");return;}
  }
  if(pipeline==="interpolate" && frames.some(s=>!captureState.records.has(s.id))){status("Run initial segmentation on missing frames before interpolation.");return;}
  try{engineConfig=engineConfig||engineSettings();}catch(e){status(e.message);return;}
  if(["initial","guided"].includes(pipeline)&&engineConfig.engine==="hybrid"&&(!keys?.length||pipeline!=="guided")){status("SAM + DINO requires guided processing and selected saved references");return;}
  if(["initial","guided"].includes(pipeline)){try{await requireLocalEngine(engineConfig);}catch(e){status(e.message);return;}}
  const options=refinementOptions();
  const mode = $("videoApproval").value;
  captureState.learningReference=steps[captureState.index]?.id;
  captureState.learningKeys=Array.isArray(keys)&&keys.length?keys:null;
  if(pipeline==="interpolate"&&(!Array.isArray(keys)||keys.length<2)){status("Select bounding manual keyframes first.");return;}
  stopRequested = false;
  captureState.inferenceStopping=false;
  const remaining=new Set(frames.map(s=>s.id));
  const activeId=steps[captureState.index]?.id;
  let completed=0,skipped=0;
  failures.clear();
  resumeJob=null;
  const jobKey="mouherInference-"+captureState.session;
  const persistJob=()=>{try{localStorage.setItem(jobKey,JSON.stringify({session:captureState.session,ids:[...remaining],force,pipeline,keys,engineConfig}));}catch{}};
  persistJob();
  captureState.videoBatchRunning = true;
  $("videoTimelineStop").disabled=false;
  captureState.busy = true;
  close();
  buttons();
  updateBatchControls();
  try {
    if (captureState.pending?.attempt) await eco("discard", {session:captureState.session, attempt:captureState.pending.attempt});
    clearPreview();
    for (const s of frames) {
      if (stopRequested) break;
      const existing=captureState.records.get(s.id);
      if(start>0 && pipeline!=="initial" && existing?.temporal?.keyframe) break;
      if(existing?.temporal?.keyframe || (existing && !existing.temporal?.stale && !force)){remaining.delete(s.id);persistJob();skipped++;continue;}
      if(!["initial","guided"].includes(pipeline)&&window.mouherHasDraft?.(s.id)){failures.set(s.id,"Unsaved draft exists — open and save it before adaptation");continue;}
      failures.delete(s.id);
      captureState.index = steps.indexOf(s);
      $("studioStep").value = String(captureState.index);
      status("AI processing " + s.title);
      try {
        const draft=["initial","guided"].includes(pipeline)?window.mouherReadDraft?.(s.id):null;
        if(draft?.draft?.length)throw Error("Finish or cancel the unfinished polygon before inference");
        await prepareFrame(s,{checkpoint,pipeline,draft,refineOptions:options,engineConfig});
        if(["initial","guided"].includes(pipeline))captureState.temporal={...captureState.temporal,segmentationEngine:engineConfig.engine,segmentationSettings:engineConfig};
        if(stopRequested)break;
        await analyzeEdit({autoAccept:false,saveOnly:true});
        const p = captureState.pending;
        if(stopRequested){if(p?.attempt)await eco("discard",{session:captureState.session,attempt:p.attempt});captureState.pending=null;break;}
        if (!p?.attempt) throw Error("No usable analysis artifacts; review raw frame");
        const auto = pipeline!=="refine" && !draft && !existing?.temporal?.keyframe && pipeline !== "interpolate" && mode !== "manual" && p.passed && !p.warnings.length && (captureState.temporal?.confidence ?? 1)>=0.75;
        const result = await eco("accept", {
          session:captureState.session, step:s.id, attempt:p.attempt,
          manualApproved:false, autoApproved:auto, deferReview:!auto,
          temporal:captureState.temporal,
          annotationState:semanticEditor.export(), annotationRevision:captureState.annotationRevision
        });
        captureState.records.set(s.id,result.record);
        if(draft)window.mouherClearDraft?.(s.id);
        completed++;
        invalidateFrameCache();
        captureState.pending = null;
        remaining.delete(s.id);persistJob();
      } catch (e) {
        if(stopRequested)break;
        failures.set(s.id, e.message);
        if(["sam3","hybrid","yolo"].includes(engineConfig.engine)&&completed===0){stopRequested=true;}
        if (captureState.pending?.attempt) {
          await eco("discard", {session:captureState.session, attempt:captureState.pending.attempt}).catch(()=>{});
          captureState.pending=null;
        }
      }
      updateBatchControls();
      await new Promise(resolve => setTimeout(resolve,0));
    }
  } catch(e) { status(e.message); }
  finally {
    if(stopRequested){resumeJob={session:captureState.session,ids:[...remaining],force,pipeline,keys,engineConfig};persistJob();}
    else{try{localStorage.removeItem(jobKey);}catch{}}
    captureState.learningKeys=null;
    captureState.inferenceStopping=false;
    captureState.videoBatchRunning=false;
    $("videoTimelineStop").disabled=true;
    captureState.busy=false;
    const index=steps.findIndex(s=>s.id===activeId);
    if(index>=0) captureState.index=index;
    render(true);
    if(failures.size&&$("videoTimelineDiagnostics"))$("videoTimelineDiagnostics").parentElement.open=true;
    updateBatchControls();
    buttons();
    status((stopRequested?"Paused: ":"Finished: ")+completed+" / "+frames.length+" updated, "+skipped+" skipped, "+failures.size+" failed"+(failures.size?" — "+[...failures.entries()].map(([id,msg])=>id+": "+msg).join("; "):""));
    if(!captureState.records.has(steps[captureState.index]?.id))window.mouherLoadCurrentVideoFrame?.();
  }
}
