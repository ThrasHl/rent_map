'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {launchBrowser} = require('./browser.js');

(async () => {
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage({viewport:{width:1366,height:780},acceptDownloads:true});
    const errors = [], remote = [];
    page.on('pageerror', e=>errors.push(e.message));
    page.on('request', request=>{ if(/^https?:/.test(request.url()))remote.push(request.url()); });
    page.setDefaultTimeout(9000);
    await page.goto(pathToFileURL(path.resolve(__dirname,'../work/demo/index.html')).href);
    const click=selector=>page.locator(selector).click();
    assert.deepEqual(errors,[]);
    assert.match(await page.title(), /模拟数据/);
    assert.match(await page.locator('#demo-notice').innerText(), /模拟数据/);
    assert.ok(await page.evaluate(()=>RENT.demo && rows.length > 0 &&
      rows.every(r=>r.source.startsWith('模拟') && r.url.startsWith('web/simulation.html#'))));
    assert.ok(await page.evaluate(()=>rows.every(r=>!mapView.at(r).excluded)));
    assert.ok(await page.evaluate(()=>mapView.groups.length>0&&mapView.lines.length===METRO.lines.length));
    await click('#guide');
    assert.match(await page.locator('#modal').innerText(), /模拟数据与统计说明/);
    await click('#close');
    await click('#coverage');
    assert.ok(await page.locator('#modal [data-area]').count()>0);
    await click('#close');
    await page.locator('#months button').first().click();
    await page.selectOption('#mode','room');
    assert.ok(await page.evaluate(()=>periodRows.length>0&&periodRows.every(r=>r.month===month&&r.leaseMode==='合租')));
    await page.locator('.source-row').first().click();
    assert.ok(await page.evaluate(()=>source.startsWith('模拟')&&periodRows.every(r=>r.source===source)));
    await page.locator('.source-details').first().click();
    assert.match(await page.locator('#records').innerText(),/模拟/);
    const download=page.waitForEvent('download');
    await click('#csv');
    const file=await download;
    assert.match(file.suggestedFilename(),/模拟数据/);
    const csv=fs.readFileSync(await file.path(),'utf8');
    assert.match(csv,/模拟/);
    assert.doesNotMatch(csv,/https?:\/\//);
    await click('#close');
    await click('#source-chip');
    await page.selectOption('#mode','all');
    await click('#year');
    await page.setViewportSize({width:390,height:844});
    await page.waitForFunction(()=>mapView.w<=390);
    assert.ok(await page.locator('#demo-notice').isVisible());
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth &&
      document.querySelector('main').getBoundingClientRect().bottom<=innerHeight+1));
    await click('#all');
    assert.deepEqual(remote,[]);
    assert.deepEqual(errors,[]);
    console.log('Public demo OK: synthetic data, offline desktop/mobile, filters, CSV.');
  } finally {
    await browser.close();
  }
})().catch(err=>{console.error(err);process.exitCode=1});
