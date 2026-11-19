"""Exercise the shipped engine through the browser worker's actual message contract."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import pytest

ROOT=Path(__file__).resolve().parents[1]
VENDOR=ROOT/'web/vendor/settlemaker'
NODE=shutil.which('node')


def worker(code):
    if not NODE: pytest.skip('Node is required for the shipped worker contract')
    script="""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
globalThis.self={postMessage(value){this.response=value;}};
await import('./web/settlement-worker.js');
const recipe={version:1,engine:'auto',seed:42,settlement:{name:'Test village',population:250,port:false,citadel:false,walls:true,plaza:true,temple:true,shanty:false,capital:false,biome:'temperate',roadBearings:[0,180]}};
async function call(action,values={}){await self.onmessage({data:{id:1,action,...values}});return self.response;}
async function generate(value=recipe){const result=await call('generate',{recipe:value});assert.equal(result.error,undefined);return result;}
"""+code
    proc=subprocess.run([NODE,'--input-type=module','-e',script],cwd=ROOT,text=True,capture_output=True,timeout=90)
    assert proc.returncode==0,proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else None


# Strict polygon overlap for generated footprints. Corners strictly inside, or edges that
# properly cross, with a centimetre of tolerance: a party wall shared by two row houses,
# or a corner resting on a neighbour's outline, is contact and not overlap.
STRICT_OVERLAP="""
const EPS=.01,ring=f=>f.geometry.coordinates[0].slice(0,-1);
const cross=(o,a,b)=>(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]);
const gap=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const within=(p,poly)=>{let yes=false;for(let i=0,j=poly.length-1;i<poly.length;j=i++){const a=poly[i],b=poly[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])yes=!yes;}return yes&&poly.every((q,i)=>gap(p,q,poly[(i+1)%poly.length])>EPS);};
// Signed distance of c from the line ab, so the tolerance is a length on every edge.
const side=(a,b,c)=>cross(a,b,c)/(Math.hypot(b[0]-a[0],b[1]-a[1])||1);
const straddles=(u,v)=>u>EPS&&v<-EPS||u<-EPS&&v>EPS;
const crossing=(a,b,c,d)=>straddles(side(a,b,c),side(a,b,d))&&straddles(side(c,d,a),side(c,d,b));
const overlap=(A,B)=>A.some(p=>within(p,B))||B.some(p=>within(p,A))||A.some((p,i)=>B.some((q,j)=>crossing(p,A[(i+1)%A.length],q,B[(j+1)%B.length])));
"""


def test_native_engine_has_no_bundled_external_engine_or_artwork():
    assert not VENDOR.exists()
    for name in ['cartovox-settlement-art.js','cartovox-settlement-shape.js','cartovox-settlement-paths.js','cartovox-settlement.js','cartovox-settlement-io.js','settlement-worker.js']:
        source=(ROOT/'web'/name).read_text()
        assert 'SPDX-License-Identifier: MIT' in source
        assert 'vendor/settlemaker' not in source and 'GPL-3.0' not in source


def test_seeded_geometry_and_saved_recipe_roundtrip():
    value=worker("""
const a=await generate(),b=await generate();assert.equal(a.source.svg,b.source.svg);
assert.deepEqual(a.source.geojson.features,b.source.geojson.features);
assert.deepEqual(a.source.geojson.metadata.cartovox_generator.recipe,recipe);
console.log(JSON.stringify(a.source));
""")
    from world import settlement_source
    assert settlement_source.clean(value)==value


@pytest.mark.parametrize('population',[1,1000,2500,200000])
def test_supported_population_endpoints(population):
    source=worker(f"recipe.settlement.population={population};const r=await generate();assert.equal(r.diagnostics.kind,{json.dumps('village' if population<=1000 else 'settlement')});console.log(JSON.stringify(r.source));")
    from world import settlement_source
    assert settlement_source.clean(source)==source


def test_all_palettes_and_village_themes():
    worker("""
const catalog=(await call('catalog')).catalog;assert.equal(catalog.palettes.length,13);
recipe.engine='city';recipe.settlement.population=500;
for(const palette of catalog.palettes){recipe.palette=palette;const r=await generate();assert.equal(r.semantic.version,1);assert.ok(r.source.svg.includes('<svg'));}
delete recipe.palette;recipe.engine='auto';recipe.settlement.population=200;
for(const theme of ['temperate','desert','tundra','tropical','coastal']){recipe.villageTheme=theme;const r=await generate();assert.equal(r.diagnostics.kind,'village');}
""")


@pytest.mark.parametrize('skin',['technological','crystal','adobe','pavilion'])
def test_portable_skins_both_planners(skin):
    worker(f"""
recipe.skin={{format:'cartovox-settlement-skin',version:1,style:'{skin}'}};
for(const population of [150,2500]){{recipe.settlement.population=population;const r=await generate();assert.deepEqual(r.source.geojson.metadata.cartovox_generator.recipe.skin,recipe.skin);}}
""")


def test_water_roads_url_and_error_preserve_previous_tile():
    worker("""
recipe.settlement.roadBearings=[{bearing_deg:0,kind:'main',route_id:'r1',through:true},{bearing_deg:170,kind:'town',route_id:'r1',through:true}];
recipe.settlement.waterContext={version:1,status:'measured',coordinateSpace:'local-metres',surveyRadiusM:3000,geometryErrorM:0.5,bodies:[]};
const original=await generate();assert.ok(original.diagnostics.water);
const tile=await call('tile',{z:1,x:0,y:1});assert.ok(tile.svg.includes('<svg'));
const exported=await call('url-export',{recipe});assert.equal(exported.error,undefined);
const decoded=await call('url',{url:exported.url});assert.deepEqual(decoded.recipe.settlement,recipe.settlement);assert.equal(decoded.recipe.seed,42);
const bad=structuredClone(recipe);bad.settlement.population=2000;
assert.match((await call('generate',{recipe:bad})).error,/village-only/);
assert.equal((await call('tile',{z:1,x:0,y:1})).svg,tile.svg);
assert.match((await call('tile',{z:1,x:2,y:0})).error,/coordinates/);
delete recipe.settlement.waterContext;
recipe.settlement.rivers=[{centreline:[{x:-100,y:-500},{x:-100,y:500}],widthM:12,meander:false}];
const river=await generate();assert.notEqual(river.source.svg,original.source.svg);
recipe.settlement.coastlineGeometry=[[{x:150,y:-700},{x:800,y:-700},{x:800,y:700},{x:150,y:700}]];
await generate();
""")


def test_renderer_scales_and_padding_alignment():
    worker("""
recipe.village={pxPerMetre:2};const v=await generate();assert.match(v.source.svg,/data-px-per-metre="2"/);
delete recipe.village;recipe.engine='city';recipe.svg={padding:35,symbols:false};recipe.geojson={padding:35,generatedAt:'2026-09-12T00:00:00Z'};
await generate();recipe.geojson.padding=25;assert.match((await call('generate',{recipe})).error,/padding must match/);
recipe.engine='village';assert.match((await call('generate',{recipe})).error,/City SVG/);
""")


def test_city_scene_rendering_and_complete_tile_pyramid():
    worker("""
import {gunzipSync} from 'node:zlib';
recipe.engine='city';recipe.settlement.population=300;
const generated=await generate();
const rendered=await call('render-scene',{scene:generated.semantic,palette:'night'});
assert.equal(rendered.error,undefined);assert.ok(rendered.svg.includes('<svg'));assert.notEqual(rendered.svg,generated.source.svg);
const pack=await call('tile-pack',{z:1});assert.equal(pack.error,undefined);assert.equal(pack.count,5);
const tar=gunzipSync(Buffer.from(pack.archive));let offset=0,files=[];
while(tar[offset]){const name=tar.subarray(offset,offset+100).toString().split('\\0')[0];const length=parseInt(tar.subarray(offset+124,offset+136).toString().trim(),8);files.push(name);if(name==='manifest.json')assert.equal(JSON.parse(tar.subarray(offset+512,offset+512+length)).tiles.length,5);offset+=512+Math.ceil(length/512)*512;}
assert.deepEqual(files,['manifest.json','0/0/0.svg','1/0/0.svg','1/0/1.svg','1/1/0.svg','1/1/1.svg']);
assert.match((await call('tile-pack',{z:9})).error,/zoom/);
""")


def test_native_layouts_landmarks_and_artwork_are_functional():
    worker("""
recipe.engine='city';recipe.settlement.population=4000;
Object.assign(recipe.settlement,{port:true,oceanBearing:90,citadel:true,walls:true,capital:true,plaza:true,trade:true,shanty:true,temple:true});
const geometries=new Set();
for(const layout of ['grid','linear','green','crossroads','radial']){recipe.layout=layout;const r=await generate();geometries.add(r.source.svg);const kinds=new Set(r.source.geojson.features.map(f=>f.properties.kind));assert.ok(kinds.has('water'));assert.ok(kinds.has('house'));assert.ok(kinds.has('wall'));assert.ok(kinds.has('temple'));}
assert.equal(geometries.size,5);
// The classic planner keeps its own street-pattern vocabulary behind an explicit opt-in.
recipe.planner='classic';
for(const layout of ['organic','grid','radial','roadside']){recipe.layout=layout;const r=await generate();assert.ok(r.source.geojson.features.length>0);}
assert.match((await call('generate',{recipe:{...recipe,planner:'blocks',layout:'roadside'}})).error,/street pattern/);
delete recipe.planner;
recipe.layout='crossroads';delete recipe.settlement.oceanBearing;recipe.settlement.port=false;
const plain=await generate();
recipe.skin={format:'cartovox-settlement-skin',version:1,colors:{roof:'#ff00ff'},glyphs:{house:[{points:[[-20,-20],[20,-20],[20,20],[-20,20]],fill:'#de1234'}]}};
const custom=await generate();assert.ok(custom.source.svg.includes('#de1234'));assert.notEqual(custom.source.svg,plain.source.svg);
recipe.skin.glyphs.house[0].fill='url(https://example.com/x)';assert.match((await call('generate',{recipe})).error,/hex/);
""")


def test_city_perimeters_grow_from_seeded_districts_instead_of_regular_templates():
    worker("""
import {chooseSettlementShape,settlementBoundary} from './web/cartovox-settlement-shape.js';
const seeded=seed=>{let value=seed>>>0;return()=>{value=(Math.imul(value,1664525)+1013904223)>>>0;return value/4294967296;};};
const families=new Set();
for(let seed=1;seed<=80;seed++)families.add(chooseSettlementShape({shape:'auto',waterSystem:{surface:seed%3?'river':'none'},worldContext:{evidence:{regional_relief_m:seed%4?640:20}}},seed%5?'organic':'radial',seeded(Math.imul(seed,2654435761))));
assert.ok(families.size>=6,[...families]);assert.ok(!families.has('round'));assert.ok(!families.has('rectangular'));
const boundaries=[];
for(const [index,shape] of ['organic','clustered','elongated','waterside','hillside','twin'].entries()){
 const points=settlementBoundary(100,shape,seeded(90+index),{rotation:.4,worldContext:{evidence:{uphill_angle_rad:1.7}},waterSystem:{surface:'river',bearingDeg:35}}),radii=points.map(([x,y])=>Math.hypot(x,y));
 assert.equal(points.length,48);assert.ok(Math.max(...radii)/Math.min(...radii)>1.16,shape);boundaries.push(JSON.stringify(points));
}
assert.equal(new Set(boundaries).size,boundaries.length);
// The radial-blob boundary is the classic planner's model and is asserted as such.
recipe.planner='classic';
recipe.engine='city';recipe.settlement.population=2400;recipe.shape='auto';recipe.layout='organic';
const grown=await generate();assert.equal(grown.source.geojson.metadata.boundary_model,'district-growth-front');
const clearing=grown.semantic.features.find(f=>f.properties.role==='town-clearing');assert.ok(clearing.geometry.coordinates[0].length>=49);
for(const shape of ['organic','clustered','elongated','waterside','hillside','twin']){
 recipe.shape=shape;const result=await generate(),capacity=result.source.geojson.metadata.building_capacity;
 assert.equal(result.source.geojson.metadata.boundary_model,'district-growth-front',shape);
 assert.ok(capacity.placed/capacity.target>=.8,`${shape}: ${capacity.placed}/${capacity.target}`);
}
recipe.shape='rectangular';const planned=await generate();assert.equal(planned.source.geojson.metadata.boundary_model,'planned-perimeter');
""")


def test_block_planner_outline_emerges_and_every_building_faces_a_street():
    worker("""
// The default planner builds the street graph first, so the outline is whatever the
// blocks add up to. Nothing chooses a silhouette in advance.
recipe.engine='city';recipe.settlement.population=2400;delete recipe.shape;delete recipe.layout;
const town=await generate();
const meta=town.source.geojson.metadata;
assert.equal(meta.boundary_model,'emergent-block-hull');
assert.ok(meta.town,'the block planner reports its structure');
assert.ok(meta.town.blocks>8,'expected real blocks, got '+meta.town.blocks);
// Every lot must face a street. A building addressing nothing is the failure this
// whole design exists to prevent.
assert.ok(meta.town.frontage_share>=.85,'frontage share '+meta.town.frontage_share);
// Housing must match the population it claims to hold.
assert.ok(meta.town.buildings>=meta.town.target*.8,`${meta.town.buildings}/${meta.town.target}`);

// Different seeds must differ structurally, not just in jitter: on open ground, where no
// world road fixes the plan (two opposed roads make a street town on every seed).
const outlines=new Set(),archetypes=new Set(),blockCounts=new Set();
for(const seed of [1,2,3,4,5,6,7,8]){
 const r=await generate({...recipe,seed,settlement:{...recipe.settlement,roadBearings:[]}});
 const clearing=r.semantic.features.find(f=>f.properties.role==='town-clearing');
 outlines.add(JSON.stringify(clearing.geometry.coordinates[0]));
 archetypes.add(r.source.geojson.metadata.town.archetype);
 blockCounts.add(r.source.geojson.metadata.town.blocks);
}
assert.equal(outlines.size,8,'every seed must produce its own outline');
assert.ok(blockCounts.size>=5,'block counts should spread across seeds');

// The outline is not a fixed-vertex radial sample any more.
const vertexCounts=new Set();
for(const seed of [11,12,13,14]){
 const r=await generate({...recipe,seed});
 vertexCounts.add(r.semantic.features.find(f=>f.properties.role==='town-clearing').geometry.coordinates[0].length);
}
assert.ok(vertexCounts.size>1,'a fixed vertex count means the outline is still a template');

// Asking for an archetype by name must actually change the plan.
const byName=new Map();
for(const layout of ['linear','green','crossroads','radial','organic','harbour','hilltop']){
 const r=await generate({...recipe,layout,seed:9});
 byName.set(layout,r.source.geojson.metadata.town);
 assert.equal(r.source.geojson.metadata.town.archetype,layout);
}
assert.ok(new Set([...byName.values()].map(t=>t.blocks)).size>=5,'archetypes must differ structurally');
""")


def test_every_lot_in_a_town_has_its_own_id():
    """A lot's id seeds its building's draws, so lots sharing an id share a building."""
    worker("""
const {planTown}=await import('./web/cartovox-settlement-town.js');
const {validateRecipe}=await import('./web/cartovox-settlement.js');
const {qid}=await import('./web/cartovox-settlement-rng.js');
const {centroid}=await import('./web/cartovox-settlement-geom.js');
// A block's id is keyed on its centroid, so a lot that fills its block sits on the
// same key. Those lots are the ones a careless combination of the two ids loses.
let whole=0;const clashes=[];
for(const seed of [1,42,777])for(const layout of ['linear','green','crossroads','radial','organic','harbour','hilltop','twin'])for(const population of [150,900,4000]){
 const town=planTown(validateRecipe({...recipe,seed,layout,settlement:{...recipe.settlement,population}}),{water:[]});
 const ids=new Set();let repeats=0;
 for(const lot of town.lots){
  if(ids.has(lot.id))repeats++;
  ids.add(lot.id);
  const c=centroid(lot.ring);if(qid(c[0],c[1])===lot.block)whole++;
 }
 if(repeats)clashes.push(`seed ${seed} ${layout} ${population}: ${repeats} of ${town.lots.length} lots repeat an id`);
}
// Town blocks are built round every street now, so a lot filling its block is rarer
// (small blocks, greens and tofts); the spread still has to include a good number.
assert.ok(whole>=20,'the spread must include lots that fill their block, got '+whole);
assert.deepEqual(clashes,[]);
""")


def test_native_buildings_avoid_water_and_keep_stable_geometry_on_view_changes():
    worker("""
recipe.settlement.population=500;recipe.settlement.coastlineGeometry=[[{x:30,y:-2000},{x:2000,y:-2000},{x:2000,y:2000},{x:30,y:2000}]];
const r=await generate();
for(const f of r.source.geojson.features.filter(f=>['house','temple','market','citadel','hall'].includes(f.properties.kind)))assert.ok(f.geometry.coordinates[0].every(([x,y])=>x<=30));
const all=r.source.geojson.features;const ids=all.map(f=>f.id);assert.equal(new Set(ids).size,ids.length);
const after=await call('render-scene',{scene:r.semantic,palette:'night'});assert.equal(after.error,undefined);assert.deepEqual(r.source.geojson.features,all);
recipe.settlement.waterContext={version:1,status:'measured',coordinateSpace:'local-metres',geometryErrorM:1,surveyRadiusM:10,bodies:[]};
assert.match((await call('generate',{recipe})).error,/cover/);
""")


def test_houses_give_way_to_landmarks_and_water_sources():
    worker(STRICT_OVERLAP+"""
// Landmarks and water sources are sited before any lot is built on, so a house may
// never stand on one. The default recipe at seed 42 is the crossroads village in which
// three cottages were drawn across the landmark temple.
const wells={version:1,basis:'authored',surface:'none',bearingDeg:0,riverWidthM:8,riverRegime:'unknown',lakeRegime:'unknown',pondCount:0,pondKind:'pond',springCount:2,wellCount:3,cisternCount:2,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[]};
const town={name:'Test town',population:3000,plaza:true,temple:true,trade:true,citadel:true,capital:true,shanty:true,walls:true,biome:'temperate',roadBearings:[0,120,240]};
const cases=[];
for(const layout of ['crossroads','linear','green','radial','organic','harbour','hilltop','twin']){
 for(const seed of [3,42,1234])cases.push({...recipe,seed,layout,...(seed===3?{waterSystem:wells}:{})});
 for(const seed of [7,99])cases.push({...recipe,seed,layout,settlement:town,...(seed===7?{waterSystem:wells}:{})});
}
let landmarks=0,sources=0;const faults=[];
for(const value of cases){
 const features=(await generate(value)).source.geojson.features;
 const homes=features.filter(f=>['house','shanty'].includes(f.properties.kind));
 const marks=features.filter(f=>f.properties.landmark&&['temple','market','hall','citadel'].includes(f.properties.kind));
 const water=features.filter(f=>['well','spring','cistern'].includes(f.properties.kind));
 landmarks+=marks.length;sources+=water.length;
 assert.ok(homes.length>40,`${value.layout} ${value.seed}: only ${homes.length} homes`);
 for(const home of homes)for(const site of [...marks,...water])if(overlap(ring(home),ring(site)))faults.push(`${value.settlement.name} ${value.layout} seed ${value.seed}: ${home.properties.kind} ${home.id} on ${site.properties.kind} ${site.id}`);
}
assert.ok(landmarks>=cases.length&&sources>=10,`too few sites to test: ${landmarks} landmarks, ${sources} water sources`);
assert.deepEqual(faults,[],faults.length+' homes stand on a landmark or water source:\\n'+faults.slice(0,20).join('\\n'));
""")


def test_planned_buildings_never_overlap_each_other():
    worker(STRICT_OVERLAP+"""
// Every planned building stands on its own lot, lots tile their block, and blocks are
// the faces of a planar street graph, so no two of them may overlap. The first three
// recipes are the reported cases. The next two came apart into a street fragment lying
// inside a face of the rest of the town. The rest spread the check over plans and sizes.
const settlement={name:'Test plan',plaza:true,temple:true,biome:'temperate',roadBearings:[20,200,110]};
const cases=[[99991,'organic',250],[42,'crossroads',900],[7,'organic',900],[5,'green',12000],
 [7,'organic',3000,{trade:true,citadel:true,capital:true,shanty:true,walls:true,roadBearings:[0,120,240]}],[4,'linear',900,{trade:true}]];
for(const layout of ['crossroads','linear','green','radial','organic','harbour','hilltop','twin'])for(const seed of [7,99991])for(const population of [250,3000])cases.push([seed,layout,population]);
const faults=[];let checked=0;
for(const [seed,layout,population,extra] of cases){
 const features=(await generate({version:1,engine:'auto',seed,layout,settlement:{...settlement,population,...extra}})).source.geojson.features;
 const planned=features.filter(f=>f.properties.ward),rings=planned.map(ring),cells=new Map();
 checked+=planned.length;
 rings.forEach((r,i)=>{const xs=r.map(p=>p[0]),ys=r.map(p=>p[1]);for(let x=Math.floor(Math.min(...xs)/16);x<=Math.floor(Math.max(...xs)/16);x++)for(let y=Math.floor(Math.min(...ys)/16);y<=Math.floor(Math.max(...ys)/16);y++){const k=x+','+y;if(!cells.has(k))cells.set(k,[]);cells.get(k).push(i);}});
 const seen=new Set();
 for(const list of cells.values())for(let a=0;a<list.length;a++)for(let b=a+1;b<list.length;b++){
  const i=Math.min(list[a],list[b]),j=Math.max(list[a],list[b]),key=i+':'+j;
  if(seen.has(key))continue;seen.add(key);
  if(overlap(rings[i],rings[j]))faults.push(`${layout} seed ${seed} population ${population}: ${planned[i].properties.ward} ${planned[i].id} overlaps ${planned[j].properties.ward} ${planned[j].id}`);
 }
}
assert.ok(checked>5000,'too few planned buildings to test: '+checked);
assert.deepEqual(faults,[],faults.length+' planned buildings overlap:\\n'+faults.slice(0,20).join('\\n'));
""")


def test_every_block_edge_is_tagged_with_the_street_it_runs_along():
    worker("""
// A block's edges carry the street they front, and lots, frontage alignment, setbacks
// and ward access all read that tag. Each edge is offset from exactly one street, so the
// street it is tagged with must run parallel to it.
import {planTown} from './web/cartovox-settlement-town.js';
const dir=(a,b)=>{const l=Math.hypot(b[0]-a[0],b[1]-a[1])||1;return [(b[0]-a[0])/l,(b[1]-a[1])/l];};
const faults=[];let checked=0,blocks=0;
for(const layout of ['crossroads','organic','radial','green','linear','hilltop'])for(const seed of [1,7,42])for(const population of [250,3000]){
 const recipe={version:1,engine:'auto',seed,layout,settlement:{name:'Test plan',population,plaza:true,temple:true,biome:'temperate',roadBearings:[20,200,110]}};
 const town=planTown(recipe,{axis:.1,water:[],archetype:layout});
 for(const block of town.blocks){
  blocks++;
  const face=block.face.ring,half=block.face.half;
  assert.equal(block.streets.length,block.ring.length);
  block.ring.forEach((p,i)=>{
   // A market town's market place fronts its row of houses across no street at all.
   if(block.streets[i].role==='market')return;
   const q=block.ring[(i+1)%block.ring.length],k=half.findIndex(h=>(h>>>1)===block.streets[i].edge);
   checked++;
   const along=k<0?-1:(([u,v],[x,y])=>u*x+v*y)(dir(p,q),dir(face[k],face[(k+1)%face.length]));
   if(along<.999)faults.push(`${layout} seed ${seed} population ${population}: block ${block.id} edge ${i} tagged with street ${block.streets[i].edge}, alignment ${along.toFixed(3)}`);
  });
 }
}
// Blocks are larger (built round, with backland inside), so the sweep has fewer of them.
assert.ok(blocks>600,'too few blocks to test: '+blocks);
assert.deepEqual(faults,[],faults.length+' of '+checked+' block edges carry the wrong street:\\n'+faults.slice(0,15).join('\\n'));
""")


def test_native_url_retains_custom_skin_and_rejects_other_formats():
    worker("""
recipe.engine='city';recipe.layout='radial';recipe.skin={format:'cartovox-settlement-skin',version:1,style:'crystal',colors:{water:'#123abc'}};
const saved=await call('url-export',{recipe,base:'http://localhost:51921/settlement-import.html'});
assert.ok(saved.url.includes('#cartovox='));assert.ok(!saved.url.includes('?'));
assert.deepEqual((await call('url',{url:saved.url})).recipe,recipe);
assert.match((await call('url',{url:'http://localhost/?i=not-native'})).error,/CartoVox recipe link/);
recipe.skin={version:1,name:'External artwork'};assert.match((await call('generate',{recipe})).error,/CartoVox settlement skin/);
""")


def test_detailed_artwork_references_resolve_and_rerender():
    source=worker("""
import {ASSETS,CASTLE_ASSETS} from './web/cartovox-settlement-art.js';
import {renderScene} from './web/cartovox-settlement.js';
assert.equal(ASSETS.length,63);assert.equal(new Set(ASSETS.map(a=>a.id)).size,63);
const r=await generate();const svg=r.source.svg;
const ids=new Set([...svg.matchAll(/<symbol id="([^"]+)"/g)].map(m=>m[1]));
const uses=[...svg.matchAll(/<use href="#([^"]+)"/g)];assert.ok(uses.length>100);
for(const match of uses)assert.ok(ids.has(match[1]),match[1]);
for(const asset of ASSETS)assert.equal(svg.includes('id="cartovox-art-'+asset.id+'-0"'),!CASTLE_ASSETS.has(asset.id),asset.id);
assert.equal(renderScene(r.semantic),svg);
assert.ok(svg.includes('data-asset="market"'));assert.ok(svg.includes('data-asset="well"'));
console.log(JSON.stringify(r.source));
""")
    from world import settlement_source
    assert settlement_source.clean(source)==source


def test_landscape_selects_trees_and_complete_scenery_stays_dry():
    worker("""
for(const [biome,allowed] of Object.entries({temperate:['oak','birch','pine','willow','poplar'],desert:['acacia','palm','deadtree'],tundra:['pine','birch','cypress'],tropical:['palm','oak','willow'],coastal:['pine','palm','oak','poplar']})){
 recipe.settlement.biome=biome;
 recipe.settlement.coastlineGeometry=[[[30,-10000],[10000,-10000],[10000,10000],[30,10000]]];
 const a=await generate(),b=await generate();assert.deepEqual(a.source.geojson.features,b.source.geojson.features);
 const features=a.source.geojson.features,trees=features.filter(f=>f.properties.kind==='tree');assert.ok(trees.length>5);
 for(const tree of trees)assert.ok(allowed.includes(tree.properties.asset));
 const scenery=features.filter(f=>['tree','field','well','cart','barrels','crates','bench','haystack','rock','garden','shrub'].includes(f.properties.kind));
 for(const f of scenery)assert.ok((f.geometry.type==='Polygon'?f.geometry.coordinates[0]:f.geometry.coordinates).every(([x])=>x<=30));
 const kinds=new Set(scenery.map(f=>f.properties.kind));for(const kind of ['well','cart','garden','tree','field'])assert.ok(kinds.has(kind));
}
""")


def test_complete_water_system_is_visible_typed_deterministic_and_keeps_buildings_dry():
    worker("""
recipe.settlement.population=2400;recipe.waterSystem={version:1,basis:'world-evidence',surface:'river',bearingDeg:35,riverWidthM:18,riverRegime:'perennial',lakeRegime:'none',pondCount:3,pondKind:'reservoir',springCount:2,wellCount:3,cisternCount:2,showAquifer:true,aquiferId:'aq_0004',aquiferName:'Grey Basin',groundwaterDepthM:17,groundwaterYieldM3Day:90,renewable:false,dailyLitresPerPerson:95,notes:['Fixture evidence.']};
const a=await generate(),b=await generate();assert.deepEqual(a.semantic.features,b.semantic.features);
const features=a.semantic.features,kinds=new Set(features.map(f=>f.properties.kind)),waterKinds=new Set(features.filter(f=>f.properties.kind==='water').map(f=>f.properties.water_kind));
for(const kind of ['aquifer','spring','well','cistern'])assert.ok(kinds.has(kind),kind);
for(const kind of ['river','reservoir'])assert.ok(waterKinds.has(kind),kind);
const report=a.source.geojson.metadata.water;assert.equal(report.features.river,1);assert.equal(report.features.reservoir,3);assert.equal(report.features.spring,2);assert.equal(report.features.well,3);assert.equal(report.features.cistern,2);assert.equal(report.groundwater.name,'Grey Basin');assert.equal(report.groundwater.renewable,false);assert.equal(report.daily_demand_m3,228);assert.equal(report.estimated_groundwater_capacity_m3_day,270);
assert.ok(a.source.svg.includes('cartovox-aquifer-pattern'));assert.ok(a.source.svg.includes('data-water-kind="river"'));assert.ok(a.source.svg.includes('data-asset="spring"'));assert.ok(a.source.svg.includes('data-asset="cistern"'));
const inside=(p,poly)=>{let yes=false;for(let i=0,j=poly.length-1;i<poly.length;j=i++){const x=poly[i],y=poly[j];if((x[1]>p[1])!==(y[1]>p[1])&&p[0]<(y[0]-x[0])*(p[1]-x[1])/(y[1]-x[1])+x[0])yes=!yes;}return yes;};
const wet=features.filter(f=>f.properties.kind==='water').map(f=>f.geometry.coordinates[0]);for(const house of features.filter(f=>['house','temple','market','citadel','hall'].includes(f.properties.kind)))for(const point of house.geometry.coordinates[0])assert.ok(!wet.some(poly=>inside(point,poly)));
""")


def test_roads_stop_visually_at_water_and_only_planned_crossings_get_bridges():
    worker("""
import {partitionPathByPolygons,pathLength,selectBridgeCrossings} from './web/cartovox-settlement-paths.js';
const river=[[[-10,-100],[10,-100],[10,100],[-10,100]]],path=[[-80,0],[80,0]],parts=partitionPathByPolygons(path,river);
assert.equal(parts.sections.length,3);assert.equal(parts.dry.length,2);assert.equal(parts.wet.length,1);assert.ok(Math.abs(pathLength(parts.wet[0])-20)<.001);
const candidates=selectBridgeCrossings([
 {id:'main',class:'main',width:10,points:[[-80,0],[80,0]]},
 {id:'nearby',class:'local',width:6,points:[[-80,18],[80,18]]},
 {id:'town',class:'town',width:6,points:[[-80,82],[80,82]]},
 {id:'ends-in-water',class:'main',width:10,points:[[-80,40],[0,40]]}
],river,{limit:2,minSeparation:40});
assert.deepEqual(candidates.map(item=>item.road.id),['main','town']);
recipe.engine='city';recipe.settlement.population=12000;recipe.settlement.walls=true;
recipe.waterSystem={version:1,basis:'world-evidence',surface:'river',bearingDeg:180,riverWidthM:180,riverRegime:'perennial',lakeRegime:'none',pondCount:2,pondKind:'pond',springCount:1,wellCount:2,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[]};
const result=await generate(),features=result.semantic.features,roads=features.filter(f=>f.properties.kind==='road'),bridges=features.filter(f=>f.properties.kind==='bridge'),riverFeature=features.find(f=>f.properties.kind==='water'&&f.properties.water_kind==='river'),walls=features.filter(f=>f.properties.kind==='wall');
assert.ok(bridges.length>=1&&bridges.length<=4,bridges.length);
assert.ok(bridges.every(bridge=>bridge.properties.role==='planned-river-crossing'&&roads.some(road=>road.id===bridge.properties.source_road)));
const inside=(p,poly)=>{let yes=false;for(let i=0,j=poly.length-1;i<poly.length;j=i++){const x=poly[i],y=poly[j];if((x[1]>p[1])!==(y[1]>p[1])&&p[0]<(y[0]-x[0])*(p[1]-x[1])/(y[1]-x[1])+x[0])yes=!yes;}return yes;};
for(const wall of walls)for(let i=1;i<wall.geometry.coordinates.length;i++){const a=wall.geometry.coordinates[i-1],b=wall.geometry.coordinates[i],mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];assert.ok(!inside(mid,riverFeature.geometry.coordinates[0]));}
const svg=result.source.svg,roadMark='data-map-feature="'+roads[0].id+'"',waterMark='data-map-feature="'+riverFeature.id+'"',bridgeMark='data-map-feature="'+bridges[0].id+'"';
assert.ok(svg.indexOf(roadMark)<svg.indexOf(waterMark));assert.ok(svg.indexOf(waterMark)<svg.indexOf(bridgeMark));
""")


def test_water_validation_missing_supply_warning_and_edit_report():
    worker("""
recipe.waterSystem={version:1,basis:'authored',surface:'none',bearingDeg:0,riverWidthM:8,riverRegime:'unknown',lakeRegime:'unknown',pondCount:0,pondKind:'pond',springCount:0,wellCount:0,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[]};
const empty=await generate();assert.equal(empty.source.geojson.metadata.water.status,'no-visible-source');assert.ok(empty.source.geojson.metadata.diagnostics.some(note=>note.includes('No visible water source')));
recipe.waterSystem.pondCount=1;recipe.waterSystem.wellCount=2;recipe.waterSystem.groundwaterYieldM3Day=12;const supplied=await generate();assert.equal(supplied.source.geojson.metadata.water.features.pond,1);assert.equal(supplied.source.geojson.metadata.water.features.well,2);
const scene=structuredClone(supplied.semantic);scene.features=scene.features.filter(f=>!['water','well'].includes(f.properties.kind));const edited=await call('edit-scene',{scene,metadata:supplied.source.geojson.metadata});assert.equal(edited.source.geojson.metadata.water.status,'no-visible-source');assert.equal(edited.source.geojson.metadata.water.features.pond,0);assert.equal(edited.source.geojson.metadata.water.features.well,0);
for(const change of [{pondCount:21},{springCount:1.5},{surface:'marsh'},{groundwaterDepthM:-1},{notes:['x'.repeat(501)]}]){const bad=structuredClone(recipe);Object.assign(bad.waterSystem,change);assert.ok((await call('generate',{recipe:bad})).error);}
""")


def test_detail_modes_and_custom_glyphs_keep_precedence():
    worker("""
recipe.engine='city';recipe.settlement.population=2500;
const detailed=await generate();assert.ok(detailed.source.svg.includes('<use'));
recipe.assetSet='schematic';const simple=await generate();assert.ok(!simple.source.svg.includes('<use'));assert.ok(!simple.source.svg.includes('<symbol'));
assert.deepEqual(simple.source.geojson.features,detailed.source.geojson.features);
recipe.assetSet='refined';const bold=await generate();assert.notEqual(bold.source.svg,detailed.source.svg);assert.deepEqual(bold.source.geojson.features,detailed.source.geojson.features);
recipe.skin={format:'cartovox-settlement-skin',version:1,glyphs:{house:[{points:[[-20,-20],[20,-20],[20,20],[-20,20]],fill:'#12de34'}],tree:[{points:[[-20,-20],[20,-20],[0,20]],fill:'#45de67'}]}};
const custom=await generate();assert.ok(custom.source.svg.includes('#12de34'));assert.ok(custom.source.svg.includes('#45de67'));
assert.ok(!custom.source.svg.includes('data-asset="oak"'));assert.ok(!custom.source.svg.includes('data-asset="cottage"'));
""")


def test_orchard_canopies_remain_round_in_long_rotated_plots():
    worker(r"""
import {fieldArtwork} from './web/cartovox-settlement-art.js';
const p={paper:'#eee5ce',land:'#baca9d',water:'#89b5bd',road:'#d1b88c',roof:'#83654c',ink:'#544b3b'};
for(const angle of [0,.4,1.2]){
 const poly=[[-70,-15],[70,-15],[70,15],[-70,15]].map(([x,y])=>[x*Math.cos(angle)-y*Math.sin(angle),x*Math.sin(angle)+y*Math.cos(angle)]);
 const svg=fieldArtwork(poly,{angle,asset:'orchard',detailSeed:42},p);
 assert.ok(svg.includes('data-orchard-tree'));
 for(const match of svg.matchAll(/matrix\(([^)]+)\)/g)){
  const [a,b,c,d]=match[1].split(' ').map(Number);
  assert.ok(Math.abs(Math.hypot(a,b)-Math.hypot(c,d))<.00001);
  assert.ok(Math.abs(a*c+b*d)<.00001);
 }
 assert.equal(svg,fieldArtwork(poly,{angle,asset:'orchard',detailSeed:42},p));
}
""")


def test_irregular_farms_and_gates_follow_actual_approaches():
    worker("""
for(const seed of [1,42,918,12209]){
 recipe.seed=seed;recipe.settlement.population=400;
 const r=await generate(),features=r.source.geojson.features;
 const fields=features.filter(f=>f.properties.kind==='field');assert.ok(fields.length>=3);
 const anchored=features.filter(f=>f.properties.near);assert.ok(anchored.length>10);
 for(const f of anchored)assert.ok(features.some(parent=>parent.id===f.properties.near));
 // Strips and closes have six corners; enclosures further out seven (their hedges
 // wander); a town's garden blocks take their block's own shape.
 assert.ok(fields.filter(f=>f.properties.farm_id).every(f=>[7,8].includes(f.geometry.coordinates[0].length)));
 const roads=features.filter(f=>f.properties.kind==='road');
 for(const gate of features.filter(f=>f.properties.kind==='gate')){const poly=gate.geometry.coordinates[0].slice(0,-1),p=[0,1].map(i=>poly.reduce((n,q)=>n+q[i],0)/poly.length);assert.ok(roads.some(road=>road.geometry.coordinates.some((b,i,pts)=>{if(!i)return false;const a=pts[i-1],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)<.05;})));}
 assert.ok(r.source.svg.includes('data-ground-washes'));
 assert.ok(r.source.svg.includes('data-field-style'));
 assert.ok(!r.source.svg.includes('data-asset="orchard"'));
 assert.ok(!r.source.svg.split('</defs>')[1].includes('<circle cx="0" cy="0" r='));
}
""")


def test_farm_groups_have_connected_lanes_boundaries_and_working_buildings():
    worker("""
for(const seed of [7,42,918,4421]){
 recipe.seed=seed;recipe.layout='organic';recipe.settlement.population=400;const r=await generate(),features=r.semantic.features,byId=new Map(features.map(f=>[f.id,f])),farm=r.source.geojson.metadata.farming;
 assert.ok(farm.groups.length>=2);assert.ok(farm.plots>=6);assert.ok(farm.buildings>0);
 for(const group of farm.groups){const access=byId.get(group.access),parent=byId.get(access.properties.source_road),p=access.geometry.coordinates[0];assert.equal(parent.properties.kind,'road');assert.equal(access.properties.class,'farm-access');
 assert.ok(parent.geometry.coordinates.some((b,i,pts)=>{if(!i)return false;const a=pts[i-1],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)<.002;}));
 for(const id of group.plots){const field=byId.get(id);assert.equal(field.properties.access_road,access.id);assert.ok(features.some(f=>f.properties.role==='field-boundary'&&f.properties.near===id));}}
}
""")


def test_population_land_budget_scales_by_area_and_exposes_supply_gap():
    worker("""
import {polygonArea} from './web/cartovox-settlement-land.js';
const small=await generate();recipe.settlement.population=12000;const large=await generate();
const a=small.source.geojson.metadata.agriculture,b=large.source.geojson.metadata.agriculture;
assert.ok(Math.abs(b.required_hectares/a.required_hectares-48)<1e-10);
// Fields radiate from the town along its roads rather than blanketing the sheet, so a
// city drawn with the same two roads as the village draws several times its fields. The
// village on two opposed roads is a street village, farmed down its length; its cottages
// stand in gardens and its crofts run a field deep (Delta V16), so it is spread wider and
// draws more than half the city's fields, where a crossroads hamlet drew a seventh.
// (Its streets no longer lose their short last legs where they cross, and the plan that
// came of that drew about 1.33 times the village's fields, in 99 plots; since its
// three-cornered blocks are built round all their streets (Delta V16) it is a little
// more compact and draws about 1.18 times, in 98.)
assert.ok(b.drawn_hectares>a.drawn_hectares*1.12,`${a.drawn_hectares} -> ${b.drawn_hectares}`);assert.ok(b.plots>90);
// Both are belt-limited now, so neither draws its whole catchment.
assert.ok(a.drawn_hectares<a.required_hectares&&b.drawn_hectares<b.required_hectares);
const area=large.semantic.features.filter(f=>f.properties.kind==='field').reduce((n,f)=>n+polygonArea(f.geometry.coordinates[0])/10000,0);
assert.equal(b.drawn_hectares,area);assert.equal(b.regional_supply_people,Math.max(0,12000-b.estimated_supported_people));
// A city built round its blocks is denser than it was, and the street village strung
// along its road, its cottages in their gardens and its crofts a field deep, is wider
// than a crossroads hamlet, so the city's sheet is under twice the village's across.
assert.ok(large.semantic.bounds.width>small.semantic.bounds.width*1.6);
recipe.agriculture={hectaresPerPerson:.6,localShare:0};const imported=await generate();
assert.equal(imported.source.geojson.metadata.agriculture.plots,0);assert.equal(imported.source.geojson.metadata.agriculture.regional_supply_people,12000);
// The sheet is sized from the settlement, never from the annual land budget.
// Importing every calorie leaves the map the same size and simply draws no fields.
assert.equal(imported.semantic.bounds.width,large.semantic.bounds.width);
// Only countryside depth widens the sheet, and it draws more of the same catchment.
recipe.agriculture={hectaresPerPerson:.6,localShare:1,countrysideDepth:2.5};const deep=await generate();
assert.ok(deep.semantic.bounds.width>large.semantic.bounds.width);
assert.ok(deep.source.geojson.metadata.agriculture.drawn_hectares>b.drawn_hectares);
assert.equal(deep.source.geojson.metadata.agriculture.required_hectares,b.required_hectares);
// The undrawn remainder is reported rather than silently dropped.
assert.ok(b.beyond_sheet_hectares>0);assert.ok(b.drawn_fraction_of_catchment<1);
assert.ok(Math.abs(b.beyond_sheet_hectares+b.drawn_hectares-b.required_hectares)<1e-6);
""")


def test_land_suitability_changes_area_demand_and_season_preserves_annual_budget():
    worker("""
recipe.worldContext={version:1,season:'annual',design:{forest_fraction:.9,farm_fraction:.2,orientation_rad:0,season_temperature_c:15}};
const poor=await generate();recipe.worldContext.design.farm_fraction=.9;const rich=await generate();
assert.ok(poor.source.geojson.metadata.agriculture.required_hectares>rich.source.geojson.metadata.agriculture.required_hectares);
recipe.worldContext.season='midwinter';recipe.worldContext.design.season_temperature_c=-10;const winter=await generate();
assert.equal(winter.source.geojson.metadata.agriculture.required_hectares,rich.source.geojson.metadata.agriculture.required_hectares);
assert.ok(winter.semantic.features.filter(f=>f.properties.kind==='field').every(f=>f.properties.fallow));
assert.notEqual(winter.source.svg,rich.source.svg);
for(const agriculture of [{hectaresPerPerson:0},{localShare:2},{invented:1}]){recipe.agriculture=agriculture;assert.ok((await call('generate',{recipe})).error);}
""")


def test_connected_cover_is_editable_and_supply_recomputes_after_field_edits():
    source=worker("""
const a=await generate(),scene=structuredClone(a.semantic),field=scene.features.find(f=>f.properties.kind==='field'),forest=scene.features.find(f=>f.properties.kind==='woodland');
assert.ok(forest);assert.ok(a.source.svg.includes('patternUnits="userSpaceOnUse"'));
assert.ok(scene.features.some(f=>f.properties.role==='town-clearing'));
field.properties.hidden=true;forest.properties.colors={land:'#167834'};
const edited=await call('edit-scene',{scene,metadata:a.source.geojson.metadata});assert.equal(edited.error,undefined);
assert.ok(edited.source.geojson.metadata.agriculture.drawn_hectares<a.source.geojson.metadata.agriculture.drawn_hectares);
assert.equal(edited.source.geojson.metadata.agriculture.plots,a.source.geojson.metadata.agriculture.plots-1);
assert.ok(edited.source.svg.includes('cartovox-cover-'));
console.log(JSON.stringify(edited.source));
""")
    from world.settlement_source import clean
    assert clean(source)==source


def test_pinning_the_plan_radius_reproduces_a_town_and_a_district_stays_local():
    """Redrawing one quarter must not move the rest of the settlement."""
    worker("""
recipe.engine='city';recipe.settlement.population=1600;delete recipe.layout;delete recipe.shape;
const plain=await generate();
const radius=plain.source.geojson.metadata.town.plan_radius_m;
assert.ok(Number.isFinite(radius),'the plan radius must be reported so it can be pinned');

// Pinning alone must reproduce the town exactly. The street graph is a continuous
// function of this number, so a rounded radius would reshuffle everything.
recipe.townPlan={radius};
const pinned=await generate();
assert.equal(pinned.source.svg,plain.source.svg,'a pinned radius must reproduce the map');

// A drawn quarter changes its own blocks and leaves the street network alone.
// Sixty metres square: towns are built round their blocks now and are denser for it,
// so the old 120 m square took in a third of this town rather than one quarter of it.
// It is drawn round the first town house: a market town's own market place now stands in
// its middle, so a market drawn on the middle changed nothing. (Not a smith's: a trade's
// yard takes only the end of a big block, so a square round its forge may reach neither
// the block's middle nor half of it.)
const home=plain.semantic.features.find(f=>f.properties.kind==='house'&&f.properties.roof&&['townhouse','residential','slum'].includes(f.properties.ward)).geometry.coordinates[0];
const [hx,hy]=[home.reduce((s,p)=>s+p[0],0)/home.length,home.reduce((s,p)=>s+p[1],0)/home.length];
recipe.townPlan={radius,districts:[{ward:'market',ring:[[hx-30,hy-30],[hx+30,hy-30],[hx+30,hy+30],[hx-30,hy+30]]}]};
const drawn=await generate();
const streets=o=>o.semantic.features.filter(f=>f.properties.kind==='road'&&!String(f.properties.class||'').startsWith('farm'))
 .map(f=>JSON.stringify(f.geometry.coordinates)).sort();
assert.deepEqual(streets(drawn),streets(plain),'redrawing a quarter must not move a single street');

const built=o=>new Set(o.semantic.features.filter(f=>['house','shanty'].includes(f.properties.kind)&&f.properties.roof)
 .map(f=>JSON.stringify(f.geometry.coordinates)));
const before=built(plain),after=built(drawn);
let kept=0;for(const k of before)if(after.has(k))kept++;
assert.ok(kept/before.size>.85,`only ${(kept/before.size*100).toFixed(0)}% of buildings survived a district redraw`);
assert.ok(kept<before.size,'the drawn quarter itself must actually change');

// The quarter really became a market place.
assert.ok(drawn.source.geojson.metadata.town.wards.market>=2);
""")


def test_overlapping_hand_edited_fields_count_their_shared_ground_once():
    worker("""
import {unionArea, agricultureReport} from './web/cartovox-settlement-land.js';
const square=(x,y,s)=>[[x,y],[x+s,y],[x+s,y+s],[x,y+s]];
assert.equal(unionArea([square(0,0,100)]),10000);
assert.ok(Math.abs(unionArea([square(0,0,100),square(50,50,100)])-17500)<1e-6);
assert.ok(Math.abs(unionArea([square(0,0,100),square(100,0,100)])-20000)<1e-6, 'touching fields share no ground');
assert.ok(Math.abs(unionArea([square(0,0,100),square(25,25,50)])-10000)<1e-6, 'a field inside another adds nothing');
const tri=[[0,0],[200,0],[0,200]],diamond=[[100,-50],[250,100],[100,250],[-50,100]];
const gross=20000+45000;assert.ok(unionArea([tri,diamond])<gross&&unionArea([tri,diamond])>45000);
const field=(ring,hidden=false)=>({properties:{kind:'field',hidden},geometry:{type:'Polygon',coordinates:[ring]}});
const plan={settlement:{population:100,biome:'temperate'},agriculture:{hectaresPerPerson:.6,localShare:1}};
const apart=agricultureReport(plan,[field(square(0,0,1000)),field(square(3000,0,1000))]);
assert.equal(apart.drawn_hectares,200);assert.equal(apart.overlapping_hectares,0);assert.equal(apart.gross_field_hectares,200);
const shared=agricultureReport(plan,[field(square(0,0,1000)),field(square(500,500,1000))]);
assert.ok(Math.abs(shared.drawn_hectares-175)<1e-6&&Math.abs(shared.overlapping_hectares-25)<1e-6);
assert.equal(shared.gross_field_hectares,200);
assert.ok(shared.estimated_supported_people<apart.estimated_supported_people);
""")


def test_architectural_styles_change_planned_and_imported_roofs_without_moving_buildings():
    worker("""
import {renderScene} from './web/cartovox-settlement.js';
import {artworkDefinitions,ASSETS} from './web/cartovox-settlement-art.js';
const a=await generate(),scene=a.semantic;
const p={paper:'#eee5ce',land:'#baca9d',water:'#89b5bd',road:'#d1b88c',roof:'#83654c',ink:'#544b3b'};
const shapes=JSON.stringify(scene.features.map(f=>f.geometry));
const renders=[];
for(const style of ['medieval','adobe','pavilion','technological','crystal']){
 scene.recipe.skin={format:'cartovox-settlement-skin',version:1,style};
 const svg=renderScene(scene);renders.push(svg);
 assert.equal(JSON.stringify(scene.features.map(f=>f.geometry)),shapes);
 assert.equal(renderScene(JSON.parse(JSON.stringify(scene))),svg);
 const defs=artworkDefinitions(p,style,1,ASSETS.filter(a=>a.id==='cottage'));
 assert.ok(defs.includes('cartovox-art-cottage-0'));
}
assert.equal(new Set(renders).size,5);
const house=scene.features.find(f=>f.properties.kind==='house'&&f.properties.roof);assert.ok(house);
const prior=renderScene(scene);house.properties.artworkStyle='adobe';assert.notEqual(renderScene(scene),prior);
""")


def test_a_town_on_open_ground_takes_the_city_builders_roads_out():
    """With no world to say where its roads go, Settlement Studio's town has the city
    builder's roads out: two from a village, three from a town, four from a larger one, on
    the seed's bearings (Delta V16). A village had none and a town two at random."""
    result = worker("""
import {blankRoadAngles} from './web/cartovox-settlement-transport.js';
const rows=[];
for(const [population,surface,seed] of [[300,'river',7],[1200,null,7],[4000,'coast',7]]){
 const value={version:1,engine:'auto',seed,settlement:{name:'Open',population,temple:true,plaza:true},...(surface?{waterSystem:{version:1,basis:'authored',surface,bearingDeg:30}}:{})};
 const scene=(await generate(value)).source.geojson;
 const roads=scene.features.filter(f=>f.properties.kind==='road'&&f.properties.bearing_deg!==undefined);
 rows.push({population,roads:roads.length,asked:blankRoadAngles(seed,population).length,
  bearings:[...new Set(roads.map(r=>Math.round(r.properties.bearing_deg)))].sort((a,b)=>a-b),
  want:blankRoadAngles(seed,population).map(a=>Math.round(a*180/Math.PI+90)).sort((a,b)=>a-b)});
}
console.log(JSON.stringify(rows));
""")
    assert [row['asked'] for row in result] == [2, 3, 3]
    for row in result:
        assert row['roads'] == row['asked'] and row['bearings'] == row['want']
