"use strict";
const original='<!doctype html>\n'+document.documentElement.outerHTML;
const $=id=>document.getElementById(id), data=JSON.parse($('scene').textContent);
const {cases,frames,motion,checks}=data, last=frames-1, unit=motion.kind==='revolute'?'°':' mm';
const mint='#5ce0c8', blue='#9eb4ff', hot='#ff706d', gold='#ffc66b';
const fmt=n=>n==null?'—':String(+n.toPrecision(6)), title=c=>c.name.replaceAll('_',' ');
const icons={save:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',info:'M12 11v6m0-10v1M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0',fit:'M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5',plus:'M4 12h16M12 4v16',minus:'M4 12h16',back:'M5 5v14m13-14L8 12l10 7Z',next:'M19 5v14M6 5l10 7-10 7Z',play:'M7 4v16l13-8Z',pause:'M7 5h3v14H7zM14 5h3v14h-3z',close:'M5 5l14 14M5 19 19 5',target:'M3 12h6m6 0h6M12 3v6m0 6v6M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0'};
function icon(id){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('width','18');svg.setAttribute('height','18');svg.setAttribute('viewBox','0 0 24 24');
  svg.innerHTML='<path d="'+icons[id]+'" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" fill="'+(['play','pause','next','back'].includes(id)?'currentColor':'none')+'"/>';
  return svg;
}
document.querySelectorAll('[data-i]').forEach(e=>e.prepend(icon(e.dataset.i)));
function el(tag,text,parent,cls){
  const node=document.createElement(tag);node.textContent=text;
  if(cls)node.className=cls;
  if(parent)parent.append(node);return node;
}
function state(s){
  if(s.geometry_state==='OVERLAP')return ['Overlap','bad'];
  if(s.threshold_state==='BELOW')return ['Below limit','bad'];
  if(s.error_code||!s.trust_distance||s.threshold_state!=='ABOVE')return [s.threshold_state==='BORDERLINE'?'Borderline':'Unknown','warn'];
  return ['Clear at pose','good'];
}
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const sub=(a,b)=>a.map((x,i)=>x-b[i]), add=(a,b)=>a.map((x,i)=>x+b[i]), mul=(a,s)=>a.map(x=>x*s);
const apply=(m,p)=>m.slice(0,3).map(r=>dot(r,p)+r[3]);
let low=[Infinity,Infinity,Infinity],high=low.map(x=>-x);
function include(p){p.forEach((x,i)=>{low[i]=Math.min(low[i],x);high[i]=Math.max(high[i],x)})}
for(const c of cases){
  const fixed=c.inputs.fixed.aabb_mm,box=c.inputs.moving.aabb_mm;
  include(fixed.slice(0,3));include(fixed.slice(3));
  for(const s of c.samples)for(let j=0;j<8;j++)
    include(apply(s.transform_row_major,[box[(j&1)*3],box[1+((j>>1)&1)*3],box[2+(j>>2)*3]]));
}
const center=mul(add(low,high),.5), extent=Math.hypot(...sub(high,low));
let az=-.44, elev=.82, zoom=1, pan=[0,0], mode='iso', dual=cases.length>1, frame=0,playing=false,raf=0;
const layers={moving:true,fixed:true,overlap:true};
const qAt=i=>cases[0].samples[i].q;
const active=()=>dual?cases:cases.slice(0,1);
const violations=()=>Array.from({length:frames},(_,i)=>i).filter(i=>active().some(c=>state(c.samples[i])[1]==='bad'));
let largest=0;
for(let i=0;i<frames;i++){
  const v=cases[0].samples[i].common_volume_mm3;
  if(v>largest){largest=v;frame=i}
}
if(!largest)frame=violations()[0]??Math.floor(last/2);
const stages=cases.map((c,i)=>{
  const div=el('div','',$('stages'),i?'case b':'case');
  const canvas=el('canvas','',div);canvas.tabIndex=0;
  canvas.setAttribute('aria-label',title(c)+' 3D. Drag to orbit, Shift-drag to pan, scroll to zoom. Arrow keys rotate.');
  const head=el('div','',div,'casehead');
  el('span',i?'B':'A',head,'letter');el('strong',title(c),head);
  const badge=el('span','',head,'badge');
  const stats=el('div','',div,'stats');
  function metric(name){const block=el('div','',stats);el('small',name,block);return el('b','',block)}
  return {div,canvas,badge,gap:metric('Gap · mm'),volume:metric('Overlap · mm³'),buffer:document.createElement('canvas')};
});
document.title='SweepGauge · '+cases.map(title).join(' / ');
$('seek').max=last;
$('limit').textContent='Limit '+fmt(checks.required_gap_mm)+' mm';
$('policy').textContent='Sampled poses only · Between poses unverified';
$('modes').hidden=cases.length===1;

// Orthographic model-to-view basis. Use a per-pixel depth buffer, including self occlusion.
function drawStage(view,c){
  const s=c.samples[frame],canvas=view.canvas;
  const [label,cls]=state(s);
  view.badge.textContent=label;view.badge.className='badge '+cls;
  view.gap.textContent=fmt(s.gap_for_policy_mm);view.volume.textContent=fmt(s.common_volume_mm3);
  view.volume.style.color=s.geometry_state==='OVERLAP'?hot:'';
  const scale=Math.min(Math.max(1.65,devicePixelRatio||1),playing?1:2,Math.sqrt(1800000/Math.max(1,canvas.clientWidth*canvas.clientHeight)));
  const w=Math.round(canvas.clientWidth*scale),h=Math.round(canvas.clientHeight*scale);
  if(!w||!h)return;
  if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h}
  const ctx=canvas.getContext('2d'),cx=w*(.5+pan[0]),cy=h*(.48+pan[1]);
  const u=[Math.cos(az),Math.sin(az),0],v=[-Math.sin(az)*Math.sin(elev),Math.cos(az)*Math.sin(elev),Math.cos(elev)];
  const n=[Math.sin(az)*Math.cos(elev),-Math.cos(az)*Math.cos(elev),Math.sin(elev)];
  const k=Math.min(w*.95,h*1.20)*zoom/extent;
  const project=p=>{const d=sub(p,center);return [cx+k*dot(d,u),cy-k*dot(d,v),k*dot(d,n)]};
  function line(a,b,color,thickness=1){
    ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);
    ctx.strokeStyle=color;ctx.lineWidth=thickness*scale;ctx.stroke()
  }
  function circle(p,r,color){ctx.fillStyle=color;ctx.beginPath();ctx.arc(p[0],p[1],r*scale,0,Math.PI*2);ctx.fill()}
  ctx.clearRect(0,0,w,h);
  const step=10**Math.floor(Math.log10(extent/zoom/6)), spacing=step*k<17*scale?step*5:step;
  const grid=spacing*80;
  for(let t=-80;t<=80;t++){
    const d=t*spacing,color=t%5?'#9abed211':'#9abed221';
    const point=(x,y)=>project([center[0]+x,center[1]+y,low[2]-extent*.025]);
    line(point(d,-grid),point(d,grid),color,.75);line(point(-grid,d),point(grid,d),color,.75)
  }
  if(view.w!==w||view.h!==h){
    view.buffer.width=w;view.buffer.height=h;view.w=w;view.h=h;
    view.depth=new Float32Array(w*h);view.face=new Uint8Array(w*h);
    view.image=ctx.createImageData(w,h)
  }
  const depth=view.depth,face=view.face,px=view.image.data;
  depth.fill(-Infinity);face.fill(0);px.fill(0);
  function solid(mesh,m,color,layer){
    const xyz=mesh.v,tri=mesh.t,points=new Float64Array(xyz.length);
    for(let i=0;i<xyz.length;i+=3){
      let p=[xyz[i],xyz[i+1],xyz[i+2]];if(m)p=apply(m,p);
      const projected=project(p);
      points[i]=projected[0];points[i+1]=projected[1];points[i+2]=projected[2];
    }
    for(let i=0;i<tri.length;i+=3){
      const a=tri[i]*3,b=tri[i+1]*3,d=tri[i+2]*3;
      const x=points[a],y=points[a+1],z=points[a+2];
      const bx=points[b]-x,by=points[b+1]-y,bz=points[b+2]-z;
      const dx=points[d]-x,dy=points[d+1]-y,dz=points[d+2]-z;
      const det=bx*dy-by*dx;if(Math.abs(det)<1e-10)continue;
      const x0=Math.max(0,Math.floor(x+Math.min(0,bx,dx))),x1=Math.min(w-1,Math.ceil(x+Math.max(0,bx,dx)));
      const y0=Math.max(0,Math.floor(y+Math.min(0,by,dy))),y1=Math.min(h-1,Math.ceil(y+Math.max(0,by,dy)));
      const nx=by*dz-bz*dy,ny=bz*dx-bx*dz,inv=Math.sign(det)/Math.hypot(nx,ny,det);
      const light=(nx*.39-ny*.38+det*.83)*inv, spec=55*Math.pow(Math.max(0,(nx*.19-ny*.21+det*.958)*inv),28);
      const l=.39+.60*Math.max(0,light)+.08*det*inv;
      const r=color[0]*l+spec,g=color[1]*l+spec,bl=color[2]*l+spec;
      const bc=dy/det,br=-dx/det,dc=-by/det,dr=bx/det;
      for(let j=y0;j<=y1;j++){
        let t=(x0+.5-x)*bc+(j+.5-y)*br,f=(x0+.5-x)*dc+(j+.5-y)*dr;
        for(let h1=x0,idx=j*w+x0;h1<=x1;h1++,idx++,t+=bc,f+=dc){
          if(t< -1e-7||f< -1e-7||t+f>1.0000001)continue;
          const dep=z+t*bz+f*dz+(layer===3?extent*k*3:0);
          if(dep<=depth[idx])continue;
          depth[idx]=dep;face[idx]=layer;
          const off=idx*4;
          px[off]=r;px[off+1]=g;px[off+2]=bl;px[off+3]=255
        }
      }
    }
  }
  if(layers.fixed)solid(c.fixed,null,[156,177,205],1);
  if(layers.moving)solid(c.moving,s.transform_row_major,[50,205,183],2);
  if(layers.overlap&&s.intersection)solid(s.intersection,null,[255,68,67],3);
  // Silhouettes and depth breaks reveal drilled holes, internal walls and hidden intersections.
  for(let j=w;j<face.length-w;j++){
    if(!face[j])continue;
    const off=4*j;
    if(face[j]!==face[j-1]||face[j]!==face[j-w]||depth[j]-depth[j-1]>5||depth[j]-depth[j-w]>5){
      const plus=face[j]===3?100:38;
      px[off]+=plus;px[off+1]+=plus;px[off+2]+=plus
    }else if(face[j]!==face[j+1]||face[j]!==face[j+w]||depth[j+1]-depth[j]>5||depth[j+w]-depth[j]>5){
      px[off]*=.56;px[off+1]*=.56;px[off+2]*=.56
    }
  }
  view.buffer.getContext('2d').putImageData(view.image,0,0);
  ctx.save();ctx.shadowColor='#000b';ctx.shadowBlur=17*scale;ctx.shadowOffsetY=10*scale;
  ctx.drawImage(view.buffer,0,0);ctx.restore();
  if($('path').getAttribute('aria-pressed')==='true'){
    if(!view.tip){
      const v=c.moving.v,axis=motion.axis;
      let best=-1;
      for(let j=0;j<v.length;j+=3){
        const p=v.slice(j,j+3),r=sub(p,motion.origin_mm||center);
        const d=dot(r,r)-dot(r,axis)**2;
        if(d>best){best=d;view.tip=p}
      }
    }
    const pts=c.samples.map(row=>project(apply(row.transform_row_major,view.tip)));
    ctx.save();ctx.setLineDash([4*scale,4*scale]);ctx.beginPath();
    pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.strokeStyle='#fff';ctx.lineWidth=1.5*scale;ctx.stroke();ctx.restore();
    for(const p of [pts[0],pts[last],pts[frame]]){
      circle(p,5,'#13222f');circle(p,3.5,'#ffffff')
    }
    circle(pts[frame],2.4,mint);
    if(motion.origin_mm){
      const pivot=project(motion.origin_mm);
      line(pivot,pts[frame],'#e1fcff99',1);circle(pivot,5,'#101a26');circle(pivot,3,mint)
    }
  }
  if(s.witness&&s.gap_for_policy_mm>0&&s.trust_distance&&layers.fixed&&layers.moving){
    const a=project(s.witness.moving_mm),b=project(s.witness.fixed_mm);
    line(a,b,'#131c28',4);line(a,b,gold,1.7);
    for(const p of [a,b]){circle(p,4,'#192335');circle(p,2.6,gold)}
  }
  const base=[w-50*scale,h-48*scale];
  ctx.font='bold '+11*scale+'px Segoe UI, sans-serif';ctx.textAlign='center';
  for(let i=0;i<3;i++){
    const color=['#ff918d','#75e3b8','#86baff'][i],delta=mul([u[i],-v[i]],25*scale),tip=add(base,delta);
    line(base,tip,color,1.6);circle(tip,2,color);ctx.fillStyle=color;
    ctx.fillText('XYZ'[i],base[0]+1.4*delta[0],base[1]+1.4*delta[1]+4*scale)
  }
  circle(base,3,'#ccd8ea')
}
function drawPlot(){
  const canvas=$('chart'),w=canvas.clientWidth,h=canvas.clientHeight,ratio=Math.min(2,devicePixelRatio||1);
  if(!w||!h)return;
  canvas.width=w*ratio;canvas.height=h*ratio;
  const g=canvas.getContext('2d');g.scale(ratio,ratio);
  const left=55,right=w-23,top=18,bottom=h-25,limit=checks.required_gap_mm;
  const gaps=active().map(c=>c.samples.map(s=>s.trust_distance?s.gap_for_policy_mm:null));
  const max=Math.max(limit,...gaps.flat().filter(Number.isFinite))*1.12;
  const x=i=>left+i/last*(right-left),y=v=>bottom-v/max*(bottom-top);
  const segment=(x0,y0,x1,y1,color,width=1)=>{
    g.beginPath();g.moveTo(x0,y0);g.lineTo(x1,y1);g.strokeStyle=color;g.lineWidth=width;g.stroke()
  };
  g.font="11px Consolas, monospace";g.textAlign='right';g.fillStyle='#a3b1c4';
  for(let j=0;j<=3;j++){
    const value=j*max/3,b=y(value);
    segment(left,b,right,b,'#2a3441');
    g.fillText(String(+value.toPrecision(3)),left-9,b+4)
  }
  g.textAlign='center';
  const ticks=w<550?4:8;
  for(let j=0;j<=ticks;j++){
    const a=x(j*last/ticks);
    segment(a,top,a,bottom,'#202a37');
    g.fillText(String(+(qAt(0)+j/ticks*(qAt(last)-qAt(0))).toPrecision(4))+unit,a,h-6)
  }
  g.setLineDash([5,5]);segment(left,y(limit),right,y(limit),gold);g.setLineDash([]);
  segment(x(frame),top,x(frame),bottom,'#f1f7ff98',1.25);
  gaps.forEach((arr,j)=>{
    const color=j?blue:mint;
    arr.forEach((v,i)=>{
      if(v===null){
        g.fillStyle=gold;g.fillText('?',x(i),top);return
      }
      const kind=state(cases[j].samples[i])[1],point=kind==='bad'?hot:kind==='warn'?gold:color;
      if(i&&arr[i-1]!==null){
        const negative=kind==='bad'&&state(cases[j].samples[i-1])[1]==='bad';
        if(j)g.setLineDash([6,3]);
        segment(x(i-1),y(arr[i-1]),x(i),y(v),negative?hot:color,1.8);
        g.setLineDash([])
      }
      g.fillStyle=point;g.beginPath();g.arc(x(i),y(v),i===frame?5:1.9,0,Math.PI*2);g.fill();
      if(i===frame){g.strokeStyle='#fff';g.lineWidth=1.6;g.stroke()}
    })
  });
}
function draw(){
  active().forEach((c,i)=>drawStage(stages[i],c));
  $('seek').value=frame;
  $('seek').setAttribute('aria-valuetext',String(qAt(frame))+unit);
  $('angle').textContent=fmt(qAt(frame))+unit;
  $('count').textContent=(frame+1)+' / '+frames;
  drawPlot()
}
let queued=false;
function redraw(){if(!queued){queued=true;requestAnimationFrame(()=>{queued=false;draw()})}}
function play(value){
  cancelAnimationFrame(raf);playing=value;
  $('play').replaceChildren(icon(value?'pause':'play'));
  $('play').setAttribute('aria-label',value?'Pause':'Play');
  if(!value){redraw();return}
  if(frame===last){frame=0;draw()}
  const start=performance.now(),initial=frame,rate=+$('speed').value*last/6500;
  function tick(now){
    const next=Math.min(last,initial+Math.floor((now-start)*rate));
    if(next!==frame){frame=next;draw()}
    if(frame===last)play(false);else raf=requestAnimationFrame(tick)
  }
  raf=requestAnimationFrame(tick)
}
function seek(i){play(false);frame=Math.max(0,Math.min(last,Math.round(i)));redraw()}
function setMode(both){
  dual=both&&cases.length>1;
  stages.forEach((v,i)=>v.div.hidden=!!i&&!dual);
  $('stages').classList.toggle('dual',dual);
  $('single').setAttribute('aria-pressed',!dual);$('compare').setAttribute('aria-pressed',dual);
  $('keys').replaceChildren();
  active().forEach((c,i)=>{
    const label=el('span',String.fromCharCode(65+i),$('keys'),i?'b':'a');label.prepend(el('i',''));
    label.title=title(c)
  });
  $('jump').disabled=!violations().length;redraw()
}
function camera(key){
  mode=key;
  for(const k of ['iso','top','front'])$(k).setAttribute('aria-pressed',k===key);
  if(key==='iso'){az=-.44;elev=.82}
  if(key==='top'){az=0;elev=Math.PI/2}
  if(key==='front'){az=0;elev=0}
  if(key){pan=[0,0];zoom=1}redraw()
}
function orbit(dx,dy){camera('');az+=dx*.009;elev=Math.max(-Math.PI/2,Math.min(Math.PI/2,elev+dy*.009))}
function magnify(f){zoom=Math.max(.18,Math.min(16,zoom*f));redraw()}
for(const key of ['iso','top','front'])$(key).onclick=()=>camera(key);
$('fit').onclick=()=>camera('iso');$('minus').onclick=()=>magnify(.8);$('plus').onclick=()=>magnify(1.25);
$('compare').onclick=()=>setMode(true);$('single').onclick=()=>setMode(false);
$('seek').oninput=e=>seek(+e.target.value);
$('back').onclick=()=>seek(frame-1);$('next').onclick=()=>seek(frame+1);
$('play').onclick=()=>play(!playing);
$('speed').onchange=()=>{if(playing)play(true)};
$('jump').onclick=()=>{const v=violations();if(v.length)seek(v.find(i=>i>frame)??v[0])};
$('path').onclick=()=>{
  $('path').setAttribute('aria-pressed',$('path').getAttribute('aria-pressed')!=='true');redraw()
};
for(const key in layers)$(key).onclick=()=>{
  layers[key]=!layers[key];$(key).setAttribute('aria-pressed',layers[key]);redraw()
};
for(const {canvas} of stages){
  const pointers=new Map();
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);pointers.set(e.pointerId,[e.clientX,e.clientY])
  };
  canvas.onpointermove=e=>{
    if(!pointers.has(e.pointerId))return;
    const p=pointers.get(e.pointerId),q=[e.clientX,e.clientY],d=sub(q,p);
    pointers.set(e.pointerId,q);
    if(pointers.size===2){
      const other=[...pointers.values()].find(x=>x!==q);
      magnify(Math.hypot(...sub(q,other))/Math.max(1,Math.hypot(...sub(p,other))))
    }else if(e.shiftKey||e.buttons===2){
      pan=add(pan,[d[0]/canvas.clientWidth,d[1]/canvas.clientHeight]);redraw()
    }else orbit(...d)
  };
  canvas.onlostpointercapture=canvas.onpointercancel=canvas.onpointerup=e=>pointers.delete(e.pointerId);
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onwheel=e=>{e.preventDefault();magnify(Math.exp(-.001*e.deltaY))};
  canvas.ondblclick=()=>camera('iso');
  canvas.onkeydown=e=>{
    const dir={ArrowLeft:[-10,0],ArrowRight:[10,0],ArrowUp:[0,-10],ArrowDown:[0,10]}[e.key];
    if(dir){e.preventDefault();orbit(...dir)}
  }
}
function plotSeek(e){
  const rect=$('chart').getBoundingClientRect();
  seek((e.clientX-rect.left-55)*last/(rect.width-78))
}
$('chart').onpointerdown=e=>{$('chart').setPointerCapture(e.pointerId);plotSeek(e)};
$('chart').onpointermove=e=>{if(e.buttons===1)plotSeek(e)};
window.onkeydown=e=>{
  if($('dialog').open||e.ctrlKey||e.altKey||e.metaKey||e.target.matches('input,select,button'))return;
  if(e.key===' '){e.preventDefault();play(!playing)}
  if(e.key.toLowerCase()==='r')camera('iso');
  if(e.key==='+'||e.key==='=')magnify(1.25);if(e.key==='-')magnify(.8);
  if(e.key==='[')seek(frame-1);if(e.key===']')seek(frame+1)
};
function popup(title){
  play(false);$('dtitle').textContent=title;$('details').replaceChildren();$('dialog').showModal();return $('details')
}
$('close').onclick=()=>$('dialog').close();
$('info').onclick=()=>{
  const root=popup('Review details');
  el('p','Drag either model to orbit. Shift-drag or right-drag to pan. Scroll or pinch to zoom. Double-click to reset. Focus a model and use arrow keys to orbit. Select a graph point to inspect it.',root);
  el('p','Moving solids are teal. The red overlay shows the common volume through both parts. Gold endpoints mark a measured nearest pair when available. Path connects the sampled positions of a mesh vertex far from the axis. Hiding a layer does not change the measurements.',root);
  el('p',frames+' uniformly spaced measurements per case. Lines connect samples for navigation only. No continuous clearance or physical fit is guaranteed. Use the check command for interval evidence.',root);
  el('p','Motion · '+motion.kind+' · '+qAt(0)+unit+' to '+qAt(last)+unit+' · axis ['+motion.axis.join(', ')+']'+(motion.origin_mm?' · pivot ['+motion.origin_mm.join(', ')+'] mm':''),root);
  el('p','Required gap '+checks.required_gap_mm+' mm · numerical allowance '+checks.numerical_allowance_mm+' mm · contact band '+checks.contact_band_mm+' mm · volume cutoff '+checks.volume_tolerance_mm3+' mm³.',root);
  cases.forEach(c=>{
    el('h3',title(c),root);
    const count=type=>c.samples.filter(s=>state(s)[1]===type).length;
    el('p',count('bad')+' below limit · '+count('warn')+' uncertain · '+count('good')+' clear at pose',root);
    for(const key of ['moving','fixed']){
      const part=c.inputs[key];
      el('p',key+' · '+part.file+' · '+fmt(part.volume_mm3)+' mm³ · display deflection '+fmt(c[key].deflection_mm)+' mm',root);
      el('code','SHA-256 '+part.sha256,root)
    }
  });
  el('p','SweepGauge '+data.version+' · OCP '+data.kernel+' · rendered triangles approximate the solids. All measurements use the STEP geometry.',root)
};
$('table').onclick=()=>{
  const root=popup('Measured poses');
  el('p','Select a coordinate to inspect that pose. Gap in mm, overlap in mm³. A dash means unavailable.',root);
  const table=el('table','',root),head=el('tr','',table);
  el('th',motion.kind==='revolute'?'Angle':'Travel',head);
  active().forEach((c,i)=>el('th',(i?'B':'A')+' · '+title(c),head));
  for(let i=0;i<frames;i++){
    const row=el('tr','',table);
    el('button',String(qAt(i))+unit,el('td','',row)).onclick=()=>{$('dialog').close();seek(i)};
    active().forEach(c=>{
      const s=c.samples[i];el('td',state(s)[0]+' · '+(s.gap_for_policy_mm??'—')+' / '+(s.common_volume_mm3??'—')+(s.error_code?' · '+s.error_code:''),row)
    })
  }
};
function download(blob,name){
  const a=el('a','');a.download=name;a.href=URL.createObjectURL(blob);a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
$('export').onclick=()=>{
  const root=popup('Export review');
  el('p','The HTML includes the display geometry and measurements for all cases. Share it only with authorized recipients. The JSON contains the measured poses without display meshes.',root);
  el('button','Standalone HTML',root).onclick=()=>download(new Blob([original],{type:'text/html'}),'sweepgauge-review.html');
  el('button','Measurements JSON',root).onclick=()=>{
    const clean={...data,cases:cases.map(c=>({name:c.name,inputs:c.inputs,samples:c.samples.map(({intersection,...rest})=>rest)}))};
    download(new Blob([JSON.stringify(clean,null,2)],{type:'application/json'}),'sweepgauge-measurements.json')
  };
  el('button','Current view PNG',root).onclick=()=>{
    const list=stages.filter(v=>!v.div.hidden),image=document.createElement('canvas');
    image.width=list.reduce((a,v)=>a+v.canvas.width,0);image.height=list[0].canvas.height;
    const ctx=image.getContext('2d');ctx.fillStyle='#131f2c';ctx.fillRect(0,0,image.width,image.height);
    let x=0;
    list.forEach(({canvas,badge,gap,volume},i)=>{
      ctx.drawImage(canvas,x,0);ctx.fillStyle='white';ctx.font='bold 14px sans-serif';
      ctx.fillText(title(cases[i])+' · '+fmt(qAt(frame))+unit+' · '+badge.textContent,x+16,25,canvas.width-32);
      ctx.fillText('Gap '+gap.textContent+' mm · Overlap '+volume.textContent+' mm³',x+16,image.height-21,canvas.width-90);
      x+=canvas.width
    });
    image.toBlob(blob=>download(blob,'sweepgauge-pose.png'))
  }
};
document.addEventListener('visibilitychange',()=>{if(document.hidden)play(false)});
new ResizeObserver(redraw).observe($('stages'));
window.addEventListener('resize',redraw);
window.addEventListener('beforeprint',()=>{play(false);draw()});
play(false);camera('iso');setMode(dual);draw();
