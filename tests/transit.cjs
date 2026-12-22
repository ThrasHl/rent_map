const assert=require('node:assert/strict');
const {network,reachable,itinerary,satisfy,nearby,settings}=require('../web/transit.js');
const metro=require('../data/metro.json');
const graph=network(metro);
const at=name=>({...graph.byName.get(name),station:name});
assert.equal(graph.byName.size,419);
assert.equal(graph.routes.length,25);
assert.equal(graph.routes.filter(r=>r.closed).length,1);
assert.equal(graph.routes.find(r=>r.closed).line.id,'4');
assert.equal(graph.routes.reduce((n,r)=>n+r.nodes.length,0),graph.vertices.length);
assert.ok(!graph.byName.has('龙居路'));
for(const [a,b] of [['嘉定北','安亭'],['闵行开发区','奉贤新城'],['航中路','虹桥1号航站楼']]){
  const direct=reachable(graph,at(b),{maxTime:180,changes:0});
  assert.equal(direct.has(a),false,a+' 到 '+b+' 未换车');
  const trip=reachable(graph,at(b),{maxTime:180,changes:1}).get(a);
  assert.equal(trip.n,1);
  assert.equal(itinerary(trip).length,2);
}
const ring=reachable(graph,at('宜山路'),{changes:0}).get('上海体育馆');
assert.equal(itinerary(ring)[0].edges.length,1);
assert.equal(itinerary(ring)[0].route.line.id,'4');
const unlimited=reachable(graph,at('陆家嘴'),{maxTime:1000,changes:8,extra:true});
assert.equal(unlimited.size,419);
for(const [name,t] of unlimited){
  const legs=itinerary(t);
  if(name==='陆家嘴'){assert.equal(t.time,0);continue}
  assert.equal(legs[0].from,name);
  assert.equal(legs.at(-1).to,'陆家嘴');
  assert.equal(legs.length,t.n+1);
  for(const leg of legs){
    const belongs=(name,index)=>graph.byName.get(name).platforms.some(p=>{
      const [lng,lat]=leg.route.path[index];
      return p.line===leg.route.line.id&&p.lng===lng&&p.lat===lat;
    });
    assert.ok(belongs(leg.from,leg.edges[0][0]));
    assert.ok(belongs(leg.to,leg.edges.at(-1)[1]));
    for(let i=1;i<leg.edges.length;i++){
      assert.deepEqual(leg.route.path[leg.edges[i-1][1]],leg.route.path[leg.edges[i][0]]);
    }
  }
  for(let i=1;i<legs.length;i++)assert.equal(legs[i-1].to,legs[i].from);
  const computed=legs.reduce((n,l)=>n+l.km*60/settings.railSpeed,0)+settings.wait+settings.transfer*t.n;
  assert.ok(Math.abs(t.time-computed)<1e-7);
}
const lu=at('陆家嘴'),near=graph.byName.get('南京东路');
const express=reachable(graph,lu,{maxTime:1000,changes:5});
assert.ok(!express.has('金山卫'));
assert.ok(express.has('滴水湖'));
const quick=reachable(graph,lu,{changes:0,railSpeed:65});
assert.ok(quick.get(near.name).time<express.get(near.name).time);
const anchor={station:near.name,lng:near.lng,lat:near.lat,precision:'站点',rent:4000,area:20};
const off={lng:lu.lng,lat:lu.lat,precision:'小区',rent:3999,area:21};
const records=[anchor,{...anchor,meters:600},{...anchor,meters:5000},{...off,rent:4100},
              {...off,area:19},off,{...off,jointQuote:42},{...off,jointQuote:42}];
const ok=satisfy(graph,lu,{},records);
assert.equal(ok.housing.length,3);
assert.equal(ok.stations.get(near.name).length,1);
const actual=ok.stations.get(near.name)[0].trip;
assert.equal(actual.walk,0.75);
assert.ok(Math.abs(actual.time-express.get(near.name).time-10)<1e-7);
assert.equal(ok.housing.find(h=>h.r===off).trip.time,0);
assert.equal(satisfy(graph,lu,{maxTime:1},[anchor,{...anchor,meters:600}]).housing.length,0);
const walks=satisfy(graph,at(near.name),{},[{...anchor,meters:600}]);
assert.equal(walks.housing.length,1);
assert.equal(walks.stations.size,0);
assert.equal(walks.housing[0].trip.time,10);
const around=nearby(graph,[0,.499,.501,.999,1.001,1.499,1.501].map(d=>({lng:lu.lng,lat:lu.lat+d/111.2})),s=>s.name==='安亭');
assert.deepEqual(around.get('陆家嘴').buckets.map(g=>g.length),[2,2,2]);
assert.ok(around.get('安亭').outside);
assert.equal(around.get('安亭').buckets.flat().length,0);
console.log('Transit network, route, rental constraints and radius checks passed.');
