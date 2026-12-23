// Synthetic UI regression only. Never treat the downloaded file as a physical observation.
const path=require("node:path"),fs=require("node:fs"),assert=require("node:assert/strict");
const url=require("node:url");
const [modulePath,exe,engine,output]=process.argv.slice(2);
(async()=>{
 fs.mkdirSync(output);
 const browser=await require(modulePath)[engine].launch({executablePath:exe,headless:true});
 try{
  const page=await browser.newPage({offline:true,acceptDownloads:true});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
  page.on("request",r=>{if(r.url().startsWith("http"))errors.push("external")});
  await page.goto(url.pathToFileURL(path.resolve("benchmarks/k14/Record-K14.html")).href);
  for(const width of [375,768,1440]){
   await page.setViewportSize({width,height:900});
   assert.equal(await page.evaluate(()=>document.body.scrollWidth),width);
   await page.screenshot({path:path.join(output,width+".png")})
  }
  assert.equal(await page.evaluate(()=>document.forms[0].checkValidity()),false);
  await page.evaluate(()=>{
   const set=(id,val)=>document.getElementById(id).value=val;
   set("specimen","SYNTHETIC-UI-ONLY");
   set("notes","Simulated UI regression, no physical apparatus");
   const dims={scale1x:100,scale1y:100,scale2x:100,scale2y:100,upper:10,lower:10,length:122,reach:110,diameter:24,u:.5,play:.5,angle_error:1,slide_error:.5};
   for(const k in dims)set(k,dims[k]);
   for(let i=1;i<=3;i++){
    const m={x:69+i,y:.25*i,far:145,slide:157,travel1:23,travel2:23,ccw1:-18,ccw2:-18,cw1:19,cw2:18,control:"clear"};
    for(const k in m)set(i+k,m[k])
   }
   document.querySelector("[type=checkbox]").checked=true;
  });
  await page.fill("#scale1x","96");
  assert.equal(await page.evaluate(()=>document.forms[0].checkValidity()),false);
  await page.fill("#scale1x","100");
  assert.equal(await page.evaluate(()=>document.forms[0].checkValidity()),true);
  const event=page.waitForEvent("download",{timeout:12000});
  await page.click("button");
  // Keep the simulated form data in Playwright's temporary download directory only.
  const download=await event;
  const doc=JSON.parse(fs.readFileSync(await download.path()));
  await download.delete();
  assert.equal(doc.mounts.length,3);
  assert.deepEqual(doc.mounts[2].ccw,[-18,-18]);
  assert.equal(doc.mounts[2].x,72);
  assert.deepEqual(errors,[]);
  console.log(engine,"offline form, ranges, responsive layout and JSON round trip passed");
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
