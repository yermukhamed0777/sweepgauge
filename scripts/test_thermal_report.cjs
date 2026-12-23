// node scripts/test_thermal_report.cjs PLAYWRIGHT_PATH EXECUTABLE ENGINE AL_HTML TI_HTML NEW_DIRECTORY
// Set SWEEPGAUGE_BROWSERS=chromium,webkit and use '-' for the bundled executables.
const [pw, executable, engine, aluminium, titanium, out] = process.argv.slice(2);
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {pathToFileURL} = require('node:url');

const screened = 'SCREENED_UNDER_ASSUMPTIONS';
const studies = [
  {file:aluminium, key:'al', gaps:[0.18, 0.06495, 0], statuses:[screened, 'FAIL', 'FAIL'], cte:'23.6'},
  {file:titanium, key:'ti', gaps:[0.18, 0.138075, 0.09615], statuses:[screened, screened, screened], cte:'8.6'},
];

async function rendered(locator) {
  const box = await locator.boundingBox();
  assert.ok(box && box.width > 0 && box.height > 0, `Missing or empty: ${locator}`);
}

async function check(page, study, directory) {
  await page.goto(pathToFileURL(path.resolve(study.file)).href);
  const data = JSON.parse(await page.locator('#thermal-data').textContent());
  const points = page.locator('svg .point');
  const rows = page.locator('#cases tr');
  const materials = page.locator('table').last();
  assert.equal(await points.count(), 3);
  assert.equal(await rows.count(), 3);
  assert.equal(await materials.locator('tbody tr').count(), 4);
  const blade = materials.locator('tbody tr').filter({hasText:'ShutterBlade'}).locator('td').nth(2);
  assert.ok((await blade.textContent()).startsWith(study.cte + ' ±'));
  assert.equal(await page.locator('header .badge').textContent(), study.statuses[2]);
  assert.equal(await page.locator('.range span').first().textContent(), '20 to 170 °C');
  for (const [width,height] of [[375,900],[390,844],[768,960],[1280,800],[1440,960]]) {
    await page.setViewportSize({width,height});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    for (const selector of ['header .badge','.range','svg','.nominal','.adjusted','svg text:text-is("Temperature (°C)")']) {
      await rendered(page.locator(selector));
    }
    await rendered(materials);
    await rendered(blade);
    // Axis-aligned paths have a zero geometric extent on one axis. Check the painted stroke too.
    for (const selector of ['.reference','.zero','.requirement','.nominal','.adjusted']) {
      const drawn = await page.locator(`svg ${selector}`).evaluate(line => {
        const style = getComputedStyle(line), box = line.getBoundingClientRect();
        return line.getTotalLength() > 0 && Math.max(box.width, box.height) > 0 &&
          style.stroke !== 'none' && parseFloat(style.strokeWidth) > 0 && style.visibility === 'visible';
      });
      assert.ok(drawn, selector);
    }
    await points.first().locator('.dot').hover();
    assert.equal(await page.locator('#temperature').innerText(), '20 °C');
    // Keyboard focus scrolls the rows into view. Park the pointer in the page
    // margin so WebKit cannot hover a different row as it passes under the cursor.
    await page.mouse.move(1, 1);
    await rows.nth(1).locator('button').press('Enter');
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)))));
    assert.equal(await rows.nth(1).locator('button').getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('#temperature').innerText(), '95 °C');
    for (const [i,temp] of [20,95,170].entries()) {
      const point = points.nth(i);
      await point.locator('.dot').click();
      assert.equal(await point.getAttribute('aria-pressed'), 'true');
      assert.equal(await page.locator('#cases tr.active').getAttribute('data-index'), String(i));
      assert.equal(await page.locator('#temperature').innerText(), `${temp} °C`);
      assert.equal(await page.locator('#verdict').innerText(), study.statuses[i]);
      const readings = await page.locator('#inspector dt').evaluateAll(items =>
        Object.fromEntries(items.map(dt => [dt.textContent,dt.nextElementSibling.textContent])));
      assert.equal(readings['Critical pair'], 'ApertureGuard/ShutterBlade');
      assert.equal(readings['Minimum nominal gap'], `${study.gaps[i]} mm`);
      const allowance = data.temperatures[i].critical_allowance_mm;
      assert.ok(allowance > 0);
      assert.equal(readings['Pair thermal allowance'], `${Number(allowance.toPrecision(8))} mm`);
      if (study.key === 'al' && i === 2) assert.equal(readings['Signed radial gap'], '-0.0501 mm');
    }
    await page.screenshot({path:path.join(directory,`${study.key}-${width}.png`),fullPage:true});
  }
}

async function test(name) {
  const directory = path.join(out, name);
  fs.mkdirSync(directory, {recursive:true});
  const browser = await require(pw)[name].launch({executablePath:executable === '-' ? undefined : executable, headless:true});
  try {
    const page = await browser.newPage({offline:true, reducedMotion:'reduce'});
    page.setDefaultTimeout(8000);
    const failure = new Promise((_,reject) => {
      page.on('pageerror', reject);
      page.on('console', m => { if (m.type() === 'error') reject(new Error(m.text())); });
      page.on('request', r => { if (/^https?:/.test(r.url())) reject(new Error(r.url())); });
    });
    for (const study of studies) await Promise.race([failure,check(page, study, directory)]);
    console.log(name, '2 reports x 5 widths x 3 temperatures, hover, keyboard, click, zero errors or remote requests');
  } finally { await browser.close(); }
}

(async () => {
  for (const name of (process.env.SWEEPGAUGE_BROWSERS || engine).split(',')) await test(name.trim());
})().catch(error => { console.error(error); process.exitCode = 1; });
