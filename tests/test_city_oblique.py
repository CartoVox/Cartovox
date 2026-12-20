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


def test_heights_follow_the_kind_of_building():
    got = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
const h=(kind,storeys=1,area=120)=>oblique.buildingHeight(kind,storeys,area);
out({house:h('house',2),keep:h('keep',6),tower:h('tower',4),barn:h('barn'),hall:h('hall'),mill:h('mill'),
     chapel:h('chapel',1,100),church:h('church',1,100),gatehouse:h('gatehouse',1)});
""")
    # A keep of six floors stands over every two-storey house, a barn's one floor over a cottage's.
    assert got['keep'] > got['tower'] > got['house']
    assert got['barn'] > 3.2 + 1.8 and got['hall'] > got['barn'] - 2
    assert got['chapel'] < got['church'] and got['gatehouse'] >= 11


def test_a_sky_stands_behind_the_city_and_the_sun_lights_the_fronts_turned_to_it():
    got = run(SHEET + """
const sheet=()=>sheetOf(60,60,{building:[20,20,40,40,12]});
const none=oblique.projectCity(sheet(),{pitch:50,plinth:false});
const day=oblique.projectCity(sheet(),{pitch:50,plinth:false,sky:'day'});
const night=oblique.projectCity(sheet(),{pitch:50,plinth:false,sky:'night'});
const corner=p=>[...p.rgba.subarray(0,4)];
const mean=p=>{let s=0,n=0;for(let i=0;i<p.rgba.length;i+=4)if(p.rgba[i+3]){s+=p.rgba[i]+p.rgba[i+1]+p.rgba[i+2];n++;}return s/n;};
out({none:corner(none),day:corner(day),bright:mean(day),dark:mean(night),
     south:oblique.frontLight(0,180,10),north:oblique.frontLight(0,0,10),turned:oblique.frontLight(180,0,10),
     high:oblique.frontLight(0,180,80),flat:oblique.frontLight(0,180,null)});
""")
    # No sky: the picture stands on nothing, as before. A clear day: blue above.
    assert got['none'][3] == 0
    assert got['day'][3] == 255 and got['day'][2] > got['day'][0]
    assert got['dark'] < got['bright'] * 0.7
    # The camera faces north up the plan, so it sees the south fronts: lit by a southern sun.
    assert got['south'] > 1 > got['north'] and abs(got['turned'] - got['south']) < 1e-9
    # A high sun lights every side nearly alike; an overcast sky exactly alike.
    assert got['south'] > got['high'] > 1 and got['flat'] == 1


def test_isometric_camera_matches_scene_hero_render():
    """TT-5: the city isometric camera shares projection, vertical ratio and sun-corner
    selection with Scene Studio's hero render (web/scene-iso.js)."""
    got = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
const {createRequire}=await import('node:module');
const sceneIso=createRequire(import.meta.url)('./web/scene-iso.js');
const pts=[];
for(let k=0;k<4;k++){
 const c=[1,0,-1,0][k],s=[0,1,0,-1][k];
 const x=17,y=-9,z=11.5;
 const rx=c*x-s*y,ry=s*x+c*y;
 const want=sceneIso.project(rx,ry,z);
 const have=oblique.isoProjectPoint(x,y,z,k);
 pts.push({k,dx:Math.abs(want[0]-have[0]),dy:Math.abs(want[1]-have[1])});
}
const best=[0,45,90,135,180,225,270,315].map(az=>({az,want:sceneIso.bestTurn(az),have:oblique.isoBestCorner(az)}));
out({kzDiff:Math.abs(oblique.ISO_CAMERA.kz-sceneIso.KZ),pitch:oblique.ISO_CAMERA.pitch,
     cornersMatch:JSON.stringify(oblique.ISO_CAMERA.corners)===JSON.stringify(sceneIso.CORNERS),
     pts,best});
""")
    assert got['kzDiff'] < 1e-12 and got['pitch'] == 60 and got['cornersMatch'], got
    assert all(p['dx'] < 1e-9 and p['dy'] < 1e-9 for p in got['pts']), got['pts']
    assert all(b['want'] == b['have'] for b in got['best']), got['best']


def test_building_heights_follow_lane_d_purposes():
    """TT-5: Lane D building uses drive real architectural heights while keeping legacy
    kind heights unchanged when `use` is omitted."""
    got = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
const h=(kind,storeys,area,use)=>oblique.buildingHeight(kind,storeys,area,use);
out({
 cathedral:h('church',1,900,'cathedral'),
 church:h('church',1,300,'church'),
 townHall:h('hall',2,250,'town_hall'),
 manor:h('house',2,180,'manor'),
 townhouse:h('house',2,70,'townhouse'),
 cottage:h('house',1,50,'cottage'),
 hovel:h('house',1,35,'hovel'),
 ruin:h('house',2,80,'ruin'),
 legacy:h('house',2,80),
 legacyNull:h('house',2,80,null),
});
""")
    assert got['cathedral'] > got['church'] > got['townHall'] > got['manor'], got
    assert got['manor'] > got['townhouse'] > got['cottage'] > got['hovel'] > got['ruin'], got
    assert got['legacy'] == got['legacyNull'], got


def test_isometric_projection_casts_3d_shadows_and_pitches_roofs():
    """TT-5: isometric projection uses 2:1 dimetric geometry, pitched 3D roof heights
    (lift > eaves) and real O(W*H) 3D cast shadows that respond to sun & shadows flag."""
    got = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
const w=80,h=80;
const pixels=new Uint8ClampedArray(w*h*4).fill(210);
for(let i=3;i<pixels.length;i+=4)pixels[i]=255;
const ground=new Float32Array(w*h).fill(10);
const lift=new Uint16Array(w*h),eaves=new Uint16Array(w*h),kind=new Uint8Array(w*h);
// One 20x12 m gabled house: eaves 8 m (80 dm), ridge 12 m (120 dm) along x.
for(let y=34;y<46;y++)for(let x=30;x<50;x++){
 const frac=1-Math.abs((y-39.5)/6);
 const hm=8+4*Math.max(0,frac);
 lift[y*w+x]=Math.round(hm/oblique.LIFT_SCALE);
 eaves[y*w+x]=Math.round(8/oblique.LIFT_SCALE);
 kind[y*w+x]=1;
 pixels.set([175,82,56,255],4*(y*w+x));
}
const sheet={width:w,height:h,mpp:1,pixels,ground,lift,eaves,kind,liftScale:oblique.LIFT_SCALE,faces:oblique.faceColours('plan')};
const lit=oblique.projectCity(sheet,{camera:'isometric',corner:0,plinth:false,sun:315,shadows:true});
const noShadow=oblique.projectCity(sheet,{camera:'isometric',corner:0,plinth:false,sun:315,shadows:false});
const overcast=oblique.projectCity(sheet,{camera:'isometric',corner:0,plinth:false,sun:315,sky:'overcast',shadows:true});
const luma=p=>{let s=0,n=0;for(let i=0;i<p.rgba.length;i+=4)if(p.rgba[i+3]>240){s+=p.rgba[i]+p.rgba[i+1]+p.rgba[i+2];n++;}return s/Math.max(1,n);};
let darkGround=0;
for(let i=0;i<lit.rgba.length;i+=4){
 if(lit.rgba[i+3]>240&&lit.rgba[i]<185&&Math.abs(lit.rgba[i]-lit.rgba[i+2])<10)darkGround++;
}
const shadowField=oblique.castShadowField(ground,lift,w,h,1,10,1,1,oblique.LIFT_SCALE,315,40);
// SE of the house (x=52, y=47) lies in shadow; NW of the house (x=24, y=28) is sunlit.
out({
 camera:lit.camera,pitch:lit.pitch,turn:lit.turn,corner:lit.corner,
 lumaShadow:luma(lit),lumaNoShadow:luma(noShadow),darkGround,
 seShadow:shadowField[47*w+52],nwShadow:shadowField[28*w+24],
 overcastOk:overcast.width>50,
});
""")
    assert got['camera'] == 'isometric' and got['pitch'] == 60 and got['turn'] == 45 and got['corner'] == 'south-east', got
    # SE ground behind the house receives a positive shadow height; NW ground is unshadowed.
    assert got['seShadow'] > 1.0 and got['nwShadow'] < 0, got
    # Real 3D cast shadow visibly darkens ground behind the building compared to shadows=false.
    assert got['lumaShadow'] < got['lumaNoShadow'] - 1.5 and got['darkGround'] > 20, got
    assert got['overcastOk']


def test_look_forms_and_face_colours_follow_the_city_look():
    """TT-5: roof forms (lane F) and facade/wall/earth/shadow colours follow the city's look."""
    got = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
// Synthetic chunk with 40 houses + 1 tower + 1 cathedral.
const n=42;
const chunk={
 district:'d1',
 enums:{'buildings.kind':['house','tower','church'],'buildings.roof':['gable'],'buildings.use':['house','tower','cathedral']},
 buildings:{
  count:n,
  serial:Uint32Array.from({length:n},(_,i)=>i+1),
  kind:Uint8Array.from({length:n},(_,i)=>i===40?1:i===41?2:0),
  roof:new Uint8Array(n),
 },
 extra:[['buildings.use','u8',Uint8Array.from({length:n},(_,i)=>i===40?1:i===41?2:0)]],
};
const norseForms=[];
for(let i=0;i<40;i++)norseForms.push(oblique.resolveRoofForm(chunk,i,'adventure~norse','house'));
out({
 norseTurf:norseForms.filter(f=>f==='turf').length,
 norseGable:norseForms.filter(f=>f==='gable').length,
 norseTower:oblique.resolveRoofForm(chunk,40,'adventure~norse','tower'),
 planTower:oblique.resolveRoofForm(chunk,40,'plan','tower'),
 cathedral:oblique.resolveRoofForm(chunk,41,'plan','cathedral'),
 ruinMood:oblique.resolveRoofForm(chunk,0,'plan~~ruin:1','house'),
 planFace:oblique.faceColours('plan'),
 bpFace:oblique.faceColours('blueprint'),
 nightFace:oblique.faceColours('night'),
 norseFace:oblique.faceColours('adventure~norse'),
});
""")
    assert got['norseTurf'] > 0 and got['norseGable'] > 0, got
    assert got['norseTower'] == 'cone' and got['planTower'] == 'flat', got
    assert got['cathedral'] == 'dome' and got['ruinMood'] == 'ruin', got
    # Blueprint is blue-dominant, night has windowGlow, norse walls are timber rather than stone.
    assert got['bpFace']['facade'][2] > got['bpFace']['facade'][0], got['bpFace']
    assert got['nightFace']['windowGlow'] is not None, got['nightFace']
    assert got['norseFace']['wall'] != got['planFace']['wall'], (got['norseFace'], got['planFace'])


def test_a_plain_slope_rising_away_has_no_dark_speckle():
    """A paved square on ground rising away from the camera climbs more than a row per
    sample at high relief; the gap down to what is already drawn is that slope's own
    top, never the dark cut side (which, outlined, left a grid of black squares)."""
    got = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
const w=120,h=120;
const pixels=new Uint8ClampedArray(w*h*4);
for(let i=0;i<w*h;i++)pixels.set([214,204,184,255],4*i);
const ground=new Float32Array(w*h);
// Higher to the north-west: rising away from the south-east camera at a 0.3 grade.
for(let y=0;y<h;y++)for(let x=0;x<w;x++)ground[y*w+x]=.3*((w-x)+(h-y))/2;
const sheet={width:w,height:h,mpp:1,pixels,ground,lift:new Uint16Array(w*h),eaves:new Uint16Array(w*h),
 kind:new Uint8Array(w*h),liftScale:oblique.LIFT_SCALE,faces:oblique.faceColours('plan')};
const share={};
for(const relief of [2,5]){
 const pic=oblique.projectCity(sheet,{camera:'isometric',corner:0,sun:315,shadows:false,relief});
 const W=pic.width,H=pic.height,l=[];
 for(let y=Math.floor(H*.3);y<H*.6;y++)for(let x=Math.floor(W*.35);x<W*.65;x++){
  const p=4*(y*W+x);if(pic.rgba[p+3]>250)l.push(pic.rgba[p]+pic.rgba[p+1]+pic.rgba[p+2]);
 }
 const med=[...l].sort((a,b)=>a-b)[l.length>>1];
 share[relief]={n:l.length,dark:l.filter(v=>v<med*.85).length/l.length};
}
out(share);
""")
    for relief, s in got.items():
        assert s['n'] > 1000, got
        # Before the fix: 23% of this square was dark speckle at relief 5.
        assert s['dark'] < .01, (relief, got)
