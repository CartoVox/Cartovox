"""Street widths graded by rank (Delta V16): a high road, a main street, a street, a lane
and an alley each keep their rank's width, in every district and in the network's own
chunk, so a plan's lanes are never wider than its streets nor its alleys its lanes."""
from city_node import run

# cartovox-settlement-graph.js RANK_WIDTH, by the chunk's class names.
BANDS = {'royal': (9, 16), 'main': (7, 12), 'town': (5.5, 7), 'local': (4, 5), 'alley': (2.5, 3.5)}
ORDER = ['alley', 'local', 'town', 'main', 'royal']


def test_every_street_keeps_its_ranks_width():
    rows = run("""
const rows={};
for(const [name,population,extra] of [['market',3000,{seed:15}],['river',20000,{seed:11,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:100,riverWidthM:30}}],['city',60000,{seed:5}]]){
 const g=await city.generateCity({version:1,recipe:recipeFor(population,extra)}),seen={};
 for(const [id,bytes] of g.chunks){
  const c=doc.decodeChunk(bytes),cl=c.enums['streets.class'],ro=c.enums['streets.role'];
  for(let i=0;i<c.streets.count;i++){
   const role=ro[c.streets.role[i]],cls=cl[c.streets.class[i]];
   // The roads in, the bridges and the ring along a wall (its wall's ground with it) are
   // not a street's rank.
   if(['approach','bridge'].includes(role)||(id==='arterials'&&c.streets.width[i]>12))continue;
   const w=c.streets.width[i];
   (seen[cls]||(seen[cls]={min:w,max:w,n:0})).n++;
   seen[cls].min=Math.min(seen[cls].min,w);seen[cls].max=Math.max(seen[cls].max,w);
  }
 }
 rows[name]=seen;
}
out(rows);
""", timeout=300)
    for name, seen in rows.items():
        for cls, row in seen.items():
            if cls not in BANDS:
                continue
            lo, hi = BANDS[cls]
            assert lo - 1e-6 <= row['min'] and row['max'] <= hi + 1e-6, (name, cls, row)
        # A town's back alleys are alleys, narrower than its lanes.
        assert seen.get('alley', {}).get('n', 0) > 0, (name, seen)
        ranks = [cls for cls in ORDER if cls in seen]
        for lower, upper in zip(ranks, ranks[1:]):
            assert seen[lower]['max'] <= seen[upper]['min'] + 1e-6 or (lower, upper) == ('main', 'royal'), (name, lower, upper, seen)


def test_a_towns_main_street_is_named_as_a_street_and_a_citys_avenue_as_an_avenue():
    """A market town's main street was named an Avenue (Delta V16 walk): an avenue is the
    city's own network's; a town's or a quarter's main street goes by street words."""
    from world.city_names import STREET_WORDS
    rows = run("""
const names=await import('./web/city-names.js');
const rows={};
for(const [name,population] of [['town',3000],['city',60000]]){
 const g=await city.generateCity({version:1,recipe:recipeFor(population,{seed:5})});
 const view={header:g.header,chunks:g.chunks,terrainFiles:{water:{bodies:[]}}};
 const classes={};
 for(const row of names.namedFeatures(view))if(row.kind==='street'){const k=row.id.split(':')[0]==='arterials'?'network':'district';(classes[k]||(classes[k]=new Set())).add(row.class);}
 rows[name]=Object.fromEntries(Object.entries(classes).map(([k,v])=>[k,[...v].sort()]));
}
out(rows);
""", timeout=300)
    assert 'avenue' not in rows['town']['district'] and 'main' in rows['town']['district'], rows
    assert 'avenue' not in rows['city']['district'] and 'avenue' in rows['city'].get('network', []), rows
    assert 'Avenue' not in STREET_WORDS['main'] and 'High Street' in STREET_WORDS['main']
