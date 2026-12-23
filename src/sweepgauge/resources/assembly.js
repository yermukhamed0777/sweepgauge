"use strict";
const $=id=>document.getElementById(id), data=JSON.parse($("data").textContent);
const {parts,frames,meshes,pairs,representative:rep}=data, canvas=$("view"), ctx=canvas.getContext("2d");
const fmt=n=>n==null?"unknown":String(+n.toPrecision(7)), unit=q=>q==="deg"?"°":" mm";
const label=s=>s==="SCREENED_UNDER_ASSUMPTIONS"?"Screened under assumptions":s;
const tag=(el,s)=>{el.className="tag "+s; el.textContent=label(s)};
const el=(type,parent,text)=>{const node=document.createElement(type);node.textContent=text;parent.appendChild(node);return node};
const priority={FAIL:0,BUDGET_SHORTFALL:0.5,UNRESOLVED:1,SCREENED_UNDER_ASSUMPTIONS:2};
function heatColor(gap,target,ramp){
 const raw=target>0?gap/target:(gap>0?2:0);
 const k=Number.isFinite(raw)?Math.min(2,Math.max(0,raw)):0,j=k>=1?1:0;
 return ramp[j].map((n,h)=>n+(ramp[j+1][h]-n)*(k-j));
}
pairs.sort((a,b)=>priority[a.status]-priority[b.status]);
let selected=pairs.find(p=>p.a===rep.pair[0]&&p.b===rep.pair[1]), yaw=-.88,pitch=.68,zoom=1,isolated=false,timer;
$("name").textContent=data.name;
tag($("status"),data.status);
$("summary").textContent=[parts.length+" parts",pairs.length+" pairs",data.counts.FAIL+" failing",
 data.counts.BUDGET_SHORTFALL+" shortfalls",data.counts.UNRESOLVED+" unresolved",data.evaluations+" measurements","Required gap "+fmt(data.checks.required_gap_mm)+" mm"].join("   ·   ");
$("export").textContent="Exported pose at t = "+rep.t+" for "+rep.pair.join(" / ")+".";
$("time").max=frames.length-1;
function world(m,x,y,z){return [0,1,2].map(i=>m[i][0]*x+m[i][1]*y+m[i][2]*z+m[i][3])}
let center,diameter;
function fit(){
 const f=frames[+$("time").value],lo=[Infinity,Infinity,Infinity],hi=lo.map(x=>-x);
 for(const part of parts){
  if(isolated&&part.id!==selected.a&&part.id!==selected.b)continue;
  const bounds=part.aabb_mm;
  for(const i of [0,3])for(const j of [1,4])for(const k of [2,5]){
   world(f.poses[part.id],bounds[i],bounds[j],bounds[k]).forEach((v,r)=>{lo[r]=Math.min(lo[r],v);hi[r]=Math.max(hi[r],v)});
  }
 }
 center=lo.map((v,i)=>(v+hi[i])/2);
 diameter=Math.hypot(...lo.map((v,i)=>hi[i]-v));
}
function draw(){
 const f=frames[+$("time").value],w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(2,devicePixelRatio);
 canvas.width=w*d;canvas.height=h*d;ctx.scale(d,d);
 fit();
 const s=zoom*Math.min(w,h)*.94/diameter,c=Math.cos(yaw),a=Math.sin(yaw),b=Math.sin(pitch),e=Math.cos(pitch);
 ctx.strokeStyle="#ffffff14";ctx.lineWidth=1;
 for(let i=0;i<w;i+=32){ctx.beginPath();ctx.moveTo(i,0);ctx.lineTo(i,h);ctx.stroke()}
 for(let i=0;i<h;i+=32){ctx.beginPath();ctx.moveTo(0,i);ctx.lineTo(w,i);ctx.stroke()}
 const layer=data.surface;
 const active=layer&&f.t===layer.t&&layer.pair.includes(selected.a)&&layer.pair.includes(selected.b);
 if(layer){
  $("scale").textContent=layer.pair.join(" / ")+" · t = "+layer.t+" · Target "+fmt(layer.target_mm)+" mm · "+(active?"Surface colors active":"Select Surface pose to restore colors");
 }
 const faces=[];
 for(const [id,mesh] of Object.entries(active?layer.fields:meshes)){
  if(active&&$("faceSide").value&&id!==$("faceSide").value)continue;
  const key=id===selected.a?1:id===selected.b?2:0;
  if(isolated&&!key)continue;
  const vs=[],v=mesh.v,t=mesh.t,m=f.poses[id];
  for(let i=0;i<v.length;i+=3){
   let [x,y,z]=world(m,v[i],v[i+1],v[i+2]);x-=center[0];y-=center[1];z-=center[2];
   const r=a*x+c*y;
   vs.push([w/2+s*(c*x-a*y),h/2-s*(b*r+e*z),s*(b*z-e*r)]);
  }
  for(let i=0;i<t.length;i+=3){
   const p=vs[t[i]],q=vs[t[i+1]],r=vs[t[i+2]];
   const u=q.map((x,j)=>x-p[j]),v2=r.map((x,j)=>x-p[j]);
   const nx=u[1]*v2[2]-u[2]*v2[1],ny=u[2]*v2[0]-u[0]*v2[2],nz=u[0]*v2[1]-u[1]*v2[0];
   const l=Math.hypot(nx,ny,nz)||1,shade=.54+.45*Math.abs((.25*nx-.52*ny+.81*nz)/l);
   const ramp=[[245,61,65],[255,219,95],[50,172,250]];
   let base=[[164,193,220],[103,242,215],[255,167,106]][key];
   if(active)base=heatColor(mesh.samples[i/3].gap_mm,layer.target_mm,ramp);
   const col=base.map(n=>Math.round(n*(active?1:shade)));
   faces.push([p[2]+q[2]+r[2],p,q,r,"rgb("+col.join(",")+")"]);
  }
 }
 faces.sort((x,y)=>x[0]-y[0]);
 ctx.lineWidth=.55;
 for(const [,p,q,r,color] of faces){
  ctx.beginPath();ctx.moveTo(p[0],p[1]);ctx.lineTo(q[0],q[1]);ctx.lineTo(r[0],r[1]);ctx.closePath();
  ctx.fillStyle=color;ctx.strokeStyle=color;ctx.fill();ctx.stroke();
 }
 if(!faces.length){ctx.fillStyle="white";ctx.fillText("Preview unavailable. See STEP files.",18,35)}
 $("position").textContent="t = "+fmt(f.t);
 $("joints").replaceChildren();
 for(const p of parts)if(p.values.length){
  const j=Math.min(Math.floor(f.t),p.values.length-2),k=f.t-j;
  el("span",$("joints"),p.id+" "+fmt((1-k)*p.values[j]+k*p.values[j+1])+unit(p.unit));
 }
 const m=selected.critical;
 $("details").textContent=(f.t===m.t?"At critical sample":"Selected pair’s critical sample")+" · t = "+m.t+" · "+m.geometry+
  " · gap "+fmt(m.gap_mm)+" mm · common volume "+fmt(m.volume_mm3)+" mm³";
}
function stop(){clearInterval(timer);timer=null;$("play").textContent="Play"}
function jump(){stop();$("time").value=frames.findIndex(f=>f.t===selected.critical.t);draw()}
const cells=[];
function paint(btn,state,margin){
 const screened=state==="SCREENED_UNDER_ASSUMPTIONS";
 const required=data.checks.required_gap_mm,ratio=required>0?margin/required:(margin>0?1:0);
 btn.style.background=screened?("hsl(163 53% "+(92-34*Math.min(1,Number.isFinite(ratio)?ratio:1))+"%)"):
   state==="FAIL"?"#ffaba5":state==="BUDGET_SHORTFALL"?"#ffdb88":"#dce3ea";
 btn.textContent=screened?fmt(margin):state==="FAIL"?"F":state==="BUDGET_SHORTFALL"?"S":"?";
}
function matrix(){
 const table=$("matrix"),head=el("tr",table,"");
 el("th",head,"mm");
 for(const part of parts)el("th",head,part.id);
 for(const a of parts){
  const tr=el("tr",table,"");
  el("th",tr,a.id);
  for(const b of parts){
   const td=el("td",tr,"");
   if(a===b){td.textContent="—";continue}
   const p=pairs.find(v=>(v.a===a.id&&v.b===b.id)||(v.b===a.id&&v.a===b.id));
   const btn=el("button",td,"");
   paint(btn,p.status,p.margin_mm);
   btn.title=a.id+" / "+b.id+" · "+label(p.status)+(p.margin_mm==null?"":" · "+fmt(p.margin_mm)+" mm");
   btn.setAttribute("aria-label",btn.title);
   btn.onclick=()=>{selected=p;$("filter").value="";list();jump()};
   cells.push([btn,p]);
  }
 }
}
function heat(){
 for(const [btn,p] of cells)btn.setAttribute("aria-pressed",String(selected===p));
 const p=selected;
 $("pairName").textContent=p.a+" / "+p.b+" · "+label(p.status);
 $("stack").textContent="Nominal "+label(p.nominal_status)+" · Target "+fmt(p.target_mm)+" mm · Stack "+fmt(p.budget_mm)+" mm"+
   p.terms.map(v=>" · "+v.part+" "+v.source+" "+fmt(v.mm)).join("");
 $("bands").replaceChildren();
 for(const x of p.intervals){
  const btn=el("button",$("bands"),"");
  paint(btn,x.heat,x.margin_mm);
  if(x.margin_mm!=null)btn.textContent="+";
  btn.style.flexGrow=String(x.hi-x.lo);
  btn.title="t = "+x.lo+" to "+x.hi+" · "+label(x.heat)+(x.margin_mm==null?"":" · Reserve "+fmt(x.margin_mm)+" mm");
  btn.setAttribute("aria-label",btn.title);
  btn.onfocus=btn.onmouseenter=btn.onclick=()=>{$("reading").textContent=btn.title};
  if(x.lo<=p.critical.t&&p.critical.t<=x.hi)$("reading").textContent=btn.title;
 }
}
matrix();
if(data.surface){
 $("surfaceFile").href="surface.csv";
 $("surface").hidden=false;
 for(const k of data.surface.pair)el("option",$("faceSide"),k).value=k;
 $("faceSide").onchange=draw;
 $("showField").onclick=()=>{
   selected=pairs.find(p=>data.surface.pair.includes(p.a)&&data.surface.pair.includes(p.b));
   $("filter").value="";list();jump();
 };
}
function list(){
 heat();
 const box=$("pairs");box.replaceChildren();
 for(const p of pairs){
  if($("filter").value&&p.status!==$("filter").value)continue;
  const btn=el("button",box,"");
  btn.setAttribute("aria-pressed",String(p===selected));
  el("b",btn,p.a+" / "+p.b);
  tag(el("span",btn,""),p.status);
  el("small",btn,"t = "+p.critical.t+" · "+p.evaluations+" measurements");
  btn.onclick=()=>{selected=p;list();jump()};
 }
 if(!box.children.length)el("p",box,"No matching pairs");
 $("one").textContent=selected.a;$("two").textContent=selected.b;
}
$("filter").onchange=list;
$("jump").onclick=jump;
$("time").oninput=()=>{stop();draw()};
$("play").onclick=()=>{
 if(timer)return stop();
 $("play").textContent="Pause";
 timer=setInterval(()=>{$("time").value=(+$("time").value+1)%frames.length;draw()},75);
};
$("isolate").onclick=()=>{isolated=!isolated;$("isolate").setAttribute("aria-pressed",String(isolated));draw()};
$("reset").onclick=()=>{yaw=-.88;pitch=.68;zoom=1;draw()};
canvas.onpointerdown=ev=>canvas.setPointerCapture(ev.pointerId);
canvas.onpointermove=ev=>{if(canvas.hasPointerCapture(ev.pointerId)){yaw+=ev.movementX*.01;pitch+=ev.movementY*.01;draw()}};
canvas.onwheel=ev=>{ev.preventDefault();zoom=Math.min(12,Math.max(.25,zoom*Math.exp(-ev.deltaY*.001)));draw()};
window.addEventListener("resize",draw);
if(data.surface)$("showField").click();else {list();jump()}
