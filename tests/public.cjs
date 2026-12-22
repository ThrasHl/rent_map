'use strict';
// Identical user interactions against the local snapshot and the isolated demo.
const path=require('node:path');
const fs=require('node:fs');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const {launchBrowser}=require('./browser.js');
const demo=process.env.RENT_DEMO==='1';
const target=pathToFileURL(path.resolve(demo?'work/demo/index.html':'index.html')).href;
(async()=>{
 const browser=await launchBrowser();
 try{
  const p=await browser.newPage({viewport:{width:1440,height:900},acceptDownloads:true});
  const errors=[],remote=[];
  p.setDefaultTimeout(9000);
  p.on('pageerror',e=>errors.push(e.message));
  p.on('request',r=>{if(/^https?:/.test(r.url()))remote.push(r.url())});
  const click=s=>p.locator(s).first().click();
  const select=v=>p.selectOption('#metric',v);
  const read=f=>p.evaluate(f);
  const csv=async s=>{
   const next=p.waitForEvent('download');
   await click(s);
   const download=await next;
   assert.equal(download.suggestedFilename().includes('模拟数据'),demo);
   return fs.readFileSync(await download.path(),'utf8');
  };
  await p.goto(target);
  assert.deepEqual(errors,[]);
  assert.equal(await read(()=>!!RENT.demo),demo);
  assert.equal(await p.locator('#metric option').count(),9);
  const base=await read(()=>avg(rows));
  for(const choice of ['mean','p25','median','p75','trim']){
   await select(choice);
   assert.ok(await p.evaluate(id=>Explore.statistic()===id&&
    document.querySelector('.metrics strong').textContent===price(avg(periodRows,'all')[id])&&
    mapView.groups.every(g=>Math.abs(g.price-avg(g.list,'all')[id])<1e-6),choice),choice);
  }
  await click('#distribution');
  assert.equal(await p.locator('.distribution b').count(),5);
  assert.equal(await p.locator('.score-detail meter').count(),4);
  assert.match(await csv('#dist-csv'),/中位数/);
  await click('#close');
  await select('density');
  assert.ok(await read(()=>mapView.options.density&&mapView.groups.every(g=>g.value===g.n)));
  await select('quality');
  assert.ok(await read(()=>!mapView.options.density&&mapView.groups.every(g=>g.value>=0&&g.value<=100&&g.value===RentStats.quality(g.list).score)));
  await select('change');
  assert.ok(await read(()=>mapView.groups.length>0&&mapView.groups.every(g=>Number.isFinite(g.value))));
  assert.ok(await read(()=>{
   const g=mapView.groups[0];
   const last=avg(rows.filter(r=>r.month===months.at(-2)&&pointKey(r)===g.key));
   return Math.abs(g.value-100*(g.price/last.price-1))<1e-6;
  }));
  await click('#months button');
  assert.ok(await read(()=>!mapView.groups.length&&$('metric-note').textContent.includes('首月')&&$('pair-result').textContent.includes('无可比点')));
  await click('#year');
  await p.selectOption('#mode','whole');
  await select('gap');
  assert.ok(await read(()=>mode==='whole'&&!mapView.groups.length));
  await click('#pair-all');
  assert.ok(await read(()=>mode==='all'&&mapView.groups.length&&mapView.groups.every(g=>{
    const full=avg(g.list.filter(r=>r.leaseMode==='整租'));
    const room=avg(g.list.filter(r=>r.leaseMode==='合租'));
    return full.n&&room.n&&Math.abs(full.price-room.price-g.value)<1e-6;
  })));
  await select('mean');
  assert.ok(await read(()=>!mapView.options.scale&&!mapView.options.density&&$('metric-note').hidden));
  await click('#explore-button');
  await click('[data-tool="weights"]');
  await click('input[value="equal"]');await click('#weight-apply');
  assert.ok(await read(()=>weighting.mode==='equal'&&avg(periodRows).n===RentStats.summarize(rows).n&&mapView.groups.every(g=>g.importance>0)));
  await click('#weights');await click('input[value="custom"]');
  await read(()=>{for(const a of document.querySelectorAll('#weight-grid input'))a.value='0'});
  await click('#weight-apply');
  assert.match(await p.innerText('#weight-error'),/非零/);
  await p.fill('#weight-0','2');
  assert.equal(await p.innerText('#weight-error'),'');
  await click('#weight-apply');
  assert.equal(await p.locator('dialog[open]').count(),0);
  assert.ok(await read(()=>periodRows.length&&periodRows.every(r=>r.source===sources[0])&&$('source').options.length===2));
  await click('.source-row');
  await click('.source-details');
  assert.ok(await read(()=>source===sources[0]&&$('records').children.length>0));
  await click('#close');await click('#source-chip');
  await click('#weights');await click('#weight-default');await click('#weight-apply');
  assert.deepEqual(await read(()=>avg(periodRows)),base);
  await click('#open-rows');
  const large=await csv('#csv');
  assert.equal(large.trimEnd().split('\r\n').length,await read(()=>rows.length+1));
  assert.ok(large.startsWith('\ufeff"月份"'));
  await click('#close');
  for(const width of [1440,1024,881,768,550,414,390,360,320]){
   await p.setViewportSize({width,height:820});
   await p.waitForFunction(()=>Math.abs(mapView.w-document.querySelector('#map').clientWidth)<2);
   const layout=await read(()=>{
    const n=$('kinds'),rect=id=>$(id).getBoundingClientRect(),head=document.querySelector('header');
    return {nav:n.scrollWidth-n.clientWidth,body:document.documentElement.scrollWidth-innerWidth,header:head.scrollWidth-innerWidth,
     right:Math.round(rect('layerbox').right-innerWidth),overlap:Math.round(Math.min(rect('metric').bottom,rect('search-wrap').bottom)-Math.max(rect('metric').top,rect('search-wrap').top))>0&&rect('metric').left<rect('search-wrap').right};
   });
   assert.ok(layout.nav<=1&&layout.body<=1&&layout.header<=1&&layout.right<=0&&!layout.overlap,width+'px '+JSON.stringify(layout));
   await click('#explore-button');
   assert.ok(await p.locator('#explore-menu').isVisible());
   await p.keyboard.press('Escape');
   assert.ok(await p.locator('#explore-menu').isHidden());
  }
  await p.setViewportSize({width:1280,height:800});
  for(const id of ['draw','dual','rail','commute','assess','cost','review']){
   await p.reload();await click('#explore-button');await click('[data-tool="'+id+'"]');
   assert.ok(await p.locator('#explore-menu').isHidden());
   assert.ok(await p.locator('dialog[open]').count()>0,id);
  }
  assert.deepEqual(errors,[]);assert.deepEqual(remote,[]);
  console.log('All main map metrics, weights, CSV exports, viewport widths and tool entries passed.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
