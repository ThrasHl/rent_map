'use strict';
(() => {
  const sides = ['A','B'];
  function matches(r,f) {
    const kinds = typeGroups[f.type][1];
    return (!f.month || r.month === f.month) && (!kinds || kinds.includes(r.kind)) &&
      (!f.source || r.source === f.source) && inMode(r,f.mode);
  }
  function startingPair(data) {
    const base = {month:'',type,mode,source};
    const available = new Set(data.filter(r=>matches(r,base)).map(r=>r.month));
    const periods = months.filter(m=>available.has(m));
    const left = month || periods.at(-2) || '';
    const right = month
      ? periods.filter(m=>m<month).at(-1) || periods.find(m=>m>month) || ''
      : periods.at(-1) || '';
    return [{...base,month:left},{...base,month:right}];
  }
  function compactDate(m) {
    const range=dateLabel(m).split(' 月 ')[1];
    return m+(range?' · '+range.replace(' 日','日'):'');
  }
  function describeDifference(a,b) {
    if(!a.n || !b.n || a.price==null || b.price==null)return '样本不足，无法比较';
    const diff = b.price - a.price;
    const signed = value => (value>=.05?'+':'')+(Math.abs(value)<.05?'0.0':value.toFixed(1));
    return signed(diff)+' 元/㎡/月'+(a.price>0?'（'+signed(100*diff/a.price)+'%）':'');
  }
  const filterNames = {month:'月份',type:'房源类型',mode:'租赁方式',source:'信息来源'};
  function panel(side) {
    const choices={
      month:opt('','全期')+months.map(m=>opt(m,compactDate(m))).join(''),
      type:typeGroups.map(([label],i)=>opt(i,label)).join(''),
      mode:Object.entries(modeNames).map(([key,name])=>opt(key,name)).join(''),
      source:opt('','全部来源')+sources.map(s=>opt(s,s)).join('')
    };
    return `<section data-side="${side}" aria-label="${side} 图">
      <div class="du-kpi">
        <strong>${side}</strong><b data-price>—</b><span>元/㎡/月</span><span data-samples></span>
      </div>
      <div class="du-filters">
        ${Object.entries(choices).map(([key,html])=>'<select data-field="'+key+'" aria-label="'+side+' 图'+filterNames[key]+'">'+html+'</select>').join('')}
      </div>
      <div class="du-canvas"><canvas tabindex="0" aria-label="${side} 图，可拖动缩放，点击选取 1.5 公里范围"></canvas>
        <div class="du-empty" hidden>此筛选组合没有样本</div>
        <span class="du-ruler"></span><output class="du-hover" hidden></output>
      </div>
    </section>`;
  }
  function open() {
    if(document.getElementById('dual-maps'))return;
    stop();
    hover();
    const data=rows.filter(eligible);
    const dialog=document.createElement('dialog');
    dialog.id='dual-maps';
    dialog.setAttribute('aria-labelledby','du-title');
    const selection=selected?placeTitle()+(radius?' · '+radius+' km':''):'';
    dialog.innerHTML=`
      <div class="du-titlebar">
        <h2 id="du-title">双图对比</h2>
        <span class="du-linkstate"><i></i>视野联动</span>
        <button type="button" id="du-swap">⇄　交换条件</button>
        <button type="button" id="du-reset">重置视野</button>
        <button type="button" id="du-close" aria-label="关闭双图对比" autofocus>×</button>
      </div>
      <div class="du-options">
        <label>统计范围<select id="du-range">
          ${selection?opt('selection','主图 · '+selection):''}
          ${opt('all','全部覆盖区')}${opt('visible','当前视野')}
          <option value="pin" hidden>选点周边 1.5 km</option>
        </select></label>
        <label>指标<select id="du-method"><option value="mean">均价</option><option value="median">中位数</option></select></label>
        <span class="du-hint">在任一地图点击，比较同一位置周边 1.5 km</span>
        <div class="du-zoom"><button type="button" id="du-plus" aria-label="同时放大">＋</button>
          <button type="button" id="du-minus" aria-label="同时缩小">－</button></div>
      </div>
      <div class="du-panes">${sides.map(panel).join('')}</div>
      <div class="du-summary">
        <div role="status" aria-live="polite">B − A <strong id="du-difference"></strong></div>
        <span id="du-context"></span>
        <div class="du-scale"><span>${defaultMapScale.min}</span><i></i><span>${defaultMapScale.max}+</span></div>
      </div>
      <div class="du-credit">两图共用主图数据质量与权重设置，统计范围只限制汇总值。不同样本的价差不等于实际涨跌。 <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a></div>`;
    const find=selector=>dialog.querySelector(selector);
    const range=find('#du-range'), method=find('#du-method');
    const ramp=defaultMapScale.colors.map(c=>'rgb('+c.join(',')+')');
    find('.du-scale i').style.background='linear-gradient(90deg,'+ramp.join(',')+')';
    const start={cx:mapView.cx,cy:mapView.cy,zoom:mapView.zoom};
    const pair=startingPair(selected?data.filter(inArea):data);
    let pin=null,timer;
    const charts=[];
    document.body.append(dialog);
    dialog.addEventListener('close',()=>{
      clearTimeout(timer);
      for(const c of charts)c.view.destroy();
      dialog.remove();
    },{once:true});
    dialog.showModal();
    function inRange(r) {
      if(range.value==='selection')return inArea(r);
      if(range.value==='pin')return !pin.excluded && dist(r,pin)<=1.5;
      if(range.value==='visible'){
        const v=charts[0].view;
        return Math.abs(r.x-v.cx)*v.zoom<=v.w/2 && Math.abs(r.y-v.cy)*v.zoom<=v.h/2;
      }
      return true;
    }
    function stats() {
      const summary=charts.map(c=>{
        const stats=avg(c.records.filter(inRange),method.value);
        c.node.querySelector('[data-price]').textContent=price(stats.price);
        c.node.querySelector('[data-samples]').textContent=amount(stats.n)+' 份样本';
        return stats;
      });
      find('#du-difference').textContent=describeDifference(...summary);
      const label=range.value==='pin'?pin.name+' · 1.5 km':range.selectedOptions[0].textContent;
      const warning=summary.some(s=>s.n>0&&s.n<10)?' · 样本偏少':'';
      find('#du-context').textContent=label+warning;
    }
    function redrawRange() {
      for(const c of charts){
        const p=range.value==='pin'?pin:range.value==='selection'?selected:null;
        c.view.selection=p;
        c.view.radius=p===pin&&pin?1.5:p?radius:0;
        c.view.redraw();
      }
      stats();
    }
    function dropPin(p){
      pin={x:p.x,y:p.y,name:p.name?p.name+(p.lines?'站':''):'地图选点'};
      pin.excluded=charts[0].view.at(pin).excluded;
      if(pin.excluded)pin.name+='（范围外）';
      const option=range.querySelector('[value="pin"]');
      option.hidden=false;
      range.value='pin';
      redrawRange();
    }
    function drawSide(i){
      const c=charts[i],f=pair[i];
      for(const sel of c.node.querySelectorAll('select')){
        const key=sel.dataset.field;
        sel.value=String(f[key]);
        sel.title=filterNames[key]+' · '+(key==='month'?dateLabel(f.month):sel.selectedOptions[0].textContent);
      }
      c.records=data.filter(r=>matches(r,f));
      c.view.groups=group(c.records,method.value);
      c.node.querySelector('.du-empty').hidden=c.records.length!==0;
      c.tip.hidden=true;
      c.view.redraw();
    }
    function refreshBoth(){
      drawSide(0);
      drawSide(1);
      redrawRange();
    }
    for(const side of sides){
      const node=find('[data-side="'+side+'"]'),canvas=node.querySelector('canvas');
      const tip=node.querySelector('.du-hover');
      const i=charts.length;
      const view=new RentMap(canvas,dropPin,p=>{
        if(!p){tip.hidden=true;return}
        const s=p.lines?avg(charts[i].records.filter(r=>dist(p,r)<=1.5),method.value):p;
        const unit=p.lines?'站 · 1.5 km':' · 本点';
        const outside=p.lines&&view.at(p).excluded;
        tip.textContent=p.name+unit+' · '+(outside?'统计范围外':s.n?price(s.price)+' 元/㎡/月 · '+amount(s.n)+' 份':'无样本');
        tip.hidden=false;
      });
      charts.push({view,node,tip,records:[]});
      view.measureEl=node.querySelector('.du-ruler');
      view.afterDraw=v=>{if(v.selection?.custom)AreaTools.draw(v)};
      view.setView(start);
      view.onViewChange=v=>{
        charts[1-i].view.setView(v);
        if(range.value==='visible'){
          clearTimeout(timer);
          timer=setTimeout(stats,90);
        }
      };
      for(const sel of node.querySelectorAll('select')){
        sel.onchange=()=>{
          const key=sel.dataset.field;
          pair[i][key]=key==='type'?Number(sel.value):sel.value;
          drawSide(i);
          stats();
        };
      }
    }
    // Update the visible-area summary on responsive reflow, without tying it to every draw.
    const observer=new ResizeObserver(()=>{
      if(dialog.open && range.value==='visible')stats();
    });
    observer.observe(charts[0].view.el);
    dialog.addEventListener('close',()=>observer.disconnect(),{once:true});
    find('#du-close').onclick=()=>dialog.close();
    find('#du-plus').onclick=()=>charts[0].view.magnify(1.6);
    find('#du-minus').onclick=()=>charts[0].view.magnify(1/1.6);
    find('#du-swap').onclick=()=>{pair.reverse();refreshBoth()};
    find('#du-reset').onclick=()=>{
      for(const c of charts)c.view.setView(start);
      if(range.value==='pin')range.value=selection?'selection':'all';
      redrawRange();
    };
    range.onchange=redrawRange;
    method.onchange=refreshBoth;
    refreshBoth();
  }
  if(typeof window==='undefined'){
    module.exports={matches,startingPair,describeDifference};
    return;
  }
  window.DualMaps={open};
})();
