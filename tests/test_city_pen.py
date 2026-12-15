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


def test_pen_clips_hatches_to_their_planes_and_grades_the_fall_lines():
    run(PEN + """
const face={kind:'polygons',fill:'#ede8d1',layer:LAYERS.roofs,
 source:{rings:[[[0,0],[10,0],[10,5],[0,5]]],origin:[-1,30]}};
const draw=(op,field)=>penOps([op],inkFor('engraved'),{mmPerM:2,field}).at(-1);
const roof=draw({...face,pen:{hatch:{by:'roof',directions:[[0,1]],spacingMm:1}}});
assert.equal(roof.kind,'lines');
const a=roof.source.segments;
assert.equal(a.length,20*4);
for(let i=0;i<a.length;i+=4){
 assert.ok(a[i]>-1&&a[i]<9&&a[i]===a[i+2]);
 assert.ok(a[i+1]>=30&&a[i+3]<=35&&a[i+3]>a[i+1]);
}
const across=draw({...face,pen:{hatch:{by:'angle',angle:0,spacingMm:1}}});
assert.equal(across.source.segments.length,10*4);
const dotted=draw({...face,pen:{stipple:{densityMm:1}}});
assert.equal(dotted.kind,'circles');
assert.ok(dotted.source.points.length>=300);
const field={cols:2,rows:1,origin:[0,0],cellM:10,slopeGrid:()=>[.12,.45]};
const marks=x=>draw({kind:'lines',pen:{hatch:{by:'slope'}},
 source:{segments:[x,2,x,7]}},field).source.segments;
assert.ok(marks(15).length>marks(5).length);
out({});
""")


def test_the_pen_inks_match_their_looks():
    import json, pathlib
    result = run(PEN + """
console.log(JSON.stringify(Object.fromEntries((await import('./web/cartovox-city-pen.js')).PEN_INKS)));
""")
    copied = result
    root = pathlib.Path(__file__).resolve().parents[1] / "web" / "looks"
    for name in ("engraved", "old-map", "ink-and-wash"):
        look = json.loads((root / f"{name}.json").read_text())
        assert copied[look["id"]] == look["ink"], name
