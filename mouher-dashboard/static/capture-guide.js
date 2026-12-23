/* Static, category-neutral illustration. No model, animation, canvas or network. */
(function(root){
'use strict';
const rad=d=>d*Math.PI/180;
function viewName(a){return ['Front','Front diagonal right','Right side','Rear diagonal right','Back','Rear diagonal left','Left side','Front diagonal left'][Math.round(a/45)%8];}
const shapes={
object:[[-28,-36],[28,-36],[28,36],[-28,36]],
head:[[-20,-30],[20,-30],[20,30],[-20,30]],
body:[[-17,-54],[17,-54],[17,54],[-17,54]],
clothing:[[-30,-33],[30,-33],[30,33],[-30,33]],
accessory:[[-32,-22],[32,-22],[32,22],[-32,22]]
};
function render(step,method,subject,previous){
 const a=Number(step.angle||0),height=step.height||'Middle',e=height==='Upper'?20:height==='Lower'?-20:0;
 const name=viewName(a),delta=previous?.height===height?((a-(previous.angle||0)+360)%360):0;
 const point=(angle,r=48)=>[90+r*Math.sin(rad(angle)),72+r*Math.cos(rad(angle))];
 const camera=(p)=>'<rect x="'+(p[0]-10)+'" y="'+(p[1]-7)+'" width="20" height="14" rx="3" fill="#818cf8"/><circle cx="'+p[0]+'" cy="'+p[1]+'" r="3" fill="#e0e7ff"/>';
 const target=point(method==='orbit'?a:0),front=point(method==='turntable'?-a:0,23);
 const prev=point(method==='orbit'?(a-delta):0);
 const arc=method==='orbit'&&delta>0?'<path d="M'+prev.join(' ')+' A48 48 0 0 0 '+target.join(' ')+'" fill="none" stroke="#4ade80" stroke-width="3" marker-end="url(#arr)"/>':method==='turntable'&&delta>0?'<path d="M'+point(-a+delta,30).join(' ')+' A30 30 0 0 1 '+point(-a,30).join(' ')+'" fill="none" stroke="#4ade80" stroke-width="3" marker-end="url(#arr)"/>':'';
 const defs='<defs><marker id="arr" markerWidth="5" markerHeight="5" refX="4" refY="2.5" orient="auto"><path d="M0 0 L5 2.5 L0 5Z" fill="#4ade80"/></marker></defs>';
 const top='<svg viewBox="0 0 180 150" role="img" aria-label="Top view camera and subject position">'+defs+'<circle cx="90" cy="72" r="48" stroke="#64748b" stroke-dasharray="4 4" fill="none"/><circle cx="90" cy="72" r="18" fill="#334155" stroke="#94a3b8"/><line x1="90" y1="72" x2="'+front[0]+'" y2="'+front[1]+'" stroke="#fbbf24" stroke-width="4"/><line x1="90" y1="72" x2="'+target[0]+'" y2="'+target[1]+'" stroke="#818cf8" stroke-dasharray="3 4"/>'+arc+camera(target)+'<text x="90" y="12" text-anchor="middle" fill="#cbd5e1" font-size="10">TOP VIEW · '+a+'°</text><text x="90" y="144" text-anchor="middle" fill="#cbd5e1" font-size="9">'+(method==='orbit'?'Move camera':'Rotate subject')+'</text></svg>';
 const sy=76-58*Math.tan(rad(e));
 const side='<svg viewBox="0 0 180 150" role="img" aria-label="Side view elevation"><line x1="20" y1="76" x2="150" y2="76" stroke="#64748b" stroke-dasharray="4 4"/><rect x="114" y="39" width="34" height="74" rx="10" fill="#334155" stroke="#94a3b8"/><line x1="73" y1="'+sy+'" x2="131" y2="76" stroke="#4ade80" stroke-width="2"/>'+camera([63,sy])+'<text x="90" y="12" text-anchor="middle" fill="#cbd5e1" font-size="10">SIDE VIEW · '+height+'</text><text x="90" y="144" text-anchor="middle" fill="#cbd5e1" font-size="9">'+(e>0?'Raise camera, aim down':e<0?'Lower camera, aim up':'Aim at subject center')+'</text></svg>';
 // Orthographic projection of a simple asymmetric reference volume. Front marker
 // makes yaw visible even for generic symmetric subjects; not a pose detector.
 const outline=shapes[subject]||shapes.object;
 const project=(x,y,z)=>[90+x*Math.cos(rad(a))-z*Math.sin(rad(a)),76+y*Math.cos(rad(e))+(x*Math.sin(rad(a))+z*Math.cos(rad(a)))*Math.sin(rad(e))];
 const faces=[{z:18,fill:'#fbbf24'},{z:-18,fill:'#475569'}].map(f=>({pts:outline.map(p=>project(p[0],p[1],f.z)),depth:f.z*Math.cos(rad(a)),fill:f.fill}));
 for(let i=0;i<4;i++){const p=outline[i],q=outline[(i+1)%4];faces.push({pts:[project(...p,-18),project(...q,-18),project(...q,18),project(...p,18)],depth:(p[0]+q[0])/2*Math.sin(rad(a))+(p[1]+q[1])/2*Math.sin(rad(e)),fill:'#64748b'});}
 const polys=faces.sort((x,y)=>x.depth-y.depth).map(f=>'<polygon points="'+f.pts.map(p=>p.join(',')).join(' ')+'" fill="'+f.fill+'" stroke="#cbd5e1" stroke-width="1"/>').join('');
 // Category-specific silhouettes with front/back cues; static SVG only.
 const frontness=Math.cos(rad(a)), lateral=Math.sin(rad(a)), shift=16*lateral;
 const skin='#d6b49a', dark='#354155', cloth='#92a9c5';
 const face=frontness>0.15?'<ellipse cx="'+(90+shift-8*frontness)+'" cy="68" rx="2.5" ry="3" fill="#263142"/><ellipse cx="'+(90+shift+8*frontness)+'" cy="68" rx="2.5" ry="3" fill="#263142"/><path d="M'+(90+shift-5)+' 85 h10" stroke="#805b50" stroke-width="2"/>':'';
 const head='<ellipse cx="90" cy="74" rx="26" ry="38" fill="'+skin+'"/><ellipse cx="90" cy="48" rx="26" ry="17" fill="'+dark+'"/><ellipse cx="'+(90+23*Math.sign(lateral||1))+'" cy="75" rx="5" ry="8" fill="'+skin+'"/>'+face+(Math.abs(lateral)>.65?'<path d="M'+(90+24*Math.sign(lateral))+' 68 l'+(9*Math.sign(lateral))+' 10 l'+(-9*Math.sign(lateral))+' 4" fill="'+skin+'"/>':'');
 const width=25+25*Math.abs(frontness);
 const shirt='<path d="M'+(90-width/2)+' 42 L'+(90-width/2-17)+' 52 L'+(90-width/2-24)+' 76 L'+(90-width/2-7)+' 83 L'+(90-width/2)+' 70 V117 H'+(90+width/2)+' V70 L'+(90+width/2+7)+' 83 L'+(90+width/2+24)+' 76 L'+(90+width/2+17)+' 52 L'+(90+width/2)+' 42 Z" fill="'+cloth+'" stroke="#cbd5e1"/>'+(frontness>0?'<path d="M80 43 Q90 60 100 43" fill="#101827"/>':'');
 const bag='<path d="M76 65 Q76 32 90 32 Q104 32 104 65" fill="none" stroke="#d6b49a" stroke-width="6"/><rect x="'+(90-width/2)+'" y="61" width="'+width+'" height="55" rx="8" fill="#b08b65" stroke="#e2c6a9"/>'+(frontness>0?'<path d="M'+(90-width/2)+' 79 H'+(90+width/2)+'" stroke="#72533b"/><rect x="85" y="78" width="10" height="9" rx="2" fill="#fbbf24"/>':'');
 const body='<g transform="translate(49 10) scale(.46)">'+head+'</g><path d="M77 62 L103 62 L116 85 L110 91 L103 79 L103 99 L108 124 H96 L90 102 L84 124 H72 L77 99 V79 L70 91 L64 85 Z" fill="'+cloth+'" stroke="#cbd5e1"/>';
 const illustration={head,body,clothing:shirt,accessory:bag,object:polys}[subject]||polys;
 const ref='<svg viewBox="0 0 180 150" role="img" aria-label="Illustrated target framing"><rect x="18" y="20" width="144" height="112" rx="6" fill="none" stroke="#64748b"/><rect x="26" y="26" width="128" height="100" rx="4" fill="none" stroke="#4ade80" stroke-dasharray="4 4"/>'+illustration+'<text x="90" y="12" text-anchor="middle" fill="#cbd5e1" font-size="10">TARGET FRAME</text><text x="90" y="144" text-anchor="middle" fill="#cbd5e1" font-size="9">'+name+'</text></svg>';
 const instruction=step.kind==='setup'?step.tip:(height!==previous?.height?'Set '+height.toLowerCase()+' camera elevation. ':'')+(method==='turntable'?'Keep camera fixed; rotate subject ':'Keep subject still; move camera ')+(delta?delta+'° from previous view to ':'to ')+a+'°. Keep the whole subject inside the frame; no zoom.';
 return {top,side,ref,instruction};
}
root.MouherCaptureGuide={render,viewName};
})(typeof window==='undefined'?globalThis:window);
