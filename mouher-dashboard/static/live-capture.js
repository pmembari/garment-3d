(() => {
'use strict';
const $=id=>document.getElementById(id);
const video=$('liveVideo'), canvas=document.createElement('canvas');
canvas.width=160;canvas.height=120;
const ctx=canvas.getContext('2d',{willReadFrequently:true});
let stream,recorder,timer,chunks=[],previous=null,good=false,streak=0,started=0,clip=null,lastSpeech=0,lastAdvice='',opening=false;
const views=['Front','Front right','Right','Back right','Back','Back left','Left','Front left'];
const covered=new Set();
let samples=[];
function status(s){$('liveStatus').textContent=s;}
function buttons(){const recording=recorder&&recorder.state!=='inactive';$('liveOpen').disabled=opening||!!stream||!!recording;$('liveStart').disabled=!stream||!!recording||!!clip||$('mode').value==='motion'||!window.MediaRecorder;$('liveStop').disabled=!recording;$('liveClose').disabled=!stream||!!recording;$('liveMark').disabled=!recording||!good||$('mode').value==='motion';$('liveSave').disabled=!clip;$('liveReset').disabled=!!recording;}
function coverage(){ $('liveCoverage').textContent=covered.size+' / 24 operator-confirmed views';$('liveRing').replaceChildren();for(const h of ['Middle','Upper','Lower']){const row=document.createElement('div');row.textContent=h+': ';for(const v of views){const s=document.createElement('span');s.textContent=covered.has(h+'/'+v)?'● ':'○ ';s.title=v;s.style.color=covered.has(h+'/'+v)?'#4ade80':'#94a3b8';row.append(s)}$('liveRing').append(row)}}
function advise(s){$('liveAdvice').textContent=s;if(s!==lastAdvice&&Date.now()-lastSpeech>5000&&$('liveVoice').checked&&window.speechSynthesis){const u=new SpeechSynthesisUtterance(s);u.lang='en-US';speechSynthesis.cancel();speechSynthesis.speak(u);lastSpeech=Date.now();lastAdvice=s;}}
function analyze(){if(!stream||video.readyState<2)return;ctx.drawImage(video,0,0,160,120);const p=ctx.getImageData(0,0,160,120).data,g=new Float32Array(19200);let sum=0,dark=0,bright=0,delta=0,lap=0,lap2=0,n=0;for(let i=0;i<g.length;i++){const j=i*4;const y=.299*p[j]+.587*p[j+1]+.114*p[j+2];g[i]=y;sum+=y;dark+=y<25;bright+=y>240;if(previous)delta+=Math.abs(y-previous[i]);}
for(let y=1;y<119;y++)for(let x=1;x<159;x++){const i=y*160+x;const l=4*g[i]-g[i-1]-g[i+1]-g[i-160]-g[i+160];lap+=l;lap2+=l*l;n++;}
const light=sum/g.length,sharp=lap2/n-(lap/n)**2,motion=previous?delta/g.length:null;previous=g;
const lighting=light>=55&&light<=205&&dark/g.length<.35&&bright/g.length<.35,focus=sharp>=45,stable=motion!==null&&motion<18;
streak=lighting&&focus&&stable?streak+1:0;good=streak>=3;
$('liveLight').textContent=Math.round(light)+' / 255 · '+(lighting?'OK':'Check light');$('liveSharp').textContent=Math.round(sharp)+' · '+(focus?'OK':'Check focus');$('liveMotion').textContent=motion===null?'Measuring':motion.toFixed(1)+' · '+(stable?'OK':'Slow down');
const settings=stream.getVideoTracks()[0].getSettings();$('liveSettings').textContent=video.videoWidth+' × '+video.videoHeight+' · '+(settings.frameRate?settings.frameRate.toFixed(1)+' fps reported':'FPS unavailable')+' · '+(Math.min(video.videoWidth,video.videoHeight)>=1080?'1080p or higher':'Below 1080p');
const recording=recorder&&recorder.state==='recording';
if(recording&&samples.length<2400)samples.push({seconds:(Date.now()-started)/1000,light,sharp,motion,good});
if(recording&&Date.now()-started>=180000){recorder.stop();status('Three-minute recording limit reached.');}
advise(!lighting?'Adjust lighting. Avoid deep shadows and glare.':!focus?'Hold steady and check focus.':!stable?'Move slowly and keep the subject centered.':'Keep the subject inside the guide. Confirm each viewpoint manually.');
buttons();}
function close(){clearInterval(timer);if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;video.srcObject=null;previous=null;good=false;streak=0;buttons();}
$('liveOpen').onclick=async()=>{if(opening||stream)return;opening=true;buttons();try{if(!navigator.mediaDevices?.getUserMedia)throw Error('Camera requires HTTPS or localhost.');stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:3840},height:{ideal:2160},frameRate:{ideal:30,max:60}}});video.srcObject=stream;await video.play();stream.getVideoTracks()[0].addEventListener('ended',()=>{if(recorder?.state==='recording')recorder.stop();close();status('Camera disconnected.');});timer=setInterval(analyze,400);status('Camera ready. No video is sent to a server.');}catch(e){close();status(e.message);}finally{opening=false;buttons();}};
$('liveClose').onclick=()=>{close();status('Camera closed.');};
$('liveStart').onclick=()=>{try{chunks=[];samples=[];covered.clear();coverage();const mime=['video/mp4','video/webm;codecs=vp8','video/webm'].find(t=>MediaRecorder.isTypeSupported(t));recorder=new MediaRecorder(stream,mime?{mimeType:mime,videoBitsPerSecond:16000000}:{videoBitsPerSecond:16000000});recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};recorder.onstop=()=>{clip=new Blob(chunks,{type:recorder.mimeType||'video/webm'});chunks=[];status(clip.size?'Recording ready. Download the original browser recording and report.':'Recording empty; reset and try again.');buttons();};recorder.onerror=()=>status('Recording error. Stop and retry.');started=Date.now();recorder.start(1000);status('Recording. Confirm each viewpoint only when actually visible.');buttons();}catch(e){status(e.message);buttons();}};
$('liveStop').onclick=()=>{if(recorder?.state==='recording')recorder.stop();buttons();};
$('liveMark').onclick=()=>{if(recorder?.state!=='recording'||!good)return;covered.add($('liveHeight').value+'/'+$('liveAngle').value);coverage();const i=views.indexOf($('liveAngle').value);$('liveAngle').value=views[(i+1)%views.length];};
function download(blob,name){const a=document.createElement('a');const u=URL.createObjectURL(blob);a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),60000);}
$('liveSave').onclick=()=>{if(clip&&clip.size)download(clip,'mouher-capture-'+started+(clip.type.includes('mp4')?'.mp4':'.webm'));};
$('liveReport').onclick=()=>download(new Blob([JSON.stringify({version:1,coverageMethod:'operator-confirmed, not geometric tracking',confirmedViews:[...covered],samples,settings:stream?.getVideoTracks()[0].getSettings()||null},null,2)],{type:'application/json'}),'mouher-quality-'+started+'.json');
$('liveReset').onclick=()=>{clip=null;samples=[];covered.clear();coverage();buttons();status('Ready for a new recording.');};
$('mode').addEventListener('change',buttons);
window.addEventListener('pagehide',()=>{if(recorder?.state==='recording')recorder.stop();close();});
for(const v of views){const o=document.createElement('option');o.textContent=v;$('liveAngle').append(o);}coverage();buttons();
})();
