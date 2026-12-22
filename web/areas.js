'use strict';
(() => {
  // Coordinates are in the same local kilometre plane as RentMap, independent of zoom.
  const types = {circle:'圆形', rect:'矩形', polygon:'多边形'};
  const gap = (a,b) => Math.hypot(a.x-b.x,a.y-b.y);
  const epsilon = 1e-9;
  const between = (v,a,b) => v>=Math.min(a,b)-epsilon && v<=Math.max(a,b)+epsilon;
  const cross = (a,b,p) => (b.x-a.x)*(p.y-a.y)-(b.y-a.y)*(p.x-a.x);
  const onEdge = (a,b,p) => Math.abs(cross(a,b,p))<epsilon && between(p.x,a.x,b.x) && between(p.y,a.y,b.y);
  function intersects(a,b,c,d) {
    if (onEdge(a,b,c)||onEdge(a,b,d)||onEdge(c,d,a)||onEdge(c,d,b)) return true;
    return cross(a,b,c)*cross(a,b,d)<0 && cross(c,d,a)*cross(c,d,b)<0;
  }
  function polygonArea(points) {
    const n=points.length;
    let twice=0;
    for(let i=0;i<n;i++) {
      const a=points[i], b=points[(i+1)%n];
      twice+=a.x*b.y-b.x*a.y;
      if(gap(a,b)<epsilon) throw Error('相邻顶点重合，请撤销后重新点选。');
      const c=points[(i+2)%n];
      if(onEdge(a,b,c)||onEdge(b,c,a)) throw Error('边线出现折返，请撤销后重新点选。');
      for(let j=i+2;j<n;j++) {
        if(!i && j===n-1) continue;
        if(intersects(a,b,points[j],points[(j+1)%n])) throw Error('边线相交，请撤销后按边界顺序点选。');
      }
    }
    return Math.abs(twice)/2;
  }
  function shapeOf({shape,points,id,name}) {
    if(!Object.hasOwn(types,shape)||!Array.isArray(points) ||
       !points.every(p=>p&&Number.isFinite(p.x)&&Number.isFinite(p.y))) throw Error('选区坐标无效。');
    if(shape==='polygon' ? points.length<3 : points.length!==2)
      throw Error(shape==='polygon' ? '请至少点选三个顶点。' : '请点选两个不同位置。');
    const xs=points.map(p=>p.x), ys=points.map(p=>p.y);
    let left=Math.min(...xs),right=Math.max(...xs),top=Math.min(...ys),bottom=Math.max(...ys), km2;
    if(shape==='circle') {
      const r=gap(points[0],points[1]),{x,y}=points[0];
      left=x-r;right=x+r;top=y-r;bottom=y+r;km2=Math.PI*r*r;
    } else if(shape==='rect') km2=(right-left)*(bottom-top);
    else km2=polygonArea(points);
    if(!(km2>epsilon&&Number.isFinite(km2))) throw Error('范围过小，请扩大选区。');
    return {custom:true,id,shape,name,points:points.map(({x,y})=>({x,y})),km2,
      bounds:{left,right,top,bottom}, x:(left+right)/2, y:(top+bottom)/2};
  }
  function contains(area,p) {
    const {left,right,top,bottom}=area.bounds;
    if(!between(p.x,left,right)||!between(p.y,top,bottom)) return false;
    if(area.shape==='rect') return true;
    if(area.shape==='circle') return gap(area,p)<=(right-left)/2+epsilon;
    let inside=false;
    const ps=area.points;
    for(let i=0,j=ps.length-1;i<ps.length;j=i++) {
      const a=ps[i],b=ps[j];
      if(onEdge(a,b,p)) return true;
      if((a.y>p.y)!==(b.y>p.y) && p.x<(b.x-a.x)*(p.y-a.y)/(b.y-a.y)+a.x) inside=!inside;
    }
    return inside;
  }

  if(typeof window==='undefined') {
    module.exports={shapeOf,contains};
    return;
  }
  const canvas=$('surface');
  const map=$('map');
  const key=RENT.demo?'rent_map.demo.savedAreas.v1':'rent_map.savedAreas.v1';
  const colours=['#2855e7','#078174','#bf6800','#8137b8','#ad366a','#356885'];
  let saved=[],draft=null,bar=null,status='',volatile=false;
  function restore(){
    try{
      const raw=JSON.parse(localStorage.getItem(key)||'[]');
      if(!Array.isArray(raw)) throw Error();
      for(const item of raw){
        if(!Number.isSafeInteger(item.id)||item.id<=0||typeof item.name!=='string'||!item.name.trim()||item.name.length>32||
           saved.some(a=>a.id===item.id||a.name===item.name)) throw Error();
        saved.push(shapeOf(item));
      }
    } catch {
      volatile=true;
      status='浏览器存储不可用或旧记录格式异常。本次变更只在当前页生效。';
    }
  }
  function persist(){
    if(volatile)return;
    try {
      localStorage.setItem(key,JSON.stringify(saved.map(({id,name,shape,points})=>({id,name,shape,points}))));
    } catch {
      volatile=true;
      status='浏览器未能保存选区，本次变更只在当前页生效。';
    }
  }
  function select(area){
    cancelDrawing();
    if($('modal').open)$('modal').close();
    window.selectCustomArea(area);
    mapView.fit(area.bounds);
    focusMap();
  }
  function focusMap(){
    if(matchMedia('(max-width:880px)').matches) document.querySelector('main').scrollTop=0;
    canvas.focus({preventScroll:true});
  }
  function draw(view){
    const preview=view===mapView?draft:null;
    const active=preview||view.selection;
    if(!preview&&!active?.custom)return;
    const pts=active.points.map(p=>view.screen(p));
    if(preview?.cursor)pts.push(view.screen(preview.cursor));
    if(!pts.length)return;
    const c=view.c;
    c.save();
    view.pixels();
    const idx=saved.findIndex(a=>a.id===active.id);
    const colour=colours[Math.max(idx,0)%colours.length];
    const [x,y]=pts[0];
    c.beginPath();
    if(pts.length>1){
      const [right,bottom]=pts[1];
      if(active.shape==='circle')c.arc(x,y,Math.hypot(right-x,bottom-y),0,2*Math.PI);
      if(active.shape==='rect')c.rect(x,y,right-x,bottom-y);
      if(active.shape==='polygon'){
        c.moveTo(x,y);for(const [u,v] of pts.slice(1))c.lineTo(u,v);
        if(pts.length>=3)c.closePath();
      }
      c.fillStyle=colour+'19'; c.fill();
      c.strokeStyle='#ffffffbd'; c.lineWidth=5; c.stroke();
      if(preview)c.setLineDash([7,4]);
      c.lineWidth=2.5; c.strokeStyle=colour; c.stroke();
      c.setLineDash([]);
      if(preview&&active.shape==='circle'){
        c.beginPath();c.moveTo(x,y);c.lineTo(right,bottom);c.lineWidth=1.5;c.stroke();
      }
    }
    if(preview){
      pts.forEach(([u,v],i)=>{
        c.beginPath();
        c.arc(u,v,i===0?6:4.5,0,Math.PI*2);
        c.fillStyle=i===0?colour:'white';c.fill();
        c.strokeStyle=i===0?'white':colour;c.lineWidth=2;c.stroke();
      });
    }
    c.restore();
  }
  function cancelDrawing(){
    if(!draft)return;
    draft=null;
    bar.remove();bar=null;
    map.classList.remove('area-drawing');
    mapView.redraw();
  }
  function instruction(message=''){
    const {shape,points}=draft, n=points.length;
    let hint;
    if(shape==='polygon')hint=n<3?'按边界顺序点选，已选 '+n+' 个点':'已选 '+n+' 个点，点击首点闭合或点完成';
    else if(n===0)hint=shape==='circle'?'从圆心拖到边界，或依次点两点':'拖出矩形，或依次点两个对角';
    else hint=shape==='circle'?'选择圆的边界':'选择矩形的另一个角';
    $('region-status').textContent=message||hint;
    $('region-undo').disabled=n===0;
    $('region-done').disabled=n<3;
  }
  function undoPoint(){
    draft.points.pop(); draft.cursor=null;
    instruction();mapView.redraw();
  }
  function begin(shape){
    $('modal').close();
    stop();hover();
    draft={shape,points:[],cursor:null,pointer:null};
    map.classList.add('area-drawing');
    bar=document.createElement('div');
    bar.className='float';bar.id='region-toolbar';
    bar.innerHTML='<div><b>'+types[shape]+'</b><span role="status" id="region-status"></span></div>'+
      '<div class="region-controls"><button id="region-undo">撤销</button><button id="region-cancel">取消</button>'+
      '<button id="region-done" class="action" '+(shape==='polygon'?'':'hidden')+'>完成</button></div>';
    map.append(bar);
    $('region-undo').onclick=undoPoint;
    $('region-cancel').onclick=()=>{cancelDrawing();focusMap()};
    $('region-done').onclick=()=>finish(draft.points);
    instruction();focusMap();mapView.redraw();
  }
  function finish(points){
    let area;
    try {
      area=shapeOf({shape:draft.shape,points,id:Math.max(0,...saved.map(a=>a.id))+1});
    } catch(e) {
      instruction(e.message);mapView.redraw();
      return;
    }
    cancelDrawing();
    nameArea(area,false);
  }
  function mapPoint(e){
    const box=canvas.getBoundingClientRect();
    return mapView.point(clamp(e.clientX-box.left,0,box.width),clamp(e.clientY-box.top,0,box.height));
  }
  function pointer(e){
    if(!draft)return;
    e.stopImmediatePropagation();
    if(e.type==='pointerdown'){
      if(e.button!==0||draft.pointer!==null)return;
      e.preventDefault();focusMap();
      canvas.setPointerCapture(e.pointerId);
      draft.pointer=e.pointerId;
      draft.initial=draft.points.length;
      if(!draft.initial&&draft.shape!=='polygon')draft.points.push(mapPoint(e));
      instruction();mapView.redraw();
      return;
    }
    const pts=draft.points;
    if(e.type==='pointermove'){
      if(pts.length&&(draft.pointer===e.pointerId||draft.pointer===null&&e.pointerType==='mouse')){
        draft.cursor=mapPoint(e);mapView.redraw();
      }
      return;
    }
    if(e.pointerId!==draft.pointer)return;
    draft.pointer=null;draft.cursor=null;
    if(e.type!=='pointerup'){
      pts.length=draft.initial;instruction();mapView.redraw();return;
    }
    const p=mapPoint(e);
    const px=q=>gap(p,q)*mapView.zoom;
    if(draft.shape==='polygon'){
      if(pts.length>=3&&px(pts[0])<=11){finish(pts);return}
      if(!pts.length||px(pts.at(-1))>=3)pts.push(p);
    }else if(draft.initial||px(pts[0])>=5){
      finish([pts[0],p]);return;
    }
    instruction();mapView.redraw();
  }
  for(const evt of ['pointerdown','pointermove','pointerup','pointercancel','lostpointercapture']){
    canvas.addEventListener(evt,pointer,true);
  }
  canvas.addEventListener('pointerleave',()=>{
    if(draft&&draft.pointer===null){draft.cursor=null;mapView.redraw()}
  });
  document.addEventListener('keydown',e=>{
    if(!draft)return;
    if(e.key==='Escape')cancelDrawing();
    else if(e.key==='Backspace'||(e.ctrlKey&&e.key==='z'))undoPoint();
    else if(e.key==='Enter'&&e.target===canvas){
      if(draft.shape==='polygon')finish(draft.points);
    } else return;
    e.preventDefault();e.stopPropagation();
  },true);
  document.addEventListener('pointerdown',e=>{
    if(draft&&e.target!==canvas&&!bar.contains(e.target)&&!$('zoom').contains(e.target)) cancelDrawing();
  },true);

  function areaText(area) {
    const size=area.km2<.01 ? Math.round(area.km2*1e6)+' m²' : area.km2.toFixed(2)+' km²';
    return types[area.shape]+' · '+size;
  }
  function nameArea(area,rename) {
    const sample=avg(filtered.filter(r=>contains(area,r)));
    const value=rename?area.name:types[area.shape]+'选区 '+area.id;
    modal(rename?'重命名区域':'保存选区','<form id="region-form">'+
      '<p>'+areaText(area)+'　'+amount(sample.n)+' 份样本'+
      (sample.n?'　'+price(sample.price)+' 元/㎡/月':'　当前筛选无样本，仍可保存。')+'</p>'+
      (volatile?'<p class="region-notice">'+esc(status)+'</p>':'')+
      '<label for="region-name">区域名称</label><input id="region-name" maxlength="32" required value="'+esc(value)+'" autocomplete="off">'+
      '<div id="region-message" role="alert"></div><div class="region-controls">'+
      '<button id="region-discard" type="button">取消</button><button class="action" type="submit">'+
      (rename?'保存名称':'保存并定位')+'</button></div></form>');
    $('region-discard').onclick=()=>rename?open():$('modal').close();
    const input=$('region-name');
    input.focus();input.select();
    $('region-form').onsubmit=e=>{
      e.preventDefault();
      const name=input.value.trim();
      if(!name || saved.some(a=>a.id!==area.id&&a.name===name)){
        $('region-message').textContent=!name?'请输入区域名称。':'已有同名区域，请更换名称。';
        input.focus();return;
      }
      area.name=name;
      if(!rename)saved.push(area);
      persist();
      if(rename){
        if(mapView.selection?.custom&&mapView.selection.id===area.id)window.selectCustomArea(area);
        open();
      }else select(area);
    };
  }
  function confirmRemoval(area) {
    modal('删除选区','<div id="region-removal"><p>确认删除「'+esc(area.name)+'」？原始租金样本会保留。</p>'+
      '<div class="region-controls"><button id="region-keep">取消</button><button class="action" id="region-remove">删除选区</button></div></div>');
    $('region-keep').onclick=open;
    $('region-remove').onclick=()=>{
      saved=saved.filter(a=>a.id!==area.id);
      persist();
      if(mapView.selection?.custom&&mapView.selection.id===area.id)pick(null);
      open();
    };
  }

  function comparisons(context) {
    const full=rows.filter(r=>inType(r)&&inSource(r));
    const figures=saved.map(area=>{
      const all=full.filter(r=>contains(area,r));
      const included=filtered.filter(r=>contains(area,r));
      const monthly=months.map(m=>avg(all.filter(r=>r.month===m)));
      return {area,monthly,...avg(included),sites:unique(included.map(pointKey)).length,
              sources:unique(included.map(r=>r.source)).length};
    });
    const top=Math.max(1,...figures.map(s=>s.price||0));
    const sheet=[['区域名称','形状','面积（平方公里）','日期范围','类型','租赁方式','来源筛选','来源权重','均价（元/㎡/月）',
                  '份数','点位数','来源数',...months.flatMap(m=>[m+'均价',m+'份数'])]];
    const table=figures.map(({area,monthly,n,price:value,sites,sources},i)=>{
      sheet.push([area.name,types[area.shape],area.km2.toFixed(6),...context,value==null?'':price(value),n,sites,sources,
        ...monthly.flatMap(m=>[m.price==null?'':price(m.price),m.n])]);
      const active=mapView.selection?.custom&&mapView.selection.id===area.id;
      const name=esc(area.name);
      return '<tr data-region-row="'+i+'"'+(active?' class="current"':'')+' style="--region-colour:'+colours[i%colours.length]+'">'+
        '<td><button class="region-name link" data-focus-region="'+i+'" title="在地图中定位">'+name+'</button>'+
        '<small>'+areaText(area)+'</small></td>'+
        '<td class="region-price"><b>'+price(value)+'</b><span><i style="width:'+100*(value||0)/top+'%"></i></span></td>'+
        '<td>'+amount(n)+'</td><td>'+amount(sites)+'</td><td>'+sources+'</td>'+
        '<td><button class="link" data-rename-region="'+i+'" aria-label="重命名'+name+'">改名</button>'+
        '<button class="link" data-delete-region="'+i+'" aria-label="删除'+name+'">删除</button></td></tr>';
    }).join('');
    const timeline=months.map((m,j)=>
      '<tr'+(m===month?' class="current"':'')+'><td>'+m+'</td>'+
      figures.map(({area,monthly},i)=>{
        const cell=monthly[j];
        return '<td>'+(cell.price==null?'—':'<button class="link" title="'+esc(area.name)+' · '+dateLabel(m)+'" data-region-month="'+j+'" data-region-index="'+i+'">'+price(cell.price)+'</button><small>'+amount(cell.n)+' 份</small>')+'</td>';
      }).join('')+'</tr>').join('');
    $('region-results').innerHTML=
      '<div class="scroll compare region-summary"><table aria-label="当前时段区域对比">'+
        '<thead><tr><th>区域 · 点击定位</th><th>均价（元/㎡/月）</th><th>样本数</th><th>点位数</th><th>来源数</th><th>管理</th></tr></thead><tbody>'+
        table+'</tbody></table></div>'+
      '<h3>逐月对比</h3><p>点击均价可定位到该区域与月份。单位为元/㎡/月，横线表示没有样本。</p>'+
      '<div class="scroll compare region-months"><table aria-label="逐月区域对比"><thead><tr><th>月份</th>'+
        saved.map(area=>'<th>'+esc(area.name)+'</th>').join('')+'</tr></thead><tbody>'+timeline+'</tbody></table></div>';
    const results=$('region-results');
    for(const b of results.querySelectorAll('[data-focus-region]'))b.onclick=()=>select(saved[+b.dataset.focusRegion]);
    for(const b of results.querySelectorAll('[data-rename-region]'))b.onclick=()=>nameArea(saved[+b.dataset.renameRegion],true);
    for(const b of results.querySelectorAll('[data-delete-region]'))b.onclick=()=>confirmRemoval(saved[+b.dataset.deleteRegion]);
    for(const b of results.querySelectorAll('[data-region-month]'))b.onclick=()=>{
      month=months[+b.dataset.regionMonth];select(saved[+b.dataset.regionIndex]);centerMonth();
    };
    $('region-export').onclick=()=>download(sheet,'自定义区域对比');
  }
  const shapes={
    circle:'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="1.5"/>',
    rect:'<rect x="2.5" y="5" width="19" height="14" rx="1.5"/><path d="m6 15 12-6" stroke-dasharray="2 3"/>',
    polygon:'<path d="M12 2 22 9 17 21 4 19 2 7z"/><circle cx="12" cy="2" r="1"/><circle cx="22" cy="9" r="1"/>'
  };
  function open(){
    cancelDrawing();
    const controls=Object.entries(types).map(([shape,label])=>
      '<button data-draw="'+shape+'"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">'+shapes[shape]+'</svg>'+label+'</button>').join('');
    const context=[dateLabel(month),typeGroups[type][0],modeNames[mode],source||'全部来源',Explore.weightName()];
    modal('自定义区域','<section id="regions">'+
      '<div class="region-shapes">'+controls+'</div>'+
      '<p>先移动地图到目标位置，再选择形状。圆形和矩形可以拖动或点两次，多边形沿边界依次点选。</p>'+
      '<div class="row"><h3>已保存区域 · '+saved.length+'</h3>'+
      '<button class="action" id="region-export" '+(saved.length?'':'disabled')+'>导出 CSV</button></div>'+
      '<p class="region-context">'+context.map(esc).join(' · ')+'</p>'+
      '<div id="region-results"></div><div class="region-notice" role="status">'+
      esc(status||'选区仅保存在当前浏览器。面积包含完整几何范围，租金统计沿用地图的排除规则，重叠区域各自计算。')+'</div></section>');
    for(const b of $('regions').querySelectorAll('[data-draw]'))b.onclick=()=>begin(b.dataset.draw);
    if(!saved.length){
      $('region-results').innerHTML='<div class="region-empty">保存选区后，可在这里比较租金、样本数和月度走势。</div>';
      return;
    }
    comparisons(context);
  }
  restore();
  window.AreaTools={open,contains,select,draw};
})();
