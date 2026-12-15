"""A small edit must not trade the whole-town plan for another town."""
import pytest

from city_node import run


@pytest.mark.xfail(strict=True, reason='CS-4: the first landmark switches planners')
def test_a_cathedral_does_not_rebuild_the_town():
    row = run("""
const {measure}=await import('./tools/city_edit_locality.mjs');
out((await measure(8000,'none',{only:'add-landmark'}))[0]);
""")
    assert row['same'] >= .90, row
    assert row['anchors'] >= .90 and row['ids'] >= .90
    assert row['after'] <= row['before'] * 1.08
    assert not row['walls'] and row['restored']


def test_first_wards_preserve_town_buildings_and_links():
    run("""
const input=inputFor(8000),first=plan.planCity(input);
const whole=fill.fillDistrict(first.districts[0]).chunk;
const made=await city.generateCity(input);
assert.ok(made.chunks.size>=3&&made.chunks.size<=12);
const seen=new Set(),roads=new Set();
let seams=0;
for(const d of made.header.plan.districts){
 assert.ok(d.boundary.length>=3);
 const c=doc.decodeChunk(made.chunks.get(d.id));
 const t=c.buildings,u=whole.buildings;
 for(let i=0;i<t.count;i++){
  const j=t.serial[i];
  assert.ok(!seen.has(j));seen.add(j);
  for(const [key] of doc.CLASSES.buildings.columns){
   if(['coords','offsets','ranges','range_offsets'].includes(key))continue;
   if(key==='lot')assert.equal(c.lots.serial[t.lot[i]],whole.lots.serial[u.lot[j]]);
   else assert.equal(t[key][i],u[key][j]);
  }
  for(const [key,offsets,n] of [['coords','offsets',2],['ranges','range_offsets',4]])
   assert.deepEqual(t[key].slice(n*t[offsets][i],n*t[offsets][i+1]),u[key].slice(n*u[offsets][j],n*u[offsets][j+1]));
 }
 for(const i of c.streets.serial){assert.ok(!roads.has(i));roads.add(i);}
 seams+=c.extra.find(([key])=>key==='streets.locked_id')?.[2].filter(Boolean).length||0;
}
assert.equal(seen.size,whole.buildings.count);
assert.equal(roads.size,whole.streets.count);
assert.ok(seams>0);
out({});
""")
