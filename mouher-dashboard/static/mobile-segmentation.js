/* Browser-only neural segmentation. No image is sent to model hosting services. */
(() => {
'use strict';
const version='0.10.21';
const local='/static/vendor/mediapipe-'+version;
const models={
 selfie:local+'/selfie.tflite',
 human:local+'/human.tflite'
};
const names=['Background','Hair','Body skin','Face skin','Clothes','Other'];
let instance=null,key=null,vision=null,tail=Promise.resolve();
async function load(model){
 if(instance&&key===model)return instance;
 if(instance){instance.close();instance=null;key=null;}
 if(!vision){
  const response=await fetch(local+'/manifest.json',{cache:'no-store'});
  if(!response.ok)throw Error('Local model assets missing. On dashboard computer run .venv/bin/python install_mobile_assets.py, then refresh.');
  const manifest=await response.json();if(manifest.version!==version)throw Error('Local model asset version mismatch');
  vision=await import(local+'/vision_bundle.mjs');
 }
 const files=await vision.FilesetResolver.forVisionTasks(local+'/wasm');
 instance=await vision.ImageSegmenter.createFromOptions(files,{
  baseOptions:{modelAssetPath:models[model],delegate:'CPU'},
  runningMode:'IMAGE',outputCategoryMask:true,outputConfidenceMasks:false
 });
 key=model;return instance;
}
function roiBounds(box,padding,w,h){
 if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite)||box[0]<0||box[1]<0||box[2]<.03||box[3]<.03||box[0]+box[2]>1.000001||box[1]+box[3]>1.000001||!Number.isFinite(padding)||padding<0||padding>.2)throw Error('Invalid processing ROI');
 const [x,y,bw,bh]=box;
 const l=Math.max(0,Math.floor((x-bw*padding)*w)),t=Math.max(0,Math.floor((y-bh*padding)*h));
 const r=Math.min(w,Math.ceil((x+bw*(1+padding))*w)),b=Math.min(h,Math.ceil((y+bh*(1+padding))*h));
 return [l,t,r-l,b-t];
}
async function segment(blob,model,box,padding){
 if(!models[model])throw Error('Unsupported mobile model');
 const bitmap=await createImageBitmap(blob);
 try{
  const [x,y,w,h]=roiBounds(box,padding,bitmap.width,bitmap.height);
  const scale=Math.min(1,768/Math.max(w,h));
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
  canvas.getContext('2d').drawImage(bitmap,x,y,w,h,0,0,canvas.width,canvas.height);
  const s=await load(model);
  return await new Promise((resolve,reject)=>{
   try{s.segment(canvas,result=>{
    try{const m=result.categoryMask;if(!m)throw Error('Model returned no category mask');
     const labels=new Uint8Array(m.getAsUint8Array());
     if(labels.length!==m.width*m.height)throw Error('Invalid model mask');
     // Restore the cropped label map to a bounded full-frame preview; 255 means outside ROI, never selectable.
     const scale=Math.min(1,768/Math.max(bitmap.width,bitmap.height)),fw=Math.max(1,Math.round(bitmap.width*scale)),fh=Math.max(1,Math.round(bitmap.height*scale));
     const full=new Uint8Array(fw*fh);full.fill(255);
     const roi=[x/bitmap.width,y/bitmap.height,w/bitmap.width,h/bitmap.height];
     for(let yy=0;yy<fh;yy++){const v=((yy+.5)/fh-roi[1])/roi[3];if(v<0||v>=1)continue;
      for(let xx=0;xx<fw;xx++){const u=((xx+.5)/fw-roi[0])/roi[2];if(u>=0&&u<1)full[yy*fw+xx]=labels[Math.min(m.height-1,Math.floor(v*m.height))*m.width+Math.min(m.width-1,Math.floor(u*m.width))];}}
     resolve({labels:full,width:fw,height:fh,cropLabels:labels,cropWidth:m.width,cropHeight:m.height,roi,names:model==='human'?names:['Background','Person'],model});
    }catch(e){reject(e);}
   });}catch(e){reject(e);}
  });
 }finally{bitmap.close();}
}
function semantic(result){
 const c=document.createElement('canvas');c.width=result.cropWidth;c.height=result.cropHeight;
 const ctx=c.getContext('2d'),im=ctx.createImageData(c.width,c.height);
 for(let i=0;i<result.cropLabels.length;i++){const v=result.cropLabels[i];im.data.set([v,v,v,255],i*4);}
 ctx.putImageData(im,0,0);return new Promise((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(Error('Semantic mask encoding failed')),'image/png'));
}
function mask(result,selected){
 const c=document.createElement('canvas');c.width=result.cropWidth;c.height=result.cropHeight;
 const ctx=c.getContext('2d'),im=ctx.createImageData(c.width,c.height),keep=new Set(selected);
 for(let i=0;i<result.cropLabels.length;i++){const v=result.cropLabels[i]!==0&&keep.has(result.cropLabels[i])?255:0;im.data.set([v,v,v,255],i*4);}
 ctx.putImageData(im,0,0);
 return new Promise((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(Error('Mask encoding failed')),'image/png'));
}
window.MouherMobileSegmentation={segment(blob,model,box,padding){const job=tail.then(()=>segment(blob,model,box,padding));tail=job.catch(()=>{});return job;},mask,semantic,names};
})();