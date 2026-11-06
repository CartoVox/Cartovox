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
