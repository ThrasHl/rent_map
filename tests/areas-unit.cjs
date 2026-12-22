'use strict';
const {strict:assert}=require('node:assert');
const {shapeOf,contains}=require('../web/areas.js');
const make=(shape,...xy)=>shapeOf({shape,points:xy.map(([x,y])=>({x,y}))});
const inArea=(a,x,y)=>contains(a,{x,y});

const circle=make('circle',[1,-2],[4,2]);
assert.equal(circle.km2,25*Math.PI);
assert.deepEqual(circle.bounds,{left:-4,right:6,top:-7,bottom:3});
assert.ok(inArea(circle,4,2)&&inArea(circle,1,-2)&&!inArea(circle,6,3));
assert.throws(()=>make('circle',[0,1],[0,1]));
console.log('Circle and boundary checks passed');

const box=make('rect',[9,4],[-1,-3]);
assert.ok(inArea(box,9,-3)&&inArea(box,0,0)&&!inArea(box,9.01,-3));
assert.deepEqual([box.x,box.y,box.km2],[4,.5,70]);
assert.throws(()=>make('rect',[2,3],[2,8]));
console.log('Rectangle including reverse drag passed');

const l=[[0,0],[4,0],[4,1],[1,1],[1,4],[0,4]];
for(const points of [l,l.slice().reverse()]) {
  const area=make('polygon',...points);
  assert.equal(area.km2,7);
  assert.ok(!inArea(area,2,2)&&inArea(area,1,1)&&inArea(area,1,2)&&inArea(area,.2,.2));
  assert.ok(!inArea(area,4,1.1));
}
assert.throws(()=>make('polygon',[0,0],[2,2],[0,2],[2,0]),/相交/);
assert.throws(()=>make('polygon',[0,0],[2,0],[1,0],[0,1]),/折返/);
assert.throws(()=>make('polygon',[0,0],[2,0]),/三个/);
assert.throws(()=>make('polygon',[0,0],[2,0],[2,0],[0,2]));
assert.throws(()=>make('rect',[0,0],[null,3]));
assert.throws(()=>make('polygon',[0,0],[1,0],[NaN,2]));
assert.throws(()=>make('unknown',[0,0],[2,0]));
console.log('Polygon, concavity, winding, invalid geometry checks passed');
