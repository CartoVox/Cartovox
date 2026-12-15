"""Pen geometry shared by the city view, single sheets and posters."""
from city_node import run

PEN = """
const {penOps,inkFor}=await import('./web/cartovox-city-pen.js');
const {LAYERS}=await import('./web/cartovox-city-art-styles.js');
"""


def test_print_sized_lines_keep_their_feature_seed_when_a_tile_omits_a_neighbour():
    result = run(PEN + """
const chunk={origin:[500,-80],streets:{serial:[101,105],coords:[0,0,40,0,0,10,40,10],offsets:[0,2,4]}};
const line={kind:'lines',layer:LAYERS.streets,width:1,stroke:'#301101',source:{chunk,cls:'streets',items:[0,1]}};
const ops=[line],ink=inkFor('engraved');
assert.ok(ink.wobble_mm>0);
assert.equal(inkFor('engraved@winter'),ink);
assert.equal(penOps(ops,inkFor('plan'),{mmPerM:2}),ops);
assert.equal(penOps(ops,{}, {mmPerM:2}),ops);
const draw=(op,mmPerM=2)=>penOps([op],ink,{mmPerM});
const a=draw(line)[0].source.rings;
const b=draw({...line,source:{...line.source,items:[1]}})[0].source.rings;
assert.deepEqual(a[1],b[0]);
assert.ok(a[0].length>2);
const delta=Math.abs(a[0][0][1]+80);
assert.ok(delta>0&&delta<=ink.wobble_mm/2);
assert.ok(Math.abs(Math.abs(draw(line,4)[0].source.rings[0][0][1]+80)*2-delta)<1e-9);
const doubled=draw({...line,pen:{line:'double'}})[0].source.rings;
assert.equal(doubled.length,4);
assert.notDeepEqual(doubled[0],doubled[1]);
const tapered=draw({...line,pen:{line:'taper'}})[0];
assert.equal(tapered.kind,'polygons');
assert.equal(tapered.fill,line.stroke);
out({untouched:!line.pen&&line.source.chunk===chunk});
""")
    assert result == {'untouched': True}
