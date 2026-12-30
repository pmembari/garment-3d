export function resolveTargets(scope,steps,index,selected,records,from,to){
 const frames=steps.filter(s=>s.kind==="photo");
 if(scope==="current")return steps[index]?.kind==="photo"?[steps[index].id]:[];
 if(scope==="selected")return frames.filter(s=>selected.has(s.id)).map(s=>s.id);
 if(scope==="all")return frames.map(s=>s.id);
 if(scope==="unprocessed")return frames.filter(s=>!records.has(s.id)).map(s=>s.id);
 if(scope==="range"){
  if(!Number.isInteger(from)||!Number.isInteger(to)||from<1||to<from||to>frames.length)throw Error("Invalid frame range");
  return frames.slice(from-1,to).map(s=>s.id);
 }
 throw Error("Unknown frame scope");
}
