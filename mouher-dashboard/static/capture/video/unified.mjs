import { $,steps,token,video,configKey } from "../configuration.mjs";
import { captureState } from "../state.mjs";
import { status,buttons,clearPreview,eco,render } from "../capture-ui.mjs";
import { close } from "../camera-lifecycle.mjs";
import { invalidateFrameCache } from "../review.mjs";
import { releaseClip } from "./editor.mjs";
import { bindWorkspaceMenus } from "./workspace-menus.mjs";
import { updateAnnotationSteps } from "../editor-controls.mjs";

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
  const projectKey="mouherVideoProjects-"+configKey;
  function projects(){try{return JSON.parse(localStorage.getItem(projectKey)||"[]").filter(p=>p&&typeof p.id==="string");}catch{return [];}}
  function remember(){if(!captureState.videoManifest?.frames?.length)return;const id=captureState.session;localStorage.setItem(projectKey,JSON.stringify([{id,date:new Date().toISOString(),frames:captureState.videoManifest.frames.length},...projects().filter(p=>p.id!==id)].slice(0,100)));}
  function locked(){return captureState.busy||captureState.opening||captureState.rec?.state==="recording";}
  async function switchProject(id=null){
    if(locked()){status("Stop recording or inference first.");return false;}
    if((captureState.dirty||captureState.videoEditorOpen)&&!confirm("Discard unsaved edits or unsampled clip? Saved projects remain on disk."))return false;
    captureState.busy=true;buttons();
    try{
      remember();
      if(captureState.pending?.attempt)await eco("discard",{session:captureState.session,attempt:captureState.pending.attempt});
      const next=id||crypto.randomUUID();
      const data=await eco("session",{session:next});
      if(id){const diag=await eco("diagnostics",{session:next});if(!diag.exists||!diag.frames)throw Error("Existing video project not found: "+next);}
      close();releaseClip();clearPreview();invalidateFrameCache();
      captureState.session=next;captureState.records=new Map(data.records.map(r=>[r.step,r]));
      localStorage.setItem("mouherGeometrySession-"+configKey,next);
      await window.mouherRestoreVideo();
      captureState.db=true;captureState.index=0;render();updateAnnotationSteps();
      $("videoFile").value="";
      $("unifiedProjectList").hidden=true;
      status(id?"Project opened":"Empty project ready");
      return true;
    }catch(error){status("Project switch failed: "+error.message);return false;}
    finally{captureState.busy=false;buttons();if(steps[captureState.index]?.kind==="photo"&&!captureState.records.has(steps[captureState.index].id))await window.mouherLoadCurrentVideoFrame?.();}
  }
  $("unifiedCamera").onclick=async()=>{if(captureState.stream){if(!locked())$("studioClose").click();return;}if(locked())return;if(steps[0].kind==="photo"||captureState.videoEditorOpen){if(!await switchProject())return;}$("studioOpen").click();};
  $("unifiedImport").onclick=()=>{if(!locked())$("videoFile").click();};
  // Keep the selected File through project reset; no programmatic file-input click after await.
  $("videoFile").addEventListener("change",async()=>{const file=$("videoFile").files[0];if(!file||locked())return;if(steps[0].kind==="photo"||captureState.videoEditorOpen){if(!await switchProject()){$("videoFile").value="";return;}}const {openEditor}=await import("./editor.mjs");close();openEditor(file,file.name);$("videoFile").value="";});
  $("unifiedSettings").onclick=()=>{settings.hidden=!settings.hidden;shell.classList.remove("hide-inspector");};
  $("unifiedNew").onclick=()=>switchProject();
  $("unifiedClose").onclick=()=>switchProject();
  $("unifiedDiscard").onclick=()=>{if(locked())return;if(captureState.videoEditorOpen){if(confirm("Discard this unsampled clip and its edits?")){releaseClip();status("Unsampled clip discarded");}}else if(captureState.dirty||captureState.pending){if(confirm("Discard unsaved frame edits?"))$("studioDiscard").click();}else status("No unsaved edits.");};
  $("unifiedProjects").onclick=async()=>{remember();const list=$("unifiedProjectList");list.hidden=!list.hidden;if(list.hidden)return;shell.classList.remove("hide-inspector");list.replaceChildren();let available;try{available=(await eco("projects",{})).projects;}catch(e){list.textContent=e.message;return;}for(const p of available){const button=document.createElement("button");button.type="button";button.textContent=p.frames+" frames · "+new Date(p.modified*1000).toISOString().slice(0,10)+" · "+p.id.slice(0,8);button.onclick=()=>switchProject(p.id);list.append(button);}if(!list.children.length)list.textContent="No saved video projects found on disk.";};
  $("unifiedTimeline").onclick=()=>{const collapsed=shell.classList.toggle("timeline-collapsed");$("unifiedTimeline").setAttribute("aria-expanded",String(!collapsed));};
  bindWorkspaceMenus(shell);
  const config=$("studioConfigPanel");settings.prepend(config);config.hidden=false;
  $("studioStart").hidden=true;$("studioConfigure").hidden=false;$("studioConfigure").textContent="Apply capture configuration";
  if(matchMedia("(max-width:760px)").matches)shell.classList.add("hide-inspector");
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
  $("projectCheck").onclick=async()=>{try{const d=await eco("diagnostics",{session:captureState.session});$("projectDiagnostic").textContent=d.path+" · "+d.saved+" saved / "+d.frames+" frames · "+(d.exists?"Found":"Missing");if(!d.exists){$("unifiedProjectList").hidden=true;$("unifiedProjects").click();}else status("Session verified on disk");}catch(e){$("projectDiagnostic").textContent=e.message;}};
  window.mouherUnifiedMedia=()=>{
    window.mouherSyncEngine?.();
    $("projectIdentity").textContent=$("captureBuild").textContent.split(" · ")[0]+" · "+(captureState.session||"Session pending");
    shell.hidden=false;shell.classList.add("annotation-expanded");
    const busy=locked();for(const id of ["unifiedNew","unifiedClose","unifiedImport","unifiedProjects","unifiedDiscard"])$(id).disabled=busy;
    $("videoFile").disabled=busy;$("videoImport").hidden=true;
    $("videoTimelineTools").hidden=!captureState.videoManifest?.frames?.length;
    $("annotationFilmstrip").hidden=!captureState.videoManifest?.frames?.length;
    const mode=!$("videoEditor").hidden?"clip":captureState.stream?"camera":"frame";
    media.hidden=mode==="frame";
    $("studioVideoWrap").hidden=mode!=="camera";
    $("editVideoPreview").hidden=mode!=="clip";
    $("editCropPreview").hidden=mode!=="clip";
    $("annotationSurface").style.display=mode==="frame"?"":"none";
    clip.hidden=mode!=="clip";
    bar.hidden=mode!=="camera";
    $("unifiedEmpty").hidden=mode!=="frame"||!!captureState.editBlob;
    if(mode===lastMode)return;
    lastMode=mode;generation++;
    clearInterval(timer);timer=null;
    if(mode==="camera"){ $("unifiedLiveQA").textContent="Checking live samples…";timer=setInterval(check,3000);check(); }
    else $("unifiedLiveQA").textContent="Recorded frame QA is shown in Quality details.";
  };
  window.mouherUnifiedMedia();
}
