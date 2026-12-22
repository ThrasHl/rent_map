'use strict';
(function(){
  // The platform coordinates are ordered nodes of each OSM track. A route state
  // belongs to one branch, so a rider travelling between branches changes trains.
  const km=(a,b)=>Math.hypot(95.2*(a.lng-b.lng),111.2*(a.lat-b.lat));
  const special=new Set(['磁浮','市域机场线','金山铁路']);
  const pos=(x,y)=>x+','+y;
  function network(metro){
    const byName=new Map(metro.stations.map(s=>[s.name,s]));
    const vertices=[],at=new Map(metro.stations.map(s=>[s.name,[]]));
    const routes=[];
    for(const line of metro.lines){
      const stops=new Map();
      for(const station of metro.stations)for(const p of station.platforms){
        if(p.line!==line.id)continue;
        const k=pos(p.lng,p.lat);
        if(stops.has(k)&&stops.get(k)!==station)throw Error('站台位置重复 '+line.name);
        stops.set(k,station);
      }
      const matched=new Set();
      line.paths.forEach((path,index)=>{
        const route={line,index,nodes:[],path,closed:false};
        routes.push(route);
        let prev,vertex,between=0;
        for(let i=0;i<path.length;i++){
          const [lng,lat]=path[i],now={lng,lat},k=pos(lng,lat);
          if(prev)between+=km(now,prev);
          prev=now;
          if(!stops.has(k))continue;
          matched.add(k);
          const station=stops.get(k);
          const closing=i===path.length-1&&station===route.nodes[0]?.station;
          const v=closing?route.nodes[0]:{id:vertices.length,station,route,edges:[],i};
          if(closing)route.closed=true;
          else{
            route.nodes.push(v);
            vertices.push(v);
            at.get(station.name).push(v);
          }
          if(vertex){
            const a=vertex.i,b=i;
            if(!between)throw Error('轨迹长度错误 '+line.name);
            vertex.edges.push({v,km:between,a,b});
            v.edges.push({v:vertex,km:between,a:b,b:a});
          }
          vertex=v;
          between=0;
        }
        if(route.nodes.length<2||route.nodes[0].i!==0||between)throw Error('轨迹首尾站缺失 '+line.name);
      });
      if(stops.size!==matched.size)throw Error('存在无法定位的站台 '+line.name);
    }
    for(const [name,states] of at){
      if(!states.length)throw Error('无线路的车站 '+name);
      for(const a of states)for(const v of states)if(v!==a)a.edges.push({v,change:true});
    }
    return {byName,vertices,at,routes};
  }

  class Queue{
    constructor(){this.heap=[]}
    add(item){
      let a=this.heap,i=a.length;
      a.push(item);
      while(i){
        const j=(i-1)>>1;
        if(a[j].time<=item.time)break;
        a[i]=a[j];i=j;
      }
      a[i]=item;
    }
    pop(){
      const a=this.heap,top=a[0],x=a.pop();
      if(a.length){
        let i=0;
        while(2*i+1<a.length){
          let child=2*i+1;
          if(child+1<a.length&&a[child+1].time<a[child].time)child++;
          if(a[child].time>=x.time)break;
          a[i]=a[child];i=child;
        }
        a[i]=x;
      }
      return top;
    }
  }
  const settings={
    maxTime:45,budget:4000,minArea:20,changes:1,maxWalk:1.5,railSpeed:32,
    walkSpeed:4.5,detour:1.25,wait:3,transfer:6,extra:false
  };
  function reachable(graph,work,config){
    // Seed a reverse search with each allowable alighting station. Distinct
    // transfer counts must remain separate even at the same route and station.
    const cfg={...settings,...config};
    const queue=new Queue(),best=new Map(),trips=new Map();
    function relax(v,time,n,next,edge,exit){
      const key=v.id*(cfg.changes+1)+n;
      if(time>cfg.maxTime||best.get(key)?.time<=time)return;
      const item={v,time,n,next,edge,key,exit};
      best.set(key,item);queue.add(item);
    }
    for(const station of graph.byName.values()){
      const exit=work.station?station.name===work.station?0:Infinity:km(work,station)*cfg.detour;
      if(exit>cfg.maxWalk)continue;
      const walk=exit/cfg.walkSpeed*60;
      if(walk>cfg.maxTime)continue;
      trips.set(station.name,{station,n:0,time:walk,exit});
      for(const v of graph.at.get(station.name)){
        if(!cfg.extra&&special.has(v.route.line.id))continue;
        relax(v,walk+cfg.wait,0,null,null,exit);
      }
    }
    while(queue.heap.length){
      const current=queue.pop();
      if(best.get(current.key)!==current)continue;
      const {v,time,n,exit}=current;
      const station=v.station,trip=trips.get(station.name);
      if(!trip||trip.time>time||trip.time===time&&trip.n>n){
        trips.set(station.name,{station,time,n,exit,state:current});
      }
      for(const edge of v.edges){
        if(edge.change){
          if(n===cfg.changes||!cfg.extra&&special.has(edge.v.route.line.id))continue;
          relax(edge.v,time+cfg.transfer,n+1,current,edge,exit);
        }else relax(edge.v,time+edge.km/cfg.railSpeed*60,n,current,edge,exit);
      }
    }
    return trips;
  }
  function itinerary(trip){
    const legs=[];
    for(let step=trip.state;step?.next;step=step.next){
      const {v,next,edge}=step;
      if(edge.change)continue;
      if(legs.at(-1)?.route!==v.route)legs.push({route:v.route,from:v.station.name,km:0,edges:[]});
      const leg=legs.at(-1);
      leg.to=next.v.station.name;leg.km+=edge.km;
      // Dijkstra ran from the destination. Read each edge in reverse.
      leg.edges.push([edge.b,edge.a]);
    }
    return legs;
  }
  function satisfy(graph,work,config,records){
    const cfg={...settings,...config},trips=reachable(graph,work,cfg);
    const housing=[],nearest=new Map(),stations=new Map(),quotes=new Set();
    const walkCost=60/cfg.walkSpeed;
    for(const r of records){
      if(!(r.rent>0&&r.area>0&&r.rent<=cfg.budget&&r.area>=cfg.minArea))continue;
      if(r.jointQuote&&quotes.has(r.jointQuote))continue;
      let trip;
      if(r.precision==='站点'){
        // A station anchor is NOT a zero-length doorstep walk.
        if(!Number.isFinite(r.meters)||r.meters<0||!trips.has(r.station))continue;
        const leg=trips.get(r.station),walk=r.meters/1000*cfg.detour;
        if(walk>cfg.maxWalk)continue;
        trip={...leg,walk,time:leg.time+walk*walkCost};
      }else{
        const key=pos(r.lng,r.lat);
        if(!nearest.has(key)){
          const foot=km(r,work)*cfg.detour;
          let winner=foot<=cfg.maxWalk?{n:0,time:foot*walkCost,walk:foot,exit:0,station:null}:null;
          for(const leg of trips.values()){
            const walk=km(r,leg.station)*cfg.detour;
            if(walk>cfg.maxWalk)continue;
            const time=leg.time+walk*walkCost;
            if(!winner||time<winner.time)winner={...leg,walk,time};
          }
          nearest.set(key,winner);
        }
        trip=nearest.get(key);
      }
      if(!trip||trip.time>cfg.maxTime)continue;
      if(r.jointQuote)quotes.add(r.jointQuote);
      const result={r,trip};
      housing.push(result);
      if(trip.station&&trip.state){
        const name=trip.station.name;
        if(!stations.has(name))stations.set(name,[]);
        stations.get(name).push(result);
      }
    }
    return {trips,housing,stations,work,cfg};
  }

  function nearby(graph,records,isOutside){
    const all=new Map();
    for(const s of graph.byName.values()){
      const buckets=[[],[],[]],outside=isOutside(s);
      if(!outside)for(const r of records){
        if(Math.abs(r.lng-s.lng)>.016||Math.abs(r.lat-s.lat)>.014)continue;
        const d=km(r,s);
        if(d<=1.5)buckets[d<=.5?0:d<=1?1:2].push(r);
      }
      all.set(s.name,{station:s,buckets,outside});
    }
    return all;
  }
  if(typeof module!=='undefined'&&module.exports){
    module.exports={network,reachable,itinerary,satisfy,nearby,settings};
    return;
  }
  let currentGraph,visible,analysisPrefs={route:0,band:2,onlyCompound:false,order:'low',min:1};
  const graph=()=>currentGraph??=network(mapView);
  const byId=id=>document.getElementById(id);
  const selectedOpt=(v,label,sel)=>'<option value="'+esc(v)+'"'+(String(v)===String(sel)?' selected':'')+'>'+esc(label)+'</option>';
  const stationLabel=s=>s.name.endsWith('站')?s.name:s.name+'站';
  const stationLink=s=>'<button class="tx-jump" data-tx-station="'+esc(s.name)+'">'+esc(s.name)+'</button>';
  const integer=n=>n.toLocaleString('zh-CN');
  const scopeText=()=>esc([dateLabel(month),typeGroups[type][0],modeNames[mode],source||'全部来源'].join(' · '));
  const routeName=r=>r.line.name+' · '+r.nodes[0].station.name+(r.closed?' 环线':' — '+r.nodes.at(-1).station.name);
  const options=(items,val)=>items.map(([v,s])=>selectedOpt(v,s,val)).join('');
  const field=(key,label,html)=>'<label class="tx-field" for="tx-'+key+'"><span>'+label+'</span>'+html+'</label>';
  const select=(key,label,items,sel)=>field(key,label,'<select id="tx-'+key+'">'+options(items,sel)+'</select>');
  const distances=[.5,1,1.5],zones=['0–500 米','500 米–1 公里','1–1.5 公里'];
  function backToMap(){
    byId('modal').close();
    if(matchMedia('(max-width:880px)').matches)document.querySelector('main').scrollTop=0;
  }
  function jumpStation(name,kmRadius){
    backToMap();clear();
    pick(graph().byName.get(name),true);
    if(radius!==kmRadius){radius=kmRadius;refresh()}
  }
  function series(profiles,color){
    const data=profiles.filter(p=>p.stat.n).map(p=>p.stat.price);
    if(!data.length)return '<div class="tx-empty">这条线路在当前条件下没有站点样本。</div>';
    const bottom=Math.max(0,Math.floor(Math.min(...data)/10-1)*10);
    const ceiling=Math.ceil(Math.max(...data)/10+1)*10;
    const h=96,w=64*profiles.length,x=i=>32+i*64;
    const y=val=>15+h*(ceiling-val)/(ceiling-bottom);
    let svg='<svg width="'+w+'" height="126" aria-hidden="true">',labels='',path='',connected=false;
    for(const v of [bottom,(bottom+ceiling)/2,ceiling]){
      svg+='<path stroke="#d6e0ed" stroke-dasharray="3 4" d="M0 '+y(v)+' H'+w+'"/>';
    }
    profiles.forEach(({station,stat,outside},i)=>{
      const title=stationLabel(station)+' · '+(outside?'统计范围外':stat.n?price(stat.price)+' 元/㎡/月 · '+stat.n+' 份':'无样本');
      if(stat.n){
        const px=x(i),py=y(stat.price);
        path+=(connected?'L':'M')+px+' '+py;
        svg+='<circle cx="'+px+'" cy="'+py+'" r="4" fill="white" stroke="'+color+'" stroke-width="2"/>';
      }
      connected=Boolean(stat.n);
      labels+='<button data-tx-station="'+esc(station.name)+'" title="'+esc(title)+'" aria-label="'+esc(title)+'" style="left:'+(64*i)+'px">'+
        '<strong style="top:'+(stat.n?y(stat.price)-19:67)+'px">'+(outside?'范围外':price(stat.price))+'</strong>'+
        '<span>'+esc(station.name)+'</span></button>';
    });
    return '<div class="tx-chart"><div style="width:'+w+'px">'+svg+
      '<path d="'+path+'" stroke="'+color+'" fill="none" stroke-width="2" stroke-linecap="round"/></svg>'+labels+'</div></div>';
  }
  function meanOfStations(items){
    const values=items.filter(x=>x.n);
    const mean=values.length?values.reduce((t,s)=>t+s.price,0)/values.length:null;
    return {mean,count:values.length};
  }
  function analysis(){
    const g=graph(),prefs=analysisPrefs;
    const focus=mapView.options.line||selected?.lines?.[0];
    const routeIndex=g.routes.findIndex(r=>r.line.id===focus);
    if(routeIndex>=0&&g.routes[prefs.route]?.line.id!==focus)prefs.route=routeIndex;
    modal('地铁沿线租金','<section class="tx" id="tx-analysis">'+
      '<div class="tx-top"><span>全市站点 · '+scopeText()+'</span><button class="action" id="tx-download">导出站点 CSV</button></div>'+
      '<div class="tx-fields tx-analysis-fields">'+
      select('line','线路与分支',[['all','全市站点'],...g.routes.map((r,i)=>[i,routeName(r)])],prefs.route)+
      select('radius','统计半径',[[0,'500 米'],[1,'1 公里'],[2,'1.5 公里']],prefs.band)+
      select('order','站点排序',[['low','单价从低到高'],['high','单价从高到低'],['many','样本从多到少'],['line','按站序']],prefs.order)+
      select('min','最少样本（排名）',[[1,'1 份'],[3,'3 份'],[5,'5 份'],[10,'10 份'],[20,'20 份']],prefs.min)+
      '<label class="tx-check"><input id="tx-compound" type="checkbox"'+(prefs.onlyCompound?' checked':'')+'>仅小区定位</label>'+
      '</div><div id="tx-analysis-data"></div></section>');
    let index;
    function render(){
      const route=g.routes[prefs.route];
      const stations=route?route.nodes.map(v=>v.station):[...g.byName.values()];
      if(!index)index=nearby(g,prefs.onlyCompound?filtered.filter(r=>r.precision==='小区'):filtered,s=>mapView.at(s).excluded);
      const profiles=stations.map(s=>{
        const item=index.get(s.name);
        const stat=avg(item.buckets.slice(0,prefs.band+1).flat());
        return {...item,stat,rings:item.buckets.map(list=>avg(list))};
      });
      const values=profiles.filter(p=>p.stat.n>=prefs.min);
      const transferMean=isHub=>meanOfStations(profiles.filter(p=>(p.station.lines.length>1)===isHub).map(p=>p.stat));
      const hubs=transferMean(true),local=transferMean(false);
      const card=(label,stat)=>'<div><span>'+label+'</span><strong>'+price(stat.mean)+'</strong><small>'+stat.count+' 站</small></div>';
      const groupCards=zones.map((s,i)=>card(s,meanOfStations(profiles.map(p=>p.rings[i])))).join('');
      const cell=s=>'<td>'+price(s.price)+(s.n?'<small>'+integer(s.n)+' 份</small>':'')+'</td>';
      if(prefs.order!=='line')values.sort((a,b)=>{
        if(prefs.order==='many')return b.stat.n-a.stat.n;
        return (a.stat.price-b.stat.price)*(prefs.order==='low'?1:-1);
      });
      byId('tx-analysis-data').innerHTML=
        '<h3>周边租金对比 <small>元/㎡/月 · 各有样本站点等权</small></h3>'+
        '<div class="tx-stats">'+card('换乘站',hubs)+card('非换乘站',local)+groupCards+'</div>'+
        (route?'<h3>沿线均价 <small>按站序排列，可横向滚动，点击站名定位</small></h3>'+series(profiles,route.line.color):'')+
        '<div class="tx-hint">前两项和沿线图采用所选半径。后三项按互不重叠的距离圈层统计，换乘站按同名多线认定。站点周边会重合。'+
        (prefs.onlyCompound?'仅本表使用小区定位样本，返回地图后沿用主图筛选。':'仅关联地铁站的记录按站点坐标计距，会集中在最近圈层。')+
        '租金统计范围外的车站保留在轨交图中。</div>'+
        '<h3>站点排名 <small>'+values.length+' / '+profiles.length+' 站达到样本门槛 · 圈层含外边界</small></h3>'+
        (values.length?'<div class="scroll tx-table"><table><thead><tr><th>站名</th><th>半径内均价</th>'+
          zones.map(s=>'<th>'+s+'</th>').join('')+'<th>线路</th></tr></thead><tbody>'+
          values.map(p=>'<tr><td>'+stationLink(p.station)+'</td>'+[p.stat,...p.rings].map(cell).join('')+
          '<td>'+p.station.lines.map(id=>esc(mapView.lines.find(l=>l.id===id).name)).join(' · ')+'</td></tr>').join('')+
          '</tbody></table></div>':'<div class="tx-empty">当前条件下没有达到门槛的车站。可降低门槛或调整筛选。</div>');
      byId('tx-download').onclick=()=>download([['站名','线路','半径（公里）','半径内均价','份数',...zones.flatMap(z=>[z+'均价',z+'份数'])],
        ...values.map(p=>[p.station.name,p.station.lines.join(' / '),distances[prefs.band],
          ...[p.stat,...p.rings].flatMap(s=>[s.n?price(s.price):'',s.n])])],'站点排名');
    }
    function update(){
      const id=byId('tx-line').value;
      prefs.route=id==='all'?id:+id;
      prefs.band=+byId('tx-radius').value;
      prefs.order=byId('tx-order').value;
      prefs.min=+byId('tx-min').value;
      const compound=byId('tx-compound').checked;
      if(compound!==prefs.onlyCompound)index=null;
      prefs.onlyCompound=compound;render();
    }
    byId('tx-analysis').onchange=update;
    byId('tx-analysis-data').onclick=e=>{
      const button=e.target.closest('[data-tx-station]');
      if(button)jumpStation(button.dataset.txStation,distances[prefs.band]);
    };
    render();
  }

  let prefs={...settings,destination:'陆家嘴',sort:'time',tab:'homes',onlyCompound:false,location:null};
  function readStation(name){
    const g=graph(),station=g.byName.get(name);
    return station?{name,station:name,x:station.x,y:station.y,lng:station.lng,lat:station.lat}:null;
  }
  function stepsOf(trip){
    const legs=itinerary(trip);
    if(!legs.length)return '步行';
    return legs.map(l=>l.route.line.name+'（'+l.from+' → '+l.to+'）').join(' · ');
  }
  function timeText(t){return (Math.ceil(t*10)/10).toFixed(1)+' 分钟'}
  function areaText(h){return +h.area.toFixed(2)+' ㎡'}
  function num(key,label,min,max,step=1){
    return field(key,label,'<input id="tx-'+key+'" type="number" min="'+min+'" max="'+max+'" step="'+step+'" value="'+prefs[key]+'" required>');
  }
  function commute(){
    const g=graph();
    const point=selected&&Number.isFinite(selected.lng)&&Number.isFinite(selected.lat)&&!selected.shapes?selected:null;
    const pointName=point?'地图选点 · '+point.name:'';
    const workplace=prefs.location?.name||prefs.destination;
    modal('通勤找房','<section id="tx-commute" class="tx">'+
      '<div class="tx-top"><span>全市房源 · '+scopeText()+'</span><span>按历史样本估算，未接入时刻表</span></div>'+
      '<form id="tx-trip-form" class="tx-fields tx-trip">'+
      field('dest','工作地点附近站名','<input id="tx-dest" value="'+esc(workplace)+'" list="tx-stations" autocomplete="off" required>')+
      '<datalist id="tx-stations">'+[...g.byName.keys()].map(n=>'<option value="'+esc(n)+'"></option>').join('')+'</datalist>'+
      num('maxTime','最长单程（分）',1,360)+num('budget','月租上限（元）',1,1000000)+num('minArea','最小面积（㎡）',0,10000,'any')+
      num('changes','最多换乘（次）',0,8)+'<button class="action" type="submit">计算通勤</button>'+
      '<div class="tx-full tx-compact">'+(point?'<button id="tx-use-point" type="button" class="link">使用地图选点 · '+esc(point.name)+'</button>':'')+
      '<label class="tx-check"><input type="checkbox" id="tx-only-estates"'+(prefs.onlyCompound?' checked':'')+'>仅小区定位</label>'+
      '<span class="tx-hint">可先在地图点选工作地点，再从这里使用选点。</span></div>'+
      '<details class="tx-full"><summary>调整步行、列车和换乘参数</summary>'+
      '<div class="tx-params">'+num('maxWalk','每段步行上限（km）',0,10,'any')+
      num('walkSpeed','步行时速（km/h）',1,15,'any')+num('detour','步行绕行系数',1,3,'any')+
      num('railSpeed','含停站平均时速（km/h）',1,150,'any')+
      num('wait','首次候车（分）',0,60,'any')+num('transfer','每次换乘含候车（分）',.1,60,'any')+'</div>'+
      '<label class="tx-check"><input type="checkbox" id="tx-extra"'+(prefs.extra?' checked':'')+'>允许磁浮、市域机场线与金山铁路（统一时速估算，不计特殊票制和班次）</label>'+
      '<div class="tx-hint">轨道按实际轨迹双向测距，步行按直线距离乘绕行系数。地铁站作为终点时，出站后的路程计为零。同名多线站按可换乘处理，换乘时间包含候车。分支间换车计一次。模型没有逐条核对过江通道、站口和站外换乘，请在签约前另查实际路线。</div></details>'+
      '</form><div role="status" id="tx-error"></div><div id="tx-rentals"></div></section>');
    const form=byId('tx-trip-form'),dest=byId('tx-dest'),result=byId('tx-rentals');
    let location=prefs.location;
    function changed(){
      if(dest.value!==location?.name)location=null;
      dest.setCustomValidity('');
      result.innerHTML='';
      byId('tx-error').textContent='设置已变更。点击「计算通勤」更新结果。';
      if(visible)clear();
    }
    form.oninput=changed;
    form.addEventListener('invalid',()=>{form.querySelector('details').open=true},true);
    byId('tx-use-point')?.addEventListener('click',()=>{
      location={name:pointName,lng:point.lng,lat:point.lat,x:point.x,y:point.y};
      dest.value=pointName;changed();form.requestSubmit();
    });
    function calculate(){
      const destination=dest.value.trim(),work=location||readStation(destination);
      if(!work){
        result.innerHTML='';
        dest.setCustomValidity('请选择列表中的轨交站名或使用地图选点。');
        byId('tx-error').textContent=dest.validationMessage;
        dest.focus();return;
      }
      const cfg={};
      for(const key of Object.keys(settings)){
        const input=byId('tx-'+key);
        cfg[key]=key==='extra'?input.checked:input.valueAsNumber;
      }
      const onlyCompound=byId('tx-only-estates').checked;
      prefs={...prefs,...cfg,location,onlyCompound,destination:location?prefs.destination:work.name};
      const input=(onlyCompound?filtered.filter(r=>r.precision==='小区'):filtered);
      const data=satisfy(g,work,cfg,input);
      data.missing=input.filter(r=>r.precision==='站点'&&!Number.isFinite(r.meters)&&r.rent>0&&r.area>0&&r.rent<=cfg.budget&&r.area>=cfg.minArea).length;
      byId('tx-error').textContent='';
      resultsUI(data);
    }
    form.onsubmit=e=>{e.preventDefault();calculate()};
    calculate();
  }

  function resultsUI(data){
    const {housing,stations,trips,work,cfg,missing}=data;
    const stopList=[...stations].map(([name,entries])=>({
      name,entries,stat:avg(entries.map(h=>h.r)),trip:trips.get(name),
      minimum:Math.min(...entries.map(h=>h.r.rent)),largest:Math.max(...entries.map(h=>h.r.area))
    }));
    const nPlaces=new Set(housing.filter(h=>h.r.precision==='小区').map(h=>pos(h.r.lng,h.r.lat))).size;
    const root=byId('tx-rentals');
    root.innerHTML='<div class="tx-results-top"><h3>'+esc(work.name)+' · '+cfg.maxTime+' 分钟内 <small>'+
      integer(housing.length)+' 条匹配记录 · '+nPlaces+' 个小区点位 · '+stopList.length+' 个上车站</small></h3>'+
      '<div class="tx-compact"><button class="link" id="tx-commute-csv">导出结果</button><button class="action" id="tx-overview">在地图上查看</button></div></div>'+
      '<div class="tx-hint">合计 '+trips.size+' 个车站可达目的地。筛选同时要求租金、面积和通勤达标。'+
      '仅关联车站的记录按明示站距估算步行，缺少站距的 '+missing+' 条未计入。步行绕行系数 '+cfg.detour+'，轨交均速 '+cfg.railSpeed+' km/h，候车 '+cfg.wait+' 分，每次换乘 '+cfg.transfer+' 分。每条记录选取总时长最短的方案。</div>'+
      '<div class="tx-results-bar"><div class="tx-tabs">'+
      '<button data-tx-tab="homes">匹配房源</button><button data-tx-tab="stations">上车站排名</button></div>'+
      '<select id="tx-sort" aria-label="通勤结果排序">'+options([['time','通勤时间最短'],['budget','月租最低'],['size','面积最大'],['changes','换乘最少']],prefs.sort)+'</select></div>'+
      '<div id="tx-result-table"></div>';
    byId('tx-overview').onclick=()=>showOverlay(data);
    const minutes=t=>Math.ceil(t*10)/10;
    const homeRow=({r,trip},i)=>'<tr><td><button class="tx-jump" data-tx-home="'+i+'">'+esc(r.name)+'</button>'+
      '<small>'+esc(r.district)+' · '+esc(r.precision)+' · '+esc(r.leaseMode)+'</small></td>'+
      '<td><b>'+amount(r.rent)+'</b><small>'+areaText(r)+(estimated(r)?' 估算':'')+'</small></td>'+
      '<td><b>'+timeText(trip.time)+'</b><small>步行 '+Math.round((trip.walk+trip.exit)*1000)+' 米 · '+trip.n+' 次换乘</small></td>'+
      '<td class="tx-route">'+esc(stepsOf(trip))+'</td><td>'+(r.url?link(r.url,r.source):esc(r.source))+'<small>'+esc(r.date||r.month)+' · '+esc(r.kind)+'</small></td>'+
      '<td><button class="link" data-tx-path="'+i+'">查看路线</button></td></tr>';
    const stopRow=({name,entries,minimum,largest,stat,trip})=>'<tr><td>'+stationLink(trip.station)+'</td><td>'+timeText(trip.time)+
      '</td><td>'+integer(entries.length)+'</td><td>'+price(stat.price)+'</td><td>'+amount(minimum)+'</td><td>'+Number(largest.toFixed(2))+
      '</td><td class="tx-route">'+esc(stepsOf(trip))+'</td></tr>';
    let start=0;
    const pageSize=70;
    const table=byId('tx-result-table');
    function render(){
      const homes=prefs.tab==='homes';
      const list=homes?housing:stopList;
      list.sort((a,b)=>{
        if(prefs.sort==='changes'&&a.trip.n!==b.trip.n)return a.trip.n-b.trip.n;
        if(prefs.sort==='budget'){
          const d=homes?a.r.rent-b.r.rent:a.minimum-b.minimum;if(d)return d;
        }
        if(prefs.sort==='size'){
          const d=homes?b.r.area-a.r.area:b.largest-a.largest;if(d)return d;
        }
        return a.trip.time-b.trip.time;
      });
      root.querySelectorAll('[data-tx-tab]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.txTab===prefs.tab));
      byId('tx-commute-csv').disabled=!list.length;
      if(!list.length){
        table.innerHTML='<div class="tx-empty">'+(homes?'没有同时满足条件的样本。可扩大预算、步行距离或调整主图筛选。':'没有符合条件的上车站。步行直达的房源只列在「匹配房源」中。')+'</div>';
        return;
      }
      const columns=homes?['小区或位置','月租（元）','单程估算','路线','报价来源','地图']:['上车站','从车站出发','匹配记录','元/㎡/月','最低月租（元）','最大面积（㎡）','路线'];
      table.innerHTML='<div class="scroll tx-table"><table><thead><tr>'+columns.map(t=>'<th>'+t+'</th>').join('')+
        '</tr></thead><tbody>'+list.slice(start,start+pageSize).map((item,i)=>homes?homeRow(item,start+i):stopRow(item)).join('')+
        '</tbody></table></div>'+(list.length>pageSize?'<div class="tx-paging"><button class="link" id="tx-prev" '+(start?'':'disabled')+'>上一页</button>'+
        '<small>'+(start+1)+'–'+Math.min(list.length,start+pageSize)+' / '+list.length+'</small>'+
        '<button class="link" id="tx-next" '+(start+pageSize<list.length?'':'disabled')+'>下一页</button></div>':'');
      byId('tx-commute-csv').onclick=()=>download(homes?
        [['工作地点','位置','定位精度','出租方式','元/月','平方米','面积口径','单程估算（分钟）','换乘次数','路线','来源','日期','原始链接'],
          ...housing.map(({r,trip:t})=>[work.name,r.name,r.precision,r.leaseMode,r.rent,r.area,r.areaBasis,minutes(t.time),t.n,stepsOf(t),r.source,r.date||r.month,r.url])]:
        [['工作地点',...columns],...stopList.map(s=>[work.name,s.name,minutes(s.trip.time),s.entries.length,price(s.stat.price),s.minimum,s.largest,stepsOf(s.trip)])],
        '通勤估算');
    }
    root.onclick=e=>{
      const button=e.target.closest('button');
      if(!button)return;
      const d=button.dataset;
      if(d.txTab){prefs.tab=d.txTab;start=0;render()}
      if(d.txPath)showOverlay(data,housing[+d.txPath]);
      if(d.txHome){
        const r=housing[+d.txHome].r;
        backToMap();clear();pick({...r,key:pointKey(r)},true);
      }
      if(d.txStation){clear();jumpStation(d.txStation,1.5)}
      if(button.id==='tx-prev'){start-=pageSize;render()}
      if(button.id==='tx-next'){start+=pageSize;render()}
    };
    byId('tx-sort').onchange=e=>{prefs.sort=e.target.value;start=0;render()};
    render();
  }
  function clear(){
    if(!visible)return;
    visible=null;
    byId('tx-overlay')?.remove();
    mapView.redraw();
  }
  function tracePaths(home,work){
    const {r,trip}=home;
    const segments=[],legs=itinerary(trip);
    let last=r;
    for(const leg of legs){
      const points=[];
      for(const [a,b] of leg.edges){
        for(let i=a;;i+=Math.sign(b-a)){
          const [lng,lat]=leg.route.path[i];
          points.push(project({lng,lat}));
          if(i===b)break;
        }
      }
      segments.push({points:[last,points[0]],walk:true},{points,color:leg.route.line.color});
      last=points.at(-1);
    }
    segments.push({points:[last,work],walk:true});
    return segments;
  }
  function showOverlay(data,home=null){
    backToMap();clear();
    const {work,housing,trips,cfg}=data;
    const paths=home?tracePaths(home,work):[];
    const points=new Map();
    if(!home)for(const {r,trip} of housing){
      const k=pos(r.lng,r.lat);
      if(!points.has(k)||points.get(k).time>trip.time)points.set(k,{r,time:trip.time});
    }
    visible={data,home,paths,points,snapshot:filtered,weight:hallWeight,scope:scopeText()};
    const panel=document.createElement('div');
    panel.id='tx-overlay';panel.className='float';
    const overview=integer(housing.length)+' 条 · '+cfg.maxTime+' 分钟内到 '+work.name;
    const route=home?home.r.name+' → '+work.name+' · '+timeText(home.trip.time):'';
    const a=+(cfg.maxTime/3).toFixed(1),b=+(cfg.maxTime*2/3).toFixed(1);
    panel.innerHTML='<strong>'+esc(home?route:overview)+'</strong>'+
      (home?'<div>'+esc(stepsOf(home.trip))+' · 虚线为步行示意'+(home.r.precision==='站点'?'，房源仅定位到站':'')+'</div>':
        '<div>估算分钟 · <i></i>≤ '+a+'　<i></i>≤ '+b+'　<i></i>≤ '+cfg.maxTime+'<br>方块为房源位置，圆圈为可达站</div>')+
      '<div class="tx-panel-tools"><button class="link" id="tx-edit">返回通勤列表</button><button class="link" id="tx-clear">清除通勤图层</button></div>';
    byId('map').append(panel);
    byId('tx-clear').onclick=clear;
    byId('tx-edit').onclick=commute;
    const all=home?paths.flatMap(s=>s.points):[work,...[...trips.values()].map(t=>t.station),...[...points.values()].map(p=>p.r)];
    const bds={left:Infinity,right:-Infinity,top:Infinity,bottom:-Infinity};
    for(const p of all){
      bds.left=Math.min(bds.left,p.x-.45);bds.right=Math.max(bds.right,p.x+.45);
      bds.top=Math.min(bds.top,p.y-.45);bds.bottom=Math.max(bds.bottom,p.y+.45);
    }
    if(!home){mapView.fit(bds);return}
    // Fit the full trip between the search bar and the floating route card.
    const canvasTop=mapView.el.getBoundingClientRect().top;
    const top=byId('map-top').getBoundingClientRect().bottom-canvasTop+16;
    const bottom=Math.max(top+75,panel.getBoundingClientRect().top-canvasTop-16);
    const z=clamp(Math.min((mapView.w-70)/(bds.right-bds.left),(bottom-top)/(bds.bottom-bds.top)),2.1,520);
    mapView.focus({x:(bds.left+bds.right)/2,y:(bds.top+bds.bottom)/2+(mapView.h-bottom-top)/(2*z)},z);
  }
  function draw(view){
    if(!visible)return;
    const {data,home,paths,points,snapshot,weight,scope}=visible;
    if(weight!==hallWeight||scope!==scopeText()||
        (snapshot!==filtered&&(snapshot.length!==filtered.length||snapshot.some((v,i)=>v!==filtered[i])))){
      clear();return;
    }
    visible.snapshot=filtered;
    const {work,cfg,trips}=data,c=view.c;
    const color=t=>t<=cfg.maxTime/3?'#00724e':t<=cfg.maxTime*2/3?'#174ed9':'#c64b07';
    c.save();view.pixels();
    c.lineCap='round';c.lineJoin='round';
    if(home){
      for(const {points,walk,color} of paths){
        c.beginPath();
        for(const p of points)c.lineTo(...view.screen(p));
        c.strokeStyle='white';c.lineWidth=walk?6:9;c.stroke();
        if(walk)c.setLineDash([4,5]);
        c.strokeStyle=walk?'#122d58':color;c.lineWidth=walk?3:5;c.stroke();
        c.setLineDash([]);
      }
      for(const {points,walk} of paths)if(!walk){
        for(const p of [points[0],points.at(-1)])view.dot(...view.screen(p),4,'white','#132c46',2);
      }
      view.dot(...view.screen(home.r),8,'#00724e','white',3);
    }else{
      for(const t of trips.values()){
        const [x,y]=view.screen(t.station);
        view.dot(x,y,6,'#fff7','white',4);
        view.dot(x,y,6,'#fff7',color(t.time),2.5);
      }
      for(const {r,time} of points.values()){
        const [x,y]=view.screen(r);
        c.fillStyle='white';c.fillRect(x-4,y-4,8,8);
        c.fillStyle=color(time);c.fillRect(x-3,y-3,6,6);
      }
    }
    const [x,y]=view.screen(work);
    view.dot(x,y,9,'#142347','white',3);
    c.font='bold 12px "Microsoft YaHei",sans-serif';
    c.fillStyle='white';c.textAlign='center';c.textBaseline='middle';c.fillText('终',x,y+.5);
    c.restore();
  }
  byId('home').addEventListener('click',clear);
  window.TransitTools={analysis,commute,draw,clear};
})();
