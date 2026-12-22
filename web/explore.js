/* Main-map display metrics, kept independent of the side-by-side maps. */
const Explore=(()=>{
  'use strict';
  const cash='元/㎡/月';
  const diffColors=[[34,98,193],[91,164,213],[226,234,235],[245,144,89],[196,37,73]];
  const layers={
    mean:{label:'租金均价',unit:cash},
    median:{label:'租金中位数',unit:cash},
    p25:{label:'下四分位数',unit:cash},
    p75:{label:'上四分位数',unit:cash},
    trim:{label:'截尾均价',unit:cash},
    density:{label:'样本密度',unit:'加权份数',scale:{min:0,max:32,colors:[[221,240,251],[133,202,232],[57,135,210],[68,71,183],[59,21,102]]}},
    quality:{label:'可信度',unit:'分',scale:{min:0,max:100,colors:[[185,79,56],[243,164,61],[242,221,131],[75,183,155],[8,123,110]]}},
    change:{label:'租金环比',unit:'%',scale:{min:-40,max:40,colors:diffColors}},
    gap:{label:'整租减合租',unit:cash,scale:{min:-120,max:120,colors:diffColors}}
  };
  let current='mean',before='',status='';
  const layer=()=>layers[current];
  const statistic=()=>layer().scale?'mean':current;
  const title=()=>layer().scale?'租金均价':layer().label;
  const signed=v=>(v>0?'+':'')+price(v);
  const weightName=()=>({sample:'样本加权',equal:'来源等权',custom:'自定义权重'})[weighting.mode];
  const codeOf=r=>r.leaseMode;
  function gap(list){
    const a=avg(list.filter(r=>codeOf(r)==='整租')),b=avg(list.filter(r=>codeOf(r)==='合租'));
    return RentStats.delta(a.price,b.price,false);
  }
  function legend(){
    const {label,unit,scale}=layer(),root=$('legend');
    root.querySelector('b').textContent=label;
    root.querySelector('span').textContent=unit;
    root.querySelector('.gradient').style.background=scale?'linear-gradient(90deg,'+scale.colors.map(c=>'rgb('+c+')').join(',')+')':'';
    const [lo,hi]=scale?[scale.min,scale.max]:[30,310];
    root.querySelector('.scale').innerHTML=Array.from({length:5},(_,i)=>'<span>'+(lo+(hi-lo)*i/4)+(i===4?'+':'')+'</span>').join('');
    $('metric').value=current;
  }
  function calculate(typed){
    let groups=group(filtered,statistic());
    const {scale}=layer();
    const opt=mapView.options;
    opt.scale=scale?{...scale,format:v=>(v>0&&scale.min<0?'+':'')+Math.round(v)+(current==='change'?'%':'')}:undefined;
    opt.density=current==='density';
    status='';before='';
    if(current==='change'){
      const now=month||months.at(-1);
      const ix=months.indexOf(now);
      before=ix>0?months[ix-1]:'';
      const prior=new Map(group(typed.filter(r=>r.month===before)).map(g=>[g.key,g]));
      groups=group(typed.filter(r=>r.month===now));
      for(const g of groups){
        const prev=prior.get(g.key);
        g.value=RentStats.delta(g.price,prev?.price,true);
        g.importance=Math.min(g.n,prev?.n||0);
      }
      groups=groups.filter(g=>g.value!=null);
      status=before?now+' 对比 '+before+' · 相同坐标 '+amount(groups.length)+' 处':'首月没有上月数据';
    }else if(current==='gap'){
      for(const g of groups){g.value=gap(g.list);g.importance=1}
      groups=groups.filter(g=>g.value!=null);
      status='同点整租均价 − 合租均价 · 可比 '+amount(groups.length)+' 处';
    }else if(current==='quality'){
      for(const g of groups){g.value=RentStats.quality(g.list).score;g.importance=1}
      status='按样本量、来源分布、定位和面积口径打分';
    }else if(current==='density'){
      for(const g of groups){g.value=g.n;g.importance=g.n}
      status='颜色显示邻近样本的距离加权份数，数字为本点份数';
    }else if(weighting.mode!=='sample'){
      const masses=new Map();
      for(const {r,mass} of RentStats.pooled(filtered,weighting).entries){
        const key=pointKey(r);
        masses.set(key,(masses.get(key)||0)+mass);
      }
      for(const g of groups){g.value=g.price;g.importance=masses.get(g.key)}
    }
    if((current==='change'||current==='gap')&&!groups.length)status+=' · 无配对数据，未补值';
    mapView.groups=groups;
    legend();
    $('metric-note').hidden=!status;
    $('metric-note').textContent=status;
    $('legend').classList.toggle('annotated',!!status);
  }
  function tooltip(p){
    if(p.lines||p.value==null||!layer().scale)return '';
    return '<br>'+layer().label+' '+(current==='gap'||current==='change'?signed(p.value):Math.round(p.value))+' '+(current==='density'?'份':layer().unit);
  }
  function openDistribution(){
    const d=avg(periodRows,'all'),q=RentStats.quality(periodRows);
    const series=[['均价',d.mean],['下四分位数',d.p25],['中位数',d.median],['上四分位数',d.p75],['截尾均价',d.trim]];
    const parts=['样本量','来源分布','定位精度','面积口径'];
    modal('价格分布与可信度','<p>'+esc(placeTitle())+' · '+dateLabel(month)+' · '+esc(modeNames[mode])+' · '+weightName()+' · '+amount(d.n)+' 份</p>'+
      '<div class="distribution">'+series.map(([key,v])=>'<div><small>'+key+'</small><b>'+price(v)+'</b></div>').join('')+'</div>'+
      '<p>单位为元/㎡/月。四分位数以累计权重为准，切点正好在两份样本之间时取两者均值。截尾均价各去除最低与最高的 10% 权重，边界按比例计算。</p>'+
      '<h3>可信度 '+(q.score??'—')+' · '+q.level+'</h3>'+
      (q.n?'<div class="score-detail">'+q.parts.map((v,i)=>'<div><span>'+parts[i]+'</span><meter value="'+v+'" max="'+[40,25,20,15][i]+'"></meter><span>'+price(v)+' / '+[40,25,20,15][i]+'</span></div>').join('')+'</div>':'')+
      '<p>这是样本覆盖评分，不能当作置信概率。样本量按对数增长，30 份封顶。来源越均衡得分越高。站点或街巷定位、估算面积及未注明租赁方式都会降低得分。单份最高 40 分，单一来源最高 65 分。评分基于去重后的样本，与价格权重分开计算。</p>'+
      '<p>热力图先在同一坐标内计算统计量，再对相邻点加权平滑。环比仅比较上月与本月都有样本的点，全期模式使用最新两月。首尾月按统计区间截取。区域环比按各点两月样本数较小值加权平均。价差只比较同一坐标的两种租法，按点位等权平均。上述数值会受到房源构成影响。</p>'+
      '<div class="row"><button class="link" id="dist-weights">设置来源权重</button><button id="dist-csv" class="action">导出分布</button></div>');
    $('dist-weights').onclick=()=>{$('modal').close();weights()};
    $('dist-csv').onclick=()=>download([['区域','月份','权重','样本数',...series.map(x=>x[0]),'可信度'],[placeTitle(),dateLabel(month),weightName(),d.n,...series.map(x=>price(x[1])),q.score]],'价格分布');
  }
  function weights(){
    modal('来源权重','<form id="weights-form"><div class="weight-choices">'+
      [['sample','按样本加权','每份有效样本权重相同'],['equal','来源等权','每个有数据的来源总权重相同'],['custom','自定义权重','按来源设置相对权重，0 表示不计入']].map(([id,label,sub])=>
        '<label><input type="radio" name="weight" value="'+id+'" '+(id===weighting.mode?'checked':'')+'><span><b>'+label+'</b><small>'+sub+'</small></span></label>').join('')+
      '</div><div id="weight-grid">'+sources.map((name,i)=>'<label><span>'+esc(name)+'</span><input id="weight-'+i+'" type="number" value="'+(weighting.weights[name]??1)+'" min="0" max="100" step="0.01" required></label>').join('')+'</div>'+
      '<p>切换来源权重后，地图和当前统计分别在可用样本中重新归一化。跨平台同报价在各参与来源间均分一份。计数与可信度不按价格权重放大。</p>'+
      '<div id="weight-error" role="alert"></div><div class="row"><button type="button" id="weight-default" class="link">恢复样本加权</button><button class="action" id="weight-apply">应用权重</button></div></form>');
    const form=$('weights-form');
    function sync(){
      const enabled=form.elements.weight.value==='custom';
      $('weight-grid').hidden=!enabled;
      for(const input of $('weight-grid').querySelectorAll('input'))input.disabled=!enabled;
      $('weight-error').textContent='';
    }
    // Clearing a tall error on blur can move the button between pointerdown and click.
    form.onchange=e=>{if(e.target.name==='weight')sync()};
    $('weight-grid').oninput=()=>{$('weight-error').textContent=''};
    sync();
    $('weight-default').onclick=()=>{form.elements.weight.value='sample';for(const i of $('weight-grid').querySelectorAll('input'))i.value=1;sync()};
    form.onsubmit=e=>{
      e.preventDefault();
      const choice=form.elements.weight.value;
      const values=Object.fromEntries(sources.map((s,i)=>[s,$('weight-'+i).valueAsNumber]));
      if(choice==='custom'&&!Object.values(values).some(v=>v>0)){
        $('weight-error').textContent='至少保留一个非零来源。';return;
      }
      weighting={mode:choice,weights:choice==='custom'?values:{}};
      $('modal').close();window.refreshQuality();
    };
  }
  function pairing(){
    if(current!=='change'&&current!=='gap')return '';
    const matched=mapView.groups.filter(g=>inArea(g.list[0]));
    let mass=0,sum=0;
    for(const g of matched){mass+=g.importance;sum+=g.importance*g.value}
    const isChange=current==='change';
    const selection=isChange?(month||months.at(-1))+' 环比':'整租减合租';
    const hint=isChange?'同一坐标两月的均价变化率，按两月中较少的样本数加权':'各点整租均价减去合租均价，再按点位等权平均';
    const result=mass?signed(sum/mass)+' '+layer().unit:'无可比点';
    const reset=!isChange&&['whole','room','unspecified'].includes(mode)
      ?'<button type="button" class="link" id="pair-all">切换到全部方式</button>':'';
    return '<div id="pair-result" title="'+hint+'"><span>'+selection+' · '+amount(matched.length)+' 处</span><b>'+result+'</b>'+reset+'</div>';
  }
  function insights(list){
    const q=RentStats.quality(list);
    const entry='<button id="distribution" title="分位数、截尾均值与可信度说明">价格分布 · 可信度 '+(q.score??'—')+icon('chevron',13)+'</button>';
    return pairing()+'<div class="insights">'+entry+'<button id="weights" title="设置来源权重">'+weightName()+icon('filter',13)+'</button></div>';
  }
  function init(){
    $('metric').innerHTML=Object.entries(layers).map(([k,v])=>opt(k,v.label)).join('');
    $('metric').onchange=e=>{
      stop();hover();current=e.target.value;
      $('heat').checked=mapView.options.heat=true;$('legend').hidden=false;
      refresh();
    };
    const menu=$('explore-menu'),btn=$('explore-button');
    function show(open){menu.hidden=!open;btn.setAttribute('aria-expanded',open)}
    btn.onclick=()=>show(menu.hidden);
    const routes={draw:()=>AreaTools.open(),dual:()=>DualMaps.open(),rail:()=>TransitTools.analysis(),commute:()=>TransitTools.commute(),assess:()=>DecisionTools.assess(),cost:()=>DecisionTools.cost(),review:()=>QualityTools.open(),weights};
    for(const b of menu.querySelectorAll('button')){
      b.onclick=()=>{show(false);stop();hover();btn.focus({preventScroll:true});routes[b.dataset.tool]()};
    }
    document.addEventListener('pointerdown',e=>{if(!e.target.closest('#explore-wrap'))show(false)});
    document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!menu.hidden){show(false);btn.focus()}});
    $('explore-wrap').addEventListener('focusout',e=>{if(e.relatedTarget&&!$('explore-wrap').contains(e.relatedTarget))show(false)});
  }
  return {init,calculate,insights,statistic,title,tooltip,weights,openDistribution,weightName};
})();
