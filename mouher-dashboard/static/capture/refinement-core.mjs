// Conservative four-connected background components. Never alter existing foreground.
export function holePatches(labels,w,h,{maxArea=300,method="hybrid",seed=null,subjectIds=null,minConfidence=.8,protectedPixels=null}={}){
 if(labels.length!==w*h)throw Error("Invalid mask dimensions");
 const seen=new Uint8Array(labels.length),queue=new Int32Array(labels.length),patches=[];
 const allowed=id=>id>0&&(!subjectIds||subjectIds.includes(id));
 const starts=seed===null?null:[seed];
 for(let k=0;k<(starts?starts.length:labels.length);k++){
  const start=starts?starts[k]:k;if(start<0||start>=labels.length||labels[start]||seen[start])continue;
  let head=0,tail=1,border=false,blocked=false;const votes=new Map();queue[0]=start;seen[start]=1;
  const visit=i=>{const id=labels[i];if(id){votes.set(id,(votes.get(id)||0)+1);}else if(!seen[i]){seen[i]=1;queue[tail++]=i;}};
  while(head<tail){const i=queue[head++],x=i%w,y=Math.floor(i/w);if(protectedPixels?.[i])blocked=true;
   if(x===0||x===w-1||y===0||y===h-1)border=true;
   if(x)visit(i-1);if(x+1<w)visit(i+1);if(y)visit(i-w);if(y+1<h)visit(i+w);
  }
  if(border||blocked||tail>maxArea||!votes.size)continue;
  const ranked=[...votes].sort((a,b)=>b[1]-a[1]||a[0]-b[0]);const total=ranked.reduce((n,x)=>n+x[1],0);
  if(!allowed(ranked[0][0])||ranked.some(([id])=>!allowed(id)))continue;
  if(method==="hybrid"&&ranked[0][1]/total<minConfidence)continue;
  const pixels=Array.from(queue.subarray(0,tail));
  if(method!=="nearest"){patches.push({pixels,id:ranked[0][0]});continue;}
  // Multi-source graph distance inside hole; ties use lower label for determinism.
  const inside=new Set(pixels),assigned=new Map(),front=[];
  const neighbors=i=>{const x=i%w,y=Math.floor(i/w);return [...(x?[i-1]:[]),...(x+1<w?[i+1]:[]),...(y?[i-w]:[]),...(y+1<h?[i+w]:[])];};
  for(const i of pixels){const ids=neighbors(i).map(j=>labels[j]).filter(allowed).sort((a,b)=>a-b);if(ids.length){assigned.set(i,ids[0]);front.push(i);}}
  for(let j=0;j<front.length;j++){const i=front[j];for(const n of neighbors(i))if(inside.has(n)&&!assigned.has(n)){assigned.set(n,assigned.get(i));front.push(n);}}
  const groups=new Map();for(const [i,id] of assigned){if(!groups.has(id))groups.set(id,[]);groups.get(id).push(i);}for(const [id,pixels] of groups)patches.push({id,pixels});
 }
 return patches;
}
export function patchRectangles(patches,w){
 const rects=[];
 for(const {id,pixels} of patches){const sorted=[...pixels].sort((a,b)=>a-b);const active=new Map();
  for(let i=0;i<sorted.length;){const start=sorted[i++],y=Math.floor(start/w),a=start%w;let b=a+1;while(i<sorted.length&&sorted[i]===y*w+b&&b<w){i++;b++;}
   const key=a+":"+b,prev=active.get(key);if(prev&&prev.y1===y)prev.y1=y+1;else{const r={id,x0:a,x1:b,y0:y,y1:y+1};rects.push(r);active.set(key,r);}
  }
 }
 return rects;
}
