"""Storm water a town's drains cannot carry runs along its streets (built ground,
world/built_ground.py): down to the river, the culvert or the low edge of the sheet,
never across the plots. A town not on built ground is drawn as it was."""
from test_settlement_generator import worker

TOWNS = """
const water=(surface,extra={})=>({version:1,basis:'world-evidence',surface,bearingDeg:90,riverWidthM:30,riverRegime:'perennial',riverForm:'meandering',floodplainWidthM:null,lakeRegime:'none',pondCount:0,pondKind:'pond',springCount:1,wellCount:2,cisternCount:0,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[],...extra});
const drains={overflow_m3s:4600,capacity_m3s:70710,area_km2:11314,overflow_seasons:['spring','autumn'],culvert:true,culvert_bearing_deg:90,river_name:'The Long Water'};
const ctx=(extra={})=>({version:1,design:{forest_fraction:.2,farm_fraction:.5,orientation_rad:0},evidence:{regional_relief_m:120,uphill_angle_rad:-1.2,grid_cell_km:{north_south:27.8,east_west:22},...extra}});
const town=(name,population,seed,rest={})=>({version:1,engine:'auto',seed,settlement:{name,population,port:false,citadel:false,walls:true,plaza:true,temple:true,shanty:false,capital:false,biome:'temperate',roadBearings:[0,180]},...rest});
const CULVERTED=town('Stonegate',6000,17,{waterSystem:water('none'),worldContext:ctx({drains})});
const RIVERSIDE=town('Ryuhanae',6000,23,{waterSystem:water('river'),worldContext:ctx({drains:{...drains,culvert:false}})});
const DRY=town('Stonegate',6000,17,{waterSystem:water('none'),worldContext:ctx()});
const kinds=out=>out.semantic.features.filter(f=>f.properties.kind);
const of=(out,k)=>out.semantic.features.filter(f=>f.properties.kind===k);
const gap=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const onStreet=(p,roads)=>roads.some(r=>{const c=r.geometry.coordinates;for(let i=1;i<c.length;i++)if(gap(p,c[i-1],c[i])<.6)return true;return false;});
const inside=([x,y],ring)=>{let s=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])s=!s;}return s;};
const crossesLot=(route,buildings)=>{const c=route.geometry.coordinates;for(let i=1;i<c.length;i++)for(let k=1;k<10;k++){const p=[c[i-1][0]+(c[i][0]-c[i-1][0])*k/10,c[i-1][1]+(c[i][1]-c[i-1][1])*k/10];if(buildings.some(b=>inside(p,b.geometry.coordinates[0])))return true;}return false;};
const BUILT=['house','shanty','temple','hall','citadel','chapel','forge','granary'];
const describe=out=>{const roads=of(out,'road'),routes=of(out,'flood-route'),buildings=out.semantic.features.filter(f=>BUILT.includes(f.properties.kind)&&f.geometry.type==='Polygon');
 return {culverts:of(out,'culvert').length,culvertName:of(out,'culvert')[0]?.properties.name||null,routes:routes.length,
  allOnStreets:routes.every(r=>r.geometry.coordinates.every(p=>onStreet(p,roads))),
  noneThroughHouses:routes.every(r=>!crossesLot(r,buildings)),
  report:out.source.geojson.metadata.overflow||null,svgRoutes:(out.source.svg.match(/opacity=".7"/g)||[]).length};};
"""


def test_overflow_runs_along_the_streets_to_the_culvert():
    result = worker(TOWNS + """
const out=await generate(CULVERTED);
console.log(JSON.stringify(describe(out)));
""")
    assert result["culverts"] == 1 and result["culvertName"] == "The Long Water in its culvert"
    assert result["routes"] >= 3
    # Along the streets, never across the plots and the houses on them.
    assert result["allOnStreets"] and result["noneThroughHouses"]
    report = result["report"]
    assert report["culvert"] and report["overflow_m3s"] == 4600.0
    # The town's share of the built area's overflow, by area, all of it reaching an outlet.
    assert 0 < report["town_share_m3s"] < 4600
    assert abs(sum(report["outlets"].values()) - report["town_share_m3s"]) < 1e-2
    assert report["outlet"] in ("culvert", "edge") and report["route_m"] > 0


def test_beside_a_river_the_overflow_runs_down_to_its_bank():
    result = worker(TOWNS + """
const out=await generate(RIVERSIDE);
console.log(JSON.stringify(describe(out)));
""")
    # The river is drawn, so no culvert is; the water runs down the valley side to it.
    assert result["culverts"] == 0 and result["routes"] >= 1
    assert result["allOnStreets"] and result["noneThroughHouses"]
    assert result["report"]["outlets"].get("river", 0) > 0


def test_a_town_off_built_ground_is_drawn_as_it_was():
    result = worker(TOWNS + """
const dry=await generate(DRY);
const keep={...CULVERTED,worldContext:ctx({drains:{...drains,overflow_m3s:0,culvert:false}})};
const quiet=await generate(keep);
const strip=out=>JSON.stringify(out.semantic.features);
console.log(JSON.stringify({dryKinds:[...new Set(kinds(dry).map(f=>f.properties.kind))].filter(k=>k==='culvert'||k==='flood-route'),
  dryReport:dry.source.geojson.metadata.overflow||null,same:strip(dry)===strip(quiet),
  sameSvg:dry.source.svg===quiet.source.svg}));
""")
    assert result["dryKinds"] == [] and result["dryReport"] is None
    # Drains that keep up and no culvert add nothing to the plan.
    assert result["same"] and result["sameSvg"]
