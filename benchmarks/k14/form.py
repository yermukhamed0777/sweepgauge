"""Create a local field-entry form without any predictions or answers."""

import json
from pathlib import Path

from bench import FIELDS, SETUP, TRIALS

template = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>SweepGauge · Bench observations</title>
<style>
*{box-sizing:border-box}body{font:16px/1.5 system-ui;margin:0;background:#eff5f5;color:#132c40}
main{max-width:950px;margin:auto;padding:24px}h1{font-size:clamp(26px,5vw,40px);line-height:1.1;margin:12px 0}
b,legend{color:#006b63}legend{font-size:20px;font-weight:bold}
fieldset{border:1px solid #becfce;border-radius:14px;background:white;min-width:0;margin:24px 0;padding:18px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr));gap:15px}
label{display:flex;flex-direction:column;justify-content:end;font-size:14px;font-weight:600}
small{color:#486272;font-weight:400}input,select,textarea,button{font:inherit;color:inherit;border:1px solid #9bb3b3;border-radius:7px;background:#f9fbfb;padding:10px;margin-top:5px;width:100%;min-width:0}
textarea{min-height:76px}button{color:#fff;background:#006b63;border:none;cursor:pointer;font-size:16px;font-weight:600}
:focus-visible{outline:3px solid #007c74;outline-offset:2px}label.check{display:block}input[type=checkbox]{width:18px;height:18px;vertical-align:middle}output{display:block;margin-top:12px}p{max-width:75ch}
</style></head><body><main>
<b>SWEEPGAUGE &nbsp; / &nbsp; K14 &nbsp; / &nbsp; FIELD RECORD</b>
<h1>First contact measurements</h1>
<p>Use your paper log. All lengths are in millimetres, angles in signed degrees. The ranges describe this fixture. Do not adjust a reading to fit. Keep out-of-range attempts on paper for review.</p>
<p>Offline only. This form saves nothing until you download the file. It contains no predicted outcomes.</p>
<form id="f" autocomplete="off">
<fieldset><legend>Specimen</legend>
<label>Session ID or date (no personal details needed)<input id="specimen" maxlength="80" required pattern=".*\S.*"></label>
<label>Equipment, resolution, material, setup issues and how you chose the error allowances<textarea id="notes" maxlength="2000" required></textarea></label>
</fieldset>
<fieldset><legend>Dimensions and error allowances</legend>
<p>Read both 100 mm bars on each sheet. Upper and lower are measured from the pointer centerline with the strip pointing right. Record maximum one-sided errors, including alignment and print distortion. Use the larger of pivot movement and guide slack.</p>
<div class="grid" id="global"></div></fieldset>
<div id="sets"></div>
<label class="check"><input type="checkbox" required> These are my physical observations. I kept the stop still, the guide straight and the pivot fixed during each run. I recorded invalid attempts separately.</label>
<button>Download observations (.json)</button><output id="status" aria-live="polite"></output>
</form><noscript>JavaScript is required to export the readings.</noscript></main>
<script>
const fields=__FIELDS__, setup=__SETUP__, trials=__TRIALS__;
const $=id=>document.getElementById(id);
function node(parent,tag,label){
 const n=document.createElement(tag);n.textContent=label;parent.append(n);return n
}
function entry(parent,id,[name,lo,hi]){
 const label=node(parent,"label",name);node(label,"small",lo+" to "+hi);
 const x=node(label,"input","");Object.assign(x,{id,type:"number",required:true,step:"any",min:lo,max:hi})
}
for(const k in fields)entry($("global"),k,fields[k]);
for(let i=1;i<=3;i++){
 const group=node($("sets"),"fieldset","");node(group,"legend","Setup "+i);
 node(group,"p","A is the near stop. B is the far control. C is on the slide board. Measure locations to the center of the stop. Record two touches from each direction.");
 const grid=node(group,"div","");grid.className="grid";
 for(const k in setup)entry(grid,i+k,setup[k]);
 for(const k in trials)for(let j=1;j<=2;j++){
   const [name,lo,hi]=trials[k];entry(grid,i+k+j,[name+" / "+j,lo,hi]);
 }
 const s=node(node(grid,"label","B sweep both ways"),"select","");s.id=i+"control";s.required=true;
 for(const value of ["","clear","contact","uncertain"])node(s,"option",value||"Choose…").value=value
}
const read=(prefix,group)=>Object.fromEntries(Object.keys(group).map(k=>[k,$(prefix+k).valueAsNumber]));
$("f").oninput=()=>{$("status").textContent="Changes have not been saved."};
$("f").onsubmit=e=>{
 e.preventDefault();
 const doc={schema:"K14.1",source:"physical-observations",specimen:$("specimen").value.trim(),notes:$("notes").value.trim(),dimensions:read("",fields),mounts:[]};
 if(!doc.notes||!doc.specimen){$("status").textContent="Enter session ID and notes.";return}
 for(let i=1;i<=3;i++){
   const m=read(i,setup);m.control=$(i+"control").value;
   for(const k in trials)m[k]=[1,2].map(j=>$(i+k+j).valueAsNumber);
   doc.mounts.push(m)
 }
 const a=document.createElement("a");a.download="K14-readings.json";a.href=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)],{type:"application/json"}));
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),8000);
 $("status").textContent="Check your downloads for K14-readings.json. Keep the original paper log."
};
</script></body></html>"""
for key, fields in (("FIELDS", FIELDS), ("SETUP", SETUP), ("TRIALS", TRIALS)):
    template = template.replace("__" + key + "__", json.dumps({k: v[:3] for k, v in fields.items()}))
Path(__file__).with_name("Record-K14.html").write_text(template, encoding="utf8")
