'use strict';
// Isolate the renderer from the dashboard so tests also run with the public example.
const {launchBrowser}=require('./browser.js');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{
 const browser=await launchBrowser();
 try{
  const page=await browser.newPage({viewport:{width:1280,height:740}});
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  await page.setContent('<style>body{margin:0}canvas{width:46vw;height:65vh}</style>'+
    '<canvas id="surface" tabindex="0"></canvas><canvas id="peer" tabindex="0"></canvas><span id="measure"></span>');
  const base=process.env.RENT_DEMO==='1'?'work/demo/web':'web';
  for(const source of ['data/basemap','data/metro','data/rent','map']){
    await page.addScriptTag({path:path.join(__dirname,'..',base,source+'.js')});
  }
  const run=f=>page.evaluate(f);
  const paint=()=>run(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)))));
  await run(()=>{
    window.leftView=new RentMap(document.getElementById('surface'));
    window.rightView=new RentMap(document.getElementById('peer'));
    window.changes=[0,0];
    leftView.onViewChange=v=>{changes[0]++;rightView.setView(v)};
    rightView.onViewChange=v=>{changes[1]++;leftView.setView(v)};
  });
  await paint();
  assert.ok(await run(()=>leftView.bases===rightView.bases&&leftView.districts===rightView.districts));
  assert.ok(await run(()=>leftView.options!==rightView.options&&leftView.heatCanvas!==rightView.heatCanvas));
  assert.ok(await run(()=>leftView.measureEl.textContent.length>0&&rightView.measureEl===null));
  const linked=()=>run(()=>['cx','cy','zoom'].every(k=>leftView[k]===rightView[k]));
  await page.mouse.move(250,210);await page.mouse.down();await page.mouse.move(320,170,{steps:4});await page.mouse.up();
  await paint();
  assert.ok(await linked());
  assert.ok(await run(()=>changes[0]>0&&changes[1]===0));
  const initialZoom=await run(()=>leftView.zoom);
  await page.locator('#peer').focus();
  await page.keyboard.press('+');await paint();
  assert.ok(await linked());
  assert.ok(await run(()=>changes[1]===1));
  assert.ok((await run(()=>rightView.zoom))>initialZoom);
  assert.ok(await run(()=>{
    const m=leftView,p=m.point(112,230);
    m.magnify(1.25,112,230);
    return dist(m.point(112,230),p)<1e-8;
  }));
  assert.ok(await run(()=>{
    let selections=0,overlays=0;
    const m=leftView,orig=m.dot;
    m.selection={custom:true,x:0,y:0};
    m.dot=()=>selections++;
    m.drawSelected();m.dot=orig;
    m.afterDraw=v=>{overlays++;v.c.globalAlpha=.1};
    m.draw();m.selection=null;m.afterDraw=null;
    return selections===0&&overlays===1&&m.c.globalAlpha===1;
  }));
  console.log('PASS shared geometry / drag and keyboard sync / pixel overlays');
  const sampled=await run(()=>{
    const m=leftView,px=Math.floor(m.w/6),py=Math.floor(m.h/6);
    Object.assign(m.options,{prices:true,rail:false,opacity:1});
    const observed=[];
    m.options.scale={min:-10,max:10,colors:[[0,0,0],[100,150,200]],format:v=>{observed.push(v);return v+'%'}};
    const x=m.point(px*3,py*3);
    const read=()=>{
      m.draw();
      return Array.from(m.heatCanvas.getContext('2d').getImageData(px,py,1,1).data);
    };
    m.groups=[{...x,value:-10,n:99,price:175,total:17325,importance:3},
              {...x,value:10,n:6,price:45,total:270,importance:1}];
    const signed=read();
    const formatted=observed[0];
    m.groups=[{...x,value:0,n:1,price:175,total:175}];
    const zero=read();
    m.options.density=true;
    m.groups=[{...x,n:2,value:-8,importance:8},{...x,n:3,value:99,importance:2}];
    const density=read();
    m.options.density=false;
    m.options.scale=null;
    m.groups=[{...x,n:3,price:100,total:300},{...x,n:1,price:240,total:240}];
    return {signed,formatted,zero,density,normal:read()};
  });
  assert.deepEqual(sampled.signed.slice(0,3),[25,38,50]);
  assert.equal(sampled.formatted,-10);
  assert.deepEqual(sampled.zero.slice(0,3),[50,75,100]);
  assert.deepEqual(sampled.density.slice(0,3),[75,112,150]);
  assert.deepEqual(sampled.normal,[255,218,85,255]);
  console.log('PASS signed and zero indicators / importance / density / original price color');
  const clip=await run(()=>{
    const m=leftView;
    m.options.prices=false;
    const probe=name=>{
      const station=m.stations.find(r=>r.name===name);
      m.focus(station,75);
      m.groups=[{...station,district:m.at(station).district,n:1,price:310,total:310}];
      const center=()=>Array.from(m.c.getImageData(Math.floor(m.el.width/2)+15,Math.floor(m.el.height/2),1,1).data);
      m.options.heat=false;m.draw();const background=center();
      m.options.heat=true;m.draw();
      return {name,excluded:m.at(station).excluded,marker:m.hits.some(h=>h.item===m.groups[0]),changed:background.some((v,i)=>v!==center()[i])};
    };
    return ['徐家汇','滴水湖','奉贤新城','松江大学城','陆家嘴'].map(probe);
  });
  assert.ok(clip.every(r=>r.excluded!==r.changed&&r.changed===r.marker),JSON.stringify(clip));
  console.log('PASS district clipping including Lingang');
  const windowInfo=await run(()=>{
    const m=leftView;
    m.focus({x:0,y:0},110);
    // The extra point just outside the canvas must still supply heat at its edge.
    const data=Array.from({length:50000},(_,i)=>({x:(i%250-125)*.4,y:(Math.floor(i/250)-100)*.4,
                        n:1,price:60+i%160,total:60+i%160,district:'徐汇区'}));
    const offEdge={...m.point(-33,m.h/2),n:7,price:260,total:1820,district:'徐汇区'};
    data.push(offEdge);
    m.groups=data;
    const start=performance.now();
    m.draw();
    const duration=performance.now()-start;
    const first=m.heatCanvas.toDataURL();
    const subset=m.visibleGroups();
    m.transform(m.c);
    m.thermal(data);
    const reference=m.heatCanvas.toDataURL();
    const background=m.background,scratch=m.scratch,grid=m.groupGrid;
    m.draw();
    const reused=m.background===background&&m.scratch===scratch&&m.groupGrid===grid;
    m.focus({x:.1,y:.1},110);m.draw();
    const small=m.background===background;
    m.focus({x:2,y:2},110);m.draw();
    const large=m.background!==background;
    m.groups=[{x:45,y:45,price:100,total:100,n:1}];
    m.draw();
    const cleared=!m.scratch.image.data.some(v=>v);
    const changed=m.groupGrid!==grid;
    m.groups=[];m.draw();
    return {duration,reused,small,large,cleared,changed,size:subset.length,
            equivalent:first===reference,offEdge:subset.includes(offEdge)};
  });
  assert.ok(windowInfo.size<5000&&windowInfo.offEdge&&windowInfo.equivalent,JSON.stringify(windowInfo));
  assert.ok(windowInfo.reused&&windowInfo.small&&windowInfo.large&&windowInfo.cleared&&windowInfo.changed,JSON.stringify(windowInfo));
  console.log('PASS 50k points, matching full raster, viewport index and cache invalidation',windowInfo);
  assert.ok(await run(()=>{
    const m=leftView;
    const tl={x:-3,y:-4},br={x:6,y:8};
    for(const [key,grid] of Object.entries(m.pathGrids)){
      const subset=grid.query(tl,br);
      const included=new Set(subset);
      if(included.size!==subset.length)return false;
      if(m.bases[key].some(b=>b.right>=tl.x&&b.left<=br.x&&b.bottom>=tl.y&&b.top<=br.y&&!included.has(b)))return false;
    }
    return true;
  }));
  console.log('PASS tile coverage of long paths and deduplication');
  await page.setViewportSize({width:390,height:780});await paint();
  assert.ok(await run(()=>leftView.w===leftView.el.clientWidth&&rightView.w===rightView.el.clientWidth));
  assert.ok(await linked());
  const retiredWidth=await run(()=>{
    const m=rightView;
    m.redraw();m.destroy();m.destroy();m.redraw();
    m.el.style.width='100px';
    return m.w;
  });
  await paint();
  assert.equal(await run(()=>rightView.w),retiredWidth);
  assert.ok(await run(()=>!rightView.frame&&!rightView.el.onpointerdown&&!rightView.onViewChange&&!rightView.heatCanvas.width));
  assert.ok(await run(()=>leftView.stations.length>0&&leftView.lines.length>0));
  await run(()=>leftView.destroy());
  assert.deepEqual(errors,[]);
  console.log('PASS narrow layout / resize / teardown without peer interference');
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
