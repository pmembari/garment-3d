import { $, configKey, format, steps, token, video } from "../configuration.mjs";
import { captureState } from "../state.mjs";
import { buttons, cameraReady, clearPreview, eco, render, showPreview, status } from "../capture-ui.mjs";
import { close } from "../camera-lifecycle.mjs";
import { resetLightState } from "../lighting.mjs";
import { drawPolygons } from "../overlay.mjs";
import { runMobile } from "../segmentation.mjs";
import { analyzeEdit } from "../quality.mjs";
import { ensureAutomaticBase } from "../automatic-base.mjs";
import { getBaseLabels } from "../renderer.mjs";
import { decodeLabelMask } from "../automatic-base.mjs";
import { baseChanged } from "../editor-state.mjs";
import { semanticEditor } from "../state.mjs";
import { bindModelManager } from "./models.mjs";
import { learnFromKeyframes } from "./fewshot.mjs";
import { bindEngineSettings } from "./engine-settings.mjs";
import { runConcepts } from "./concepts.mjs";
import { fuseYolo } from "./yolo.mjs";
import { bindTimeline } from "./timeline.mjs";
import { trackFromPrevious } from "./temporal.mjs";
import { refineFrame,refinementOptions } from "../refinement.mjs";
import { restoreSavedFrame } from "../restore-frame.mjs";
import { mergeManualAnnotations } from "./manual-preservation.mjs";
import { bindDrafts } from "./drafts.mjs";
import { bindUnified } from "./unified.mjs";
import { bindEditor, openEditor } from "./editor.mjs";
import { recordingBitrate, videoCameraError } from "./resolution.mjs";
import { recordingIndicator } from "./recording-indicator.mjs";
import { bindBatch, processBatch, updateBatchControls } from "./batch.mjs";

const placeholder = {id:"video_capture", kind:"video", group:"static_subject", title:"Record or import video", tip:"Record a rigid subject, then review sampled frames.", optional:true};

async function post(endpoint, data, multipart=false) {
  const headers = {"X-Control-Token":token};
  if (!multipart) headers["Content-Type"]="application/json";
  const response = await fetch("/api/capture/video/"+endpoint, {method:"POST",headers,body:multipart?data:JSON.stringify(data)});
  if (!response.ok) throw Error((await response.json()).error || "Video request failed");
  return response;
}

function samplingValue() {
  const mode=$("videoSampleFps").value;
  if(mode==="native")return mode;
  if(["stride","target","interval"].includes(mode)){
    const n=Number($("videoSamplingParameter").value);
    if(!Number.isFinite(n)||n<=0||(mode!=="interval"&&!Number.isInteger(n))||(mode==="target"&&n>999)||(mode==="stride"&&n>100000)||(mode==="interval"&&(n<1/240||n>3600)))throw Error("Invalid sampling parameter");
    return mode+":"+n;
  }
  const value = Number($("videoSampleFps").value === "custom" ? $("videoCustomFps").value : $("videoSampleFps").value);
  if (!Number.isFinite(value) || value < 0.1 || value > 240) throw Error("Sampling FPS must be between 0.1 and 240.");
  return value;
}

function updateSamplingEstimate(){
  const m=captureState.videoManifest;
  const out=$("videoSamplingEstimate");
  if(!m?.decodedFrames){out.textContent="Source rate and frame count detected during decoding.";return;}
  try{const spec=samplingValue(),[mode,p]=String(spec).split(":"),duration=m.durationSeconds||m.decodedFrames/m.sourceFps;
    const n=mode==="native"?m.decodedFrames:mode==="stride"?Math.ceil(m.decodedFrames/Number(p)):mode==="target"?Math.min(m.decodedFrames,Number(p)):Math.min(m.decodedFrames,Math.ceil(duration*(mode==="interval"?1/Number(p):Number(spec))));
    out.textContent=m.sourceFps.toFixed(2)+" source FPS · "+m.decodedFrames+" source frames · approx. "+n+" sampled"+(n>999?" — exceeds 999 frame limit":"");
  }catch(e){out.textContent=e.message;}
}
function applyManifest(manifest) {
  if (manifest.frames.length) {
    const value = String(manifest.requestedSamplingFps ?? manifest.effectiveSamplingFps);
    const select = $("videoSampleFps");
    select.value = [...select.options].some(o => o.value === value) ? value : "custom";
    $("videoCustomFps").value = value;
    const spec=manifest.samplingSpec;
    if(typeof spec==="string"){const [mode,n]=spec.split(":");select.value=mode;if(n)$("videoSamplingParameter").value=n;}
    $("videoCustomWrap").hidden = select.value !== "custom";
    $("videoSamplingParameterWrap").hidden=!["stride","target","interval"].includes(select.value);
  }
  captureState.sourceOrder=manifest.frames.slice().sort((a,b)=>a.sourceIndex-b.sourceIndex).map(f=>f.step);
  captureState.videoManifest=manifest;
  updateSamplingEstimate();
  const active=(manifest.timelineOrder||captureState.sourceOrder).map(id=>manifest.frames.find(f=>f.step===id)).filter(Boolean);
  steps.splice(0,steps.length,...(active.length ? active.map((f,i)=>({
    id:f.step, kind:"photo", group:"static_subject", title:"Frame "+(i+1)+" · "+f.timestamp.toFixed(3)+" s",
    tip:"Review foreground classes and approve only useful frames. Geometry is not verified.", optional:true
  })) : [placeholder]));
  const select=$("studioStep");
  select.replaceChildren();
  steps.forEach((s,i)=>{const option=document.createElement("option");option.value=i;option.textContent=s.title;select.append(option);});
  captureState.index=0;
  updateBatchControls();
  $("videoStatus").textContent=manifest.frames.length ? manifest.frames.length+" raw frames · "+(manifest.width && manifest.height ? manifest.width+"×"+manifest.height : "legacy resolution not verified")+" · source "+manifest.sourceFps.toFixed(2)+" FPS · requested sampling "+(manifest.requestedSamplingFps ?? manifest.effectiveSamplingFps)+" FPS · target "+manifest.effectiveSamplingFps.toFixed(2)+" FPS" : "Choose FPS and open camera, or import a video.";
}

async function ingest(blob,name, project=null) {
  let sampling;
  try { sampling = samplingValue(); } catch(e) { $("videoStatus").textContent=e.message; return; }
  const data=new FormData();
  data.append("session",captureState.session);
  data.append("sampling",String(sampling));
  data.append("video",blob,name);
  if(project) data.append("project",JSON.stringify(project));
  captureState.busy=true; buttons();
  $("videoWorking").hidden=false;
  $("videoStatus").textContent="Saving original and extracting raw frames…";
  let extracted=false;
  try {
    const response=await post(project?"edit-upload":"upload",data,true);
    applyManifest(await response.json());
    extracted=true;
    render();
  } catch(e) { $("videoStatus").textContent=e.message;status(e.message); }
  finally { $("videoWorking").hidden=true;captureState.busy=false;buttons(); }
  if(extracted){window.mouherUnifiedMedia?.();if(!captureState.records.has(steps[captureState.index].id))await loadFrame();}
  if(extracted && $("videoAutoBatch").checked) await processBatch(prepareFrame);
  return extracted;
}

async function loadFrame() {
  const s=steps[captureState.index];
  if(captureState.busy || s.kind!=="photo")return;
  if(captureState.dirty && !confirm("Discard unsaved edits and load the original raw frame?"))return;
  captureState.busy=true;buttons();
  try {
    if(captureState.pending?.attempt)await eco("discard",{session:captureState.session,attempt:captureState.pending.attempt});
    close();
    await prepareFrame(s, {rawOnly:true});
    window.mouherRestoreDraft?.(s.id);
    status("Raw frame ready. Draw annotations or explicitly run segmentation.");
  }catch(e){status(e.message);}
  finally{captureState.busy=false;buttons();}
}

async function prepareFrame(s, {rawOnly=false, checkpoint=async()=>{}, pipeline="initial",draft=null,refineOptions=null,engineConfig=null}={}) {
    const existing=captureState.records.get(s.id);
    const savedManual=!rawOnly&&["initial","guided"].includes(pipeline)&&existing?await eco("review",{session:captureState.session,step:s.id}):null;
    if(savedManual&&!savedManual.annotationState&&!draft?.state)throw Error("Saved manual annotations unavailable; previous record preserved");
    const manualState=draft?.state||savedManual?.annotationState;
    clearPreview(!!captureState.editBlob);
    captureState.temporal=null;
    captureState.box=null;
    const response=await post("frame",{session:captureState.session,step:s.id});
    const blob=await response.blob();
    showPreview(blob);captureState.editBlob=blob;resetLightState(blob);
    captureState.editZoom=null;captureState.capturedPose=null;
    $( "studioPolygonEditor").hidden=false;
    await $("studioPhoto").decode();
    if(pipeline==="refine"){const saved=await eco("review",{session:captureState.session,step:s.id});if(!saved.annotationState||!saved.baseMask)throw Error("Run initial segmentation first");if(!await restoreSavedFrame(saved))throw Error("Cannot restore saved annotations");refineFrame({quiet:true,options:refineOptions});return;}
    if(rawOnly){captureState.manualBase=true;drawPolygons();return;}
    await checkpoint();
    try{captureState.capturedScene=await window.MouherScene.photo(blob);}catch(_){}
    await checkpoint();
    drawPolygons();
    const im=$("studioPhoto");
    if(pipeline==="adaptive"||pipeline==="interpolate"){
      const saved=await eco("review",{session:captureState.session,step:s.id});
      if(!saved.semanticMask||!saved.annotationState)throw Error("Run initial segmentation first: no saved semantic mask");
      semanticEditor.importState({version:2,classes:saved.annotationState.classes,annotations:[],objects:[]});
      captureState.reopenedBaseLabels=await decodeLabelMask(saved.semanticMask);
      captureState.manualBase=false;captureState.mobileResult=null;captureState.selectedRegions=null;
      captureState.editBlob=await (await post("frame",{session:captureState.session,step:s.id})).blob();
      baseChanged();
      await checkpoint();
      // Apply corrected-reference matching first; unrelated previous-frame flow must not block it.
      await learnFromKeyframes(s.id,pipeline==="interpolate"?"interpolate":null);
    }else{
      const config=engineConfig;
      if(!config)throw Error("Missing engine configuration");
      if(["sam3","hybrid"].includes(config.engine)){await runConcepts(s.id,manualState,config);}
      else if(config.engine==="yolo"){
        captureState.manualBase=true;captureState.mobileResult=null;captureState.serverBaseLabels=null;captureState.reopenedBaseLabels=null;baseChanged();
        await fuseYolo(s.id,{preserveRegistry:true,config});
      }else if(config.engine==="grabcut"){
        captureState.mobileResult=null;captureState.serverBaseLabels=null;captureState.manualBase=false;baseChanged();
        await ensureAutomaticBase();
      }else{
        await runMobile({choice:config.engine,padding:config.roiPadding});
      }
      await checkpoint();
      if(!getBaseLabels(im.naturalWidth,im.naturalHeight).some(x=>x>0))throw Error("Selected engine produced an empty mask");
      if(pipeline==="guided"&&!existing?.temporal?.keyframe)await learnFromKeyframes(s.id,config.engine==="hybrid"?"appearance":"hybrid");
      if(manualState){
        const w=im.naturalWidth,h=im.naturalHeight;
        const merged=mergeManualAnnotations(manualState,semanticEditor.export(),getBaseLabels(w,h));
        semanticEditor.importState(merged.state);
        captureState.reopenedBaseLabels={width:w,height:h,labels:merged.labels};
        captureState.mobileResult=null;captureState.serverBaseLabels=null;captureState.manualBase=false;captureState.selectedRegions=null;baseChanged();
        captureState.temporal={...captureState.temporal,keyframe:!!(existing?.temporal?.keyframe||draft)};
        drawPolygons();
      }
    }
    if(["initial","guided"].includes(pipeline)&&$("refineAuto").checked)refineFrame({quiet:true,options:refineOptions||refinementOptions()});
    await checkpoint();
    if(!getBaseLabels(im.naturalWidth,im.naturalHeight).some(x=>x>0))
      throw Error("Adaptation produced an empty mask; previous saved mask preserved");
}

async function resample() {
  if(captureState.busy || captureState.rec?.state==="recording" || steps[0].kind!=="photo") return;
  let sampling;
  try { sampling=samplingValue(); } catch(e) { $("videoStatus").textContent=e.message; return; }
  const oldSession=captureState.session;
  if(!confirm("Create a new session at "+sampling+"? Existing frames, masks and exports remain in "+oldSession+". Exact matching saved independent masks and keyframes are copied; other frames remain in the original project. Unsaved editor changes will not be transferred."))return;
  captureState.busy=true;
  close();
  buttons();
  $("videoWorking").hidden=false;
  $("videoStatus").textContent="Resampling original video into a new session…";
  let success=false;
  try {
    const result=await (await post("resample",{session:oldSession,sampling})).json();
    localStorage.setItem("mouherGeometrySession-"+configKey,result.session);
    captureState.session=result.session;
    const saved=await eco("session",{session:result.session});
    captureState.records=new Map(saved.records.map(r=>[r.step,r]));
    applyManifest(result.manifest);
    render();
    $("videoPreviousSession").textContent="Previous session preserved: "+oldSession+" · Current: "+result.session;
    success=true;
  } catch(e) { $("videoStatus").textContent=e.message; }
  finally { $("videoWorking").hidden=true;captureState.busy=false;buttons(); }
  if(success && $("videoAutoBatch").checked) await processBatch(prepareFrame);
}

export function bindVideoReview() {
  $("switchVideoMode").textContent=format==="video"?"Switch to photo capture":"Switch to video recording";
  $("switchVideoMode").onclick=()=>{
    if(captureState.busy || captureState.rec?.state==="recording")return;
    const query=new URLSearchParams(location.search);
    query.set("format",format==="video"?"photo":"video");
    query.set("subject",$("studioSubject").value);
    query.set("method",$("studioMethod").value);
    query.set("detail",$("studioDetail").value);
    close();location.search=query.toString();
  };
  if(format!=="video")return;
  $("videoControls").hidden=false;
  bindBatch(prepareFrame);
  bindModelManager();
  window.mouherRefreshBatch=updateBatchControls;
  bindTimeline({run:(ids,force,pipeline,keys)=>processBatch(prepareFrame,0,ids,force,pipeline,keys),save:async payload=>{
    const manifest=await (await post("timeline",{session:captureState.session,...payload})).json();
    applyManifest(manifest);render();
  }});
  bindEditor(async (blob,name,project)=>ingest(blob,name,project));
  bindUnified();
  bindEngineSettings();
  bindDrafts();
  const receive = (blob,name) => openEditor(blob,name);
  $("videoSampleFps").onchange=()=>{const mode=$("videoSampleFps").value;$("videoCustomWrap").hidden=mode!=="custom";$("videoSamplingParameterWrap").hidden=!["stride","target","interval"].includes(mode);$("videoSamplingParameter").value=mode==="target"?200:mode==="interval"?0.2:3;updateSamplingEstimate();};
  $("videoSamplingParameter").oninput=updateSamplingEstimate;$("videoCustomFps").oninput=updateSamplingEstimate;
  $("videoResample").onclick=resample;

  window.mouherRestoreVideo=async()=>applyManifest(await (await post("session",{session:captureState.session})).json());
  window.mouherLoadCurrentVideoFrame=loadFrame;
  $("videoRecordFps").onchange=()=>{if(captureState.stream && !captureState.rec){close();status("Reopen camera to apply FPS.");}};
  $("videoStart").onclick=()=>{
    if(!cameraReady() || captureState.busy)return;
    try{
      samplingValue();
      if(steps[0].kind!=="video")throw Error("Start a new session before recording another clip.");
      const track=captureState.stream.getVideoTracks()[0];
      const requested=Number($("videoRecordFps").value);
      const settings=track.getSettings();
      const error=videoCameraError(video,settings,requested);
      if(error)throw Error(error);
      const actual=settings.frameRate;
      const rec=new MediaRecorder(captureState.stream,{videoBitsPerSecond:recordingBitrate(requested)});
      captureState.rec=rec;
      const chunks=[];
      const indicator=recordingIndicator(rec, actual);
      rec.ondataavailable=e=>{if(e.data.size){chunks.push(e.data);indicator.addBytes(e.data.size);}};
      rec.onerror=e=>{indicator.stop();$("videoStatus").textContent=e.error?.message||"Recording failed";};
      rec.onstop=async()=>{
        indicator.stop();
        captureState.rec=null;
        close();
        const type=rec.mimeType||"video/webm";
        const blob=new Blob(chunks,{type});
        if(blob.size)receive(blob,type.includes("mp4")?"recording.mp4":"recording.webm");
        else buttons();
      };
      window.MouherLivePose?.stop();window.MouherScene?.stop();
      rec.onstart=()=>{indicator.start();$("videoStatus").textContent="Recording in progress. Press Stop recording to finish.";buttons();};
      rec.start(500);
      buttons();
    }catch(e){captureState.rec=null;$("videoStatus").textContent=e.message;buttons();}
  };
  $("videoStop").onclick=()=>{if(captureState.rec?.state==="recording")captureState.rec.stop();};
  $("videoImport").onclick=()=>{const file=$("videoFile").files[0];if(file)receive(file,file.name);else $("videoStatus").textContent="Choose a video file first.";};
  $("videoLoadFrame").onclick=loadFrame;
  window.addEventListener("mouher-video-step",()=>{if(!captureState.records.has(steps[captureState.index].id))loadFrame();});
}
