"""Rules the city planner keeps (web/cartovox-city-plan.js, -arterials.js, -districts.js, -fill.js)."""
from city_node import run

WALL_GAP = """
const arterials=await import('./web/cartovox-city-arterials.js');
const segDist=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const lineDist=(p,line)=>{let d=Infinity;for(let i=1;i<line.length;i++)d=Math.min(d,segDist(p,line[i-1],line[i]));return d;};
const along=(line,step)=>{const out=[];for(let i=1;i<line.length;i++){const a=line[i-1],b=line[i],n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/step));for(let k=0;k<n;k++)out.push([a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n]);}return out;};
/* Metres of a newer wall built within `tol` of an older one, away from where the two meet. */
function besideOlder(walls,tol){
 let metres=0;
 walls.forEach((wall,j)=>{
  const older=walls.slice(0,j).filter(w=>w.era!==wall.era).flatMap(w=>w.runs||[[...w.ring,w.ring[0]]]);
  for(const run of wall.runs||[[...wall.ring,wall.ring[0]]]){
   const pts=along(run,5),inner=wall.runs?pts.slice(Math.ceil(3*tol/5),-Math.ceil(3*tol/5)):pts;
   for(const p of inner)if(older.some(line=>lineDist(p,line)<tol))metres+=5;
  }
 });
 return metres;
}
"""


def test_a_newer_wall_joins_an_older_one_where_their_circuits_meet():
    result = run(WALL_GAP + """
// An old square and a newer circuit sharing its left side and part of its top and bottom
// (a circuit has a point every few metres, as a traced wall does).
const circuit=along([[0,0],[300,0],[300,100],[0,100],[0,0]],5);
const runs=arterials.freeRuns(circuit,[[[0,0],[100,0],[100,100],[0,100]]],10);
const length=runs.reduce((s,r)=>s+r.slice(1).reduce((t,p,i)=>t+Math.hypot(p[0]-r[i][0],p[1]-r[i][1]),0),0);
const apart=arterials.freeRuns(circuit,[[[1000,0],[1100,0],[1100,100]]],10);
const inside=arterials.freeRuns(along([[0,0],[100,0],[100,100],[0,100],[0,0]],5),[[[0,0],[100,0],[100,100],[0,100]]],10);
// A city on a valley floor walls each era along the same steep sides.
const engine=await import('./tests/fixtures/city-shapes/engine.mjs');
const shapes=await import('./tests/fixtures/city-shapes/shapes.mjs');
const made=await city.generateCity(engine.shapeInput(shapes.load('valley'),300000));
const walls=made.header.plan.walls;
const ring=made.header.plan.arterials.edges.filter(e=>e.kind==='ring');
out({runs:runs.length,ends:[runs[0][0],runs[0].at(-1)],length,apart,inside,walls:walls.length,shared:walls.filter(w=>w.runs).length,
 beside:besideOlder(walls,24),roads:ring.length,closedRoads:ring.filter(e=>e.points.length>2&&Math.hypot(e.points[0][0]-e.points.at(-1)[0],e.points[0][1]-e.points.at(-1)[1])<1e-6).length});
""", timeout=300)
    assert result['runs'] == 1 and abs(result['length'] - 500) < 15
    # It starts and ends on the old wall, where the two part.
    assert sorted(round(y) for _, y in result['ends']) == [0, 100] and all(abs(x - 100) < 1 for x, _ in result['ends'])
    assert result['apart'] is None and result['inside'] == []
    assert result['walls'] >= 3 and result['shared'] >= 1
    # No newer wall runs beside an older one; where they share a side the newer one's
    # ring road stops at the older wall too (open lines, not a second closed ring).
    assert result['beside'] == 0
    assert result['roads'] > result['closedRoads']


def test_a_small_town_houses_its_people_in_households_whichever_way_it_is_planned():
    """An 800-person river town planned by districts once came out as 39 tall buildings."""
    result = run("""
const rows=[];
const waters={dry:null,river:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:30},coast:{version:1,basis:'authored',surface:'coast',bearingDeg:120}};
for(const [population,water,path] of [[300,'dry','districts'],[800,'river','districts'],[800,'river','whole'],[5000,'dry','districts'],[12000,'coast','districts'],[30000,'river','districts']]){
 const recipe=recipeFor(population,waters[water]?{waterSystem:waters[water]}:{});
 // Anything drawn (a square here) plans a town by districts.
 const made=await city.generateCity({version:1,recipe,...(path==='districts'?{intent:{plazas:[{id:'square-1',point:[0,0],size:40}]}}:{})});
 let buildings=0,top=0;
 for(const bytes of made.chunks.values()){const c=doc.decodeChunk(bytes);buildings+=c.buildings.count;for(const s of c.buildings.storeys)top=Math.max(top,s);}
 rows.push({population,water,path,districts:made.header.plan.districts.length,buildings,placed:made.header.population.placed,top});
}
out(rows);
""", timeout=300)
    for row in result:
        per = row['placed'] / row['buildings']
        assert 3 <= per <= 8.5, row
        assert row['placed'] >= .9 * row['population'], row
        # Cottages in a village, two or three floors in a market town.
        assert row['top'] <= (2 if row['population'] < 3000 else 3 if row['population'] < 12000 else 4 if row['population'] < 30000 else 6), row
    assert [r['path'] for r in result if r['districts'] > 1] == ['districts'] * 5


def test_a_town_planned_whole_draws_no_lane_running_on_into_the_fields():
    """The planner rules its lanes past the last back street; a lane end that meets no
    other street is cut back to within 15 m of the town's blocks and houses (Delta V16).
    A coastal town of 4,000 drew lanes up to 386 m long into the fields before."""
    result = run("""
const loose=[];
for(const [population,surface,seed] of [[4000,'coast',11],[2000,'lake',9],[800,null,5]]){
 const recipe=recipeFor(population,{seed,...(surface?{waterSystem:{version:1,basis:'authored',surface,bearingDeg:30}}:{})});
 const made=await city.generateCity({version:1,recipe});
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes),s=c.streets,key=p=>`${Math.round(p[0])},${Math.round(p[1])}`,ends=new Map(),lines=[];
  for(let i=0;i<s.count;i++){const r=doc.ringOf(c,'streets',i);lines.push(r);for(const p of [r[0],r.at(-1)])ends.set(key(p),(ends.get(key(p))||0)+1);}
  const rings=[...Array(c.blocks.count).keys()].map(i=>doc.ringOf(c,'blocks',i)).concat([...Array(c.buildings.count).keys()].map(i=>doc.ringOf(c,'buildings',i)));
  const gap=p=>Math.min(...rings.map(r=>Math.min(...r.map((a,j)=>{const b=r[(j+1)%r.length],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(a[0]+dx*t-p[0],a[1]+dy*t-p[1]);}))));
  lines.forEach((r,i)=>{
   if(c.enums['streets.role'][s.role[i]]!=='lane')return;
   for(const p of [r[0],r.at(-1)])if(ends.get(key(p))===1&&gap(p)>16)loose.push([population,Math.round(gap(p))]);
  });
 }
}
out({loose});
""")
    assert result['loose'] == []


def test_a_city_s_high_roads_run_on_over_the_fields_to_the_sheet_edge():
    """The arterials stop where the built ground does; from each gate a country road runs
    on over the fields to the edge of the sheet, kept off the water (Delta V16)."""
    result = run("""
const made=await city.generateCity(inputFor(40000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const [x,y,w,h]=made.header.frame.extent;
const roads=made.header.plan.arterials.edges.filter(e=>e.kind==='country');
const edge=p=>Math.min(p[0]-x,p[1]-y,x+w-p[0],y+h-p[1]);
const terrainField=terrain.fieldFromDocument(made.header.terrain,made.terrainFiles.height,made.terrainFiles.water);
const net=doc.decodeChunk(made.chunks.get('arterials'));
const approach=net.enums['streets.role'].indexOf('approach');
out({count:roads.length,ends:roads.map(r=>Math.round(edge(r.points.at(-1)))),wet:roads.flatMap(r=>r.points).filter(p=>terrainField.isWet(p)).length,
 tracks:[...net.streets.role].filter(r=>r===approach).length});
""")
    assert result['count'] >= 3
    assert all(e <= 30 for e in result['ends'])
    assert result['wet'] == 0
    assert result['tracks'] == result['count']


def test_a_town_on_open_ground_has_roads_out_to_the_edge_of_its_sheet():
    """With no world to say where its roads go, a town planned whole on blank ground still
    has country roads out over its fields to the sheet's edge, none over its water, and
    its sheet is laid round the town, not round the roads (Delta V16)."""
    result = run("""
const rows=[];
for(const [population,surface,seed] of [[4000,'coast',11],[800,null,5],[300,'river',7]]){
 const recipe=recipeFor(population,{seed,...(surface?{waterSystem:{version:1,basis:'authored',surface,bearingDeg:30}}:{})});
 const made=await city.generateCity({version:1,recipe});
 const [x,y,w,h]=made.header.frame.extent,c=doc.decodeChunk([...made.chunks.values()][0]);
 const approach=c.enums['streets.role'].indexOf('approach'),edges=[];
 for(let i=0;i<c.streets.count;i++)if(c.streets.role[i]===approach){const r=doc.ringOf(c,'streets',i),p=r.at(-1);edges.push(Math.round(Math.min(p[0]-x,p[1]-y,x+w-p[0],y+h-p[1])));}
 rows.push({population,roads:edges.length,edges});
}
out(rows);
""")
    for row in result:
        assert row['roads'] >= 1, row
        assert all(e <= 30 for e in row['edges']), row


def test_a_village_whose_plans_jump_past_its_number_is_gardened_down_not_left_short():
    """A plan's houses jump with its radius; past the band the outer blocks become gardens.
    The planner now prefers a plan with too many houses to one with far too few: a river
    village of 300 (seeds 7 and 1) was planned for 172 and 160 people (Delta V16)."""
    result = run("""
const rows=[];
for(const seed of [7,1])rows.push((await city.generateCity({version:1,recipe:recipeFor(300,{seed,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:10}})})).header.population.placed);
out(rows);
""")
    assert all(placed >= 255 for placed in result), result
