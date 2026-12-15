"""The TerrainField (web/cartovox-city-terrain.js), the author's terrain edits
(-terrain-edit.js) and water as a site (-water.js)."""
import math

from city_node import run

WATER = """
const water=await import('./web/cartovox-city-water.js');
const edit=await import('./web/cartovox-city-terrain-edit.js');
const st=await import('./web/cartovox-settlement-terrain.js');
"""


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


def test_the_wet_grid_answers_as_the_exact_test_does():
    result = run(WATER + """
const ring=edit.islandRing({centre:[30,-40],radius:420,seed:3,roughness:.3});
const field=terrain.flatField({extent:[-600,-600,1200,1200],cellM:7,water:[
 {id:'sea',kind:'sea',polygon:ring},
 {id:'cut',kind:'canal',centreline:[[-580,300],[0,250],[580,330]],width_m:23}]});
let seed=11,disagree=0;
const rnd=()=>{seed=(seed*16807)%2147483647;return seed/2147483647;};
for(let i=0;i<20000;i++){const p=[-600+1200*rnd(),-600+1200*rnd()];if((field.waterAt(p)?.id??null)!==(field._waterExact(p)?.id??null))disagree++;}
const grid=field.waterGrid();let wet=0;for(const v of grid)if(v>=0)wet++;
out({disagree,wet,cells:grid.length});
""")
    assert result['disagree'] == 0
    assert 0 < result['wet'] < result['cells']


def test_cliffs_and_water_shape_the_cost_and_the_grids():
    result = run(WATER + """
const field=terrain.flatField({extent:[0,0,500,500],cellM:10,cliffs:[[[0,250],[500,250]]],
 water:[{id:'pond',kind:'pond',polygon:[[300,50],[400,50],[400,150],[300,150]]}]});
const build=field.buildableGrid(),cost=field.costGrid();
const at=(x,y)=>Math.floor(y/10)*field.cols+Math.floor(x/10);
const travel=terrain.travelField(field,[[50,50]]);
const bridged=terrain.travelField(field,[[50,50]],{bridges:[{a:[50,240],b:[50,265],cost:5}]});
out({over:field.cost([100,100],[100,400]),along:field.cost([100,100],[400,120]),
 cliffCell:build[at(55,255)],pond:cost[at(350,100)],open:cost[at(55,55)],
 south:travel[at(55,400)],southBridged:bridged[at(55,400)]});
""")
    assert result['over'] is None          # Infinity: no road over a cliff
    assert result['along'] is None         # nor through the pond
    assert result['cliffCell'] == 0 and result['pond'] is None and result['open'] == 1
    assert result['south'] is None         # the cliff runs the width of the sheet
    assert 150 < result['southBridged'] < 400


def test_the_site_form_tells_a_valley_floor_from_a_hill():
    result = run(WATER + """
const base=terrain.flatField({extent:[-2000,-2000,4000,4000],cellM:10,heightM:50});
const hill=edit.applyTerrainEdits(base,[{op:'raise',centre:[0,0],radius:700,amount_m:80}]);
const valley=edit.applyTerrainEdits(base,[{op:'ridge',line:[[-900,-2000],[-900,2000]],radius:900,amount_m:600},
 {op:'ridge',line:[[900,-2000],[900,2000]],radius:900,amount_m:600}]);
const bowl=edit.applyTerrainEdits(base,[{op:'lower',centre:[0,0],radius:900,amount_m:60}]);
const tilted=edit.applyTerrainEdits(base,[{op:'heightmap',extent:[-2000,-2000,4000,4000],cols:2,rows:2,values:[0,100,0,100],low_m:0,high_m:400}]);
out({hill:terrain.siteForm(hill,[0,0],{radius:400}).form,valley:terrain.siteForm(valley,[0,0],{radius:400}).form,
 bowl:terrain.siteForm(bowl,[0,0],{radius:400}).form,flat:terrain.siteForm(base,[0,0]).form,
 slope:terrain.siteForm(tilted,[0,0]).form});
""")
    assert result == {'hill': 'summit', 'valley': 'valley', 'bowl': 'basin', 'flat': 'flat', 'slope': 'slope'}


def test_terrain_edits_draw_coast_rivers_hills_contours_and_cliffs():
    result = run(WATER + """
let field=terrain.flatField({extent:[-1000,-1000,2000,2000],cellM:10,heightM:5});
field=edit.applyTerrainEdits(field,[
 {op:'water',kind:'sea',polygon:[[-1100,200],[1100,200],[1100,1100],[-1100,1100]],name:'Grey Sea'},
 {op:'land',polygon:edit.islandRing({centre:[0,600],radius:200,seed:2})},
 {op:'river',line:[[-200,-1100],[-100,0],[0,210]],width_m:30,name:'Little Water'},
 {op:'raise',centre:[600,-600],radius:300,amount_m:40},
 {op:'contour',line:[[-900,-900],[-500,-900]],level_m:20},
 {op:'cliff',line:[[300,-200],[900,-200]],drop_m:12,side:'right'},
 {op:'flatten',centre:[-600,-400],radius:150,level_m:9}]);
const sea=field.water.find(b=>b.kind==='sea'),river=field.water.find(b=>b.kind==='river');
out({kinds:field.water.map(b=>b.kind),seaName:sea.name,island:field.isWet([0,600]),open:field.isWet([0,900]),
 river:field.isWet([-100,0]),riverName:river.name,bed:field.heightAt([-100,0]),bank:field.heightAt([-100+60,0]),
 hill:field.heightAt([600,-600]),contour:field.heightAt([-700,-900]),flat:field.heightAt([-600,-400]),
 above:field.heightAt([600,-230]),below:field.heightAt([600,-170]),cliffs:field.cliffs.length,
 provenance:field.provenance.slice(1).map(p=>p.op),
 bounds:edit.editBounds({op:'raise',centre:[0,0],radius:50,amount_m:1})});
""")
    assert result['kinds'].count('sea') == 1 and 'river' in result['kinds']
    assert result['seaName'] == 'Grey Sea'
    assert not result['island'] and result['open']   # the island cut out of the sea
    assert result['river'] and result['riverName'] == 'Little Water'
    assert result['bed'] < result['bank'] - 1
    assert abs(result['hill'] - 45) < 1 and abs(result['contour'] - 20) < .2 and abs(result['flat'] - 9) < .2
    assert result['above'] - result['below'] > 10 and result['cliffs'] == 1
    assert result['provenance'] == ['water', 'land', 'river', 'raise', 'contour', 'cliff', 'flatten']
    assert result['bounds'] == [-50, -50, 50, 50]


def test_a_bad_terrain_edit_is_refused_with_a_reason():
    result = run(WATER + """
const errors=[];
for(const e of [{op:'tsunami'},{op:'raise',centre:[0,0],radius:-1,amount_m:2},{op:'river',line:[[0,0]],width_m:4},
 {op:'water',polygon:[[0,0],[1,0],[1,1]],kind:'ocean'},{op:'heightmap',extent:[0,0,10,10],cols:2,rows:2,values:[1,2,3]}]){
 try{edit.cleanTerrainEdit(e);errors.push(null);}catch(error){errors.push(error.message);}
}
out(errors);
""")
    assert all(result), result


def test_water_offers_bridges_shores_harbours_locks_and_a_recipe():
    result = run(WATER + """
let field=terrain.flatField({extent:[-1500,-1500,3000,3000],cellM:10,heightM:6});
field=edit.applyTerrainEdits(field,[
 {op:'water',kind:'sea',polygon:[[-1600,600],[1600,600],[1600,1600],[-1600,1600]]},
 {op:'water',kind:'sea',polygon:edit.islandRing({centre:[0,450],radius:380,seed:1,roughness:0})},
 {op:'river',line:[[-1000,-1600],[-900,0],[-800,620]],width_m:40,name:'Mill Water'},
 {op:'raise',centre:[600,-1400],radius:900,amount_m:30,falloff:'linear'},
 {op:'canal',line:[[600,-1400],[600,-200]],width_m:12}]);
const bridges=water.bridgeSites(field);
const onRiver=bridges.filter(b=>field.water.find(w=>w.id===b.body).name==='Mill Water');
const shores=water.shoreSegments(field),classes=[...new Set(shores.map(s=>s.cls))];
const harbours=water.harbourSites(field,{count:3});
const canal=field.water.find(b=>b.kind==='canal');
const locks=water.canalLocks(field,canal);
const recipe=water.siteRecipe({version:1,engine:'auto',seed:1,waterSystem:{surface:'river'},settlement:{name:'Port',population:3000,oceanBearing:180}},field);
const banks=water.riverBanks(field,field.water.find(b=>b.kind==='river'));
out({bridges:onRiver.length,span:onRiver[0]?.span,classes,harbour:harbours[0],locks:locks.length,
 coast:recipe.settlement.coastlineGeometry.length,surface:recipe.waterSystem.surface,ocean:'oceanBearing' in recipe.settlement,
 banks:banks.left.length===banks.right.length});
""")
    assert result['bridges'] >= 3 and 35 <= result['span'] <= 80
    assert 'quay' in result['classes'] or 'beach' in result['classes']
    # The round bay's water is sheltered: its best site sits inside the bay.
    harbour = result['harbour']
    assert harbour['shelter'] >= .5 and math.hypot(harbour['water'][0], harbour['water'][1] - 450) < 420
    assert result['locks'] >= 1
    assert result['coast'] >= 3 and result['surface'] == 'none' and not result['ocean']
    assert result['banks']


def test_the_settlement_planner_reads_a_field_through_site_terrain():
    result = run(WATER + """
const base=terrain.flatField({extent:[-1000,-1000,2000,2000],cellM:10,heightM:30});
const field=edit.applyTerrainEdits(base,[{op:'heightmap',extent:[-1000,-1000,2000,2000],cols:2,rows:2,values:[0,100,0,100],low_m:0,high_m:200}]);
const ground=st.siteTerrain({},{radius:300,field});
out({h0:ground.height([0,0]),east:ground.height([100,0]),tilt:ground.tilt,uphill:ground.uphill,maxSlope:ground.maxSlope});
""")
    # 200 m over the kilometre between the heightmap's two cell centres: a 20% grade.
    assert result['h0'] == 0
    assert abs(result['east'] - 20) < .2
    assert abs(result['tilt'] - .2) < .005 and result['uphill'][0] > .99
    assert abs(result['maxSlope'] - .2) < .01


def test_a_town_on_a_field_keeps_off_its_water_and_is_a_hilltop_only_on_a_summit():
    """The whole-town plan on real ground: siteRecipe's water, the field's heights, siteForm's hilltop."""
    result = run(WATER + """
const base=terrain.flatField({extent:[-3000,-3000,6000,6000],cellM:5,heightM:40});
const asDoc=f=>{const d=terrain.fieldToDocument(f);return {meta:d.meta,height:d.height,water:d.water};};
const river=edit.applyTerrainEdits(base,[{op:'river',line:[[-3000,400],[3000,400]],width_m:40,name:'Bourne'},{op:'ridge',line:[[-3000,-1400],[3000,-1400]],radius:900,amount_m:300}]);
const hill=edit.applyTerrainEdits(base,[{op:'raise',centre:[0,0],radius:900,amount_m:70}]);
// The world asked for a river and a hilltop plan; the site has its own river and a valley floor.
const asked=recipeFor(9000,{layout:'hilltop',waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:90,riverWidthM:30}});
const onRiver=await city.generateCity({version:1,recipe:asked,terrain:asDoc(river)});
const onHill=await city.generateCity({version:1,recipe:recipeFor(9000),terrain:asDoc(hill)});
const spec=plan.planCity({version:1,recipe:asked,terrain:asDoc(river)}).districts[0];
out({riverPlan:onRiver.report.districts[0].archetype,hillPlan:onHill.report.districts[0].archetype,
 bodies:onRiver.terrain.water.map(w=>w.name||w.id),form:spec.site_form,surface:spec.recipe.waterSystem.surface,
 obstacles:spec.recipe.settlement.coastlineGeometry.length,ground:!!spec.ground_hash,
 buildings:onRiver.header.stats.buildings});
""")
    assert result['form'] != 'summit' and result['riverPlan'] != 'hilltop'
    assert result['hillPlan'] == 'hilltop'
    # One river, the site's: the recipe's own is turned off and the field's is an obstacle.
    assert result['bodies'] == ['Bourne'] and result['surface'] == 'none' and result['obstacles'] == 1
    assert result['ground'] and result['buildings'] > 500


def test_a_town_a_drawn_river_runs_past_near_its_market_is_planned_whole_and_bridged():
    """A river near the market, not over it: the town planner read it as a lake it could not
    bridge and kept a scrap of plan on one bank, so the town is planned by districts."""
    result = run(WATER + """
const rows=[];
for(const seed of [7,15,31]){
 const made=await city.generateCity({version:1,recipe:{...recipeFor(5000),seed},
  intent:{...plan.emptyIntent(),terrainEdits:[{id:'t1',op:'river',line:[[-2600,-300],[0,60],[2600,300]],width_m:16}]}});
 rows.push({placed:made.header.population.placed,districts:made.header.plan.districts.length,bridges:made.header.plan.bridges.length});
}
out(rows);
""")
    for row in result:
        # Before: 1,448, 1,176 and 2,480 of the 5,000 people, on one bank.
        assert row['placed'] >= 4500 and row['districts'] > 1 and row['bridges'] >= 1, row


def test_a_town_whose_centre_is_in_the_sites_river_grows_from_its_banks():
    """A world river through the town's own cell: planned by districts from the dry ground."""
    result = run(WATER + """
const base=terrain.flatField({extent:[-1500,-1500,3000,3000],cellM:5,heightM:60});
const field=edit.applyTerrainEdits(base,[{op:'river',line:[[-1500,-1500],[0,0],[1500,1400]],width_m:80,name:'Through'}]);
const d=terrain.fieldToDocument(field);
const made=await city.generateCity({version:1,recipe:recipeFor(1500),terrain:{meta:d.meta,height:d.height,water:d.water}});
const geom=await import('./web/cartovox-settlement-geom.js');
let wet=0,n=0;
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes),t=c.buildings;
 for(let i=0;i<t.count;i++){const ring=[];for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+c.origin[0],t.coords[2*v+1]+c.origin[1]]);n++;if(made.terrain.isWet(geom.centroid(ring)))wet++;}
}
out({n,wet,placed:made.header.population.placed,districts:made.header.stats.districts,water:made.terrain.water.length});
""")
    assert result['n'] > 20 and result['wet'] == 0
    assert result['placed'] >= .85 * 1500 and result['districts'] >= 1 and result['water'] == 1


def test_a_river_drawn_past_the_shore_ends_at_its_mouth():
    result = run(WATER + """
const ground=await import('./web/cartovox-city-art-ground.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const base=terrain.flatField({extent:[-1500,-1000,3000,2000],cellM:10,heightM:5});
const sea={op:'water',kind:'sea',polygon:[[500,-3000],[3000,-3000],[3000,3000],[500,3000],[420,1000],[460,0],[420,-1000]]};
const river={op:'river',line:[[-3000,-200],[-1200,-60],[0,0],[520,20]],width_m:45};
const end=f=>f.water.find(w=>w.kind==='river').centreline.at(-1);
const seaFirst=edit.applyTerrainEdits(base,[sea,river]),riverFirst=edit.applyTerrainEdits(base,[river,sea]);
// The sea's floor past the shore is the sea's, not a channel cut on out over it.
const floor=seaFirst.heightAt([505,20]);
const ops=ground.paintGround(seaFirst,[],'plan','blocks',[-1500,-1000,1500,1000],{});
const wet=ops.filter(op=>op.layer===styles.LAYERS.water);
out({seaFirst:end(seaFirst),riverFirst:end(riverFirst),floor,
 riverBeforeSea:wet.findIndex(op=>op.kind==='lines')<wet.findIndex(op=>op.kind==='polygons')});
""")
    # A river drawn 60 m on past the shore was painted out over the sea to a rounded end.
    # It ends where it meets the shore (about x 459), carried on its width under the sea,
    # whichever was drawn first, and is drawn under the sea, so its end is hidden.
    for key in ('seaFirst', 'riverFirst'):
        x = result[key][0]
        assert 458 < x <= 460 + 46, result
    assert result['floor'] <= -1.5, result
    assert result['riverBeforeSea'], result


def test_a_town_on_a_volcanos_flank_has_its_sheet_round_it():
    result = run("""
const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:67,settlement:{name:'Emberfold',population:3500,temple:true,plaza:true,walls:true,
 goods:['sulphur','wine','obsidian'],temperature:15,elevation:700,roadBearings:[200,300]}},
 intent:{terrainEdits:[{op:'raise',centre:[1500,-1200],radius:2200,amount_m:900,falloff:'smooth'}]}});
let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
for(const r of g.header.plan.footprint)for(const p of r){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
out({extent:g.header.frame.extent,town:[x0,y0,x1,y1],placed:g.header.population.placed});
""", timeout=300)
    # Its roads run on to the edge of the ground the volcano was drawn on, kilometres off,
    # and the sheet was laid round them: 2.1 by 2.8 km with the town against its east edge.
    ex, ey, ew, eh = result['extent']
    x0, y0, x1, y1 = result['town']
    assert ew < 1200 and eh < 1400, result
    for lo, hi, a, b in ((ex, ex + ew, x0, x1), (ey, ey + eh, y0, y1)):
        assert a - lo > 100 and hi - b > 100, result
    assert result['placed'] == 3500, result


# Fill water (1.0.1): standing water to a height on the ground the edits before it made.
FILL = WATER + """
// A bowl 40 m deep in ground at 50 m, with a hill standing 20 m over the rim in its middle.
const base=terrain.flatField({extent:[-1000,-1000,2000,2000],cellM:10,heightM:50});
const bowl=[{op:'lower',centre:[0,0],radius:700,amount_m:40},{op:'raise',centre:[0,0],radius:150,amount_m:60}];
const hash=f=>{let h=0x811c9dc5;for(const v of f.height){h^=v&0xffff;h=Math.imul(h,0x01000193)>>>0;}return h;};
"""


def test_a_flood_fills_the_bowl_round_its_island_and_stops_at_the_rim():
    result = run(FILL + """
const field=edit.applyTerrainEdits(base,[...bowl,{id:'t3',op:'fill',mode:'flood',point:[300,0],level_m:30,kind:'lake',name:'Mere'}]);
const lake=field.water.filter(b=>b.id==='t3'||b.id.startsWith('t3.'));
out({bodies:lake.length,kind:lake[0]?.kind,level:lake[0]?.level_m,name:lake[0]?.name,
 wet:field.isWet([300,0]),island:field.isWet([0,0]),rim:field.isWet([800,0]),corner:field.isWet([950,950]),
 bed:field.heightAt([300,0]),islandHeight:field.heightAt([0,0]),provenance:field.provenance.at(-1)});
""")
    assert result['bodies'] == 1 and result['kind'] == 'lake' and result['level'] == 30 and result['name'] == 'Mere'
    assert result['wet'] and not result['island'] and not result['rim'] and not result['corner']
    assert result['bed'] <= 29 and result['islandHeight'] > 60
    assert result['provenance']['op'] == 'fill' and result['provenance']['layer'] == 'water'


def test_a_sea_level_fills_only_low_ground_that_reaches_the_edge():
    result = run(FILL + """
// The bowl's floor is inland: at 30 m a sea fills nothing; at 55 m the whole sheet goes
// under but the hill, which stays an island, with the bowl's ring of water joined to it.
const low=edit.applyTerrainEdits(base,[...bowl,{op:'fill',mode:'sea',level_m:30}]);
const high=edit.applyTerrainEdits(base,[...bowl,{id:'t3',op:'fill',mode:'sea',level_m:55}]);
// A shelf down the west edge at 5 m and a hollow inland at 5 m: only the shelf fills.
const shelf=edit.applyTerrainEdits(base,[{op:'flatten',polygon:[[-1000,-1000],[-700,-1000],[-700,1000],[-1000,1000]],level_m:5},
 {op:'lower',centre:[400,0],radius:200,amount_m:60,falloff:'flat'},{op:'fill',mode:'sea',level_m:10}]);
const sea=high.water.find(b=>b.id==='t3');
out({low:low.water.length,kind:sea?.kind,level:'level_m' in (sea||{}),island:high.isWet([0,0]),ring:high.isWet([300,0]),corner:high.isWet([950,950]),
 shelf:shelf.isWet([-850,0]),hollow:shelf.isWet([400,0]),seaFloor:high.heightAt([950,950])});
""")
    assert result['low'] == 0
    assert result['kind'] == 'sea' and not result['level']
    assert not result['island'] and result['ring'] and result['corner']
    assert result['shelf'] and not result['hollow']
    assert result['seaFloor'] <= 53


def test_a_flood_stops_at_a_ridge_and_drops_specks():
    result = run(FILL + """
// Low ground at 10 m split by a ridge rising to 40 m: a flood to 20 m stays on its side.
const flat=terrain.flatField({extent:[-1000,-1000,2000,2000],cellM:10,heightM:10});
const ridge={op:'ridge',line:[[0,-1100],[0,1100]],radius:150,amount_m:30};
const west=edit.applyTerrainEdits(flat,[ridge,{op:'fill',mode:'flood',point:[-500,0],level_m:20}]);
// A knoll 20 m across in a sea is a speck: it goes under; one 300 m across stays.
const knolls=edit.applyTerrainEdits(flat,[{op:'raise',centre:[-500,0],radius:10,amount_m:30,falloff:'flat'},
 {op:'raise',centre:[500,0],radius:150,amount_m:30,falloff:'flat'},{op:'fill',mode:'sea',level_m:20}]);
// A flood from ground above its height fills nothing.
const dry=edit.applyTerrainEdits(flat,[ridge,{op:'fill',mode:'flood',point:[0,0],level_m:20}]);
out({west:west.isWet([-500,0]),east:west.isWet([500,0]),ridge:west.isWet([0,0]),bodies:west.water.length,
 speck:knolls.isWet([-500,0]),knoll:knolls.isWet([500,0]),dry:dry.water.length,
 bounds:edit.editBounds({op:'fill',mode:'sea',level_m:1})});
""")
    assert result['west'] and not result['east'] and not result['ridge'] and result['bodies'] == 1
    assert result['speck'] and not result['knoll']
    assert result['dry'] == 0
    assert result['bounds'] == [-1e9, -1e9, 1e9, 1e9]


def test_a_fill_is_the_same_on_the_page_and_in_the_worker():
    result = run(FILL + """
// A heightmap with an island in it, filled to its sea: the page lays every edit on the
// base; the worker's ground may already carry the heightmap, rounded to decimetres.
const values=[];
for(let r=0;r<32;r++)for(let c=0;c<32;c++)values.push(Math.max(0,255-Math.round(Math.hypot(c-15.5,r-15.5)*22)));
const edits=[{id:'t1',op:'heightmap',extent:[-1000,-1000,2000,2000],cols:32,rows:32,values,low_m:0,high_m:120},
 {id:'t2',op:'fill',mode:'sea',level_m:20}];
const page=edit.applyTerrainEdits(base,edits);
const baked=terrain.fieldToDocument(edit.applyTerrainEdits(base,edits.slice(0,1)));
const worker=plan.cityGround({terrain:{meta:{...baked.meta,base:'terrain/base.i16.gz'},height:baked.height,water:baked.water}},edits,null).field;
const fresh=plan.cityGround({terrain:(()=>{const d=terrain.fieldToDocument(base);return {meta:d.meta,height:d.height,water:d.water};})()},edits,null).field;
const preview=edit.fillPreview(edit.applyTerrainEdits(base,edits.slice(0,1)),{mode:'sea',level_m:20});
out({same:hash(page)===hash(worker)&&JSON.stringify(page.water)===JSON.stringify(worker.water),
 fresh:hash(page)===hash(fresh)&&JSON.stringify(page.water)===JSON.stringify(fresh.water),
 island:page.isWet([0,0]),sea:page.isWet([-950,-950]),bodies:page.water.length,rings:preview.rings.length,share:preview.share});
""")
    assert result['same'] and result['fresh']
    assert not result['island'] and result['sea'] and result['bodies'] == 1
    assert result['rings'] == 1 and .3 < result['share'] < .95


def test_a_bad_fill_is_refused_with_a_reason():
    result = run(WATER + """
const errors=[];
for(const e of [{op:'fill',mode:'tide',level_m:1},{op:'fill',mode:'sea'},{op:'fill',mode:'flood',level_m:3},
 {op:'fill',mode:'sea',level_m:2,kind:'river'},{op:'fill',mode:'sea',level_m:9000}]){
 try{edit.cleanTerrainEdit(e);errors.push(null);}catch(error){errors.push(error.message);}
}
const ok=edit.cleanTerrainEdit({op:'fill',mode:'flood',level_m:3,point:[1,2]});
out({errors,kind:ok.kind,sea:edit.cleanTerrainEdit({op:'fill',level_m:0}).kind});
""")
    assert all(result['errors']), result
    assert 'sea, lake, pond or salt flat' in result['errors'][3]
    assert result['kind'] == 'lake' and result['sea'] == 'sea'


def test_an_islands_keyhole_is_drawn_as_rings_of_its_own():
    result = run(FILL + """
// The bowl filled to 55 m: one sea round one island, its keyhole opened for the map, so
// its slit gets no shore of its own; the rings still cover the water's area.
const field=edit.applyTerrainEdits(base,[...bowl,{op:'fill',mode:'sea',level_m:55}]);
const area=r=>{let s=0;for(let i=0;i<r.length;i++){const a=r[i],b=r[(i+1)%r.length];s+=a[0]*b[1]-a[1]*b[0];}return s/2;};
const ring=field.water[0].polygon,parts=edit.openKeyholes(ring);
const plain=[[0,0],[10,0],[10,10],[0,10]];
out({parts:parts.length,signs:parts.map(p=>Math.sign(area(p))),sum:parts.reduce((s,p)=>s+area(p),0),whole:area(ring),
 plain:edit.openKeyholes(plain)[0]===plain,cached:edit.openKeyholes(ring)===parts});
""")
    assert result['parts'] == 2 and result['signs'][0] == -result['signs'][1]
    assert abs(result['sum'] - result['whole']) < 1
    assert result['plain'] and result['cached']


def test_a_painted_stroke_is_compact_and_independent_of_pointer_frequency():
    run(WATER + """
const slow=edit.groundStroke([0,0],30);
for(let i=0;i<1990;i++)slow.move([i,0]);
const quick=edit.groundStroke([0,0],30);
const line=slow.finish([1990,0]);
assert.deepEqual(line,quick.finish([1990,0]));
assert.equal(line.length,200);
const e={id:'t1',op:'stroke',brush:'raise',seed:42,line,radius:30,strength:.8,hardness:.3,coastLock:true};
assert.ok(JSON.stringify(e).length<4096);
assert.deepEqual(edit.editBounds(e),[-30,-30,2020,30]);
const f=terrain.flatField({extent:[-100,-100,2200,200],cellM:5});
const painted=edit.applyTerrainEdits(f,[e]);
assert.deepEqual(painted.height,edit.applyTerrainEdits(f,[{...e,line:[...line,...line.slice().reverse()]}]).height);
assert.ok(painted.heightAt([900,0])>0);
assert.equal(painted.heightAt([900,40]),0);
assert.equal(f.heightAt([900,0]),0);
out({});
""")


def test_town_brush_effects_and_coast_lock():
    run(WATER + """
const f=terrain.flatField({extent:[-200,-200,400,400],cellM:5,heightM:2});
const make=(brush,extra={})=>({op:'stroke',line:[[-90,0],[90,0]],brush,
 seed:71,radius:32,strength:.8,hardness:.5,coastLock:true,...extra});
const paint=(brush,field=f,extra={})=>edit.applyTerrainEdits(field,[make(brush,extra)]);
const height=field=>field.heightAt([0,0]);
assert.ok(height(paint('raise'))>2&&height(paint('lower'))<2);
const rough=paint('roughen');
const variance=g=>g.height.reduce((s,h)=>s+(h-20)**2,0);
assert.ok(variance(rough)>0&&variance(paint('smooth',rough))<variance(rough));
const bump=edit.applyTerrainEdits(f,[{op:'raise',centre:[0,0],amount_m:20,radius:40}]);
assert.ok(height(paint('flatten',bump))<height(bump));
assert.ok(paint('water').isWet([0,0]));
assert.ok(paint('river').isWet([0,0]));
const bridge=paint('land',paint('river'),{line:[[0,-45],[0,45]],radius:15});
assert.ok(!bridge.isWet([0,0])&&bridge.isWet([55,0]));
assert.ok(!paint('land',paint('water')).isWet([0,0]));
const coast=edit.applyTerrainEdits(f,[{op:'water',kind:'sea',polygon:[[0,-200],[200,-200],[200,200],[0,200]]}]);
assert.ok(paint('land',coast).isWet([60,0]));
assert.ok(!paint('land',coast,{coastLock:false}).isWet([60,0]));
assert.equal(paint('raise',coast).heightAt([60,0]),coast.heightAt([60,0]));
out({});
""")


def test_painted_cover_and_sea_materials_reach_the_shared_art_ops():
    run(WATER + """
const {paintGround}=await import('./web/cartovox-city-art-ground.js');
const {site}=await import('./web/cartovox-city-sites.js');
for(const [brush,sea] of [['forest','ice'],['marsh','lava'],['farm','ice']]){
 const base=terrain.flatField({extent:[-500,-500,1000,1000],cellM:5});
 const terrainEdits=site('coast',{extentM:1000,sea}).terrainEdits;
 const field=edit.applyTerrainEdits(base,terrainEdits);
 const draw=()=>paintGround(field,[],'plan','full',[-500,-500,500,500],
  {header:{intent:{terrainEdits},frame:{extent:[-500,-500,1000,1000]}}});
 const plain=draw();
 terrainEdits.push({op:'stroke',brush,radius:60,line:[[-100,-100],[100,-100]],hardness:.5,strength:1,seed:42});
 const art=draw();
 if(brush==='farm')assert.ok(art.some(op=>op.role==='furrows'&&op.source.segments.length));
 assert.ok(art.length>plain.length);
 assert.ok(art.some(op=>op.legend==='water'&&op.fill));
 assert.ok(art.some(op=>op.texture==='water.'+sea));
 assert.ok(art.some(op=>brush==='forest'?op.source?.points?.length:op.source?.segments?.length));
}
out({});
""")
