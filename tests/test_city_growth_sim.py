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
let wet=0,steep=0,count=[0,0,0];
for(let i=0;i<n;i++)if(foot.inside[i]){
 if(grid.water[i])wet++;
 if(!grid.buildable[i])steep++;
 count[foot.era[i]]++;
}
out({wet,steep,count,edge:sim.erasGrowFromEdge(foot),nucleusEra:foot.era[cellOf([0,0])],
 reached:foot.reached,added:foot.added});
""")
    assert rows['wet'] == 0 and rows['steep'] == 0
    assert rows['edge'] is True and rows['nucleusEra'] == 0 and rows['reached']
    # Every era added ground, and the eras' cells are the ones it says it added.
    assert all(c > 0 for c in rows['count']) and rows['count'] == rows['added']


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
for(let i=0;i<n;i++)if(foot.inside[i]&&foot.era[i]===0){const p=xy(i);x0=Math.min(x0,p[0]);x1=Math.max(x1,p[0]);y0=Math.min(y0,p[1]);y1=Math.max(y1,p[1]);cells++;}
const box=((x1-x0)/cell+1)*((y1-y0)/cell+1);
// Later eras: not a rectangle round the founding.
let lx0=Infinity,lx1=-Infinity,ly0=Infinity,ly1=-Infinity,later=0;
for(let i=0;i<n;i++)if(foot.inside[i]){const p=xy(i);lx0=Math.min(lx0,p[0]);lx1=Math.max(lx1,p[0]);ly0=Math.min(ly0,p[1]);ly1=Math.max(ly1,p[1]);later++;}
out({fill:cells/box,long:(x1-x0)/(y1-y0),laterFill:later/(((lx1-lx0)/cell+1)*((ly1-ly0)/cell+1)),edge:sim.erasGrowFromEdge(foot)});
""")
    # The founding fills its box; it runs along the east-west road, twice as long as wide.
    assert rows['fill'] > .95 and rows['long'] > 1.6, rows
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
out({ford:a.layout.growth,grid:g.layout.growth.planned,same:JSON.stringify(a.layout)===JSON.stringify(b.layout)});
""", timeout=300)
    assert rows['ford']['nucleus']['kind'] == 'ford' and rows['ford']['planned'] is False
    assert all(c > 0 for c in rows['ford']['cells'])
    assert rows['grid'] is True and rows['same'] is True
