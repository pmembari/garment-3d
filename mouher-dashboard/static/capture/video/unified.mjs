import { $,steps,token,video } from "../configuration.mjs";
import { captureState } from "../state.mjs";
import { status } from "../capture-ui.mjs";

// The same camera, recording and trim controls are reparented once.
// No second MediaStream, modal, or duplicate IDs.
export function bindUnified(){
  const shell=$("annotationShell"),media=$("unifiedMedia"),settings=$("unifiedCaptureSettings"),bar=$("unifiedRecordBar"),clip=$("unifiedClipTools");
  const controls=$("videoControls");
  settings.append(controls);
  media.append($("studioVideoWrap"),$("editVideoPreview"),$("editCropPreview"));
  clip.append($("videoEditor"));
  for(const id of ["studioOpen","studioClose","videoStart","videoStop","videoFile","videoImport","videoReopenEditor"])bar.append($(id));
  $("studioOpen").textContent="Open camera";$("studioClose").textContent="Close camera";
  $("annotationExit").hidden=true;$("annotationRecapture").hidden=true;
  $("unifiedCamera").onclick=()=>{if(captureState.stream){if(!captureState.rec)$("studioClose").click();return;}if(captureState.busy||captureState.videoEditorOpen)return;if(captureState.dirty){status("Save keyframe before opening camera.");return;}$("studioOpen").click();};
  $("unifiedImport").onclick=()=>{if($("videoImport").disabled){status("Start a new clip to preserve the current session.");return;}$("videoFile").click();};
  $("videoFile").addEventListener("change",()=>{if(!$("videoImport").disabled)$("videoImport").click();});
  $("unifiedSettings").onclick=()=>{settings.hidden=!settings.hidden;shell.classList.remove("hide-inspector");};
  $("unifiedNew").onclick=()=>{if(!$("studioNew").disabled)$("studioNew").click();};
  let lastMode="",timer=null,checking=false,generation=0;
  const canvas=document.createElement("canvas");
  async function check(){
    if(checking||!captureState.stream||video.readyState<2)return;
    const stream=captureState.stream,revision=generation;
    checking=true;
    try{
      canvas.width=video.videoWidth;canvas.height=video.videoHeight;
      canvas.getContext("2d").drawImage(video,0,0);
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",.85));
      if(!blob)return;
      const data=new FormData();data.append("image",blob,"live.jpg");data.append("box",JSON.stringify([.02,.02,.96,.96]));data.append("setup_preview","1");data.append("capture_target",$("studioSubject").value);
      const response=await fetch("/api/capture/subject-quality",{method:"POST",headers:{"X-Control-Token":token},body:data});
      const result=await response.json();
      if(revision!==generation||stream!==captureState.stream)return;
      if(!response.ok)throw Error(result.error||"QA unavailable");
      const q=result.report;
      $("unifiedLiveQA").textContent=(q.passed?"Live sample passed":"Live sample needs review")+" · "+video.videoWidth+" × "+video.videoHeight+(q.warnings?.length?" · "+q.warnings.join(", "):"");
    }catch(e){if(revision===generation)$("unifiedLiveQA").textContent="Live QA unavailable: "+e.message;}
    finally{checking=false;}
  }
  window.mouherUnifiedMedia=()=>{
    shell.hidden=false;shell.classList.add("annotation-expanded");
    const mode=!$("videoEditor").hidden?"clip":captureState.stream?"camera":"frame";
    media.hidden=mode==="frame";
    $("studioVideoWrap").hidden=mode!=="camera";
    $("editVideoPreview").hidden=mode!=="clip";
    $("editCropPreview").hidden=mode!=="clip";
    $("annotationSurface").style.display=mode==="frame"?"":"none";
    clip.hidden=mode!=="clip";
    $("unifiedEmpty").hidden=mode!=="frame"||!!captureState.editBlob;
    if(mode===lastMode)return;
    lastMode=mode;generation++;
    clearInterval(timer);timer=null;
    if(mode==="camera"){ $("unifiedLiveQA").textContent="Checking live samples…";timer=setInterval(check,3000);check(); }
    else $("unifiedLiveQA").textContent="Recorded frame QA is shown in Quality details.";
  };
  window.mouherUnifiedMedia();
}
