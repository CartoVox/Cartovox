"""The TerrainField interface and its flat implementation (web/cartovox-city-terrain.js)."""
from city_node import run


def test_a_flat_field_is_level_dry_buildable_and_costs_its_length():
    result = run("""
const field=terrain.flatField({extent:[-500,-400,1000,800],cellM:10,heightM:42.37});
assert.equal(field.cols,100);assert.equal(field.rows,80);
assert.equal(field.heightAt([0,0]),42.4);           // whole decimetres
assert.equal(field.heightAt([-499,-399]),42.4);     // clamped at the edge
assert.equal(field.slopeAt([12,-7]),0);
assert.equal(field.isWet([0,0]),false);
assert.equal(field.buildable([0,0]),true);
assert.equal(field.buildable([900,0]),false);       // off the grid
assert.ok(Math.abs(field.cost([0,0],[300,400])-500)<1e-9);
out({extent:field.extent,provenance:field.provenance});
""")
    assert result['extent'] == [-500, -400, 1000, 800]
    assert result['provenance'][0]['source'] == 'flat'


def test_water_is_wet_and_crossing_it_costs_infinity():
    result = run("""
const water=[
 {id:'lake',kind:'lake',polygon:[[100,-50],[200,-50],[200,50],[100,50]]},
 {id:'brook',kind:'river',centreline:[[-300,-200],[-300,200]],width_m:20,name:'Brook'},
];
const field=terrain.flatField({extent:[-500,-500,1000,1000],water});
assert.equal(field.isWet([150,0]),true);
assert.equal(field.waterAt([150,0]).id,'lake');
assert.equal(field.isWet([-305,0]),true);
assert.equal(field.isWet([-280,0]),false);
assert.equal(field.buildable([150,0]),false);
assert.equal(field.cost([0,0],[300,0]),Infinity);
assert.ok(Number.isFinite(field.cost([0,100],[300,100])));
assert.throws(()=>terrain.flatField({extent:[0,0,10,10],water:[{id:'x',kind:'ocean',polygon:[[0,0],[1,0],[1,1]]}]}),/sea, lake/);
out(true);
""")
    assert result is True


def test_a_sloping_field_reports_its_grade_and_charges_for_it():
    result = run("""
// A ramp rising 1 m every 10 m eastward: a 10% grade.
const cols=50,rows=10,height=new Int16Array(cols*rows);
for(let r=0;r<rows;r++)for(let c=0;c<cols;c++)height[r*cols+c]=c*10*1;   // decimetres: 1 m per 10 m cell
const field=new terrain.TerrainField({cellM:10,cols,rows,origin:[0,0],height});
const slope=field.slopeAt([250,50]);
const flat=field.cost([100,50],[100,60]),climb=field.cost([100,50],[110,50]);
out({slope,flat,climb,height:field.heightAt([255,50])});
""")
    assert abs(result['slope'] - 0.1) < 1e-9
    assert abs(result['flat'] - 10) < 1e-9
    assert abs(result['climb'] - 20) < 1e-9   # a 10% grade costs double
    assert abs(result['height'] - 25) < 1e-9


def test_a_field_round_trips_through_its_document_form():
    result = run("""
const field=terrain.flatField({extent:[0,0,640,320],cellM:5,heightM:-3.5,water:[{id:'pond',kind:'pond',polygon:[[10,10],[30,10],[30,30]]}]});
const files=terrain.fieldToDocument(field);
assert.equal(files.height.length,field.cols*field.rows*2);
const back=terrain.fieldFromDocument(files.meta,files.height,files.water);
assert.deepEqual([...back.height],[...field.height]);
assert.deepEqual(back.water,field.water);
assert.equal(back.heightAt([1,1]),-3.5);
assert.throws(()=>terrain.fieldFromDocument(files.meta,files.height.slice(2),files.water),/do not match/);
out(files.meta);
""")
    assert result['height'] == 'terrain/height.i16.gz' and result['water'] == 'terrain/water.json'
    assert result['cols'] == 128 and result['rows'] == 64
