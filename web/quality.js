// Local review and corrections for the read-only rent snapshot.
(() => {
  'use strict';
  const VERSION = 1;
  const STORE = 'rent_map.quality.v1';
  const EXACT_NOTE = '同日同小区、坐标、面积及价格跨平台一致，综合统计仅计一次。';
  const signatureKeys = ['source','kind','name','date','month','url','lng','lat','leaseMode','areaBasis',
    'price','rent','area','count','roomArea','totalArea','bedrooms','halls','bathrooms','floor'];
  const editable = ['rent','price','area','leaseMode','areaBasis','roomArea','totalArea',
    'bedrooms','halls','hallWeight','evidence','note','jointQuote'];
  const methods = {'整套面积':'整租','房间面积':'合租','户型估算':'合租','平台面积':'未注明','项目公示':'项目'};
  const methodLabel = {'整套面积':'整租 · 整套面积','房间面积':'合租 · 房间面积','户型估算':'合租 · 户型估算',
    '平台面积':'未注明 · 平台面积','项目公示':'项目公示单价'};
  let records=[], byRow=new WeakMap(), byId=new Map(), patches=new Map(), storageWarning='';
  const key = (r,fields) => JSON.stringify(fields.map(f=>r[f]));
  const add = (m,k,e) => {if(!m.has(k))m.set(k,[]);m.get(k).push(e)};
  const fmt = n => Number.isFinite(n)?String(+n.toFixed(2)):'—';
  const changed = row => patches.has(byRow.get(row)?.id);
  const enabled = row => patches.get(byRow.get(row)?.id)?.exclude!==true;
  const flags = row => byRow.get(row)?.flags || [];
  const assert = (test,reason) => {if(!test)throw new Error(reason)};

  function init(rows) {
    byRow=new WeakMap();
    byId=new Map();
    storageWarning='';
    patches=new Map();
    const seen=new Map();
    records=rows.map((row,index)=>{
      const base=key(row,signatureKeys);
      const number=seen.get(base)||0;
      seen.set(base,number+1);
      const id=number ? base+'#'+number : base;
      const rec={row,index,id,original:{...row},flags:[],peers:[],reasons:[]};
      byRow.set(row,rec);
      byId.set(id,rec);
      return rec;
    });
    hydrate(load(),RENT.scope.hallWeight);
  }

  function quartile(sorted,q){
    const x=(sorted.length-1)*q,lo=Math.floor(x),hi=Math.ceil(x);
    return sorted[lo]+(sorted[hi]-sorted[lo])*(x-lo);
  }

  function warn(e,label,message){
    if(!e.flags.includes(label))e.flags.push(label);
    e.reasons.push(message);
  }

  function outliers(group,field,label,unit){
    const values=group.filter(e=>enabled(e.row)).map(e=>e.row[field]).filter(Number.isFinite).sort((a,b)=>a-b);
    if(values.length<12)return;
    const q1=quartile(values,.25),q3=quartile(values,.75),band=1.5*(q3-q1);
    if(band<=0)return;
    const lo=Math.max(0,q1-band), hi=q3+band;
    for(const e of group) {
      const n=e.row[field];
      if(n<lo||n>hi)warn(e,label+'离群','同区、同类型和租赁方式共 '+values.length+' 条，'+label+'复核范围 '+fmt(lo)+'–'+fmt(hi)+' '+unit+'。');
    }
  }

  function recheck(){
    const sets=new Map();
    for(const e of records){
      const r=e.row;
      e.flags=[];e.peers=[];e.reasons=[];
      if(r.leaseMode==='项目')continue;
      add(sets,key(r,['district','kind','leaseMode']),e);
      if(r.bedrooms===1&&r.area>=100)warn(e,'面积需核对','一室记录的计价面积达到 100 ㎡，请核对租用范围。');
      if(r.areaBasis==='房间面积'&&r.area>60)warn(e,'面积需核对','单间记录超过 60 ㎡，请核对是否填入整套面积。');
      if((r.leaseMode==='整租'&&(/合租|出租一间|只租一间|单间出租|主卧出租|次卧出租/.test(r.evidence+r.note)||r.roomArea!=null))
        ||(r.leaseMode==='合租'&&r.areaBasis==='整套面积')
        ||(r.leaseMode==='合租'&&r.totalArea!=null&&r.area>=r.totalArea))
        warn(e,'租法冲突','租赁方式、房间面积或原文提示不一致。');
      if(Number.isFinite(r.rent)&&Math.abs(r.rent/r.area-r.price)>.01)
        warn(e,'单价不符','月租除以计价面积与原单价不符。');
    }
    compareQuotes();
    for(const group of sets.values()){
      outliers(group,'price','单价','元/㎡/月');
      outliers(group,'area','面积','㎡');
    }
  }
  // Preserve source rows, but recalculate the exact groups if local corrections
  // change a merge key. Near matches are review links only.
  function compareQuotes(){
    const exact=new Map(),near=new Map();
    for (const e of records) {
      const r=e.row;
      delete r.jointQuote;
      if(r.note?.endsWith(EXACT_NOTE))r.note=r.note.slice(0,-EXACT_NOTE.length);
      if(r.kind!=='市场挂牌'||r.precision!=='小区'||!r.date||!r.rent||r.count!==1)continue;
      const fields=['name','district','lng','lat','date','area','rent','price','leaseMode','areaBasis'];
      if(r.areaBasis==='户型估算')fields.push('totalArea','bedrooms','halls');
      if(enabled(r))add(exact,key(r,fields),e);
      e.day=Date.parse(r.date+'T00:00:00Z')/86400000;
      add(near,key(r,['name','district','leaseMode']),e);
    }
    let id=0;
    for(const group of exact.values()){
      if(group.length<2||new Set(group.map(e=>e.row.source)).size!==group.length)continue;
      id++;
      for(const e of group){
        e.row.jointQuote=id;
        e.row.note=(e.row.note||'')+EXACT_NOTE;
      }
    }
    for(const group of near.values()){
      if(group.length<2)continue;
      group.sort((a,b)=>a.day-b.day);
      for(let i=0;i<group.length;i++){
        const a=group[i], r=a.row;
        for(let j=i+1;j<group.length;j++){
          const b=group[j],s=b.row;
          if(b.day-a.day>7)break;
          if(r.source===s.source||!Number.isFinite(b.day-a.day))continue;
          if(r.jointQuote&&r.jointQuote===s.jointQuote){
            a.peers.push(b);b.peers.push(a);continue;
          }
          if(Math.abs(r.area-s.area)>Math.max(.5,.01*Math.min(r.area,s.area)))continue;
          if(Math.abs(r.rent-s.rent)>.03*Math.min(r.rent,s.rent))continue;
          if(['bedrooms','halls','bathrooms','floor'].some(k=>r[k]!=null&&s[k]!=null&&r[k]!==s[k]))continue;
          a.peers.push(b);b.peers.push(a);
          if(enabled(r)&&enabled(s)){
            for(const peer of [a,b])if(!peer.flags.includes('跨平台相似'))warn(peer,'跨平台相似','不同平台在 7 日内发布的小区、出租方式、面积和租金相近，逐条核对后再决定是否排除。');
          }
        }
      }
    }
  }
  function values(r){
    const v={areaBasis:r.areaBasis};
    if(v.areaBasis==='项目公示')v.price=r.price;
    else {
      v.rent=r.rent;
      if(v.areaBasis==='户型估算')Object.assign(v,{totalArea:r.totalArea,bedrooms:r.bedrooms,halls:r.halls});
      else v.area=r.area;
    }
    return v;
  }

  function fields(object,names){
    return !!object&&typeof object==='object'&&!Array.isArray(object)
      &&Object.keys(object).length===names.length&&names.every(k=>Object.hasOwn(object,k));
  }

  function calculate(v,weight){
    const basis=v.areaBasis;
    assert(typeof basis==='string'&&Object.hasOwn(methods,basis)&&fields(v,Object.keys(values(v))),'请按当前计价方式填写全部对应字段。');
    const patch={areaBasis:basis,leaseMode:methods[basis]};
    const valid=n=>typeof n==='number'&&n>0&&Number.isFinite(n);
    if(basis==='项目公示'){
      assert(valid(v.price),'请输入大于零的项目单价。');
      return {...patch,price:v.price};
    }
    assert(valid(v.rent),'月租必须大于零。');
    patch.rent=v.rent;
    if(basis==='户型估算'){
      assert(valid(v.totalArea),'请填写整套总面积。');
      assert(Number.isSafeInteger(v.bedrooms)&&v.bedrooms>=1&&
        Number.isSafeInteger(v.halls)&&v.halls>=0&&v.bedrooms+v.halls>1,'房间和厅均须为整数，一室零厅应使用房间标注面积。');
      Object.assign(patch,{totalArea:v.totalArea,bedrooms:v.bedrooms,halls:v.halls,hallWeight:weight});
      patch.area=v.totalArea/(v.bedrooms+weight*v.halls);
    }else{
      assert(valid(v.area),'计价面积必须大于零。');
      patch.area=v.area;
      if(basis==='房间面积')patch.roomArea=v.area;
    }
    patch.price=+(v.rent/patch.area).toFixed(4);
    assert(valid(patch.area)&&valid(patch.price),'请核对月租和计价面积。');
    return patch;
  }

  const whole=r=>r.totalArea??(r.areaBasis==='整套面积'?r.area:null);
  function checkEdit(rec,p,weight){
    assert(fields(p,['exclude','reason','values'])&&typeof p.exclude==='boolean'
      &&typeof p.reason==='string'&&p.reason.length<=240,'修订格式不正确，备注应在 240 字以内。');
    assert(p.values&&typeof p.values==='object','修订缺少计价字段。');
    const calc=calculate(p.values,weight);
    assert((rec.original.areaBasis==='项目公示')===(calc.areaBasis==='项目公示'),'项目公示与单套房源不能互相改写。');
    if(calc.areaBasis==='房间面积'&&whole(rec.original)!=null)
      assert(calc.area<whole(rec.original),'房间标注面积应小于原始整套面积。');
    return calc;
  }

  function current(e,p,weight){
    const r={...e.original};
    if(r.areaBasis==='户型估算')Object.assign(r,calculate(values(r),weight));
    if(!p)return r;
    const corrected=checkEdit(e,p,weight);
    if(key(values(r),Object.keys(values(r)))!==key(values(corrected),Object.keys(values(corrected)))){
      for(const k of ['hallWeight','totalArea','roomArea'])delete r[k];
      if(corrected.areaBasis==='房间面积'&&whole(e.original)!=null)r.totalArea=whole(e.original);
      Object.assign(r,corrected);
      r.evidence='本地修正。'+p.reason;
      r.note='原计价方式为'+e.original.areaBasis+'，原单价 '+fmt(e.original.price)+' 元/㎡/月。';
    }else if(p.reason)r.evidence='本地备注。'+p.reason+' '+(r.evidence||'');
    return r;
  }

  function hydrate(next,weight){
    // Validate every modified row before touching the live objects.
    const changedIds=new Set([...patches.keys(),...next.keys()]);
    const diff=[];
    for(const id of changedIds){
      const e=byId.get(id);
      assert(e,'找不到修订对应的原始记录。');
      diff.push([e.row,current(e,next.get(id),weight)]);
    }
    for(const [row,r] of diff){
      for(const name of editable){
        if(Object.hasOwn(r,name))row[name]=r[name];
        else delete row[name];
      }
    }
    patches=next;
    recheck();
  }

  const encode=entries=>JSON.stringify({version:VERSION,edits:Array.from(entries,([id,edit])=>({id,edit}))},null,2);
  function decode(text,weight,allowMissing=false){
    const file=JSON.parse(text);
    assert(fields(file,['version','edits'])&&file.version===VERSION&&Array.isArray(file.edits),'请选择由本工具导出的修订 JSON。');
    const result=new Map();
    let missing=0;
    for(const item of file.edits){
      assert(fields(item,['id','edit'])&&typeof item.id==='string','原始记录编号或修订格式不正确。');
      const rec=byId.get(item.id);
      if(allowMissing&&!rec){missing++;continue}
      assert(rec,'修订文件含本批次不存在或已经变化的记录，未导入。');
      assert(!result.has(item.id),'修订文件中同一记录出现了多次，未导入。');
      checkEdit(rec,item.edit,weight);
      result.set(item.id,item.edit);
    }
    if(missing)storageWarning='有 '+missing+' 条修订对应的原始记录已变化，本次没有套用。';
    return result;
  }

  // Separate archives by page path and scope. Keep discarded source records
  // in a previous snapshot's local store when the user switches time windows.
  const storeKey=()=>STORE+'.'+JSON.stringify([RENT.demo===true,window.location?.pathname,RENT.scope.start,RENT.scope.end]);
  function load(){
    try{
      const raw=localStorage.getItem(storeKey());
      if(raw)return decode(raw,RENT.scope.hallWeight,true);
    }catch{
      storageWarning='无法读取本地修订。本页仍可使用，建议导出备份。';
    }
    return new Map();
  }

  function commit(next){
    hydrate(next,hallWeight);
    try{
      localStorage.setItem(storeKey(),encode(next));
      storageWarning='';
    }catch{
      storageWarning='浏览器无法持久保存，更改仅在本页生效。请导出修订。';
    }
    window.refreshQuality();
  }
  const element=id=>document.getElementById(id);
  const safe=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const option=(v,t)=>'<option value="'+safe(v)+'">'+safe(t)+'</option>';
  const pageSize=25;
  let filter={tab:'review',term:'',source:'',page:0};
  function present(title,html){
    if(element('modal').open)element('modal').close();
    modal(title,'<section class="q-tools">'+html+'</section>');
  }

  function saveBackup(){
    const blob=new Blob([encode(patches)],{type:'application/json'});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download='上海租金_本地修订.json';
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  }

  function notice(message){
    const status=element('q-status');
    status.textContent=[message,storageWarning].filter(Boolean).join(' ');
    status.hidden=!status.textContent;
  }

  function stageUpload(batch){
    const conflicts=[...batch.keys()].filter(k=>patches.has(k)).length;
    const box=element('q-confirm');
    box.hidden=false;
    box.innerHTML='<span>已验证 '+batch.size+' 条修订，将覆盖本地其中 '+conflicts+' 条，其他修订保持不变。</span>'+
      '<button id="q-commit-import" class="action">合并修订</button><button id="q-abort">取消</button>';
    element('q-abort').onclick=()=>box.hidden=true;
    element('q-commit-import').onclick=()=>{
      commit(new Map([...patches,...batch]));
      filter={tab:'changed',term:'',source:'',page:0};
      dashboard('已导入 '+batch.size+' 条修订。');
    };
  }

  function open(){
    filter={tab:'review',term:'',source:'',page:0};
    dashboard();
  }

  function dashboard(message=''){
    const pool=records.filter(e=>e.flags.length||!enabled(e.row)||changed(e.row));
    const tabs=[
      ['review','待核对',records.filter(e=>e.flags.length&&enabled(e.row))],
      ['similar','跨平台相似',records.filter(e=>e.flags.includes('跨平台相似'))],
      ['merged','同报价已合并',records.filter(e=>e.row.jointQuote)],
      ['changed','本地修订',pool.filter(e=>changed(e.row))],
      ['excluded','已排除',pool.filter(e=>!enabled(e.row))],
      ['all','全部记录',records]
    ];
    const tab=tabs.find(t=>t[0]===filter.tab);
    const sources=[...new Set(records.map(e=>e.row.source))].sort((a,b)=>a.localeCompare(b,'zh-CN'));
    present('房源复核与纠错',
      '<div class="q-toolbar"><div>全库检查 · '+records.length.toLocaleString('zh-CN')+' 条记录。提示仅供核对，未自动移除。</div>'+
      '<div class="q-buttons"><button id="q-upload">导入修订</button><input type="file" hidden accept=".json,application/json" id="q-file">'+
      '<button id="q-export" '+(patches.size?'':'disabled')+'>导出修订 ('+patches.size+')</button></div></div>'+
      '<div id="q-status" role="status" hidden></div><div class="q-buttons" id="q-confirm" hidden></div>'+
      '<div class="q-tabs">'+tabs.map(([k,t,set])=>'<button data-q-tab="'+k+'" aria-pressed="'+(k===filter.tab)+'">'+t+' <b>'+set.length+'</b></button>').join('')+'</div>'+
      '<div class="q-search"><input id="q-find" type="search" placeholder="搜小区、区名、日期、提示或备注" aria-label="搜索复核记录">'+
      '<select id="q-source" aria-label="复核来源">'+option('','全部来源')+sources.map(s=>option(s,s)).join('')+'</select></div>'+
      '<div class="q-scroll" id="q-results"></div>'+
      '<div class="q-toolbar"><div id="q-count" aria-live="polite"></div><div class="q-buttons"><button id="q-prev">上一页</button><button id="q-next">下一页</button></div></div>'+
      '<details class="q-rule"><summary>规则、去重与本地保存</summary>按区、类型和租赁方式分组。至少 12 条记录时，以四分位距的 1.5 倍向外延伸筛查极端值。'+
      '房间面积超过 60 ㎡、一室达到 100 ㎡、租赁方式与文字或面积冲突也会提示。不同来源的同小区同租法挂牌，日期相差不超过 7 天、面积差不超过 0.5 ㎡ 或 1%、月租差不超过 3%，且双方提供的户型和楼层字段不冲突时列为相似。'+
      '同一天且小区、坐标、单价、月租及计价面积等完全一致并各来源各一条时，综合统计只计一次，来源各自保留。'+
      '纠错仅写入此浏览器。导出文件包括原始记录标识、房源链接及用户备注，请勿填写个人信息。'+
      (patches.size?'<button id="q-reset">恢复全部原始记录</button>':'')+'</details>');
    notice(message);
    const term=element('q-find'),source=element('q-source');
    term.value=filter.term;source.value=filter.source;
    let found=tab[2];
    function render(){
      filter.page=Math.min(Math.max(0,Math.ceil(found.length/pageSize)-1),filter.page);
      const start=filter.page*pageSize;
      const results=element('q-results');
      results.innerHTML=found.slice(start,start+pageSize).map(e=>{
        const r=e.row,edit=patches.get(e.id);
        let labels=[...e.flags];
        if(edit)labels.unshift(edit.exclude?'已排除':'本地修订');
        if(r.jointQuote)labels.push('已合并');
        return '<article><div><b>'+safe(r.name)+'</b><small>'+safe(r.district)+' · '+safe(r.date||r.month)+' · '+safe(r.source)+'</small></div>'+
          '<div><b>'+fmt(r.price)+' 元/㎡/月</b><small>'+safe(r.leaseMode)+' · '+(r.rent?fmt(r.rent)+' 元 / '+fmt(r.area)+' ㎡':'项目公示')+'</small></div>'+
          '<div class="q-flags">'+(labels.map(t=>'<span>'+safe(t)+'</span>').join('')||'<small>'+safe(r.kind)+'</small>')+'</div>'+
          '<button data-q-edit="'+e.index+'" aria-label="复核 '+safe(r.name)+' '+safe(r.date||r.month)+'">复核</button></article>';
      }).join('')||'<div class="q-empty">该筛选下没有记录，试试“全部记录”。</div>';
      results.scrollTop=0;
      element('q-count').textContent=found.length?(start+1)+'–'+Math.min(found.length,start+pageSize)+' / '+found.length+' 条':'0 条';
      element('q-prev').disabled=start===0;
      element('q-next').disabled=start+pageSize>=found.length;
    }
    function search(){
      const q=term.value.trim();
      found=tab[2].filter(({row:r,flags,id})=>(!source.value||r.source===source.value)&&
        (!q||[r.name,r.district,r.source,r.date||r.month,r.kind,r.leaseMode,...flags,patches.get(id)?.reason].some(t=>t?.includes(q))));
      render();
    }
    search();
    term.oninput=source.onchange=()=>{
      filter.term=term.value;filter.source=source.value;filter.page=0;search();
    };
    element('q-prev').onclick=()=>{filter.page--;render()};
    element('q-next').onclick=()=>{filter.page++;render()};
    element('q-results').onclick=e=>{
      const b=e.target.closest('[data-q-edit]');
      if(b)editor(records[Number(b.dataset.qEdit)]);
    };
    for(const b of document.querySelectorAll('[data-q-tab]'))b.onclick=()=>{
      filter.tab=b.dataset.qTab;filter.page=0;dashboard();
    };
    element('q-export').onclick=saveBackup;
    const input=element('q-file');
    element('q-upload').onclick=()=>input.click();
    input.onchange=async()=>{
      const file=input.files[0];
      if(!file)return;
      input.value='';
      element('q-confirm').hidden=true;
      try{
        assert(file.size<=16*1024*1024,'修订文件超过 16 MB。');
        const batch=decode(await file.text(),hallWeight);
        if(!input.isConnected)return;
        assert(batch.size,'文件中没有修订。');
        notice('');stageUpload(batch);
      }catch(err){if(input.isConnected)notice('未导入。'+err.message)}
    };
    if(element('q-reset'))element('q-reset').onclick=()=>{
      const box=element('q-confirm');
      box.hidden=false;
      box.innerHTML='<span>将清除本地 '+patches.size+' 条修订。可先导出备份。</span><button id="q-reset-yes">确定恢复</button><button id="q-abort">取消</button>';
      element('q-abort').onclick=()=>box.hidden=true;
      element('q-reset-yes').onclick=()=>{commit(new Map());open()};
      box.scrollIntoView({block:'nearest'});
    };
  }
  function edit(row){
    const e=byRow.get(row);
    if(!e)return;
    filter={tab:'all',term:row.name,source:'',page:0};
    editor(e);
  }

  function describe(r){
    const apartment=r.bedrooms!=null?r.bedrooms+' 室'+(r.halls!=null?' '+r.halls+' 厅':''):'';
    const floor=r.floor!=null?' · 楼层 '+safe(r.floor):'';
    const breakdown=r.areaBasis==='户型估算'?' · 总面积 '+fmt(r.totalArea)+' ㎡，厅 × '+fmt(r.hallWeight):'';
    return safe(methodLabel[r.areaBasis])+' · '+(r.rent?fmt(r.rent)+' 元 ÷ '+fmt(r.area)+' ㎡ · ':'')+
      '<strong>'+fmt(r.price)+' 元/㎡/月</strong>'+(apartment?' · '+apartment:'')+floor+breakdown;
  }

  function editor(rec){
    const {row:r,original:raw,id}=rec;
    const project=raw.areaBasis==='项目公示';
    const p=patches.get(id);
    const number=(name,label,val,integer=false)=>
      '<label>'+label+'<input id="q-'+name+'" type="number" '+(integer?'step="1"':'step="any"')+
      ' value="'+safe(val)+'" inputmode="'+(integer?'numeric':'decimal')+'"></label>';
    const options=Object.keys(methods).filter(b=>(b==='项目公示')===project);
    const peers=rec.peers.map(e=>{
      const other=e.row;
      const status=(!enabled(other)?'已排除':r.jointQuote&&r.jointQuote===other.jointQuote?'精确相同，综合已合并':'核对是否为同一房源');
      return '<li><div>'+safe(other.source)+' · '+safe(other.date)+' · '+status+'<small>'+describe(other)+'</small></div>'+
        '<button data-q-peer="'+e.index+'">复核此条</button></li>';
    }).join('');
    present('复核 · '+r.name,
      '<div class="q-toolbar"><div>'+safe(r.district)+' · '+safe(r.kind)+' · '+safe(r.date||r.month)+' · '+link(raw.url,raw.source)+
      (raw.evidenceUrl?'　'+link(raw.evidenceUrl,'核对依据'):'')+(raw.contractUrl?'　'+link(raw.contractUrl,'成交详情'):'')+'</div><button id="q-back">返回列表</button></div>'+
      '<div class="q-original"><b>原始记录</b><div>'+describe(raw)+'</div><small>'+safe(raw.evidence)+' '+safe(raw.note)+'</small></div>'+
      (rec.reasons.length?'<div class="q-alert">'+safe(rec.reasons.join(' '))+'</div>':'')+
      (peers?'<details open class="q-peers"><summary>跨来源对照 · '+rec.peers.length+' 条</summary><ul>'+peers+'</ul></details>':'')+
      '<form id="q-form" novalidate><div class="q-fields"><label>计价方式<select id="q-method">'+
      options.map(b=>option(b,methodLabel[b])).join('')+'</select></label>'+
      (project?number('price','单价 · 元/㎡/月',r.price):number('rent','月租 · 元',r.rent))+'<div id="q-size"></div></div>'+
      '<div id="q-preview" role="status"></div><label class="q-reason">修订说明（可选）'+
      '<input id="q-note" maxlength="240" placeholder="例如原网页说明出租一间，已核对房间面积" value="'+safe(p?.reason)+'"></label>'+
      '<label class="q-exclude"><input id="q-skip" type="checkbox" '+(p?.exclude?'checked':'')+'>标为错误，从地图和统计中排除</label>'+
      '<div class="q-toolbar"><small>原始数据保留，修订只在本浏览器生效。</small><div class="q-buttons">'+
      (p?'<button type="button" id="q-revert">恢复原始记录</button>':'')+
      '<button id="q-save" class="action" type="submit">保存修订</button></div></div></form>');
    element('q-back').onclick=()=>dashboard();
    for(const button of document.querySelectorAll('[data-q-peer]')){
      button.onclick=()=>editor(records[+button.dataset.qPeer]);
    }
    const method=element('q-method'),form=element('q-form');
    method.value=r.areaBasis;
    function showFields(){
      let fields='';
      if(method.value==='户型估算'){
        fields=number('total','整套总面积 · ㎡',r.totalArea??(r.areaBasis!=='房间面积'?r.area:null))+
          number('bedrooms','卧室数',r.bedrooms,true)+number('halls','厅数',r.halls,true);
      }else if(!project){
        const room=method.value==='房间面积';
        // Do not silently reuse a whole-home denominator for an individual room.
        fields=number('area',room?'出租房间面积 · ㎡':method.value+' · ㎡',room?r.roomArea:
          r.totalArea??(r.areaBasis==='房间面积'?null:r.area));
      }
      element('q-size').innerHTML=fields;
      preview();
    }
    const amount=id=>element('q-'+id).valueAsNumber;
    function draft(){
      const v={areaBasis:method.value};
      if(project)v.price=amount('price');
      else{
        v.rent=amount('rent');
        if(method.value==='户型估算')Object.assign(v,{totalArea:amount('total'),bedrooms:amount('bedrooms'),halls:amount('halls')});
        else v.area=amount('area');
      }
      return {values:v,reason:element('q-note').value.trim(),exclude:element('q-skip').checked};
    }
    function preview(){
      const output=element('q-preview');
      try{
        const patch=draft(),updated=current(rec,patch,hallWeight);
        const difference=updated.price-raw.price;
        output.innerHTML=describe(updated)+'<br><small>相对原始单价 '+(difference>0?'+':'')+fmt(difference)+' 元/㎡/月'+
          (patch.exclude?' · 本条将排除':'')+'</small>';
        output.classList.remove('q-error');element('q-save').disabled=false;
      }catch(err){
        output.textContent=err.message;output.classList.add('q-error');element('q-save').disabled=true;
      }
    }
    function save(patch){
      const next=new Map(patches);
      if(patch)next.set(id,patch);else next.delete(id);
      commit(next);
      dashboard(patch?(patch.exclude?'已排除该记录。':'已保存修订。'):'已恢复原始记录。');
    }
    method.onchange=showFields;
    form.oninput=event=>{if(event.target!==method)preview()};
    showFields();
    form.onsubmit=event=>{
      event.preventDefault();
      preview();
      if(element('q-save').disabled)return;
      const patch=draft();
      save(!patch.exclude&&!patch.reason&&JSON.stringify(values(raw))===JSON.stringify(patch.values)?null:patch);
    };
    if(p)element('q-revert').onclick=()=>save(null);
  }
  window.QualityTools={init,enabled,changed,flags,recheck,open,edit};
})();
