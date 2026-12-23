// node scripts/test_assembly.cjs PLAYWRIGHT_PATH EXECUTABLE ENGINE CELL_REPORT_HTML
const [pw,exe,engine,html]=process.argv.slice(2),assert=require('node:assert/strict'),url=require('node:url'),path=require('node:path')
;(async()=>{
const browser=await require(pw)[engine].launch({executablePath:exe,headless:true})
try{
const p=await browser.newPage({offline:true,reducedMotion:"reduce"}),errors=[]
p.on("pageerror",e=>errors.push(e.message))
p.on("console",m=>{if(m.type()==="error")errors.push(m.text())})
p.on("request",r=>{if(/^https?:/.test(r.url()))errors.push(r.url())})
await p.goto(url.pathToFileURL(path.resolve(html)).href)
assert.deepEqual(errors,[])
assert.equal(await p.locator("#surfaceFile").getAttribute("href"),await p.locator("#surface").isVisible()?"surface.csv":null)
if(await p.locator("#surface").isVisible()){
 for(const width of [375,768,1440]){
  await p.setViewportSize({width,height:900})
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),width)
  assert.match(await p.locator("#scale").innerText(),/colors active/)
  await p.selectOption("#faceSide","Gate")
  const gate=await p.locator("#view").evaluate(c=>c.toDataURL())
  await p.selectOption("#faceSide","Tool")
  assert.notEqual(gate,await p.locator("#view").evaluate(c=>c.toDataURL()))
  await p.locator("#time").press("Home")
  assert.match(await p.locator("#scale").innerText(),/restore colors/)
  await p.locator("#showField").press("Enter")
  assert.match(await p.locator("#scale").innerText(),/colors active/)
 }
 assert.deepEqual(errors,[])
 console.log(engine,"offline surface, visibility, pose, layouts passed")
 return
}
for(const width of [375,768,1440]){
 await p.setViewportSize({width,height:900})
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),width)
 assert.equal(await p.locator("#pairs button").count(),10)
 assert.match(await p.locator("#details").innerText(),/OVERLAP/)
 assert.match(await p.locator("#details").innerText(),/8 mm³/)
 assert.match(await p.locator("#joints").innerText(),/90°/)
}
assert.equal(await p.locator("#matrix button").count(),20)
await p.locator("#matrix button").first().press("Enter")
assert.match(await p.locator("#pairName").innerText(),/Base/)
await p.locator("#bands button").first().focus()
assert.match(await p.locator("#reading").innerText(),/t = 0 to/)
await p.locator("#matrix button").filter({hasText:"F"}).first().click()
assert.match(await p.locator("#details").innerText(),/OVERLAP/)
await p.selectOption("#filter","FAIL");assert.equal(await p.locator("#pairs button").count(),1)
await p.selectOption("#filter","SCREENED_UNDER_ASSUMPTIONS");assert.equal(await p.locator("#pairs button").count(),9)
await p.locator("#pairs button").first().click()
assert.match(await p.locator("#details").innerText(),/SEPARATED/)
await p.click("#isolate");assert.equal(await p.getAttribute("#isolate","aria-pressed"),"true")
const old=await p.locator("#time").inputValue()
await p.click("#play");await p.waitForFunction(v=>document.querySelector("#time").value!==v,old,{timeout:3000})
await p.click("#jump");assert.equal(await p.locator("#time").inputValue(),old)
assert.deepEqual(errors,[])
console.log(engine,"offline pair selection, layouts, playback, isolation and evidence jump passed")
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
