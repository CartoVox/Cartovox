"""CB2: a town grown era by era from where it began (web/cartovox-city-growth-sim.js)."""
from city_node import run

# A 10 m grid 1.6 km a side: a river running north-south 300 m east of the centre (water),
# a cliff band north-west (too steep to build on), a high road out to the west.
GRID = """
const sim=await import('./web/cartovox-city-growth-sim.js');
const cols=160,rows=160,cell=10,n=cols*rows;
const grid={cols,rows,cell,n,origin:[-800,-800],buildable:new Uint8Array(n),water:new Uint16Array(n),height:new Float32Array(n)};
for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
 const i=r*cols+c,x=-800+(c+.5)*cell,y=-800+(r+.5)*cell;
 const river=x>300&&x<340, cliff=x<-200&&x>-260&&y<-150;
 grid.water[i]=river?1:0;
 grid.height[i]=cliff?(x+260)*4:0;
 grid.buildable[i]=river||cliff?0:1;
}
const eras=[{id:'e1',share:.15,density:120},{id:'e2',share:.35,density:90},{id:'e3',share:.5,density:60}];
const grow=(extra={})=>sim.growEras(grid,{nucleus:{kind:'crossroads',point:[0,0]},population:6000,eras,seed:7,
 recipe:{settlement:{roadBearings:[{bearing_deg:270,kind:'trunk'}]}},...extra});
const cellOf=p=>Math.floor((p[1]+800)/cell)*cols+Math.floor((p[0]+800)/cell);
const xy=i=>{const c=i%cols,r=(i-c)/cols;return [-800+(c+.5)*cell,-800+(r+.5)*cell];};
"""


def test_a_town_grows_from_its_nucleus_out_from_its_edge_and_never_onto_water_or_cliffs():
    rows = run(GRID + """
const foot=grow();
let wet=0,steep=0,count=foot.stages.map(()=>0),order=true;
for(let i=0;i<n;i++)if(foot.inside[i]){
 if(grid.water[i])wet++;
 if(!grid.buildable[i])steep++;
 count[foot.stage[i]]++;
 if(foot.stages[foot.stage[i]].era!==foot.era[i])order=false;
}
out({wet,steep,count,order,edge:sim.erasGrowFromEdge(foot),nucleusStage:foot.stage[cellOf([0,0])],
 reached:foot.reached,added:foot.added,names:foot.stages.map(s=>s.name)});
""")
    assert rows['wet'] == 0 and rows['steep'] == 0
    assert rows['edge'] is True and rows['nucleusStage'] == 0 and rows['reached']
    # Every stage added ground, each within its era, and the cells are the ones it says it added.
    assert all(c > 0 for c in rows['count']) and rows['count'] == rows['added'] and rows['order']
    assert rows['names'][0] == 'Hamlet'


def test_early_growth_strings_out_along_the_high_road():
    rows = run(GRID + """
const road=p=>Math.abs(p[1])<=70&&p[0]<0;  // the corridor of the road west
const share=foot=>{let on=0,all=0;for(let i=0;i<n;i++)if(foot.inside[i]&&foot.era[i]===1){all++;if(road(xy(i)))on++;}return on/all;};
const roads=grow(),plain=grow({recipe:{settlement:{roadBearings:[]}}});
// How far west the second era reaches, on the road and without one.
const west=foot=>{let m=0;for(let i=0;i<n;i++)if(foot.inside[i]&&foot.era[i]<=1)m=Math.max(m,-xy(i)[0]);return m;};
out({roads:share(roads),plain:share(plain),westRoads:west(roads),westPlain:west(plain)});
""")
    assert rows['roads'] > rows['plain'] * 1.3, rows
    assert rows['westRoads'] > rows['westPlain'] * 1.25, rows


def test_a_planned_founding_is_a_rectangle_on_its_main_road_and_grows_organically_after():
    rows = run(GRID + """
const foot=grow({planned:true});
let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity,cells=0;
for(let i=0;i<n;i++)if(foot.inside[i]&&foot.stage[i]===0){const p=xy(i);x0=Math.min(x0,p[0]);x1=Math.max(x1,p[0]);y0=Math.min(y0,p[1]);y1=Math.max(y1,p[1]);cells++;}
const box=((x1-x0)/cell+1)*((y1-y0)/cell+1);
// Later eras: not a rectangle round the founding.
let lx0=Infinity,lx1=-Infinity,ly0=Infinity,ly1=-Infinity,later=0;
for(let i=0;i<n;i++)if(foot.inside[i]){const p=xy(i);lx0=Math.min(lx0,p[0]);lx1=Math.max(lx1,p[0]);ly0=Math.min(ly0,p[1]);ly1=Math.max(ly1,p[1]);later++;}
out({fill:cells/box,long:(x1-x0)/(y1-y0),laterFill:later/(((lx1-lx0)/cell+1)*((ly1-ly0)/cell+1)),edge:sim.erasGrowFromEdge(foot)});
""")
    # The founding (its hamlet stage, a small grid) fills its box; it runs along the
    # east-west road, twice as long as wide.
    assert rows['fill'] > .9 and rows['long'] > 1.6, rows
    assert rows['laterFill'] < .9 and rows['edge'] is True, rows


def test_the_same_seed_site_and_eras_grow_the_same_town():
    rows = run(GRID + """
const a=grow(),b=grow(),c=grow({seed:8});
const same=(p,q)=>p.era.every((v,i)=>v===q.era[i]);
out({same:same(a,b),other:same(a,c)});
""")
    assert rows == {'same': True, 'other': False}


def test_a_town_begins_where_its_site_says():
    rows = run("""
const sim=await import('./web/cartovox-city-growth-sim.js');
const harbour={point:[120,-80],start:40};
const river={water:[{kind:'river'}]};river.waterAt=p=>Math.abs(p[0]-50)<20?river.water[0]:null;
out({
 harbour:sim.chooseNucleus({recipe:{settlement:{port:true}},field:{water:[]},harbour}).kind,
 notPort:sim.chooseNucleus({recipe:{settlement:{}},field:{water:[]},harbour}).kind,
 ford:sim.chooseNucleus({recipe:{settlement:{}},field:river}).kind,
 bridgehead:sim.chooseNucleus({recipe:{settlement:{}},field:{water:[]},bridgeheads:[{point:[0,300]}]}).kind,
 crossroads:sim.chooseNucleus({recipe:{settlement:{roadBearings:[0,90]}},field:{water:[]}}),
});
""")
    assert rows['harbour'] == 'harbour' and rows['notPort'] == 'crossroads'
    assert rows['ford'] == 'ford' and rows['bridgehead'] == 'ford'
    assert rows['crossroads'] == {'kind': 'crossroads', 'point': [0, 0], 'why': 'where its roads met'}


def test_a_planned_city_records_how_it_began():
    rows = run("""
const river={waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:40}};
const a=plan.planCity(inputFor(40000,river)),b=plan.planCity(inputFor(40000,river));
const g=plan.planCity(inputFor(40000,{layout:'grid'}));
delete a.layout.plan_ms;delete b.layout.plan_ms;
const fc=a.layout.footprint_cells,n=fc.grid.cols*fc.grid.rows;
const {decodeCells}=await import('./web/cartovox-city-footprint.js');
const era=decodeCells(fc.cells,n),stage=decodeCells(a.layout.growth.cells,n);
const st=a.layout.growth.stages;
let agree=true;for(let i=0;i<n;i++)if((era[i]<0)!==(stage[i]<0)||(stage[i]>=0&&st[stage[i]].era!==fc.eras[era[i]]))agree=false;
out({ford:a.layout.growth,grid:g.layout.growth.planned,same:JSON.stringify(a.layout)===JSON.stringify(b.layout),agree});
""", timeout=300)
    assert rows['ford']['nucleus']['kind'] == 'ford' and rows['ford']['planned'] is False
    # Hamlet, market town, medieval town, faubourgs, suburbs: every cell of the plan's
    # footprint has a stage, within the era the footprint gives it.
    assert [s['name'] for s in rows['ford']['stages']] == ['Hamlet', 'Market town', 'Medieval town', 'Faubourgs', 'Suburbs']
    assert all(s['cells'] > 0 for s in rows['ford']['stages']) and rows['agree']
    assert rows['grid'] is True and rows['same'] is True


def test_stages_by_size_a_hamlet_first_and_faubourgs_only_for_larger_towns():
    rows = run('''
const sim=await import('./web/cartovox-city-growth-sim.js');
const fp=await import('./web/cartovox-city-footprint.js');
const era={id:'e1',name:'Old town',share:1,walled:true,density:300};
const one=(e,p)=>sim.growthStages([e],p).map(s=>s.name);
out({sizes:Object.fromEntries([800,8000,25000,60000,400000].map(p=>[p,sim.growthStages(fp.defaultEras(p),p).map(s=>[s.name,Math.round(s.part*100)/100])])),
 one:{5000:one(era,5000),210000:one(era,210000),named:one({...era,name:'Fortress quarter'},210000)}});
''')
    # A city of 210,000 that grew in one era was called a market town.
    rows, one = rows['sizes'], rows['one']
    names = {p: [s[0] for s in v] for p, v in rows.items()}
    assert names['800'] == ['Hamlet', 'Market town', 'Outskirts']
    assert names['8000'] == ['Hamlet', 'Market town', 'Outskirts']
    assert names['25000'] == ['Hamlet', 'Market town', 'Faubourgs', 'Outskirts']
    assert names['60000'] == ['Hamlet', 'Market town', 'Medieval town', 'Faubourgs', 'Suburbs']
    assert names['400000'][:2] == ['Hamlet', 'Market town'] and names['400000'][-2:] == ['Faubourgs', 'Suburbs']
    assert one['210000'] == ['Hamlet', 'City'] and one['5000'] == ['Hamlet', 'Market town']
    assert one['named'] == ['Hamlet', 'Fortress quarter']
    # A hamlet is a few hundred people, however big the town became: a small part of a
    # city's old town, half a village's at most.
    assert rows['60000'][0][1] <= .05 and rows['800'][0][1] == .5


def test_a_dated_town_planned_whole_grows_stage_by_stage_over_its_own_buildings():
    """A town of 30,000 or fewer is planned whole; where the world's history dates it, its
    plan keeps the stage each of its cells was built in (cartovox-city-town-growth.js);
    an undated town keeps the growth its plan is read as."""
    rows = run("""
const {decodeCells}=await import('./web/cartovox-city-footprint.js');
const dated=(population,extra={})=>{const r=recipeFor(population,{seed:11,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:25},...extra});
 r.worldContext={version:1,design:{forest_fraction:.2,farm_fraction:.5},chronicle:{founded:812,present:1460,basis:'chronicle',events:[]}};return r;};
const a=await city.generateCity({version:1,recipe:dated(5000)}),b=await city.generateCity({version:1,recipe:dated(5000)});
const plain=await city.generateCity({version:1,recipe:recipeFor(5000,{seed:11,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:25}})});
const g=a.header.plan.growth,G=g.grid,stage=decodeCells(g.cells,G.cols*G.rows);
// The buildings each stage holds, by the cell their middle stands in.
const per=g.stages.map(()=>0);let outside=0;
for(const bytes of a.chunks.values()){
const c=doc.decodeChunk(bytes),[ox,oy]=c.origin,u=c.buildings;
for(let i=0;i<u.count;i++){
 let x=0,y=0,k=0;for(let v=u.offsets[i];v<u.offsets[i+1];v++){x+=u.coords[2*v]+ox;y+=u.coords[2*v+1]+oy;k++;}
 const cc=Math.floor((x/k-G.origin[0])/G.cell_m),rr=Math.floor((y/k-G.origin[1])/G.cell_m),s=stage[rr*G.cols+cc];
 if(s>=0)per[s]++;else outside++;
}
}
out({stages:g.stages.map(s=>s.name),kind:g.nucleus.kind,per,outside,total:a.header.stats.buildings,
 same:JSON.stringify(g)===JSON.stringify(b.header.plan.growth),plain:plain.header.plan.growth??null,
 fabric:a.header.plan.districts[0].sha256===plain.header.plan.districts[0].sha256});
""", timeout=300)
    assert rows['stages'] == ['Hamlet', 'Market town', 'Outskirts'] and rows['kind'] == 'ford'
    # The hamlet is houses (a few dozen), each later stage more; every building has a stage.
    assert 5 <= rows['per'][0] <= 60 and rows['per'][0] < rows['per'][1] < rows['per'][2], rows
    assert rows['outside'] == 0
    assert rows['same'] and rows['plain'] is None
    # The town itself is the same town, dated or not: the stages only say when.
    assert rows['fabric']


def test_the_growth_view_reads_stages_a_hamlet_first_and_a_burnt_quarter_rebuilt():
    rows = run("""
const g=await import('./web/city-growth.js').catch(e=>({err:String(e)}));
const r=recipeFor(60000,{seed:11,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:40}});
r.worldContext={version:1,design:{forest_fraction:.2,farm_fraction:.5},chronicle:{founded:812,present:1460,basis:'chronicle',
 events:[{year:1250,title:'Sacked: by the river raiders',kind:'sacked',source:'living_history',founding:false}]}};
const doc0=await city.generateCity({version:1,recipe:r});
const steps=g.growthSteps?g.growthSteps(doc0):null;
out({err:g.err||null,kind:steps?.kind,names:steps?.steps.map(s=>s.title),standing:steps?.steps.map(s=>s.buildings),
 walls:steps?.steps.map(s=>s.walls.length),burnt:steps?.steps.map(s=>s.burnt),fire:steps?.steps.map(s=>s.fire?.year??null),
 years:steps?.steps.map(s=>s.years),later:steps?.steps.map((s,k)=>steps.later(k).rings.length),burntRings:steps?.steps.map((s,k)=>steps.burntAt(k).length),
 total:steps?.total,people:steps?.steps.map(s=>s.people),placed:doc0.header.population.placed});
""", timeout=300)
    assert rows['err'] is None, rows['err']
    assert rows['kind'] == 'stages'
    assert rows['names'] == ['Hamlet', 'Market town', 'Medieval town', 'Faubourgs', 'Suburbs']
    standing = rows['standing']
    # What stands only grows, from a hamlet of a few dozen buildings to the whole city.
    assert all(a < b for a, b in zip(standing, standing[1:])) and standing[-1] == rows['total']
    assert standing[0] < 0.02 * rows['total']
    # The hamlet has no wall; the two walled eras' circuits stand by their last stages.
    assert rows['walls'][0] == 0 and rows['walls'][-1] >= 1
    # The sack of 1250 burnt a fifth of the town standing in its stage, rebuilt by the next.
    k = next(i for i, y in enumerate(rows['fire']) if y == 1250)
    assert k < len(standing) - 1
    assert rows['burntRings'][k] == rows['burnt'][k] == -(-standing[k] // 5)
    assert sum(1 for b in rows['burntRings'] if b) == 1
    # The last stage is the city as planned: nothing masked; people rise to it.
    assert rows['later'][-1] == 0 and rows['later'][0] > rows['later'][1]
    assert rows['people'][-1] == rows['placed']


def test_history_dates_the_stages_plans_a_realms_new_town_and_raises_its_walls():
    rows = run("""
const view=await import('./web/cartovox-city-growth-view.js');
const sim=await import('./web/cartovox-city-growth-sim.js');
const g=await import('./web/city-growth.js');
const grown={year:930,kind:'grown',title:'Grown: Ardane',source:'living_history',founding:false};
const walled={year:1300,kind:'other',title:'The walls of Ardane are raised',source:'chronicle',founding:false};
const years=view.stageYears({founded:812,present:1460,events:[grown,walled]},5);
const none=view.stageYears({founded:812,present:1460,events:[{year:1000,kind:'battle',title:'A battle',founding:false}]},5);
// A town a Living History realm founded was laid out; one the world began with was not.
const founded={founded:812,present:1460,events:[{year:812,kind:'founded',title:'Founded: Ardane',source:'living_history',founding:true}]};
const ctx=chron=>({version:1,design:{forest_fraction:.2,farm_fraction:.5},chronicle:chron});
const realm=recipeFor(40000,{seed:11});realm.worldContext=ctx(founded);
const plain=recipeFor(40000,{seed:11});plain.worldContext=ctx({founded:812,present:1460,events:[]});
const a=plan.planCity({version:1,recipe:realm}),b=plan.planCity({version:1,recipe:plain});
const oldTown=p=>p.districts.filter(d=>d.type==='old-town').map(d=>d.pattern);
// A faith's seat began round its temple.
const temple=sim.chooseNucleus({recipe:{settlement:{},worldContext:{faith_seat:{name:'X'}}},field:{water:[]}}).kind;
// Walls the history dates late wait for that stage.
const late=recipeFor(60000,{seed:11});late.worldContext=ctx({founded:812,present:1460,events:[900,1000,1100].map(year=>({year,kind:'grown',title:'Grown',source:'living_history',founding:false})).concat([{year:1420,kind:'other',title:'New walls round the town',source:'chronicle',founding:false}])});
const early=recipeFor(60000,{seed:11});early.worldContext=ctx({founded:812,present:1460,events:[]});
const walls=async r=>{const d=await city.generateCity({version:1,recipe:r});return g.growthSteps(d).steps.map(s=>s.walls.length);};
out({years,none,planned:[a.layout.growth.planned,b.layout.growth.planned],grid:[oldTown(a),oldTown(b)],temple,
 late:await walls(late),early:await walls(early)});
""", timeout=300)
    assert [y['from'] for y in rows['years']][:2] == [812, 930]
    assert 1300 in [y['from'] for y in rows['years']] and rows['years'][-1]['to'] == 1460
    assert rows['none'] is None
    assert rows['planned'] == [True, False]
    assert rows['grid'][0] and all(p == 'grid' for p in rows['grid'][0]) and 'grid' not in rows['grid'][1]
    assert rows['temple'] == 'temple'
    # The circuits stand at the end of their eras; the town grew in 900, 1000 and 1100
    # and walled itself in 1420, so no circuit stands before the stage of 1420.
    assert rows['early'][1] >= 1 and rows['late'][1] == 0
    assert rows['late'][3] == 0 and rows['late'][4] >= 1


def test_each_growth_stage_accounts_for_the_placed_population_exactly():
    rows = run("""
const {readStages}=await import('./web/cartovox-city-growth-view.js');
const D=await city.generateCity(inputFor(60000,{seed:11}));
const {stages,total,buildings}=readStages(D),districts=D.header.plan.districts.filter(d=>d.people);
const placed=D.header.population.placed,sum=districts.reduce((n,d)=>n+d.people,0);
let weight=0,allocated=0;
const expected=stages.map(()=>0);
for(const d of districts){
 const homes=buildings.filter(b=>b.district===d.id);
 weight+=d.people;
 const next=Math.round(placed*weight/sum),quota=next-allocated;
 allocated=next;
 for(let k=0;k<stages.length;k++)expected[k]+=Math.round(quota*homes.filter(b=>b.stage<=k).length/homes.length);
}
out({sum,placed,total,expected,people:stages.map(s=>s.people),standing:stages.map(s=>s.buildings),built:stages.map(s=>s.built)});
""", timeout=300)
    assert rows["sum"] == rows["placed"] + 1  # Independent rounding in this saved city.
    assert rows["people"] == rows["expected"]
    assert rows["people"][-1] == rows["placed"]
    assert rows["standing"] == [sum(rows["built"][:i+1]) for i in range(len(rows["built"]))]
    assert sum(rows["built"]) == rows["total"]


def test_the_hamlet_market_widens_on_its_own_ground_in_the_town():
    rows = run("""
const {datedStages}=await import('./web/cartovox-city-growth-view.js');
const {growthSteps}=await import('./web/city-growth.js');
const r=recipeFor(5000,{seed:1});
r.worldContext={version:1,design:{forest_fraction:.2,farm_fraction:.5},
 chronicle:{founded:812,present:1460,basis:'chronicle',events:[]}};
const D=await city.generateCity({version:1,recipe:r}),before=await doc.packForSave(D);
const growth=growthSteps(D),index=new Map(),map=datedStages(D,{index});
const area=ring=>Math.abs(ring.reduce((a,[x,y],i)=>{
 const [u,v]=ring[(i+1)%ring.length];return a+x*v-y*u;
},0))/2;
const sizes=growth.steps.map((step,k)=>{
 const squares=growth.marketsAt(k);
 assert.deepEqual(squares,map.marketsAt(k));
 assert.equal(squares.length,1);
 const {ring,site}=squares[0];
 return [area(ring),area(site)];
});
assert.deepEqual(await doc.packForSave(D),before);
out(sizes);
""")
    hamlet, market, present = rows
    assert 0 < hamlet[0] < market[0] == present[0]
    assert hamlet[1] == market[1] == present[0]
