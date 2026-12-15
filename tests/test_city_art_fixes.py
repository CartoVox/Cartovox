"""City art fixes (CS-2 part a): the farmland's wash edge, derived palettes' country
colours, the illustrated sheet's sea, seasons in town, per-style roofs, jetties and
compasses, chimneys and street ends, the sea's shallows and the tilted city's fronts."""
import math

from city_node import run


def test_derived_palettes_draw_their_country_in_their_own_colours():
    """Black and white drew yellow and green fields and trees, Blueprint the same: the
    derived palettes never set fields, trees, greens or hedges."""
    result = run("""
const st=await import('./web/cartovox-city-art-styles.js');
const rgb=c=>st.parseColour(c).slice(0,3);
const country=id=>{const s=st.styleFor(id);return [...s.fields,s.tree,s.treeDark,s.green,s.hedge,s.wards.garden,s.wards.park,s.countryside].map(rgb);};
out({bw:country('bw'),blueprint:country('blueprint'),painted:country('adventure')});
""")
    # Black and white: greys, every one.
    assert all(max(c) - min(c) <= 6 for c in result['bw']), result['bw']
    # Blueprint: its own blues.
    assert all(c[2] > c[0] + 20 and c[2] >= c[1] for c in result['blueprint']), result['blueprint']
    # A painted style keeps its greens.
    assert sum(c[1] > c[2] for c in result['painted']) >= len(result['painted']) - 1, result['painted']


def test_the_farmlands_edge_is_a_smooth_wash_not_squares():
    """The fields' edge stepped in 30 m squares (frayPieces). It is the country's colour
    washed over the fields along smooth lines of the farmland's reach now, the same
    operations on screen, in SVG and in PDF."""
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const st=await import('./web/cartovox-city-art-styles.js');
const svg=await import('./web/cartovox-city-art-svg.js');
const f=terrain.flatField({extent:[-1000,-1000,2000,2000],cellM:5,heightM:20});
const town=[Array.from({length:40},(_,k)=>[160*Math.cos(k/40*2*Math.PI),130*Math.sin(k/40*2*Math.PI)])];
const land=veg.countryside(f,town,f.extent,42,[]);
const box=[-1000,-1000,1000,1000],ops=veg.washOps(land.wash,box,'#e0e0c0',st.LAYERS.fields);
// Turns at the corners of each step's lines.
let right=0,total=0;
for(const step of land.wash.steps)for(const {ring} of step.rings){
 if(ring.length<12)continue;
 for(let k=0;k<ring.length;k++){
  const a=ring[(k+ring.length-1)%ring.length],b=ring[k],c=ring[(k+1)%ring.length];
  const u=[b[0]-a[0],b[1]-a[1]],v=[c[0]-b[0],c[1]-b[1]];
  const turn=Math.abs(Math.atan2(u[0]*v[1]-u[1]*v[0],u[0]*v[0]+u[1]*v[1]))*180/Math.PI;
  total++;if(turn>=70&&turn<=110)right++;
 }
}
// The composed share along a line out from the town: it rises smoothly to the country's.
const along=[];for(let x=150;x<=1000;x+=10)along.push(veg.washAt(land.wash,x,0));
let steps=0;for(let k=1;k<along.length;k++)steps=Math.max(steps,Math.abs(along[k]-along[k-1]));
const drawn=await svg.opsToSvg(ops,{box,width:400,height:400,style:'plan'});
out({ops:ops.length,steps:veg.WASH_STEPS,holes:ops.every(op=>op.holes),right,total,first:along[0],last:along[along.length-1],jump:steps,
 svg:(drawn.match(/evenodd/g)||[]).length});
""", timeout=300)
    assert result['ops'] == result['steps'] and result['holes'], result
    assert result['total'] > 200 and result['right'] / result['total'] < .05, result
    # The town's fields in their own colour, the far country in its own, and no step.
    assert result['first'] < .05 and result['last'] > .95, result
    assert result['jump'] < .2, result
    # The vector drawing holds the same washes, cut by their holes.
    assert result['svg'] >= result['steps'], result


def test_the_illustrated_sheet_of_a_saved_coast_town_has_its_sea():
    """A saved city has its terrain's files, not a decoded field: the illustrated sheet
    read no water from it and left a coast town's sea out."""
    result = run("""
const sheet=await import('./web/city-sheet.js');
const g=await city.generateCity({version:1,recipe:recipeFor(3500,{seed:13,waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:90}})});
const saved={header:g.header,chunks:g.chunks,terrainFiles:g.terrainFiles};
const [x,y,w,h]=g.header.frame.extent;
const features=sheet.cityFeatures(saved,[x,y,x+w,y+h],{fields:true});
out({water:features.filter(f=>f.properties.kind==='water').map(f=>f.properties.water_kind),fields:features.filter(f=>f.properties.kind==='field').length});
""", timeout=300)
    assert 'coast' in result['water'], result
    assert result['fields'] > 10, result


def test_winter_snows_the_streets_and_keeps_a_sepia_style_sepia():
    result = run("""
const st=await import('./web/cartovox-city-art-styles.js');
const rgb=c=>st.parseColour(c).slice(0,3),light=c=>{const [r,g,b]=rgb(c);return .3*r+.59*g+.11*b;};
const of=id=>st.styleFor(id);
out({summerRoad:light(of('adventure').road),winterRoad:light(of('adventure@winter').road),
 winterTrack:light(of('adventure@winter').track),summerTrack:light(of('adventure').track),
 oldPaper:rgb(of('old-map@winter').paper),oldRoad:rgb(of('old-map@winter').road),oldLand:rgb(of('old-map@winter').land),
 autumn:(of('adventure@autumn').treeTints||[]).length,spring:(of('adventure@spring').treeTints||[]).length,summer:(of('adventure').treeTints||[]).length,
 springGarden:rgb(of('adventure@spring').wards.garden),summerGarden:rgb(of('adventure').wards.garden)});
""")
    # Winter's snow lies on the streets and the roads out, not on the roofs alone.
    assert result['winterRoad'] > result['summerRoad'] + 8, result
    assert result['winterTrack'] > result['summerTrack'] + 8, result
    # The old map's winter stays in its sepia: warm, not blue-white.
    for c in (result['oldPaper'], result['oldRoad'], result['oldLand']):
        assert c[0] >= c[2] + 8, result
    # Spring's blossom and autumn's colours reach the town's own trees and gardens.
    assert result['autumn'] >= 2 and result['spring'] >= 1 and result['summer'] == 0, result
    assert result['springGarden'] != result['summerGarden'], result


def test_each_style_family_keeps_its_own_roofs_jetties_and_compass():
    result = run("""
const st=await import('./web/cartovox-city-art-styles.js');
const furn=await import('./web/cartovox-city-furniture.js');
const rgb=c=>st.parseColour(c).slice(0,3);
const kinds={};for(const id of ['adventure','old-map','engraved','survey','blueprint','bw','atlas-colour','night','plan'])kinds[id]=furn.compassKind(st.styleFor(id));
// Each rose's drawing: its points and rings, as many vertices as it has.
const shapes=new Set(['adventure','old-map','survey','atlas-colour'].map(id=>furn.compassRose({cx:0,cy:0,size:30,style:st.styleFor(id),family:'serif'}).reduce((n,o)=>n+(o.source?.rings||[]).reduce((m,r)=>m+r.length,0),0)));
out({kinds,shapes:shapes.size,
 slate:['old-map','engraved','parchment'].map(id=>rgb(st.styleFor(id).materials.slate.base)),
 timber:['survey','bw'].flatMap(id=>[rgb(st.styleFor(id).timber),rgb(st.styleFor(id).boat)]),
 landmark:st.styleFor('adventure').type.landmark.size});
""")
    k = result['kinds']
    assert k['old-map'] == k['engraved'] == 'engraved' and k['survey'] == k['bw'] == k['blueprint'] == 'arrow', k
    assert k['atlas-colour'] == 'star' and k['adventure'] == 'rose', k
    assert result['shapes'] == 4, result
    # Slate in a sepia style is sepia, not blue-grey.
    assert all(c[0] >= c[2] for c in result['slate']), result
    # Jetties and boats in an outline style are its greys, not brown timber.
    assert all(max(c) - min(c) <= 8 for c in result['timber']), result
    # A church's or a mill's name is readable.
    assert result['landmark'] >= 12, result


def test_streets_end_square_and_chimneys_stand_towards_a_gable():
    result = run("""
const idx=await import('./web/cartovox-city-index.js');
const paint=await import('./web/cartovox-city-paint.js');
const roofs=await import('./web/cartovox-city-art-roofs.js');
const st=await import('./web/cartovox-city-art-styles.js');
const g=await city.generateCity(inputFor(3000));
const d=g.header.plan.districts.find(d=>d.id!=='arterials');
const view=idx.indexChunk(doc.decodeChunk(g.chunks.get(d.id))),c=view.chunk,[ox,oy]=c.origin;
const box=[ox-1e5,oy-1e5,ox+1e5,oy+1e5];
const ops=paint.paint(view,'adventure','full',box,{ctx:{climate:'temperate'}});
const streets=ops.filter(o=>o.layer===st.LAYERS.streets&&o.kind==='lines'&&o.source.cls==='streets');
const joints=ops.filter(o=>o.layer===st.LAYERS.streets&&o.kind==='circles');
const t=c.buildings,items=[];for(let i=0;i<t.count;i++)items.push(i);
const style=st.styleFor('adventure');
const chimneys=roofs.paintBuildings(view,items,style,'full',{climate:'temperate'}).filter(o=>o.layer===st.LAYERS.roofDetail&&o.kind==='polygons'&&o.fill===st.mix(style.stone,style.roof,.3));
// Each chimney's distance from the middle of the building it stands on, against its length.
const centres=[];for(let i=0;i<t.count;i++){let x=0,y=0;const a=t.offsets[i],b=t.offsets[i+1];for(let v=a;v<b;v++){x+=t.coords[2*v];y+=t.coords[2*v+1];}centres.push([x/(b-a),y/(b-a)]);}
const off=[];
for(const op of chimneys)for(const sq of op.source.rings){
 const m=[(sq[0][0]+sq[2][0])/2,(sq[0][1]+sq[2][1])/2];
 off.push(Math.min(...centres.map(p=>Math.hypot(p[0]-m[0],p[1]-m[1]))));
}
off.sort((a,b)=>a-b);
out({caps:[...new Set(streets.map(o=>o.cap))],joints:joints.reduce((n,o)=>n+o.source.points.length/3,0),road:joints.every(o=>o.fill===style.road),
 chimneys:off.length,median:off[Math.floor(off.length/2)]});
""", timeout=300)
    # Square ends: a round end stood out past a narrower street it met as a blob.
    assert result['caps'] == ['butt'], result
    assert result['joints'] > 10 and result['road'], result
    # Chimneys towards the gable, not one square in the middle of every roof.
    assert result['chimneys'] > 20 and result['median'] > 1.5, result


def test_the_shallows_are_one_smooth_fall_of_light():
    """Four stacked strokes (150/70/28/9 m) drew the sea's shallows in four hard steps."""
    result = run("""
const ground=await import('./web/cartovox-city-art-ground.js');
const bands=ground.SHALLOWS;
// The light share at d metres from the shore: every band at least 2d wide lies there.
const at=d=>1-bands.filter(b=>b.width/2>d).reduce((p,b)=>p*(1-b.alpha),1);
const profile=[];for(let d=0;d<=100;d+=1)profile.push(at(d));
let jump=0;for(let k=1;k<profile.length;k++)jump=Math.max(jump,profile[k-1]-profile[k]);
out({n:bands.length,profile,jump,want:[0,20,45].map(d=>[at(d),ground.shallowLight(d)])});
""")
    assert result['n'] >= 12, result
    p = result['profile']
    assert all(p[k] >= p[k + 1] - 1e-9 for k in range(len(p) - 1)), p
    assert p[0] > .8 and p[-1] < .01, p
    assert result['jump'] < .05, result
    for got, want in result['want']:
        assert abs(got - want) < .08, result['want']


def test_the_tilted_citys_fronts_are_lit_by_the_way_they_face():
    """Seen whole, every front of the tilted city was one shade of beige."""
    result = run("""
const oblique=await import('./web/cartovox-city-oblique.js');
const w=80,h=80,pixels=new Uint8ClampedArray(w*h*4).fill(200),ground=new Float32Array(w*h).fill(10);
const lift=new Uint8Array(w*h),kind=new Uint8Array(w*h);
for(let y=30;y<50;y++)for(let x=30;x<50;x++){lift[y*w+x]=24;kind[y*w+x]=1;pixels.set([150,60,40,255],4*(y*w+x));}
const sheet={width:w,height:h,mpp:1,pixels,ground,lift,kind,faces:{facade:[230,220,200],wall:[160,150,140],earth:[90,70,50]}};
const pic=oblique.projectCity(sheet,{pitch:50,turn:45,plinth:false,sun:135});
const shades=new Set();
for(let i=0;i<pic.rgba.length;i+=4){const r=pic.rgba[i],g=pic.rgba[i+1],b=pic.rgba[i+2];if(pic.rgba[i+3]>250&&r-b>15&&r-b<40&&g>b)shades.add(Math.round(r/8));}
out({shades:[...shades].sort((a,b)=>a-b)});
""")
    # Turned 45 degrees the camera sees two fronts; one turned to the sun, one away.
    s = result['shades']
    assert len(s) >= 2 and (s[-1] - s[0]) * 8 >= 24, s


def test_a_pdf_keeps_a_holes_first_figure():
    """A hole's path ran on after the outline's closing 'h': 'h-103.8 -838 m' is one
    unknown operator to a PDF reader, so the wash's hole was lost and its fields covered
    over in the PDF (the SVG and the screen were right)."""
    result = run("""
const pdf=await import('./web/cartovox-city-art-pdf.js');
const png=await import('./web/cartovox-city-art-png.js');
const zlib=await import('node:zlib');
const op={layer:1,kind:'polygons',fill:'#c3d29f',alpha:.5,source:{rings:[[[-100,-100],[100,-100],[100,100],[-100,100]]]},holes:[[[-50,-50],[50,-50],[50,50],[-50,50]]]};
const bytes=Buffer.from(png.joinBytes(await pdf.opsToPdf([{size:[595.28,841.89],map:[28,28,539,785],box:[-100,-100,100,100],ops:[op],paper:'#ffffff',pageOps:[]}],{})));
const text=[];let at=0;
for(;;){const s=bytes.indexOf('stream',at);if(s<0)break;const start=bytes.indexOf('\\n',s)+1,end=bytes.indexOf('endstream',start);
 try{text.push(zlib.inflateSync(bytes.subarray(start,end)).toString('latin1'));}catch{}at=end+9;}
const all=text.join('\\n');
out({fill:all.includes('f*'),runOn:/h-?\\d/.test(all),holeStart:/-50 -50 m|-50 50 m/.test(all.replace(/\\.0+\\b/g,''))});
""")
    assert result['fill'] and not result['runOn'], result
