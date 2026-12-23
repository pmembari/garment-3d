/* Browser-only neural segmentation. No image is sent to model hosting services. */
(() => {
'use strict';
const version='0.10.22';
const cdn='https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@'+version;
const models={
 selfie:'https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/1/selfie_segmenter.tflite',
 human:'https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite'
};
const names=['Background','Hair','Body skin','Face skin','Clothes','Other'];
let instance=null,key=null,vision=null,tail=Promise.resolve();
async function load(model){
 if(instance&&key===model)return instance;
 if(instance){instance.close();instance=null;key=null;}
 if(!vision)vision=await import(cdn+'/vision_bundle.mjs');
 const files=await vision.FilesetResolver.forVisionTasks(cdn+'/wasm');
 instance=await vision.ImageSegmenter.createFromOptions(files,{
  baseOptions:{modelAssetPath:models[model],delegate:'CPU'},
  runningMode:'IMAGE',outputCategoryMask:true,outputConfidenceMasks:false
 });
 key=model;return instance;
}
async function segment(blob,model){
 if(!models[model])throw Error('Unsupported mobile model');
 const bitmap=await createImageBitmap(blob);
 try{
  const scale=Math.min(1,768/Math.max(bitmap.width,bitmap.height));
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));
  canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height);
  const s=await load(model);
  return await new Promise((resolve,reject)=>{
   try{s.segment(canvas,result=>{
    try{const m=result.categoryMask;if(!m)throw Error('Model returned no category mask');
     const labels=new Uint8Array(m.getAsUint8Array());
     if(labels.length!==m.width*m.height)throw Error('Invalid model mask');
     resolve({labels,width:m.width,height:m.height,names:model==='human'?names:['Background','Person'],model});
    }catch(e){reject(e);}
   });}catch(e){reject(e);}
  });
 }finally{bitmap.close();}
}
function mask(result,selected){
 const c=document.createElement('canvas');c.width=result.width;c.height=result.height;
 const ctx=c.getContext('2d'),im=ctx.createImageData(c.width,c.height),keep=new Set(selected);
 for(let i=0;i<result.labels.length;i++){const v=keep.has(result.labels[i])?255:0;im.data.set([v,v,v,255],i*4);}
 ctx.putImageData(im,0,0);
 return new Promise((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(Error('Mask encoding failed')),'image/png'));
}
window.MouherMobileSegmentation={segment(blob,model){const job=tail.then(()=>segment(blob,model));tail=job.catch(()=>{});return job;},mask,names};
})();