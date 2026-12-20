// node scripts/test_viewer.cjs <playwright-core> <browser executable> <engine> <rocker HTML> <new folder>
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),url=require('node:url');
const [modulePath,exe,engine,html,output]=process.argv.slice(2);
const file=name=>url.pathToFileURL(path.resolve(name)).href;
(async()=>{
  fs.mkdirSync(output,{recursive:false});
  const browser=await require(modulePath)[engine].launch({executablePath:exe,headless:true});
  const errors=[];
  try{
    const p=await browser.newPage({offline:true,acceptDownloads:true, reducedMotion:'reduce'});
    p.setDefaultTimeout(6000);
    p.on('pageerror',e=>errors.push(e.message));
    p.on('console',msg=>{if(msg.type()==='error')errors.push(msg.text())});
    p.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('external '+r.url())});
    const settle=()=>p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)))));
    const click=async id=>{await p.click('#'+id);await settle()};
    const badges=()=>p.locator('.badge').allTextContents();
    const angle=()=>p.locator('#angle').textContent();
    const signature=()=>p.locator('.case canvas').evaluateAll(nodes=>nodes.map(c=>{
      const px=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
      let red=0,green=0,total=0;
      for(let i=0;i<px.length;i+=4){
        if(px[i]>120&&px[i]>2*px[i+1])red++;
        if(px[i+3]===255&&px[i+1]>80&&px[i+1]>px[i]*1.8)green++;
        total+=px[i]*((i%349)+1)
      }
      return {red,green,total}
    }));
    await p.goto(file(html));
    for(const width of [375,768,1440]){
      await p.setViewportSize({width,height:900});await settle();
      assert.equal(await p.evaluate(()=>document.body.scrollWidth),width);
      assert.equal(await p.locator('.brand').innerText(),'SweepGauge');
      assert.deepEqual(await badges(),['Overlap','Clear at pose']);
      const [a,b]=await signature();
      assert(a.green>500&&b.green>500&&a.red>50&&b.red<50);
      await p.screenshot({path:path.join(output,width+'.png'),fullPage:true});
      await click('next');await click('back');
    }
    const orig=await signature();
    await click('overlap');assert((await signature())[0].red<50);await click('overlap');
    await click('moving');assert((await signature())[1].green<200);await click('moving');
    await click('fixed');assert.notDeepEqual(await signature(),orig);await click('fixed');
    await click('path');assert.notDeepEqual(await signature(),orig);await click('path');
    await click('top');const top=await signature();assert.notDeepEqual(top,orig);
    await click('front');assert.notDeepEqual(await signature(),top);
    await click('fit');assert.deepEqual(await signature(),orig);
    await click('plus');assert.notDeepEqual(await signature(),orig);
    await click('minus');assert.deepEqual(await signature(),orig);
    const canvas=p.locator('.case canvas').first(),box=await canvas.boundingBox();
    const drag=async()=>{
      await p.mouse.move(box.x+100,box.y+100);await p.mouse.down();
      await p.mouse.move(box.x+195,box.y+145,{steps:4});await p.mouse.up();await settle()
    };
    await drag();const moved=await signature();
    assert(moved.every((v,i)=>v.total!==orig[i].total));
    await p.keyboard.down('Shift');await drag();await p.keyboard.up('Shift');assert.notDeepEqual(await signature(),moved);
    await click('fit');await canvas.focus();await p.keyboard.press('ArrowLeft');await settle();
    assert.notDeepEqual(await signature(),orig);await p.keyboard.press('r');await settle();
    assert.deepEqual(await signature(),orig);
    await click('single');assert.equal(await p.locator('.case:visible').count(),1);await click('compare');
    await p.locator('#seek').press('Home');await settle();assert.equal(await angle(),'-32°');
    assert.deepEqual(await badges(),['Clear at pose','Clear at pose']);
    await click('jump');assert((await badges())[0]!=='Clear at pose');
    const chart=await p.locator('#chart').boundingBox();
    await p.mouse.click(chart.x+55+(chart.width-78)/2,chart.y+40);await settle();
    assert.equal(await angle(),'0°');
    await p.selectOption('#speed','2');await click('play');await p.waitForTimeout(300);
    await click('play');const paused=await angle();assert.notEqual(paused,'0°');
    await p.waitForTimeout(200);assert.equal(await angle(),paused);
    await click('info');assert((await p.locator('#details').innerText()).includes('SHA-256'));await click('close');
    await click('table');assert.equal(await p.locator('tbody tr, #details table > tr').count(),66);
    await p.locator('#details button').first().click();await settle();assert.equal(await angle(),'-32°');
    await click('export');
    for(const [i,name] of ['copy.html','data.json','pose.png'].entries()){
      // Exercise separate user gestures, outside the browser's burst-download window.
      if(i){await click('close');await p.waitForTimeout(1200);await click('export')}
      const event=p.waitForEvent('download',{timeout:15000});await p.locator('#details button').nth(i).click();
      const dl=await event;await dl.saveAs(path.join(output,name))
    }
    const payload=JSON.parse(fs.readFileSync(path.join(output,'data.json')));
    assert.equal(payload.cases.length,2);assert.equal(payload.cases[0].samples.length,65);
    assert(!payload.cases[0].moving);
    assert(fs.statSync(path.join(output,'pose.png')).size>10000);
    await p.goto(file(path.join(output,'copy.html')));await settle();assert.deepEqual(await badges(),['Overlap','Clear at pose']);
    await click('next');assert.equal(await angle(),'3°');
    assert.deepEqual(errors,[]);
    console.log(engine,'offline 3D interactions, layouts, downloads and re-open passed')
  }catch(e){console.error(errors);throw e}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
