"""Animated town frames (TT-7, web/cartovox-city-animate.js): a coast town's frames are
the same for the same seed and differ for another, a loop's frame after its last is its
first, the scene's memory is the frame's and not the clip's, and every effect moves
something on the town's own water, houses and lights."""
import json

from city_node import run

COAST = "{version:1,basis:'authored',surface:'coast',bearingDeg:30}"

SCENE = f"""
const tiles=await import('./web/cartovox-city-tiles.js');
const A=await import('./web/cartovox-city-animate.js');
const crypto=await import('node:crypto');
const hash=a=>crypto.createHash('sha256').update(a).digest('hex').slice(0,16);
const g=await city.generateCity(inputFor(6000,{{seed:7,waterSystem:{COAST}}}));
const view=tiles.loadDocView(g.header,{{terrain:{{height:g.terrainFiles.height,water:g.terrainFiles.water}},chunks:Object.fromEntries(g.chunks)}});
const [x,y,w,h]=g.header.frame.extent,W=320,H=180,box=A.frameBox([x,y,x+w,y+h],W,H);
const features=tiles.areaFeatures(view,box,{{classes:['buildings']}});
// A day picture of sand and sea, and a night picture with a lamp at every tenth pixel.
const day=new Uint8ClampedArray(W*H*4),night=new Uint8ClampedArray(W*H*4);
for(let i=0;i<W*H;i++){{day.set([200,184,150,255],i*4);night.set(i%10?[30,34,60,255]:[255,210,122,255],i*4);}}
const scene=(options={{}})=>A.prepareScene({{box,width:W,height:H,features,day,night,options:{{seconds:2,fps:10,...options}}}});
"""


def test_the_frame_box_fills_the_frame_and_keeps_the_area():
    result = run("""
const A=await import('./web/cartovox-city-animate.js');
out({tall:A.frameBox([0,0,100,400],1920,1080),wide:A.frameBox([0,0,1000,10],1280,720),
 frames:A.frameCount(10,30),sizes:A.SIZES});
""")
    x0, y0, x1, y1 = result['tall']
    assert (x1 - x0) / (y1 - y0) == 1920 / 1080 and y0 == 0 and y1 == 400 and x0 < 0 < 100 < x1
    x0, y0, x1, y1 = result['wide']
    assert round((x1 - x0) / (y1 - y0), 6) == round(1280 / 720, 6) and x0 == 0 and x1 == 1000
    assert result['frames'] == 300 and result['sizes']['1080p'] == [1920, 1080]


def test_the_same_seed_draws_the_same_frames_and_a_loop_runs_into_itself():
    result = run(SCENE + """
const rows={};
for(const weather of A.WEATHER){
 const a=scene({weather,seed:3}),b=scene({weather,seed:3}),c=scene({weather,seed:4});
 const frame=k=>s=>hash(A.drawFrame(s,k));
 rows[weather]={same:frame(7)(a)===frame(7)(b),other:frame(7)(a)!==frame(7)(c),
  seam:hash(A.drawFrame(a,a.frames))===hash(A.drawFrame(a,0)),moves:frame(0)(a)!==frame(5)(a)};
}
// A clip that ends (no loop) goes from day to night and does not come back.
const once=scene({loop:false});
rows.once={start:A.nightAt(once,A.phaseOf(once,0)),end:A.nightAt(once,A.phaseOf(once,once.frames-1))};
out(rows);
""")
    for weather in ('clear', 'rain', 'snow', 'storm'):
        assert result[weather] == {'same': True, 'other': True, 'seam': True, 'moves': True}, (weather, result)
    assert result['once'] == {'start': 0, 'end': 1}


def test_memory_is_the_frame_s_not_the_clip_s():
    result = run(SCENE + """
const short=scene({seconds:2}),long=scene({seconds:60,fps:30});
const frame=new Uint8ClampedArray(W*H*4);
A.drawFrame(short,1,frame);
for(let k=0;k<long.frames;k+=97)A.drawFrame(long,k,frame);
out({short:A.sceneBytes(short),long:A.sceneBytes(long),frames:long.frames,picture:W*H*4});
""")
    assert result['frames'] == 1800
    # Two pictures, a frame's masks and glows: a few pictures' worth, whatever the length.
    assert result['long'] == result['short'] < 8 * result['picture'], result


def test_each_effect_moves_the_town_s_own_water_smoke_and_lights():
    result = run(SCENE + """
const base={clouds:false,shimmer:false,waves:false,smoke:false,night:false,seed:5};
const changed=(options,k)=>{
 const s=scene({...base,...options}),a=A.drawFrame(s,0),b=A.drawFrame(s,k);
 let n=0,wet=0;
 for(let i=0;i<W*H;i++){const d=Math.abs(a[i*4]-b[i*4])+Math.abs(a[i*4+2]-b[i*4+2]);if(d>2){n++;if(s.water[i])wet++;}}
 return {n,wet};
};
const s=scene({...base});
const still=hash(A.drawFrame(s,0))===hash(A.drawFrame(s,9));
// Night falls in the middle of a loop: the lamps are lit there.
const lit=scene({...base,night:true}),noon=A.drawFrame(lit,0),midnight=A.drawFrame(lit,lit.frames/2);
let warm=0,bright=0,dim=0;for(let i=0;i<W*H;i++){if(i%10===0&&midnight[i*4]>midnight[i*4+2]+40)warm++;bright+=noon[i*4+1];dim+=midnight[i*4+1];}
out({still,water:s.wet.length,chimneys:s.chimneys.length,
 shimmer:changed({shimmer:true},3),waves:changed({waves:true},3),smoke:changed({smoke:true},3),
 clouds:changed({clouds:true},6),warm,dark:dim<bright*.7});
""")
    assert result['still'], 'with every effect off a frame does not move'
    assert result['water'] > 1000 and result['chimneys'] > 20, result
    # Shimmer and waves move only the water; smoke and clouds move the town.
    for name in ('shimmer', 'waves'):
        assert result[name]['n'] > 50 and result[name]['wet'] == result[name]['n'], (name, result)
    assert result['smoke']['n'] > 50 and result['smoke']['wet'] < result['smoke']['n'], result
    assert result['clouds']['n'] > 1000, result
    assert result['warm'] > 100 and result['dark'], result
