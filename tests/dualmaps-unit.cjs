// One deterministic fixture per comparison operation, independent of the bundled data snapshot.
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('web/dualmaps.js','utf8');
const sandbox={
  module:{exports:{}},typeGroups:[['全部类型',null],['市场成交',['市场成交']]],
  type:0,source:'',mode:'all',month:'',months:['2025-12','2026-01','2026-03'],
  inMode:(r,m)=>m==='all'||r.leaseMode===m
};
vm.runInNewContext(source,sandbox);
const {matches,startingPair,describeDifference}=sandbox.module.exports;
const data=sandbox.months.map((month,i)=>({month,source:i?'乙':'甲',leaseMode:i===1?'合租':'整租',kind:i===2?'市场挂牌':'市场成交'}));
assert.equal(startingPair(data).map(f=>f.month).join(','),'2026-01,2026-03');
sandbox.month='2026-03';
assert.equal(startingPair(data).map(f=>f.month).join(','),'2026-03,2026-01');
sandbox.month='2025-12';
assert.equal(startingPair(data).map(f=>f.month).join(','),'2025-12,2026-01');
sandbox.month='';
sandbox.source='甲';
assert.equal(startingPair(data).map(f=>f.month).join(','),',2025-12');
const select={month:'',type:0,mode:'all',source:''};
for(const [condition,count] of [[{},3],[{type:1},2],[{source:'甲'},1],[{month:'2026-03'},1],[{mode:'合租'},1],[{source:'甲',mode:'合租'},0]]) {
  assert.equal(data.filter(r=>matches(r,{...select,...condition})).length,count);
}
assert.equal(describeDifference({price:100,n:1},{price:120,n:2}),'+20.0 元/㎡/月（+20.0%）');
assert.equal(describeDifference({price:120,n:2},{price:100,n:1}),'-20.0 元/㎡/月（-16.7%）');
assert.equal(describeDifference({price:null,n:0},{price:120,n:2}),'样本不足，无法比较');
console.log('Dual map filtering, period selection, missing data and differences passed.');
