"""The tilted city's camera (web/cartovox-city-oblique.js projectCity): the plan turned
and tilted, the ground in relief, buildings standing with their fronts, a plinth under
the cut ground, all without a canvas, so it runs in Node."""
from city_node import run

SHEET = """
const oblique=await import('./web/cartovox-city-oblique.js');
// A sheet of w x h pixels at 1 m a pixel: grey ground at 10 m, nothing standing.
function sheetOf(w,h,{building=null}={}){
 const pixels=new Uint8ClampedArray(w*h*4).fill(200),ground=new Float32Array(w*h).fill(10);
 const lift=new Uint8Array(w*h),kind=new Uint8Array(w*h);
 if(building){
  const [x0,y0,x1,y1,metres]=building;
  for(let y=y0;y<y1;y++)for(let x=x0;x<x1;x++){lift[y*w+x]=metres*2;kind[y*w+x]=1;pixels.set([150,60,40,255],4*(y*w+x));}
 }
 return {width:w,height:h,mpp:1,pixels,ground,lift,kind,faces:{facade:[230,220,200],wall:[160,150,140],earth:[90,70,50]}};
}
"""


def test_straight_down_is_the_plan_and_a_turn_swaps_its_sides():
    got = run(SHEET + """
const flat=oblique.projectCity(sheetOf(40,20),{pitch:0,turn:0,plinth:false});
const turned=oblique.projectCity(sheetOf(40,20),{pitch:0,turn:90,plinth:false});
out({flat:[flat.width,flat.height],turned:[turned.width,turned.height]});
""")
    # Within the pixel of sky the picture keeps round what was painted.
    assert abs(got['flat'][0] - 40) <= 2 and abs(got['flat'][1] - 20) <= 2, got
    assert abs(got['turned'][0] - 20) <= 2 and abs(got['turned'][1] - 40) <= 2, got


def test_a_tilt_foreshortens_the_ground_and_a_plinth_stands_under_it():
    got = run(SHEET + """
const bare=oblique.projectCity(sheetOf(60,60),{pitch:60,plinth:false});
const slab=oblique.projectCity(sheetOf(60,60),{pitch:60,plinth:true});
out({bare:bare.height,slab:slab.height,earth:[...slab.rgba.subarray(4*((slab.height-2)*slab.width+30),4*((slab.height-2)*slab.width+30)+3)]});
""")
    # cos 60 = 0.5: sixty rows of ground stand thirty high.
    assert 29 <= got['bare'] <= 33, got
    assert got['slab'] > got['bare'] + 2, got
    # The plinth is the cut ground's colour, not the map's.
    assert got['earth'][0] < 120 and got['earth'][0] > got['earth'][2], got


def test_a_building_stands_with_a_lit_front():
    got = run(SHEET + """
const plain=oblique.projectCity(sheetOf(60,60),{pitch:50,plinth:false});
const built=oblique.projectCity(sheetOf(60,60,{building:[20,20,40,40,12]}),{pitch:50,plinth:false});
const taller=oblique.projectCity(sheetOf(60,60,{building:[20,20,40,40,12]}),{pitch:50,raise:2,plinth:false});
let front=0;
for(let i=0;i<built.rgba.length;i+=4)if(built.rgba[i]>170&&built.rgba[i]<235&&built.rgba[i+2]<200&&built.rgba[i]-built.rgba[i+2]>15)front++;
out({plain:plain.height,built:built.height,taller:taller.height,front});
""")
    # Twelve metres at 1 m a pixel lift the roof twelve pixels above the far ground's line.
    assert got['built'] >= got['plain'] and got['taller'] > got['built'], got
    # The front is drawn in the facade colour.
    assert got['front'] > 40, got


def test_building_heights_follow_kind_storeys_and_floor():
    got = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
out({house:oblique.buildingHeight('house',1,80),tall:oblique.buildingHeight('house',4,80),
     stall:oblique.buildingHeight('stall',1,20),church:oblique.buildingHeight('church',1,1200),
     chapel:oblique.buildingHeight('church',1,100)});
""")
    assert got['stall'] < got['house'] < got['tall']
    assert got['chapel'] < got['church'] <= 38
    assert abs(got['tall'] - (4 * 3.2 + 1.8)) < 1e-6
