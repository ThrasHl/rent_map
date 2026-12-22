/* Works from file://, Node, and the optional background worker. */
(function(root){
  'use strict';
  const countOf=r=>r.count;
  function pooled(rs,preferences={}){
    const mode=preferences.mode||'sample';
    const entries=[],counts=new Map(),shares=new Map();
    for(const r of rs){
      if(mode==='custom'&&preferences.weights[r.source]===0)continue;
      if(r.jointQuote)shares.set(r.jointQuote,(shares.get(r.jointQuote)||0)+1);
    }
    let n=0;
    for(const r of rs){
      if(mode==='custom'&&preferences.weights[r.source]===0)continue;
      const mass=countOf(r)/(shares.get(r.jointQuote)||1);
      n+=mass;
      counts.set(r.source,(counts.get(r.source)||0)+mass);
      entries.push({r,mass});
    }
    const factor=s=>mode==='custom'?(preferences.weights[s]??1):1;
    const sum=Array.from(counts.keys()).reduce((a,s)=>a+factor(s),0);
    if(mode!=='sample')for(const e of entries)e.mass*=n*factor(e.r.source)/counts.get(e.r.source)/sum;
    return {entries,n:Math.round(n),counts};
  }
  // At a cut exactly between observations, use the midpoint of the two prices.
  function quantile(sorted,n,q){
    if(!n)return null;
    const cut=n*q,eps=1e-10*n;
    let used=0;
    for(let i=0;i<sorted.length;i++){
      const e=sorted[i];
      used+=e.mass;
      if(used>cut+eps)return e.r.price;
      if(Math.abs(used-cut)<=eps&&i+1<sorted.length)return (e.r.price+sorted[i+1].r.price)/2;
    }
    return sorted.at(-1).r.price;
  }
  function trimmed(sorted,n){
    if(!n)return null;
    let total=0,from=0;
    for(const e of sorted){
      const to=from+e.mass;
      total+=e.r.price*Math.max(0,Math.min(.9*n,to)-Math.max(.1*n,from));
      from=to;
    }
    return total/(.8*n);
  }
  function summarize(rs,statistic='mean',preferences={}){
    if(statistic==='mean'&&(!preferences.mode||preferences.mode==='sample')){
      let n=0,total=0,seen;
      for(const row of rs){
        if(row.jointQuote){
          seen??=new Set();
          if(seen.has(row.jointQuote))continue;
          seen.add(row.jointQuote);
        }
        n+=row.count;
        total+=row.price*row.count;
      }
      return {n,total,price:n?total/n:null};
    }
    const {entries,n,counts}=pooled(rs,preferences);
    const result={n,total:0,price:null,mean:null,p25:null,median:null,p75:null,trim:null,sources:counts.size};
    if(!n)return result;
    result.mean=entries.reduce((s,e)=>s+e.mass*e.r.price,0)/n;
    if(statistic!=='mean'){
      entries.sort((a,b)=>a.r.price-b.r.price);
      result.p25=quantile(entries,n,.25);
      result.median=quantile(entries,n,.5);
      result.p75=quantile(entries,n,.75);
      result.trim=trimmed(entries,n);
    }
    result.price=statistic==='all'?result.mean:result[statistic];
    result.total=n*result.price;
    return result;
  }
  // A coverage heuristic. The score is neither a probability nor a margin of error.
  function quality(rs){
    const {entries,n,counts}=pooled(rs);
    if(!n)return {score:null,level:'无数据',n:0,sources:0};
    let precision=0,basis=0;
    for(const {mass,r} of entries){
      precision+=mass*(r.precision==='小区'?1:r.precision==='街巷'?.65:.4);
      basis+=mass*(r.areaBasis==='户型估算'?.5:r.leaseMode==='未注明'?.25:1);
    }
    const independent=n*n/[...counts.values()].reduce((sum,mass)=>sum+mass*mass,0);
    const parts=[40*Math.min(1,Math.log(1+n)/Math.log(31)),25*Math.min(1,(independent-1)/2),20*precision/n,15*basis/n];
    const score=Math.min(n===1?40:counts.size===1?65:100,Math.round(parts.reduce((a,b)=>a+b,0)));
    return {score,n,sources:counts.size,independent,parts,level:score>=75?'较高':score>=50?'中等':'有限'};
  }
  function delta(now,previous,percent){
    if(now==null||previous==null||(percent&&previous===0))return null;
    return percent?100*(now-previous)/previous:now-previous;
  }
  const api={pooled,summarize,quality,delta};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.RentStats=api;
})(globalThis);
