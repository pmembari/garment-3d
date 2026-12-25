// Keep saved IDs, class settings, object references and geometry intact.
export function mergeManualAnnotations(saved,fresh,labels){
  const classes=saved.classes.map(c=>({...c}));
  const used=new Set(classes.map(c=>c.id));
  const map=new Map([[0,0]]);
  for(const c of fresh.classes){
    if(c.id===0)continue;
    let match=classes.find(x=>x.builtin&&c.builtin&&x.id===c.id)||classes.find(x=>x.name.toLowerCase()===c.name.toLowerCase());
    if(!match){
      let id=c.id;
      if(used.has(id))id=Array.from({length:254},(_,i)=>i+1).find(i=>!used.has(i));
      if(id===undefined)throw Error("No free semantic class ID; previous keyframe preserved");
      match={...c,id};classes.push(match);used.add(id);
    }
    map.set(c.id,match.id);
  }
  const remapped=Uint8Array.from(labels,id=>{
    if(!map.has(id))throw Error("AI returned an unknown class ID");
    return map.get(id);
  });
  return {state:{...saved,classes},labels:remapped};
}
