"""A town on a small drawn island (1.0.1): it fills the land it has.

The quay margin grown round a drawn sea (cartovox-settlement-outline.js grownRing) was
traced as its outline alone, which covered the sea's islands: a town on an island under
about 700 m across stood wholly in its sea's margin and placed no one, silently.
"""
import pytest

from city_node import run

ISLAND = """
const D=await import('./web/cartovox-city-doc.js');
const circle=(r,n=48)=>Array.from({length:n},(_,i)=>[r*Math.cos(2*Math.PI*i/n),r*Math.sin(2*Math.PI*i/n)]);
// Cut water over the whole sheet and Add land for the island, or the island raised 10 m
// out of level ground and the sea filled to 8 m round it.
const islandEdits=(r,how)=>how==='fill'
 ?[{id:'t1',op:'raise',centre:[0,0],radius:r,amount_m:10,falloff:'flat'},{id:'t2',op:'fill',mode:'sea',level_m:8}]
 :[{id:'t1',op:'water',kind:'sea',polygon:[[-3000,-3000],[3000,-3000],[3000,3000],[-3000,3000]]},{id:'t2',op:'land',polygon:circle(r)}];
const islandTown=async(r,people,how,seed=42)=>{
 const g=await city.generateCity({version:1,recipe:{...recipeFor(people),seed},intent:{terrainEdits:islandEdits(r,how)}});
 let houses=0,wet=0;
 for(const bytes of g.chunks.values()){
  const chunk=D.decodeChunk(bytes);
  for(let i=0;i<chunk.buildings.count;i++){
   const ring=D.ringOf(chunk,'buildings',i),mid=[ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length];
   houses++;
   if(g.terrain.isWet(mid))wet++;
  }
 }
 return {placed:g.header.population.placed,target:g.header.population.target,houses,wet};
};
"""


@pytest.mark.parametrize('radius,people,how', [
    (500, 1000, 'cut'), (400, 3000, 'cut'), (630, 8000, 'cut'), (450, 2000, 'fill'),
])
def test_a_town_on_a_small_island_places_its_people(radius, people, how):
    # Before: 0 of 1,000 on 500 m, 0 of 3,000 on 400 m, 0 of 8,000 on 630 m.
    result = run(ISLAND + f"out(await islandTown({radius},{people},'{how}'));", timeout=300)
    assert result['placed'] >= .9 * people, result
    assert result['houses'] > 0 and result['wet'] == 0, result


def test_an_island_too_small_for_its_town_places_what_fits():
    # 60 m across holds a few houses of the 3,000 asked for, not none and not all.
    result = run(ISLAND + "out(await islandTown(60,3000,'fill'));", timeout=300)
    assert 0 < result['placed'] < 3000 and result['wet'] == 0, result


def test_a_grown_shore_keeps_its_islands_dry():
    result = run("""
const outline=await import('./web/cartovox-settlement-outline.js');
const geom=await import('./web/cartovox-settlement-geom.js');
// A sea round a 300 m island, as Cut water and Add land leave it: one keyholed ring.
const island=Array.from({length:32},(_,i)=>[300*Math.cos(Math.PI*i/16),300*Math.sin(Math.PI*i/16)]);
const sea=[[-2000,-2000],[2000,-2000],[2000,2000],[-2000,2000],[-2000,0],...island.slice(16),...island.slice(0,17),[-2000,0]];
const grown=outline.grownRing(sea,{grow:4,cell:2,window:1000});
// A lake with no island in it grows as before: one outline, no slit.
const lake=outline.grownRing([[-100,-100],[200,-100],[200,60],[40,60],[40,200],[-100,200]],{grow:4,cell:2,window:1000});
const key=p=>p.join(','),edges=new Set(lake.map((p,i)=>key(p)+'>'+key(lake[(i+1)%lake.length])));
out({middle:geom.pointInRing([0,0],grown),inland:geom.pointInRing([280,0],grown),margin:geom.pointInRing([0,302],grown),
 open:geom.pointInRing([0,600],grown),slit:lake.some((p,i)=>edges.has(key(lake[(i+1)%lake.length])+'>'+key(p)))});
""")
    assert not result['middle'] and not result['inland'], result
    assert result['margin'] and result['open'], result
    assert not result['slit'], result


# Mainland towns are planned exactly as before the fix: the plan and every chunk, hashed.
# (Measured at 53659b72b with and without it; refresh only for a deliberate engine change.
# drawn-coast re-pinned for CS-2 (1.2.1): a town on drawn ground now has its roads out.)
# CS-5 C2 removed the unplanned grid draw for seed 42. Plain and drawn-coast
# still hold all 3,000 people, with 366 and 353 buildings (was 405 and 356).
# With the D2 terraces, C6 gives each coast two moles and four piers. Street and building
# coordinates are unchanged (docs/qa/1.2.1-cs-sites.md).
# CB1 D3 adds typed premises, anchors and household counts to the hashed chunks.
MAINLAND = {
    'plain': (3000, 42, '{}', 'null', '9a76290dbf06840f'),
    'coast': (8000, 3, "{waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:90}}", 'null', 'e6dc652e41cfcf14'),
    'drawn-coast': (3000, 42, '{}', "[{id:'t1',op:'water',kind:'sea',polygon:[[300,-3000],[3000,-3000],[3000,3000],[300,3000]]}]",
                    'bd9dc6f2ee32643d'),
}


@pytest.mark.parametrize('name', sorted(MAINLAND))
def test_a_mainland_town_is_planned_as_before(name):
    people, seed, extra, edits, expected = MAINLAND[name]
    result = run(f"""
const {{createHash}}=await import('node:crypto');
const edits={edits};
const g=await wholeTown({{version:1,recipe:{{...recipeFor({people},{extra}),seed:{seed}}},...(edits?{{intent:{{terrainEdits:edits}}}}:{{}})}});
const h=createHash('sha256').update(doc.canonicalJSON(g.header.plan));
for(const [id,bytes] of [...g.chunks.entries()].sort())h.update(id).update(createHash('sha256').update(bytes).digest('hex'));
out(h.digest('hex').slice(0,16));
""", timeout=300)
    assert result == expected
