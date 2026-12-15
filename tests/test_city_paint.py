"""City art: paint operations per style, level of detail, labels, furniture and the export
sinks (web/cartovox-city-paint.js, -tiles.js, -labels.js, -furniture.js, -art-*.js)."""
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from city_node import run

# A city with a river, loaded the way a tile worker holds it.
LOADED = """
const paint=await import('./web/cartovox-city-paint.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const generated=await wholeTown(inputFor(20000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const files={terrain:{height:generated.terrainFiles.height,water:generated.terrainFiles.water},chunks:Object.fromEntries(generated.chunks)};
const view=tiles.loadDocView(generated.header,files);
const zmax=tiles.maxZoom(generated.header);
const centre=z=>{const n=2**z,[sx,sy,side]=tiles.tileSquare(generated.header),size=side/n;return [Math.floor(-sx/size),Math.floor(-sy/size)];};
"""


def test_screen_detail_uses_loaded_building_counts_and_device_pixels():
    result = run(LOADED + """
// A 10 m pitch reaches the threshold at four metres per device pixel.
const band=(mpp,dpr=1)=>paint.detailFor({mpp,dpr,density:10000});
assert.equal(band(4),'buildings');
assert.equal(band(4.01),'overview');
assert.equal(band(8,2),'buildings');
assert.equal(band(.2),'full');
assert.equal(paint.detailFor({mpp:2,dpr:1,density:62500}),'blocks');
const d=view.header.plan.districts.find(d=>view.buildingCounts[d.id]>0), [x,y,r,b]=d.bbox;
const counts=view.buildingCounts;
assert.equal(counts[d.id],view.chunks.get(d.id).chunk.buildings.count);
// Empty network districts must not dilute the density of a town.
const ds=[d,{id:'road',bbox:[0,0,1e6,1e6]}];
assert.equal(tiles.buildingDensity(ds,counts),counts[d.id]*1e6/((r-x)*(b-y)));
const [tx,ty]=centre(1);
const sheet=tiles.tileOps(view,1,tx,ty,'plan');
assert.equal(sheet.lod,paint.lodFor(sheet.mpp));
const {ops,lod}=tiles.tileOps(view,1,tx,ty,'plan',{labels:false});
assert.notEqual(lod,sheet.lod);
out({lod,roofs:ops.some(o=>o.layer===styles.LAYERS.buildings)});
""")
    assert result == {"lod": "buildings", "roofs": True}


def test_overview_roofs_share_one_plain_silhouette_per_district_revision():
    result = run(LOADED + """
const masses=(lod='overview')=>tiles.tileOps(view,0,0,0,'plan',{lod}).ops.filter(o=>o.roofMass);
const first=masses(),again=masses('blocks');
assert.equal(first.length,Object.values(view.buildingCounts).filter(Boolean).length);
for(const [i,op] of first.entries()){
 assert.equal(op.fill,styles.styleFor('plan').roof);
 assert.equal(op.layer,styles.LAYERS.buildings);
 assert.equal(op.source,again[i].source);
 assert.equal(op.source.items.length,op.source.chunk.buildings.count);
 assert.ok(!op.stroke&&!op.texture&&!op.offset);
}
const districtId=first[0].source.chunk.district;
tiles.updateDistrict(view,{districtId,bytes:files.chunks[districtId],sha256:'e'.repeat(64)});
const changed=masses();
assert.notEqual(changed[0].source,first[0].source);
assert.equal(changed[0].source, masses()[0].source);
out({close:masses('buildings').length});
""")
    assert result == {"close": 0}


def test_each_level_of_detail_draws_its_own_layers():
    result = run(LOADED + """
const bands={};
for(let z=0;z<=zmax;z++){
 const [x,y]=centre(z);
 // Force each band independently of the fixture's density.
 const {ops,lod,mpp}=tiles.tileOps(view,z,x,y,'plan',{lod:paint.lodFor(tiles.tileBox(view.header,z,x,y).mpp)});
 const layers=[...new Set(ops.map(op=>op.layer))].sort((a,b)=>a-b);
 const kinds=[...new Set(ops.map(op=>op.kind))].sort();
 (bands[lod]||(bands[lod]=[])).push({z,mpp,layers,kinds,textures:ops.filter(o=>o.texture).length});
}
assert.equal(paint.lodFor(10),'overview');assert.equal(paint.lodFor(2),'blocks');assert.equal(paint.lodFor(.5),'buildings');assert.equal(paint.lodFor(.1),'full');
// The tile key names the revision and the chunk's sha256 of every district a tile touches.
const key=tiles.tileKey(generated.header,'plan',0,0,0);
const header2=structuredClone(generated.header);header2.plan.districts[0].revision=3;
const header3=structuredClone(generated.header);header3.plan.districts[0].sha256='f'.repeat(64);
out({bands,zmax,key,key2:tiles.tileKey(header2,'plan',0,0,0),key3:tiles.tileKey(header3,'plan',0,0,0),sha:generated.header.plan.districts[0].sha256,layers:paint.LAYERS});
""")
    L, bands = result['layers'], result['bands']
    assert set(bands) == {'overview', 'blocks', 'buildings', 'full'}
    for tile in bands['overview'] + bands['blocks']:
        assert L['buildings'] in tile['layers'] and L['roofDetail'] not in tile['layers']
    assert all(L['buildings'] in t['layers'] for t in bands['buildings'])
    assert all(L['roofDetail'] not in t['layers'] for t in bands['buildings'])
    assert any(L['roofDetail'] in t['layers'] and t['textures'] for t in bands['full'])
    assert all(L['water'] in t['layers'] and L['symbols'] in t['layers'] for t in bands['overview'])
    assert any('text' in t['kinds'] for t in bands['buildings'])
    # z0 is the whole city in one tile.
    assert bands['overview'][0]['z'] == 0
    sha12 = result['sha'][:12]
    assert result['key'] == f'plan|0/0/0|d1@0#{sha12}' and result['key2'] == f'plan|0/0/0|d1@3#{sha12}'
    assert result['key3'] == 'plan|0/0/0|d1@0#ffffffffffff'
    assert result['zmax'] >= 6


def test_close_up_the_roofs_read_before_their_shadows():
    result = run(LOADED + """
const shadows=mpp=>{
 const out=[];
 for(const id of styles.STYLE_IDS){
  const {ops}=tiles.opsForBox(view,[-60,-60,60,60],mpp,id,{labels:false,relief:false});
  for(const op of ops)if(op.layer===styles.LAYERS.shadows&&op.offset)out.push({px:op.offset[0]/mpp,alpha:op.alpha??1});
 }
 return out;
};
out({street:shadows(.35),near:shadows(.12),far:shadows(.9)});
""")
    street, near, far = result['street'], result['near'], result['far']
    assert street and near and far
    # A tall house's shadow runs about seven pixels at street zoom before; now at most six,
    # and lighter the closer the view.
    assert max(s['px'] for s in street + near) <= 6.2
    assert max(s['alpha'] for s in near) < max(s['alpha'] for s in street) < 1
    # From further off a shadow keeps its length in metres.
    assert max(s['px'] for s in far) < 6.2 and min(s['alpha'] for s in far) > .9


def test_every_style_paints_every_level_with_valid_colours():
    result = run(LOADED + """
const textures=await import('./web/cartovox-city-art-textures.js');
const colour=/^(#[0-9a-f]{6}|#[0-9a-f]{3}|rgba?\\([0-9., ]+\\))$/i;
const report={};
for(const style of styles.STYLE_IDS){
 const counts={};
 for(const z of [0,2,4,zmax-1]){
  const [x,y]=centre(z);
  const {ops,lod}=tiles.tileOps(view,z,x,y,style,{lod:paint.lodFor(tiles.tileBox(view.header,z,x,y).mpp)});
  for(const op of ops){
   for(const key of ['fill','stroke'])if(op[key])assert.match(op[key],colour,`${style} ${op.kind} ${key} ${op[key]}`);
   if(op.kind==='polygons'||op.kind==='lines'||op.kind==='circles')assert.ok(op.fill||op.stroke||op.texture,`${style} ${op.kind} draws nothing`);
   for(const key of ['fill','stroke'])assert.ok(op[key]===undefined||op[key]===null||typeof op[key]==='string',`${style} ${key}`);
   if(op.texture)textures.texture(style,op.texture);
   if(op.kind==='text')for(const item of op.items)assert.ok(item.size>0&&item.width>0&&item.text.length,style);
  }
  counts[lod]=ops.length;
 }
 report[style]=counts;
}
out({report,featured:styles.FEATURED_STYLES,ids:styles.STYLE_IDS});
""")
    ids = result['ids']
    assert len(ids) >= 17
    assert result['featured'] == ['plan', 'verdigris', 'madder', 'saffron', 'iris', 'lichen', 'slate', 'copper', 'blush', 'night']
    for name in ('ink-and-wash', 'atlas-colour', 'survey', 'adventure', 'engraved', 'tabletop', 'blueprint', 'night'):
        assert name in ids
    for style, counts in result['report'].items():
        assert {'overview', 'full'} <= set(counts), (style, counts)
        assert all(n > 3 for n in counts.values()), (style, counts)


def test_roof_materials_follow_climate_ward_and_kind():
    result = run(LOADED + """
const roofs=await import('./web/cartovox-city-art-roofs.js');
const chunk=view.chunks.get('d1').chunk;
const count=ctx=>{const m=roofs.chunkMaterials(chunk,ctx),c={};for(const i of m)c[styles.MATERIALS[i]]=(c[styles.MATERIALS[i]]||0)+1;return c;};
const temperate=count({climate:'temperate',core:[0,0],reach:600});
const again=count({climate:'temperate',core:[0,0],reach:600});
const hot=count({climate:'hot',core:[0,0],reach:600}),cold=count({climate:'cold',core:[0,0],reach:600});
const churches=[...chunk.buildings.kind].filter(k=>chunk.enums['buildings.kind'][k]==='church').length;
const warm=count({climate:'warm',core:[0,0],reach:600}),tropical=count({climate:'tropical',core:[0,0],reach:600});
// One climate reading for the roofs and the fields: a mountain fortress at 1,800 m and
// 4 degrees, farmed as cold country, was roofed in tile.
const veg=await import('./web/cartovox-city-art-vegetation.js');
const places=[{biome:'desert'},{temperature:-4},{},{elevation:1800,temperature:4},{temperature:5},{elevation:1800,temperature:14},{temperature:18},{biome:'tropical',temperature:26},{temperature:24}];
const climates=places.map(s=>roofs.climateOf({settlement:s})),farming=places.map(s=>veg.farmingFor({recipe:{settlement:s}}));
out({temperate,again,hot,cold,warm,tropical,churches,climates,farming});
""")
    t, hot, cold = result['temperate'], result['hot'], result['cold']
    assert t == result['again']
    assert t.get('tile', 0) > 0 and t.get('slate', 0) > 0 and t.get('thatch', 0) > 0
    assert hot.get('thatch', 0) == 0 and hot.get('tile', 0) > t.get('tile', 0)
    assert cold.get('slate', 0) > t.get('slate', 0)
    assert t.get('lead', 0) + t.get('copper', 0) >= result['churches']
    assert result['climates'] == ['hot', 'cold', 'temperate', 'cold', 'cold', 'temperate', 'warm', 'tropical', 'hot']
    # The tundra, too cold for a crop, is roofed as the cold is.
    assert [c == 'cold' for c in result['climates']] == [f in ('cold', 'tundra') for f in result['farming']]
    warm, tropical = result['warm'], result['tropical']
    assert warm.get('tile', 0) > t.get('tile', 0) and warm.get('thatch', 0) < t.get('thatch', 0)
    assert tropical.get('thatch', 0) > t.get('thatch', 0) and tropical.get('slate', 0) == 0
    assert cold.get('thatch', 0) < t.get('thatch', 0)


def test_labels_never_overlap_at_any_zoom():
    result = run(LOADED + """
const labels=await import('./web/cartovox-city-labels.js');
const report=[];
for(const style of ['plan','engraved','survey']){
 for(let z=0;z<=zmax;z++){
  const {mpp}=tiles.tileBox(generated.header,z,0,0);
  const placed=labels.placeLabels(view,mpp,style);
  let overlaps=0;
  for(let i=0;i<placed.length;i++)for(let j=i+1;j<placed.length;j++)if(labels.boxesOverlap(placed[i].corners,placed[j].corners))overlaps++;
  const [ex,ey,ew,eh]=generated.header.frame.extent;
  const outside=placed.filter(l=>l.corners.some(p=>p[0]<ex||p[1]<ey||p[0]>ex+ew||p[1]>ey+eh)).length;
  // The same placement every time: a tile and its neighbour draw the same names.
  const again=JSON.stringify(labels.placeLabels({...view,labelCache:{}},mpp,style).map(l=>[l.text,l.x,l.y]));
  report.push({style,z,count:placed.length,overlaps,outside,kinds:[...new Set(placed.map(l=>l.kind))],stable:again===JSON.stringify(placed.map(l=>[l.text,l.x,l.y]))});
 }
}
// Names from names.json win over placeholders.
const chains=labels.streetChains(view.chunks.get('d1'));
const longest=chains.filter(c=>c.cls==='main').sort((a,b)=>b.points.length-a.points.length)[0];
tiles.setNames(view,{names:{[longest.ids[0]]:'Via Aurelia'}});
const named=labels.placeLabels(view,tiles.tileBox(generated.header,3,0,0).mpp,'plan').some(l=>l.text==='Via Aurelia');
out({report,named,em:labels.measureEm('Mill Lane'),overlap:labels.boxesOverlap(labels.labelCorners(0,0,10,2,0),labels.labelCorners(4,0,10,2,Math.PI/2)),apart:labels.boxesOverlap(labels.labelCorners(0,0,10,2,0),labels.labelCorners(20,0,10,2,0))});
""", timeout=300)
    assert result['overlap'] is True and result['apart'] is False
    assert 3 < result['em'] < 6
    for row in result['report']:
        assert row['overlaps'] == 0, row
        assert row['outside'] == 0, row
        assert row['stable'], row
    kinds = {k for row in result['report'] for k in row['kinds']}
    assert {'street', 'water', 'district', 'landmark'} <= kinds
    assert sum(row['count'] for row in result['report']) > 100
    assert result['named']


def test_street_placeholders_are_unique_and_fit_their_ground():
    """A coastal capital's placeholders stood on two streets each ("Stone Hill" twice), a
    level waterfront street was "Hay Hill" and lanes far inland were "Harbour Yard".
    Placeholders are unique within the plan now, a Hill climbs, a Harbour, Pier or
    Anchor street is by the sea and a street along the water is a quay or a wharf."""
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
const recipe={version:1,engine:'auto',seed:21,settlement:{name:'Testford',population:80000,capital:true,port:true,walls:true,temple:true,plaza:true},
 waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:90}};
const g=await city.generateCity({version:1,recipe});
const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
const names=labels.streetPlaceholders(view),field=view.field;
const chains=[];for(const v of view.chunks.values())chains.push(...labels.streetChains(v));
const grade=c=>{let r=0,l=0;for(let k=1;k<c.points.length;k++){const a=c.points[k-1],b=c.points[k];l+=Math.hypot(b[0]-a[0],b[1]-a[1]);r+=Math.abs(field.heightAt(a)-field.heightAt(b));}return l?r/l:0;};
const bySea=c=>c.points.some(p=>{for(let d=0;d<8;d++){const b=field.waterAt([p[0]+Math.cos(d*Math.PI/4)*30,p[1]+Math.sin(d*Math.PI/4)*30]);if(b&&['sea','lake','coast'].includes(b.kind))return true;}return false;});
const list=chains.map(c=>names[c.ids[0]]);
out({chains:chains.length,named:list.filter(Boolean).length,distinct:new Set(list).size,
 flatHills:chains.filter(c=>/ Hill$/.test(names[c.ids[0]])&&grade(c)<.05).length,
 inlandHarbour:chains.filter(c=>/^(Harbour|Pier|Anchor) /.test(names[c.ids[0]])&&!bySea(c)).length,
 quays:list.filter(n=>/ (Quay|Wharf)$/.test(n)).length,same:labels.streetPlaceholders(view)===names});
""")
    assert result['named'] == result['chains'] and result['distinct'] == result['chains'], result
    assert result['flatHills'] == 0 and result['inlandHarbour'] == 0, result
    assert result['quays'] >= 5 and result['same'], result


def test_relief_contours_walls_and_bridges_from_the_document():
    result = run(LOADED + """
const ground=await import('./web/cartovox-city-art-ground.js');
const works=await import('./web/cartovox-city-art-works.js');
// A hill in the middle of the town: the shading and contours follow it.
const f=view.field,h=new Int16Array(f.cols*f.rows);
for(let r=0;r<f.rows;r++)for(let c=0;c<f.cols;c++){const x=f.origin[0]+(c+.5)*f.cellM,y=f.origin[1]+(r+.5)*f.cellM;h[r*f.cols+c]=Math.round(10*(40+60*Math.exp(-(x*x+y*y)/(2*250*250))));}
const hilly=new f.constructor({cellM:f.cellM,cols:f.cols,rows:f.rows,origin:f.origin,height:h,water:f.water,cliffs:[[[-300,200],[-100,260],[100,240]]]});
const flatOps=ground.paintGround(f,[],'engraved','blocks',[-400,-400,400,400],{mpp:1.5});
const hillOps=ground.paintGround(hilly,[],'engraved','blocks',[-400,-400,400,400],{mpp:1.5});
const relief=ground.fieldRelief(hilly),interval=ground.contourInterval(relief,1.5);
const seg=ground.contourSegments(hilly,[-400,-400,400,400],1.5,interval);
// Contours meet across a tile edge: the same lattice on both sides.
const left=ground.contourSegments(hilly,[-400,-400,0,400],1.5,interval),right=ground.contourSegments(hilly,[0,-400,400,400],1.5,interval);
const ends=s=>{const e=[];for(let k=0;k<s.length;k+=2)if(Math.abs(s[k])<1e-6)e.push(Math.round(s[k+1]*100));return e.sort((a,b)=>a-b);};
// A wall circuit with no gates given: gates stand where main streets cross it.
const header=structuredClone(generated.header);
const ring=[];for(let k=0;k<24;k++){const a=k/24*2*Math.PI;ring.push([Math.cos(a)*220,Math.sin(a)*220]);}
header.plan.walls=[{id:'w1',era:'e1',circuit:ring}];
const wallDoc={header,chunks:view.chunks};
const wallOps=works.paintWorks(wallDoc,styles.styleFor('engraved'),'buildings',[-500,-500,500,500],{});
const gates=works.inferGates(works.wallLines(header)[0],[...view.chunks.values()]);
const vtt=tiles.areaFeatures({...view,header},[-500,-500,500,500],{doors:true,classes:['buildings']});
const kinds={};for(const f of vtt.features)kinds[f.properties.kind]=(kinds[f.properties.kind]||0)+1;
// The doors of the houses alone: a church and a market hall have theirs too.
const houseIds=new Set(vtt.features.filter(f=>f.properties.kind==='house').map(f=>f.properties.id));
kinds.houseDoor=vtt.features.filter(f=>f.properties.kind==='door'&&houseIds.has(f.properties.of)).length;
out({flat:flatOps.some(o=>o.kind==='image'),hill:hillOps.some(o=>o.kind==='image'),contours:hillOps.filter(o=>o.layer===styles.LAYERS.contours).length,
 interval,segments:seg.minor.length+seg.index.length,leftEnds:ends([...left.minor,...left.index]),rightEnds:ends([...right.minor,...right.index]),
 wallKinds:wallOps.map(o=>o.legend).filter(Boolean),gates:gates.length,bridges:works.bridgeList(generated.header).length,
 bridgeOps:tiles.tileOps(view,4,...centre(4),'plan').ops.filter(o=>o.layer===styles.LAYERS.bridges).length,vtt:kinds});
""")
    assert not result['flat'] and result['hill']
    assert result['contours'] >= 2 and result['segments'] > 20 and result['interval'] >= 1
    assert result['leftEnds'] and result['leftEnds'] == result['rightEnds']
    assert {'walls', 'gates'} <= set(result['wallKinds'])
    assert result['gates'] >= 2
    assert result['bridges'] >= 1
    k = result['vtt']
    assert k['house'] > 50 and k['house'] - k['houseDoor'] <= k['house'] * .01, k
    assert k['door'] >= k['houseDoor'] and k['gate'] == result['gates'] and k['wall'] >= 1


def test_contours_follow_the_grounds_own_shape_not_a_long_even_slope():
    result = run("""
const terr=await import('./web/cartovox-city-terrain.js');
const ground=await import('./web/cartovox-city-art-ground.js');
const styles=await import('./web/cartovox-city-art-styles.js');
// A world site read from cells far wider than the sheet: 300 m of slope down to a coast
// across 12 km, a gentle bow, and a few metres of drawn lie on it; and the same slope
// with hills on it 80 m high.
const sheet=(hills)=>{
 const f=terr.flatField({extent:[-6000,-6000,12000,12000],cellM:20,heightM:0});
 for(let r=0;r<f.rows;r++)for(let c=0;c<f.cols;c++){
  const x=c/f.cols,y=r/f.rows,lie=4*Math.sin(c/7)*Math.cos(r/5);
  f.height[r*f.cols+c]=Math.round(10*(300*x+40*x*y+lie+hills*Math.sin(c/40)*Math.cos(r/33)));
 }
 delete f._relief;
 return f;
};
const count=(f,lod,mpp)=>{
 const r=lod==='overview'?3000:500;
 return ground.paintGround(f,[],'plan',lod,[-r,-r,r,r],{mpp}).filter(o=>o.layer===styles.LAYERS.contours).map(o=>o.width);
};
const slope=sheet(0),hills=sheet(80);
out({slope:ground.fieldRelief(slope),hills:ground.fieldRelief(hills),
 slopeOverview:count(slope,'overview',16),slopeClose:count(slope,'buildings',.4),hillsOverview:count(hills,'overview',16),hillsClose:count(hills,'buildings',.4)});
""")
    # The slope is 300 m from end to end but keeps under 20 m of shape of its own.
    assert result['slope']['range'] > 300 and result['slope']['shape'] < 20, result['slope']
    assert result['hills']['shape'] > 100, result['hills']
    # From afar the long slope draws no ruled lines; its hills do draw index contours.
    assert result['slopeOverview'] == [] and result['hillsOverview'] == [.9]
    # Close up both draw contours at an interval their own shape carries.
    assert result['hillsClose'] and result['slopeClose'] in ([], [.5])


def test_furniture_scale_bar_compass_legend_and_cartouche():
    result = run("""
const furniture=await import('./web/cartovox-city-furniture.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const style=styles.styleFor('engraved');
const texts=ops=>ops.filter(o=>o.kind==='text').flatMap(o=>o.items.map(i=>i.text));
const metric=furniture.scaleBar({x:0,y:0,mpp:2,style,family:'serif'});
const imperial=furniture.scaleBar({x:0,y:0,mpp:20,units:'imperial',style,family:'serif'});
const all=furniture.furnitureOps({show:{title:true,legend:true,scale:true,compass:true},title:'Harrowgate',subtitle:'27,920 people',
 legend:[{key:'water',label:'Water'},{key:'roof:slate',label:'Slate roofs'},{key:'walls',label:'Town walls'}],legendHeading:'Map key',northRad:.3,north:'N'},'engraved',1600,1000,2);
const keys=furniture.legendKeys([{legend:'water'},{legend:'ward:market'},{legend:'arterials'},{legend:'water'},{}]);
const inside=all.every(op=>op.kind==='text'?op.items.every(i=>i.x>=0&&i.x<=1600&&i.y>=0&&i.y<=1000):true);
out({metric:texts(metric.ops),metricPx:metric.width,imperial:texts(imperial.ops),all:texts(all),keys,inside});
""")
    assert result['metric'] == ['0', '200 m'] and 100 < result['metricPx'] < 220
    assert result['imperial'][1].endswith('mi') or result['imperial'][1].endswith('ft')
    assert 'HARROWGATE' in result['all'] and 'N' in result['all'] and 'Slate roofs' in result['all']
    assert result['keys'] == ['arterials', 'water', 'ward:market']
    assert result['inside']


def test_an_exports_names_keep_clear_of_its_map_key_and_cartouche():
    """A district's or a street's name could sit under an export's map key: placed for the
    whole city, it was drawn and the key drawn over it. Furniture is ground no name takes."""
    result = run(LOADED + """
const labels=await import('./web/cartovox-city-labels.js');
const furniture=await import('./web/cartovox-city-furniture.js');
// The middle of the city, as an export of what is on screen.
const [fx,fy,fw,fh]=generated.header.frame.extent,ex=fx+fw/3,ey=fy+fh/3,ew=fw/3,eh=fh/3;
const area=[ex,ey,ex+ew,ey+eh],W=1200,mpp=ew/W,H=Math.round(eh/mpp);
// A key as tall as half the page, so it lies over the town at the page's corner.
const legend=Array.from({length:22},(_,k)=>({key:'water',label:'A long map key entry '+k}));
const ops=furniture.furnitureOps({show:{title:true,legend:true,scale:true,compass:true},title:'Testford',subtitle:'20,000 people',
 legend,legendHeading:'Map key',north:'N'},'plan',W,H,mpp);
const boxes=furniture.furnitureBoxes(ops);
const avoid=boxes.map(([x0,y0,x1,y1])=>[ex+x0*mpp,ey+y0*mpp,ex+x1*mpp,ey+y1*mpp]);
const corners=([x0,y0,x1,y1])=>[[x0,y0],[x1,y0],[x1,y1],[x0,y1]];
const under=placed=>placed.filter(l=>avoid.some(b=>labels.boxesOverlap(l.corners,corners(b)))).map(l=>l.text);
const plain=labels.placeLabels({...view,labelCache:{}},mpp,'plan'),kept=labels.placeLabels({...view,labelCache:{}},mpp,'plan',{avoid});
const ops2=tiles.opsForBox(view,area,mpp,'plan',{avoid}).ops.filter(o=>o.kind==='text').flatMap(o=>o.items);
out({boxes:boxes.length,before:under(plain),after:under(kept),kept:kept.length,plain:plain.length,
 districts:[plain,kept].map(p=>p.filter(l=>l.kind==='district').length),drawn:under(ops2)});
""", timeout=300)
    # The key, the cartouche, the scale bar and the compass, not every word and swatch in them.
    assert 4 <= result['boxes'] <= 12, result['boxes']
    assert result['before'], 'the test page must put the key over some name'
    assert result['after'] == [] and result['drawn'] == []
    # A district's name moves off the key rather than leaving the map.
    assert result['districts'][1] >= result['districts'][0] - 1, result['districts']
    assert result['kept'] >= result['plain'] - len(result['before'])


def test_the_live_views_names_keep_clear_of_its_furniture_and_the_rest_stay_put():
    """The live view's tiles are drawn once for every pan, so a name drawn into one sat
    under the map key wherever the key came to lie. The view's tiles carry no names; it
    draws the tiles' own names over them, with those the furniture covers placed again."""
    result = run(LOADED + """
const labels=await import('./web/cartovox-city-labels.js');
const furniture=await import('./web/cartovox-city-furniture.js');
const [fx,fy,fw,fh]=generated.header.frame.extent,box=[fx+fw/3,fy+fh/3,fx+2*fw/3,fy+2*fh/3];
const z=Math.min(zmax,3),{mpp}=tiles.tileBox(generated.header,z,0,0),W=Math.round((box[2]-box[0])/mpp),H=Math.round((box[3]-box[1])/mpp);
const legend=Array.from({length:22},(_,k)=>({key:'water',label:'A long map key entry '+k}));
const ops=furniture.furnitureOps({show:{title:true,legend:true,scale:true,compass:true},title:'Testford',subtitle:'20,000 people',
 legend,legendHeading:'Map key',north:'N'},'plan',W,H,mpp);
const avoid=furniture.furnitureBoxes(ops).map(([x0,y0,x1,y1])=>[box[0]+x0*mpp,box[1]+y0*mpp,box[0]+x1*mpp,box[1]+y1*mpp]);
const plain=tiles.liveLabels(view,{z,style:'plan',box}).labels;
const started=performance.now();
const live=tiles.liveLabels(view,{z,style:'plan',box,avoid}).labels;
const ms=performance.now()-started;
const key=l=>`${l.kind}|${l.text}|${l.x}|${l.y}`,liveKeys=new Set(live.map(key));
const clear=plain.filter(l=>!labels.labelCovered(l,avoid));
let overlaps=0;
for(let i=0;i<live.length;i++)for(let j=i+1;j<live.length;j++)if(labels.boxesOverlap(live[i].corners,live[j].corners))overlaps++;
const tile=tiles.tileOps(view,z,...centre(z),'plan',{labels:false}).ops.filter(o=>o.kind==='text').length;
const named=tiles.tileOps(view,z,...centre(z),'plan').ops.filter(o=>o.kind==='text').length;
out({covered:plain.length-clear.length,under:live.filter(l=>labels.labelCovered(l,avoid)).length,
 stayed:clear.every(l=>liveKeys.has(key(l))),added:live.length-clear.length,overlaps,tile,named,ms,
 moved:live.filter(l=>!clear.some(c=>key(c)===key(l))).every(l=>plain.some(p=>labels.labelKey(p)===labels.labelKey(l))),
 same:JSON.stringify(plain.map(key))===JSON.stringify(labels.labelsIn(labels.placeLabels({...view,labelCache:{}},mpp,'plan'),box).map(key))});
""", timeout=300)
    assert result['covered'] > 0, 'the test view must put the key over some name'
    assert result['under'] == 0 and result['overlaps'] == 0
    # Names clear of the furniture never move; a covered one may find other ground of its
    # own (a street another spot along it), as an export's does, and nothing else appears.
    assert result['stayed'] and result['moved'] and result['added'] >= 0, result
    # Without furniture the live names are the tiles' own names for that ground.
    assert result['same']
    assert result['tile'] == 0 and result['named'] == 1
    assert result['ms'] < 1500, result['ms']


def test_exports_are_valid_png_zip_svg_and_pdf(tmp_path):
    pypdf = pytest.importorskip('pypdf')
    from PIL import Image
    result = run(LOADED + f"""
const png=await import('./web/cartovox-city-art-png.js');
const fs=await import('node:fs');
const dir={json.dumps(str(tmp_path))};
// A PNG written in bands, as a print far past the canvas limit is.
const w=300,h=200,writer=png.pngWriter(w,h,{{dpi:300}});
for(let y=0;y<h;y+=64){{const rows=Math.min(64,h-y),band=new Uint8Array(w*rows*4);for(let i=0;i<band.length;i+=4){{band[i]=(i/4)%w;band[i+1]=y;band[i+2]=128;band[i+3]=255;}}await writer.writeRows(band,rows);}}
fs.writeFileSync(dir+'/band.png',png.joinBytes(await writer.finish()));
const tile=await png.encodePng(4,4,new Uint8Array(64).fill(200));
fs.writeFileSync(dir+'/tiles.zip',png.joinBytes(png.zipStored([{{name:'row-01-col-01.png',bytes:tile}},{{name:'row-01-col-02.png',bytes:tile}}])));
const {{box}}=tiles.tileBox(generated.header,3,...centre(3));
const furniture=(await import('./web/cartovox-city-furniture.js')).furnitureOps({{show:{{title:true,scale:true,compass:true}},title:'Testford',subtitle:'x'}},'engraved',800,800,(box[2]-box[0])/800);
const svg=await tiles.areaSvg(view,{{area:box,width:800,height:800,style:'engraved',furniture,title:'Testford & Co'}});
fs.writeFileSync(dir+'/area.svg',svg);
const [x,y,ew,eh]=generated.header.frame.extent;
const pdf=png.joinBytes(await tiles.areaPdf(view,{{area:[x,y,x+ew,y+eh],sheet:[595.28,841.89],cols:2,rows:2,style:'survey',furniture:[],title:'Testford'}}));
fs.writeFileSync(dir+'/poster.pdf',pdf);
const one=png.joinBytes(await tiles.areaPdf(view,{{area:box,sheet:[841.89,595.28],style:'engraved',furniture,title:'Testford'}}));
fs.writeFileSync(dir+'/sheet.pdf',one);
out({{svgBytes:svg.length,crc:png.crc32(new TextEncoder().encode('123456789'))}});
""")
    assert result['crc'] == 0xCBF43926
    with Image.open(tmp_path / 'band.png') as image:
        image.load()
        assert image.size == (300, 200) and image.getpixel((7, 70))[:3] == (7, 64, 128)
        assert round(image.info['dpi'][0]) == 300
    with zipfile.ZipFile(tmp_path / 'tiles.zip') as archive:
        assert archive.testzip() is None and len(archive.namelist()) == 2
        Image.open(io.BytesIO(archive.read('row-01-col-02.png'))).load()
    svg = (tmp_path / 'area.svg').read_text()
    root = ET.fromstring(svg)
    ns = '{http://www.w3.org/2000/svg}'
    assert root.get('width') == '800' and root.find(f'{ns}title').text == 'Testford & Co'
    assert root.findall(f'.//{ns}pattern') and root.findall(f'.//{ns}text')
    assert 'TESTFORD' in svg
    for name, pages in (('poster.pdf', 4), ('sheet.pdf', 1)):
        reader = pypdf.PdfReader(str(tmp_path / name), strict=True)
        assert len(reader.pages) == pages
        text = ''.join(page.extract_text() or '' for page in reader.pages)
        assert re.search(r'[A-Z][a-z]+ (Street|Road|Lane|Row|Alley|Close|Yard|Walk|Hill|Way|Gate)', text), text[:200]
    assert 'TESTFORD' in pypdf.PdfReader(str(tmp_path / 'sheet.pdf')).pages[0].extract_text()


def test_a_sketch_draws_the_ground_drawn_on_it_before_the_first_plan():
    """A blank city's sheet with nothing planned: its drawn water is in the tiles."""
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const made=await city.generateCity({...inputFor(45000),terrain:null,intent:{terrainEdits:[{op:'water',kind:'lake',polygon:[[-600,-300],[600,-300],[600,300],[-600,300]],name:'Long Water'}]}});
const base=made.terrainFiles.base;
// The sheet as a page holds it before Generate: the ground under the edits, no districts.
const sketch={...made.header,terrain:{...made.header.terrain,provenance:made.header.terrain.provenance.filter(r=>r.source!=='authored')},
 plan:{...made.header.plan,districts:[],footprint:[],arterials:{nodes:[],edges:[],ports:[]},walls:[],bridges:[],harbours:[]},index:{tile_m:512,tiles:{}}};
delete sketch.terrain.base;
const view=tiles.loadDocView(sketch,{terrain:{height:base.height,water:base.water},chunks:{}});
const {ops}=tiles.opsForBox(view,[-800,-800,800,800],2,'plan');
// Ground already carrying its edits is not edited twice.
const edited=tiles.loadDocView({...sketch,terrain:made.header.terrain},{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:{}});
out({water:view.field.water.map(w=>w.name),wet:view.field.isWet([0,0]),drawn:ops.some(op=>op.legend==='water'),twice:edited.field.water.length});
""")
    assert result == {'water': ['Long Water'], 'wet': True, 'drawn': True, 'twice': 1}


def test_the_overview_names_every_district_once_spreads_its_landmarks_and_fields_follow_the_town():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
const works=await import('./web/cartovox-city-art-works.js');
const veg=await import('./web/cartovox-city-art-vegetation.js');
const made=await city.generateCity(inputFor(300000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
// Names the world gave twice are told apart.
const ids=made.header.plan.districts.filter(d=>d.type!=='network').map(d=>d.id);
const names=labels.districtNames(made.header,{[ids[0]]:'Upper Town',[ids[1]]:'Upper Town',[ids[2]]:'Upper Town'});
const values=Object.values(names);
const [ex,ey,ew,eh]=made.header.frame.extent,mpp=Math.max(ew,eh)/1400;
const pts=works.landmarkPoints({header:made.header,chunks:view.chunks},mpp,{});
let closest=Infinity;for(let i=0;i<pts.length;i++)for(let j=i+1;j<pts.length;j++)closest=Math.min(closest,Math.hypot(pts[i][0]-pts[j][0],pts[i][1]-pts[j][1]));
const land=veg.countryside(view.field,made.header.plan.footprint,made.header.frame.extent,made.header.seed);
// Fields in the outer tenth of the sheet, against those beside the town.
const edge=p=>Math.min(p[0]-ex,ex+ew-p[0],p[1]-ey,ey+eh-p[1]);
const centre=r=>[(r[0][0]+r[2][0])/2,(r[0][1]+r[2][1])/2];
const outer=land.parcels.filter(p=>edge(centre(p.ring))<Math.min(ew,eh)*.04).length,all=land.parcels.length;
out({count:values.length,unique:new Set(values.map(v=>v.toLowerCase())).size,upper:values.filter(v=>v==='Upper Town').length,
 symbols:pts.length,closest:closest/mpp,outer,all});
""", timeout=300)
    assert result['unique'] == result['count'] and result['upper'] == 1
    # Symbols at least about 70 pixels apart, never in a row along a district's edge.
    assert result['symbols'] >= 5 and result['closest'] >= 69
    # The farmland thins out before the sheet's edge rather than filling it to a square.
    assert result['all'] > 50 and result['outer'] < .2 * result['all']  # was 52% before V15's polish


def test_the_town_meets_its_fields_and_its_roads_run_on_to_the_edge_of_its_ground():
    result = run("""
const terr=await import('./web/cartovox-city-terrain.js');
const veg=await import('./web/cartovox-city-art-vegetation.js');
const ground=await import('./web/cartovox-city-art-ground.js');
const docs=await import('./web/cartovox-city-doc.js');
const files=terr.fieldToDocument(terr.flatField({extent:[-1500,-1500,3000,3000],cellM:5,heightM:20}));
const made=await wholeTown({version:1,terrain:{meta:files.meta,height:files.height,water:files.water},
 recipe:{version:1,engine:'auto',seed:42,settlement:{name:'Testford',population:4000,temple:true,plaza:true,roadBearings:[80,260]}}});
const field=terr.fieldFromDocument(made.header.terrain,made.terrainFiles.height,made.terrainFiles.water);
// The fields: how far each stretch of the town's outline is from the nearest field.
const land=veg.countryside(field,made.header.plan.footprint,made.header.frame.extent,made.header.seed);
const ring=made.header.plan.footprint[0],gaps=[];
for(let k=0;k<ring.length;k++){
 const a=ring[k],b=ring[(k+1)%ring.length];
 for(let t=0;t<1;t+=.25){
  const p=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
  let best=Infinity;
  for(const plot of land.plots)best=Math.min(best,Math.max(0,veg.distanceToRing(p[0],p[1],plot.ring)));
  gaps.push(best);
 }
}
gaps.sort((p,q)=>p-q);
const chunk=docs.decodeChunk(made.chunks.get('d1')),t=chunk.streets,roles=chunk.enums['streets.role'];
const reach=[];
for(let i=0;i<t.count;i++){
 if(roles[t.role[i]]!=='approach')continue;
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)reach.push(Math.abs(t.coords[2*v]+chunk.origin[0]));
}
// Relief on a tile reaching past the ground stops at the ground's edge.
const hills=terr.flatField({extent:[0,0,1000,1000],cellM:10,heightM:0});
for(let r=0;r<hills.rows;r++)for(let c=0;c<hills.cols;c++)hills.height[r*hills.cols+c]=Math.round(400*Math.sin(c/9)*Math.cos(r/7));
const ops=ground.paintGround(hills,[],'plan','overview',[-500,-500,1500,1500],{mpp:4});
const image=ops.find(op=>op.kind==='image'),country=ops.find(op=>op.layer===0&&op.fill);
out({median:gaps[Math.floor(gaps.length/2)],p90:gaps[Math.floor(gaps.length*.9)],extent:made.header.frame.extent,
 reach:Math.max(...reach),relief:image.raster.box,country:country.source.rings[0]});
""", timeout=300)
    # The fields come up to the town: no pale band a parcel wide between them.
    assert result['median'] < 40 and result['p90'] < 90, result
    # The roads in leave the sheet; the sheet stays on the ground it was planned on.
    assert result['reach'] > 1400
    x, y, w, h = result['extent']
    assert x >= -1500 and y >= -1500 and x + w <= 1500 and y + h <= 1500
    assert result['relief'] == [0, 0, 1000, 1000]
    # So does the country's colour: past the ground a plain band with no relief read as a
    # seam where the tiles over a sheet that is not square reach past it.
    assert result['country'] == [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]


def test_a_villages_fields_fade_into_the_country_with_no_tinted_square_round_them():
    """The faint square round a world village's fields: the last fields before open
    country were drawn a fifth of the way from their own colour at most, so the farmland's
    outer edge (a square on a small sheet) stood as a tone step on the countryside. The
    fields keep their colour and the farmland's wash of the country's colour lies over
    them (veg.washOps): what shows is the two composed (veg.washAt)."""
    result = run("""
const terr=await import('./web/cartovox-city-terrain.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const veg=await import('./web/cartovox-city-art-vegetation.js');
// A village on the 2 km sheet a world site gives it, on rolling ground.
const f=terr.flatField({extent:[-1000,-1000,2000,2000],cellM:5,heightM:20});
for(let r=0;r<f.rows;r++)for(let c=0;c<f.cols;c++)f.height[r*f.cols+c]=Math.round(10*(40+2.5*Math.sin(c/37)*Math.cos(r/29)));
const files=terr.fieldToDocument(f);
const made=await city.generateCity({version:1,terrain:{meta:files.meta,height:files.height,water:files.water},
 recipe:{version:1,engine:'auto',seed:42,settlement:{name:'Testby',population:724,temple:true,plaza:true,roadBearings:[80,260]}}});
// Framed as a world site's village is: the whole of its ground (its roads run to the edge).
made.header.frame.extent=[-1000,-1000,2000,2000];
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const [ex,ey,ew,eh]=made.header.frame.extent,town=made.header.plan.footprint.filter(r=>r.length>=3);
const result={};
for(const id of ['plan','ink-and-wash','atlas-colour','adventure']){
 const {ops}=tiles.opsForBox(view,[ex,ey,ex+ew,ey+eh],2.9,id,{labels:false});
 const country=styles.parseColour(styles.styleFor(id).countryside),wash=view.cache.countryside.wash;
 // The wash's own fills are the country's colour, over the fields: not fields.
 const washes=new Set(veg.washOps(wash,[ex,ey,ex+ew,ey+eh],styles.styleFor(id).countryside,styles.LAYERS.fields).map(o=>o.alpha));
 const fills=ops.filter(o=>o.layer===styles.LAYERS.fields&&o.fill&&!o.texture&&!o.stroke&&!(o.fill===styles.styleFor(id).countryside&&washes.has(o.alpha)))
  .flatMap(o=>o.source.rings.map(ring=>({ring,rgb:styles.parseColour(o.fill),box:[Math.min(...ring.map(p=>p[0])),Math.min(...ring.map(p=>p[1])),Math.max(...ring.map(p=>p[0])),Math.max(...ring.map(p=>p[1]))]})));
 // The fields' colour every 20 m: how far it stands from the open country's (null: no field).
 const S=20,n=Math.floor(ew/S),m=Math.floor(eh/S),tint=new Array(n*m).fill(null),inTown=new Array(n*m).fill(false);
 for(let j=0;j<m;j++)for(let i=0;i<n;i++){
  const x=ex+(i+.5)*S,y=ey+(j+.5)*S;
  inTown[j*n+i]=town.some(r=>veg.pointInRing(x,y,r)||veg.distanceToRing(x,y,r)<60);
  const hit=fills.find(p=>x>=p.box[0]&&x<=p.box[2]&&y>=p.box[1]&&y<=p.box[3]&&veg.pointInRing(x,y,p.ring));
  if(hit)tint[j*n+i]=(1-veg.washAt(wash,x,y))*Math.hypot(hit.rgb[0]-country[0],hit.rgb[1]-country[1],hit.rgb[2]-country[2]);
 }
 // The step at the farmland's outer edge: fields beside open country (not the town or
 // the narrow gap the fields leave round it),
 // against the fields' own contrast with the country.
 const edge=[],all=[];
 for(let j=1;j+1<m;j++)for(let i=1;i+1<n;i++){
  const v=tint[j*n+i];
  if(v===null)continue;
  all.push(v);
  if([[1,0],[-1,0],[0,1],[0,-1]].some(([a,b])=>tint[(j+b)*n+i+a]===null&&!inTown[(j+b)*n+i+a]))edge.push(v);
 }
 all.sort((p,q)=>p-q);edge.sort((p,q)=>p-q);
 result[id]={contrast:all[Math.floor(all.length*.75)],edge:edge[Math.floor(edge.length/2)],edgeP90:edge[Math.floor(edge.length*.9)],cells:all.length};
}
out(result);
""", timeout=300)
    for style in ('plan', 'ink-and-wash', 'atlas-colour', 'adventure'):
        r = result[style]
        assert r['cells'] > 500, result
        # The fields at the edge of open country are the country's own colour, near enough:
        # no step a fifth of the fields' contrast round them (was 0.2 to 0.4 before).
        assert r['edge'] <= .06 * r['contrast'] and r['edgeP90'] <= .15 * r['contrast'], (style, r)


@pytest.mark.parametrize('seed', [42, 7])
def test_a_villages_farmland_has_its_own_wandering_edge_not_the_sheets_square(seed):
    """Round a world village on its 2 km sheet the farmland reached past the sheet, so its
    limit was the sheet's: a near-square patch with straight sides, hedges and all."""
    import math

    import cv2
    import numpy as np
    result = run("""
const terr=await import('./web/cartovox-city-terrain.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const veg=await import('./web/cartovox-city-art-vegetation.js');
const f=terr.flatField({extent:[-1000,-1000,2000,2000],cellM:5,heightM:20});
for(let r=0;r<f.rows;r++)for(let c=0;c<f.cols;c++)f.height[r*f.cols+c]=Math.round(10*(40+2.5*Math.sin(c/37)*Math.cos(r/29)));
const files=terr.fieldToDocument(f);
const made=await city.generateCity({version:1,terrain:{meta:files.meta,height:files.height,water:files.water},
 recipe:{version:1,engine:'auto',seed:SEED,settlement:{name:'Testby',population:724,temple:true,plaza:true,roadBearings:[80,260]}}});
made.header.frame.extent=[-1000,-1000,2000,2000];
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const roads=veg.fieldRoads(made.header,id=>view.chunks.get(id).chunk);
const land=veg.countryside(view.field,made.header.plan.footprint,made.header.frame.extent,made.header.seed,roads);
const town=made.header.plan.footprint.filter(r=>r.length>=3);
// The farmland as it reads: the town and its fields still more their own colour than
// the country's wash over them, every 10 m.
const own=(x,y)=>veg.washAt(land.wash,x,y)<.5;
const shown=land.plots.filter(p=>own((p.box[0]+p.box[2])/2,(p.box[1]+p.box[3])/2)),S=10,n=200,grid=[];
let overlaps=0;
for(let j=0;j<n;j++)for(let i=0;i<n;i++){
 const x=-1000+(i+.5)*S,y=-1000+(j+.5)*S;
 const hits=land.plots.filter(p=>x>=p.box[0]&&x<=p.box[2]&&y>=p.box[1]&&y<=p.box[3]&&veg.pointInRing(x,y,p.ring)).length;
 if(hits>1)overlaps++;
 grid.push(town.some(r=>veg.pointInRing(x,y,r))||own(x,y)&&land.plots.some(p=>x>=p.box[0]&&x<=p.box[2]&&y>=p.box[1]&&y<=p.box[3]&&veg.pointInRing(x,y,p.ring))?1:0);
}
// How far the farmland reaches beside the roads in and away from them.
const near=[],off=[];
for(const p of shown){
 const c=[(p.box[0]+p.box[2])/2,(p.box[1]+p.box[3])/2],r=Math.hypot(c[0],c[1]);
 let gap=Infinity;
 for(const line of roads)for(let k=1;k<line.length;k++)gap=Math.min(gap,veg.distanceToRing(c[0],c[1],[line[k-1],line[k]]));
 (gap<60?near:off).push(r);
}
const top=list=>list.sort((a,b)=>a-b)[Math.floor(list.length*.95)]||0;
out({n,grid,overlaps,alongRoads:top(near),offRoads:top(off)});
""".replace('SEED', str(seed)), timeout=300)
    n = result['n']
    farm = np.array(result['grid'], dtype=np.uint8).reshape(n, n)
    contours, _ = cv2.findContours(farm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    outline = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(outline)
    sides = cv2.approxPolyDP(outline, 1.5, True)[:, 0, :].astype(float)
    longest = np.hypot(*np.diff(np.vstack([sides, sides[:1]]), axis=0).T).max()
    # No straight side: the longest run of the outline that stays within 15 m of a straight
    # line, against the farmland's own scale, is near a round outline's 0.25, not a
    # square's 1 (it was 0.56 and 0.65 before). A street village lies along its road since
    # V16, so its own long street front runs straight a little further (0.41 on seed 42).
    assert longest / math.sqrt(area) < .42, longest / math.sqrt(area)
    # The farmland ends inside its sheet, with room to spare.
    assert not farm[:6].any() and not farm[-6:].any() and not farm[:, :6].any() and not farm[:, -6:].any()
    # Farms string out along the roads in (both of them: the village's roads east and west
    # were once folded into one, so fewer fields stood beside a road).
    assert result['alongRoads'] > 1.05 * result['offRoads'], result
    # The parcels still tile: no two fields share ground.
    assert result['overlaps'] == 0


def test_the_faded_fields_at_the_farmlands_edge_fade_along_it_not_in_squares():
    """At the farmland's edge the faded fields were small squares, each one tint, so the
    edge of each tint was a staircase (and then 30 m fray squares, CS-2). The country's
    wash over them follows smooth lines along the farmland's edge now."""
    import math

    import cv2
    import numpy as np
    result = run("""
const terr=await import('./web/cartovox-city-terrain.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const veg=await import('./web/cartovox-city-art-vegetation.js');
const f=terr.flatField({extent:[-1000,-1000,2000,2000],cellM:5,heightM:20});
for(let r=0;r<f.rows;r++)for(let c=0;c<f.cols;c++)f.height[r*f.cols+c]=Math.round(10*(40+2.5*Math.sin(c/37)*Math.cos(r/29)));
const files=terr.fieldToDocument(f);
const made=await city.generateCity({version:1,terrain:{meta:files.meta,height:files.height,water:files.water},
 recipe:{version:1,engine:'auto',seed:42,settlement:{name:'Testby',population:724,temple:true,plaza:true,roadBearings:[80,260]}}});
made.header.frame.extent=[-1000,-1000,2000,2000];
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const roads=veg.fieldRoads(made.header,id=>view.chunks.get(id).chunk);
const land=veg.countryside(view.field,made.header.plan.footprint,made.header.frame.extent,made.header.seed,roads);
// How far each point's field has taken the country's colour, every 4 m (-1: no field).
const S=4,n=500,ease=[];
let overlaps=0;
for(let j=0;j<n;j++)for(let i=0;i<n;i++){
 const x=-1000+(i+.5)*S,y=-1000+(j+.5)*S;
 const hits=land.plots.filter(p=>x>=p.box[0]&&x<=p.box[2]&&y>=p.box[1]&&y<=p.box[3]&&veg.pointInRing(x,y,p.ring));
 if(hits.length>1)overlaps++;
 ease.push(hits.length?veg.washAt(land.wash,x,y):-1);
}
out({n,ease,overlaps});
""", timeout=300)
    n = result['n']
    ease = np.array(result['ease'], dtype=float).reshape(n, n)
    for level in (0.75, 1.0):
        # The outline of the fields still more their own colour than the country's: few
        # right-angled corners along it (over half of its corners were, as squares).
        mask = ((ease >= 0) & (ease < level)).astype(np.uint8)
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        right = total = 0
        for contour in (c for c in contours if len(c) >= 20):
            poly = cv2.approxPolyDP(contour, 1.0, True)[:, 0, :].astype(float)
            for k in range(len(poly)):
                u, v = poly[k] - poly[k - 1], poly[(k + 1) % len(poly)] - poly[k]
                turn = abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v)))
                total += 1
                right += 70 <= turn <= 110
        assert total > 50 and right / total < .4, (level, right, total)
    assert result['overlaps'] == 0


def test_a_villages_roads_in_are_country_roads_that_bend_with_the_land():
    result = run("""
const terr=await import('./web/cartovox-city-terrain.js');
const docs=await import('./web/cartovox-city-doc.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const styles=await import('./web/cartovox-city-art-styles.js');
// Rolling ground round a village.
const f=terr.flatField({extent:[-1500,-1500,3000,3000],cellM:5,heightM:20});
for(let r=0;r<f.rows;r++)for(let c=0;c<f.cols;c++)f.height[r*f.cols+c]=Math.round(10*(40+12*Math.sin(c/37)*Math.cos(r/29)));
const files=terr.fieldToDocument(f);
const made=await wholeTown({version:1,terrain:{meta:files.meta,height:files.height,water:files.water},
 recipe:{version:1,engine:'auto',seed:42,settlement:{name:'Testby',population:800,temple:true,plaza:true,roadBearings:[80,260]}}});
const chunk=docs.decodeChunk(made.chunks.get('d1')),t=chunk.streets,roles=chunk.enums['streets.role'];
// How far each road in strays from the straight line between its ends.
const roads=[];
for(let i=0;i<t.count;i++){
 if(roles[t.role[i]]!=='approach')continue;
 const pts=[];for(let v=t.offsets[i];v<t.offsets[i+1];v++)pts.push([t.coords[2*v]+chunk.origin[0],t.coords[2*v+1]+chunk.origin[1]]);
 const a=pts[0],b=pts.at(-1),l=Math.hypot(b[0]-a[0],b[1]-a[1])||1;
 const stray=Math.max(...pts.map(p=>Math.abs((p[0]-a[0])*(b[1]-a[1])-(p[1]-a[1])*(b[0]-a[0]))/l));
 roads.push({length:l,stray,points:pts.length,reach:Math.max(...pts.map(p=>Math.abs(p[0])))});
}
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const ops=tiles.opsForBox(view,[-1500,-1500,1500,1500],2.5,'plan',{labels:false}).ops.filter(o=>o.legend==='roads');
out({roads,ops:ops.map(o=>({stroke:o.stroke,width:o.width})),track:styles.styleFor('plan').track,road:styles.styleFor('plan').road});
""", timeout=300)
    long = [r for r in result['roads'] if r['length'] > 600]
    # The roads in still leave the sheet, and bend on the way rather than ruling a line.
    assert long and max(r['reach'] for r in long) > 1400, result['roads']
    assert all(r['points'] > 5 and r['stray'] > 8 for r in long), long
    # Drawn as earth, narrower than a main street, under the map key's Country roads.
    assert result['ops'] and all(o['stroke'] == result['track'] and o['width'] <= 3.5 for o in result['ops'])
    assert result['track'] != result['road']


def test_a_districts_main_street_bends_and_a_towns_is_planned_as_before():
    result = run("""
const seedPlan=await import('./web/cartovox-settlement-plan.js');
const {streams}=await import('./web/cartovox-settlement-rng.js');
const sharpest=eased=>{
 let worst=0;
 for(let seed=1;seed<=12;seed++){
  const {lines}=seedPlan.planSeed('organic',600,streams(seed).stream('t'),{block:45,axis:0,eased});
  const spine=lines.find(l=>l.role==='main').pts;
  for(let k=1;k+1<spine.length;k++){
   const a=Math.atan2(spine[k][1]-spine[k-1][1],spine[k][0]-spine[k-1][0]),b=Math.atan2(spine[k+1][1]-spine[k][1],spine[k+1][0]-spine[k][0]);
   worst=Math.max(worst,Math.abs(((b-a+3*Math.PI)%(2*Math.PI))-Math.PI)*180/Math.PI);
  }
 }
 return worst;
};
out({eased:sharpest(true),town:sharpest(false)});
""")
    # A district's spine turns gently at every vertex; the town planner's own is unchanged.
    assert result['eased'] < 40 and result['town'] > 90, result


def test_a_streams_quays_stand_on_its_banks_and_leave_its_water_showing():
    result = run("""
const terr=await import('./web/cartovox-city-terrain.js');
const docs=await import('./web/cartovox-city-doc.js');
const files=terr.fieldToDocument(terr.flatField({extent:[-2500,-2500,5000,5000],cellM:10,heightM:5}));
const made=await city.generateCity({version:1,recipe:recipeFor(60000),terrain:{meta:files.meta,height:files.height,water:files.water},
 intent:{terrainEdits:[{id:'t1',op:'river',line:[[-2600,-300],[0,60],[2600,300]],width_m:16}]}});
const field=terr.fieldFromDocument(made.header.terrain,made.terrainFiles.height,made.terrainFiles.water);
let quays=0,wet=0;
for(const [id,bytes] of made.chunks){
 const chunk=docs.decodeChunk(bytes),t=chunk.streets,roles=chunk.enums['streets.role'];
 for(let i=0;i<t.count;i++){
  if(roles[t.role[i]]!=='quay')continue;
  for(let v=t.offsets[i];v<t.offsets[i+1];v++){
   quays++;
   if(field.isWet([t.coords[2*v]+chunk.origin[0],t.coords[2*v+1]+chunk.origin[1]]))wet++;
  }
 }
}
out({quays,wet});
""", timeout=300)
    # A quay along a 16 m stream stands on its bank: its line is not in the water.
    assert result['quays'] > 50 and result['wet'] <= .02 * result['quays'], result


def test_a_cemetery_with_a_great_many_headstones_paints():
    result = run(LOADED + """
const one=view.chunks.values().next().value;
const veg=await import('./web/cartovox-city-art-vegetation.js');
const green=veg.blockGreenery(one.chunk);
// One block holds 200,000 headstones: more than a spread may pass as arguments.
green.stones.set(0,new Array(600000).fill(1));
one.art={...(one.art||{}),green};
const [x,y,w,h]=generated.header.frame.extent;
const ops=paint.paint(one,'plan','full',[x,y,x+w,y+h],{});
out({stones:ops.filter(op=>op.kind==='circles'&&op.source.points&&op.source.points.length>=600000).length});
""")
    assert result['stones'] == 1


def test_a_wall_stops_at_a_river_on_a_tower_each_side_with_a_chain_across():
    """A town wall does not run on over a river: it stops on each bank at a tower, and a
    chain hung between them closes the water (Delta V16). A wall along a bank that only
    dips into the water's edge is drawn whole."""
    result = run("""
const works=await import('./web/cartovox-city-art-works.js');
const river={id:'r',kind:'river',polygon:[[-400,-20],[400,-20],[400,20],[-400,20]]};
const field=terrain.flatField({extent:[-500,-500,1000,1000],cellM:10,water:[river]});
const square={id:'w',points:[[-200,-200],[200,-200],[200,200],[-200,200]],closed:true,width:4,gates:[],givenGates:false,box:[-210,-210,210,210]};
const crossed=works.wallOverWater(square,field);
// A wall whose side runs a few metres into the water along the bank.
const bank={...square,points:[[-200,-200],[200,-200],[200,-17],[-200,-17]]};
const along=works.wallOverWater(bank,field);
out({runs:crossed.runs.length,booms:crossed.runs.map(r=>r.boom.length),spans:crossed.crossings.map(c=>Math.round(Math.hypot(c.b[0]-c.a[0],c.b[1]-c.a[1]))),
 dry:crossed.runs.every(r=>r.points.every(p=>!field.isWet(p))),along:along.runs.length,alongWhole:along.runs[0]===bank});
""")
    assert result['runs'] == 2 and result['booms'] == [2, 2]
    assert len(result['spans']) == 2 and all(38 <= s <= 46 for s in result['spans'])
    assert result['dry']
    assert result['along'] == 1 and result['alongWhole']


def test_a_city_has_one_district_called_a_minster():
    result = run("""
const labels=await import('./web/cartovox-city-labels.js');
const districts=[];
for(let i=0;i<40;i++)districts.push({id:`d${i}`,type:i%2?'old-town':'temple',area_m2:100000-i,bbox:[0,0,100,100]});
const names=Object.values(labels.districtNames({name:'Hallowmere',plan:{districts}},{}));
out({minsters:names.filter(n=>n.endsWith(' Minster')).length,unique:new Set(names).size,count:names.length});
""")
    # A temple city of 25,000 had five quarters called a Minster: Gallows, Cheap, Mint,
    # Barrow and Stone Minster.
    assert result['minsters'] == 1 and result['unique'] == result['count'] == 40, result


def test_a_citys_quarters_do_not_share_a_stem():
    result = run("""
const labels=await import('./web/cartovox-city-labels.js');
const districts=[];
for(let i=0;i<16;i++)districts.push({id:`q${i}`,type:['residential','old-town','suburb','wealthy'][i%4],area_m2:100000-i,bbox:[0,0,100,100]});
districts.push({id:'p1',type:'square',place:'square',area_m2:900,bbox:[0,0,30,30]});
const names=Object.values(labels.districtNames({name:'Crownhill',plan:{districts}},{}));
const stems=names.slice(0,16).map(n=>n.split(' ')[0]);
out({names,stems:new Set(stems).size});
""")
    # A walled hill capital of 40,000 had a Fuller Side and a Fuller Ward.
    assert result['stems'] == 16 and len(set(result['names'])) == 17, result


def test_a_lake_towns_quay_fronts_its_houses_and_no_chain_spans_its_mere():
    result = run("""
const works=await import('./web/cartovox-city-art-works.js');
const recipe={version:1,engine:'auto',seed:61,settlement:{name:'Merewick',population:6000,temple:true,plaza:true,port:true,walls:true},
 waterSystem:{version:1,basis:'authored',surface:'lake',bearingDeg:60}};
const g=await wholeTown({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1')),[ox,oy]=chunk.origin;
const ring=(t,k)=>{const r=[];for(let v=t.offsets[k];v<t.offsets[k+1];v++)r.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);return r;};
const seg=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy,t=L?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L)):0;return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const houses=[];for(let k=0;k<chunk.buildings.count;k++)houses.push(ring(chunk.buildings,k));
const roles=chunk.enums['streets.role'];
let quay=0,lonely=0;
for(let k=0;k<chunk.streets.count;k++){
 if(roles[chunk.streets.role[k]]!=='quay')continue;
 const pts=ring(chunk.streets,k);
 for(let i=1;i<pts.length;i++){
  const L=Math.hypot(pts[i][0]-pts[i-1][0],pts[i][1]-pts[i-1][1]),m=[(pts[i][0]+pts[i-1][0])/2,(pts[i][1]+pts[i-1][1])/2];
  quay+=L;
  if(!houses.some(r=>r.some((q,j)=>seg(m,q,r[(j+1)%r.length])<45+L/2)))lonely+=L;
 }
}
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
const wall=g.header.plan.walls[0],points=wall.circuit||wall.points||wall.ring;
const split=works.wallOverWater({id:'w',points,closed:true,width:4},field);
out({quay:Math.round(quay),lonely:Math.round(lonely),crossings:split.crossings.map(c=>({chain:c.chain,span:Math.round(Math.hypot(c.b[0]-c.a[0],c.b[1]-c.a[1]))}))});
""", timeout=300)
    # Walking a lake town of 6,000: its quay ran round the mere's far shore through the
    # fields (about 500 m with no house within 45 m), and the chain between its wall's two
    # shore towers ran 370 m down the length of the mere.
    assert result['quay'] > 600 and result['lonely'] == 0, result
    assert result['crossings'] and all(not c['chain'] and c['span'] > 160 for c in result['crossings']), result


def test_the_fields_round_a_city_are_farmed_as_its_climate_farms_them():
    """A world gives a city its landscape and temperature; its fields follow them (Delta
    V16): vineyards and olive groves in a warm temperate land, rice paddies in the tropics,
    grazing in the cold. A blank city is farmed exactly as before."""
    result = run("""
const veg=await import('./web/cartovox-city-art-vegetation.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const made=await city.generateCity(inputFor(12000));
const field=made.terrain,h=made.header,args=[field,h.plan.footprint||[],h.frame.extent,h.seed,veg.fieldRoads(h)];
const kinds=farming=>{const c={};for(const p of veg.countryside(...args,farming).plots)c[p.kind]=(c[p.kind]||0)+1;return c;};
const same=JSON.stringify(veg.countryside(...args))===JSON.stringify(veg.countryside(...args,'temperate'));
const profile=s=>veg.farmingFor({recipe:{settlement:s}});
// The tropical city draws: no colour or texture is missing for a paddy.
h.recipe={...h.recipe,settlement:{...h.recipe.settlement,biome:'tropical'}};
const view=tiles.loadDocView(h,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const {ops}=tiles.tileOps(view,1,0,0,'plan');
const small=await city.generateCity(inputFor(2500)),sh=small.header,smallArgs=[small.terrain,sh.plan.footprint||[],sh.frame.extent,sh.seed,veg.fieldRoads(sh)];
const farmed=farming=>veg.countryside(...smallArgs,farming).plots.reduce((n,p)=>n+Math.abs(p.ring.reduce((s,q,i)=>{const r=p.ring[(i+1)%p.ring.length];return s+q[0]*r[1]-r[0]*q[1];},0))/2,0);
out({farmedShare:farmed('desert')/farmed('temperate'),same,warm:kinds('mediterranean'),tropical:kinds('tropical'),cold:kinds('cold'),temperate:kinds('temperate'),desert:kinds('desert'),
 palms:veg.countryside(...args,'desert').trees.filter(t=>t.kind==='palm').length,
 profiles:[profile({}),profile({biome:'temperate',temperature:17}),profile({biome:'tropical'}),profile({biome:'tundra'}),profile({biome:'temperate',temperature:9})],
 bad:ops.filter(o=>o.kind==='polygons'&&o.fill!==undefined&&!/^(#|rgb)/.test(String(o.fill))).length});
""")
    assert result['same']
    assert result['warm'].get('vineyard') and result['warm'].get('olive') and not result['temperate'].get('vineyard')
    assert result['tropical'].get('paddy')
    # A desert town's watered ground stands under date palms, its outer land grazed.
    assert result['desert'].get('palm') and result['palms'] and not result['desert'].get('wood')
    # And a town's is a garden belt round it with the open desert beyond, not farmland to
    # its sheet's edges as a temperate town's is.
    # (A town of 2,500 has a sheet only a few hundred metres past its edge: two thirds.)
    assert result['farmedShare'] < .75, result['farmedShare']
    assert result['cold'].get('pasture', 0) > result['temperate'].get('pasture', 0)
    assert result['profiles'] == ['temperate', 'mediterranean', 'tropical', 'cold', 'temperate']
    assert result['bad'] == 0


def test_a_city_keys_its_sights_by_number_in_reading_order():
    """The Places key numbers a city's landmarks, squares, markets, churches, gates and
    bridges (Delta V16): at most 24, apart from one another, named once each, numbered
    north to south, and an author's landmark always among them."""
    result = run("""
const places=await import('./web/cartovox-city-places.js');
const made=await city.generateCity({version:1,recipe:recipeFor(40000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}})});
const [x,y,w,h]=made.header.frame.extent;
made.header.intent={...(made.header.intent||{}),landmarks:[{id:'cathedral1',kind:'cathedral',point:[x+w/2,y+h/2]}]};
const view={header:made.header,names:{cathedral1:'Minster of Hild'},chunks:new Map([...made.chunks].map(([id,b])=>[id,{chunk:doc.decodeChunk(b)}]))};
const list=places.cityPlaces(view);
const gap=Math.min(w,h)/20;
let close=0;
for(const p of list)for(const q of list)if(p!==q&&Math.hypot(p.x-q.x,p.y-q.y)<gap)close++;
const band=h/6,order=list.every((p,i)=>!i||Math.floor((p.y-y)/band)>=Math.floor((list[i-1].y-y)/band));
const inner=places.cityPlaces(view,{area:[x+w/4,y+h/4,x+3*w/4,y+3*h/4]});
out({n:list.length,numbers:list.map(p=>p.n),kinds:[...new Set(list.map(p=>p.kind))],names:new Set(list.map(p=>p.name)).size,close,order,
 minster:list.some(p=>p.name==='Minster of Hild'),inner:inner.every(p=>p.x>=x+w/4&&p.x<=x+3*w/4),innerFirst:inner[0]?.n,gates:list.filter(p=>p.kind==='gate').length,
 inset:(()=>{const {places:keyed,inset}=places.placesWithInset(view);return {same:keyed.length===list.length,ring:inset?.ring?.length||0,church:keyed.find(p=>p.n===inset?.n)?.kind,plain:keyed.every(p=>!('ring' in p))};})()});
""")
    assert 8 <= result['n'] <= 24
    assert result['numbers'] == list(range(1, result['n'] + 1))
    assert result['names'] == result['n'] and result['close'] == 0 and result['order']
    assert result['minster'] and {'church', 'gate'} <= set(result['kinds'])
    assert result['gates'] <= 6
    assert result['inner'] and result['innerFirst'] == 1
    # The key's inset is the plan of its greatest church, and the list carries no rings.
    assert result['inset']['same'] and result['inset']['ring'] >= 4
    assert result['inset']['church'] == 'church' and result['inset']['plain']


def test_a_places_figure_stands_off_the_walls_and_streets_with_a_line_back_to_it():
    result = run("""
const places=await import('./web/cartovox-city-places.js');
const works=await import('./web/cartovox-city-art-works.js');
const furniture=await import('./web/cartovox-city-furniture.js');
const made=await city.generateCity({version:1,recipe:recipeFor(40000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}})});
const view={header:made.header,names:{},chunks:new Map([...made.chunks].map(([id,b])=>[id,{chunk:doc.decodeChunk(b)}]))};
const radius=12,list=places.cityPlaces(view,{marker:radius}),plain=places.cityPlaces(view);
const near=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy||1,t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const bands=[];
for(const w of works.wallLines(made.header)){const pts=w.closed?[...w.points,w.points[0]]:w.points;for(let k=1;k<pts.length;k++)bands.push([pts[k-1],pts[k],w.width/2,true]);}
for(const {chunk} of view.chunks.values()){const s=chunk.streets,[ox,oy]=chunk.origin;for(let i=0;i<s.count;i++)for(let q=s.offsets[i]+1;q<s.offsets[i+1];q++)
 bands.push([[s.coords[2*q-2]+ox,s.coords[2*q-1]+oy],[s.coords[2*q]+ox,s.coords[2*q+1]+oy],(s.width[i]||6)/2]);}
const on=(p,walls=false)=>bands.some(([a,b,half,wall])=>(wall||!walls)&&near(p,a,b)<half+radius);
const at=p=>Number.isFinite(p.mx)?[p.mx,p.my]:[p.x,p.y];
const moved=list.filter(p=>Number.isFinite(p.mx));
// The figures drawn with a leader: a line and a dot under each.
const ops=furniture.placeMarkers({places:moved.map(p=>({n:p.n,px:p.x,py:p.y,mx:p.mx,my:p.my,leader:p.leader})),style:styles.styleFor('plan'),family:'serif'});
out({n:list.length,same:list.map(p=>[p.n,p.x,p.y]).join()===plain.map(p=>[p.n,p.x,p.y]).join(),
 onBefore:plain.filter(p=>on([p.x,p.y])).length,stillOn:list.filter(p=>on(at(p))).length,onWall:list.filter(p=>on(at(p),true)).length,moved:moved.length,gatesMoved:moved.filter(p=>p.kind==='gate').length,
 far:moved.map(p=>Math.hypot(p.mx-p.x,p.my-p.y)/radius),leaders:moved.filter(p=>p.leader).length,
 leadersRight:moved.every(p=>!!p.leader===Math.hypot(p.mx-p.x,p.my-p.y)>radius*1.2),lines:ops.filter(o=>o.kind==='lines').reduce((n,o)=>n+o.source.rings.length,0)});
""".replace('styles.styleFor', "(await import('./web/cartovox-city-art-styles.js')).styleFor"))
    # The same places, numbered the same; a gate's figure sat on its wall's line.
    assert result['same'] and result['onBefore'] >= 1 and result['gatesMoved'] >= 1, result
    # Now none stands on a wall and at most one, hemmed in, on a street; none moved more
    # than five radii, and one moved off its place has a line back to it.
    assert result['onWall'] == 0 and result['stillOn'] <= 1 and max(result['far']) <= 5.01, result
    assert result['leadersRight'] and result['lines'] == result['leaders'], result


def test_a_desert_towns_yards_are_earth_not_grass():
    """A desert town's yards, courts and greens are drawn as packed earth and sand, not a
    temperate sheet's green; its yard trees are a few palms (Delta V16). A temperate town
    draws exactly as before."""
    result = run(LOADED + """
const lum=c=>{const m=String(c).match(/^#(..)(..)(..)/);return m?[1,2,3].map(i=>parseInt(m[i],16)):null;};
// Greenness: green over red (sand and earth are redder than they are green).
const green=c=>{const v=lum(c);return v?v[1]-v[0]:0;};
const z=Math.min(zmax,2),[x,y]=centre(z);
const draw=farming=>{
 view.ctx={...view.ctx,farming};
 for(const c of view.chunks.values())c.art={};
 const {ops}=tiles.tileOps(view,z,x,y,'adventure');
 const blocks=ops.filter(o=>o.layer===styles.LAYERS.blocks&&o.fill&&['ward:residential','ward:craft','ward:townhouse'].includes(o.legend)).map(o=>o.fill);
 const textures=ops.filter(o=>o.texture).map(o=>o.texture);
 const trees=ops.filter(o=>o.layer===styles.LAYERS.trees&&o.kind==='circles').reduce((n,o)=>n+o.source.points.length/3,0);
 return {blocks,grass:textures.filter(t=>t==='grass').length,trees,json:JSON.stringify(ops)};
};
const before=JSON.stringify(tiles.tileOps(view,z,x,y,'adventure').ops);
const temperate=draw('temperate'),desert=draw('desert');
out({same:before===temperate.json,temperateGreen:Math.max(...temperate.blocks.map(green)),desertGreen:Math.max(...desert.blocks.map(green)),
 blocks:desert.blocks.length,trees:[temperate.trees,desert.trees]});
""")
    assert result['same']
    assert result['blocks'] > 0, result
    assert result['desertGreen'] < result['temperateGreen'] and result['desertGreen'] <= -12, result
    assert result['trees'][1] < result['trees'][0], result


def test_a_districts_name_fits_its_ground():
    result = run("""
const labels=await import('./web/cartovox-city-labels.js');
// A lake on the west, level dry ground in the middle, a hillside rising 1 in 7 on the east.
const cols=300,rows=100,height=new Int16Array(cols*rows);
for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){const x=(c+.5)*10;height[r*cols+c]=Math.round(Math.max(0,x-2000)*.15*10);}
const field=new terrain.TerrainField({cellM:10,cols,rows,origin:[0,0],height,water:[{id:'mere',kind:'lake',polygon:[[0,0],[200,0],[200,1000],[0,1000]]}]});
const types=['suburb','wealthy','docks','residential','slums','warehouse'],districts=[],ground={};
for(const [g,x] of [['shore',210],['level',1100],['hill',2400]])for(let i=0;i<30;i++){
 const y=(i%6)*160+10,id=`${g}${i}`,box=[x,y,x+150,y+150];
 districts.push({id,type:types[i%6],area_m2:22500-i,bbox:box,boundary:[[box[0],box[1]],[box[2],box[1]],[box[2],box[3]],[box[0],box[3]]]});
 ground[id]=g;
}
const names=labels.districtNames({name:'Fitton',plan:{districts}},{},field);
const plain=labels.districtNames({name:'Fitton',plan:{districts}},{});
const by={shore:[],level:[],hill:[]};
for(const [id,n] of Object.entries(names))by[ground[id]].push(n);
out({by,kept:Object.keys(names).filter(id=>names[id]===plain[id]).length,count:Object.keys(names).length});
""")
    stem = lambda n: n.split(' ')[0]
    word = lambda n: n.split(' ', 1)[1] if ' ' in n else n
    wet = {'Marsh', 'Brook', 'Willow', 'Heron', 'Duck', 'Water', 'Harbour', 'Pier', 'Anchor', 'Ferry', 'Sluice', 'Lock', 'Weir'}
    by = result['by']
    # A hill town had a Marsh Green on its hillside: wet stems only by water, Marsh only
    # on low ground by it; Hill, Heights and Mount only on a slope; Strand, Quay, Wharf and
    # Docks only by the water.
    assert not [n for n in by['level'] + by['hill'] if stem(n) in wet], by
    assert not [n for n in by['shore'] + by['level'] if word(n) in {'Hill', 'Heights', 'Mount'}], by
    assert not [n for n in by['level'] + by['hill'] if word(n) in {'Strand', 'Quay', 'Wharf', 'Docks'}], by
    assert not [n for n in by['hill'] if word(n) == 'Bottoms'], by
    assert any(word(n) in {'Strand', 'Quay', 'Wharf', 'Docks'} for n in by['shore']), by
    # A name that suits its ground is the one it had.
    assert result['kept'] >= result['count'] // 3, result


def test_material_tiles_match_the_print_marks_and_meet_across_the_frame_origin(playwright_browser):
    from pathlib import Path

    import numpy as np

    web = Path(__file__).resolve().parents[1] / 'web'
    page = playwright_browser.new_page()
    try:
        def scripts(route):
            path = route.request.url.split('city.test/')[1]
            if not path:
                return route.fulfill(body='<title>City tile</title>', content_type='text/html')
            assert path.endswith('.js') and '..' not in path
            route.fulfill(path=web / path, content_type='text/javascript')

        page.route('https://city.test/**', scripts)
        page.goto('https://city.test/')
        result = page.evaluate("""async()=>{
          const {drawOps}=await import('/cartovox-city-paint.js');
          const {styleFor}=await import('/cartovox-city-art-styles.js');
          const {texture}=await import('/cartovox-city-art-textures.js');
          const m=CartoVoxMaterials, look=styleFor('adventure');
          const sources=[],raster=m.raster;
          m.raster=(id,options)=>{
            const tile=raster(id,options);
            sources.push(tile.canvas);
            return tile;
          };
          const out={};
          for(const id of ['tile','slate','thatch','shingle','plaster','dirt','ripples']){
            const tex=texture('adventure',id),marks=m.vector(id,{look,detail:'print'}).marks;
            if(JSON.stringify(tex.marks)!==JSON.stringify(marks))throw Error(id);
            if(m.resolve(id).startsWith('roof.')&&
              (marks[0].stroke||marks[0].fill)!==look.materials[id].line)throw Error(id);
            const scale=id==='ripples'?8:32;
            const op={layer:1,kind:'polygons',texture:id,textureAngle:.48,
              source:{rings:[[[-20,-20],[20,-20],[20,20],[-20,20]]]}};
            const frames=[];
            function read(x,w){
              const c=new OffscreenCanvas(w,96).getContext('2d');
              // Undo just this viewport's displacement. All three fills
              // must sample exactly the same bitmap at the same phase.
              const create=c.createPattern.bind(c);
              c.createPattern=(...args)=>{
                const pattern=create(...args),set=pattern.setTransform.bind(pattern);
                pattern.setTransform=matrix=>{
                  const m=c.getTransform().multiply(DOMMatrix.fromMatrix(matrix));
                  if(Math.abs(Math.atan2(m.b,m.a)-op.textureAngle)>1e-7)throw Error(id+" angle");
                  frames.push([m.a,m.b,m.c,m.d,m.e+x*scale,m.f]);
                  set(matrix);
                };
                return pattern;
              };
              c.fillStyle='#fff';c.fillRect(0,0,w,96);
              drawOps(c,[op],{scale,box:[x,-1,x+w/scale,96/scale-1],style:'adventure',tile:true});
              return c.getImageData(0,0,w,96).data;
            }
            const whole=read(-128/scale,256),sides=[read(-128/scale,128),read(0,128)];
            if(!whole.some(v=>v<255))throw Error(id);
            if(new Set(sources.slice(-3)).size!==1||frames.length!==3||
               frames.some(frame=>frame.some((v,k)=>v!==frames[0][k])))throw Error(id+' phase');
            const errors=new Uint8Array(256*96);
            for(let j=0;j<whole.length;j++){
              const half=(j>>9)&1, i=(j>>10)*512+(j&511);
              errors[j>>2]=Math.max(errors[j>>2],Math.abs(whole[j]-sides[half][i]));
            }
            out[id]=Array.from(errors);
          }
          return [sources.length,out];
        }""")
        calls, differences = result
        assert calls == 3 * len(differences)
        # Skia's filtered samples can round differently at a new raster
        # origin. Allow under 2% of full contrast at an isolated pixel
        # only. Across an 8-pixel-wide patch (one minimum pattern
        # repeat) or along the join, require at most one level of
        # absolute error on average, even taking the worst channel.
        for name, errors in differences.items():
            diff = np.reshape(errors, (96, 256))
            patches = np.lib.stride_tricks.sliding_window_view(diff, (8, 8))
            assert diff.max() / 255 < .02, name
            assert patches.mean(axis=(-1, -2)).max() <= 1, name
            assert diff[:, 127:129].mean() <= 1, name
    finally:
        page.close()
