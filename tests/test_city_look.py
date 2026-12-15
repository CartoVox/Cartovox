"""How a city looks (Delta V16): the sun and its shadows, trees in yards and along the
avenues, castles and keeps, the night style and the old map style
(web/cartovox-city-art-*.js, -paint.js, -tiles.js, -furniture.js, -labels.js)."""
from city_node import run

# A walled river city, loaded the way a tile worker holds it, and a close tile at its centre.
LOADED = """
const paint=await import('./web/cartovox-city-paint.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const generated=await city.generateCity(inputFor(20000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const files={terrain:{height:generated.terrainFiles.height,water:generated.terrainFiles.water},chunks:Object.fromEntries(generated.chunks)};
const view=tiles.loadDocView(generated.header,files);
const zmax=tiles.maxZoom(generated.header);
const centre=z=>{const n=2**z,[sx,sy,side]=tiles.tileSquare(generated.header),size=side/n;return [Math.floor(-sx/size),Math.floor(-sy/size)];};
const closeOps=(style='plan')=>{const [x,y]=centre(zmax);return tiles.tileOps(view,zmax,x,y,style).ops;};
"""


def test_the_sun_sets_the_side_the_shadows_fall_and_can_be_turned_off():
    result = run(LOADED + """
const shadows=light=>{tiles.setLight(view,light);return closeOps().filter(o=>o.layer===styles.LAYERS.shadows&&o.offset).map(o=>o.offset);};
const nw=shadows(null),se=shadows({sun:135,shadows:true}),east=shadows({sun:90,shadows:true}),off=shadows({sun:315,shadows:false});
const same=JSON.stringify(shadows({sun:315,shadows:true}))===JSON.stringify(nw);
out({nw,se,east,off:off.length,same,light:styles.lightOf(null)});
""")
    assert result['nw'] and result['se'] and result['east']
    # From the north-west the shadows fall south-east; from the south-east, north-west;
    # from the east, west.
    assert all(dx > 0 and dy > 0 for dx, dy in result['nw'])
    assert all(dx < 0 and dy < 0 for dx, dy in result['se'])
    assert all(dx < 0 and abs(dy) < 1e-9 for dx, dy in result['east'])
    assert result['off'] == 0
    # The default sun draws exactly as before.
    assert result['same'] and result['light']['cast'] == [1, 1] and result['light']['hill'] == [-.5, -.5]


def test_trees_stand_in_the_yards_and_in_rows_down_the_avenues():
    result = run(LOADED + """
const veg=await import('./web/cartovox-city-art-vegetation.js');
let yards=0,inHouse=0;
for(const [id,v] of view.chunks){
 if(id==='arterials')continue;
 const c=v.chunk,t=veg.yardTrees(c),houses=[];
 for(let i=0;i<c.buildings.count;i++){const r=[];for(let k=c.buildings.offsets[i];k<c.buildings.offsets[i+1];k++)r.push([c.buildings.coords[2*k],c.buildings.coords[2*k+1]]);houses.push(r);}
 for(let k=0;k<t.length;k+=3){yards++;if(houses.some(r=>veg.pointInRing(t[k],t[k+1],r)))inHouse++;}
}
// A city of 60,000 planned by districts: its high roads out through the newer town.
const big=await city.generateCity(inputFor(60000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const bigField=(await import('./web/cartovox-city-terrain.js')).fieldFromDocument(big.header.terrain,big.terrainFiles.height,big.terrainFiles.water);
const avenues=veg.avenueTrees(big.header,bigField);
let wet=0,onOld=0;
const old=big.header.plan.districts.filter(d=>d.type==='old-town'&&d.boundary).map(d=>d.boundary);
for(let k=0;k<avenues.length;k+=3){
 if(bigField.isWet([avenues[k],avenues[k+1]]))wet++;
 if(old.some(r=>veg.pointInRing(avenues[k],avenues[k+1],r)))onOld++;
}
const treeLayer=closeOps().filter(o=>o.layer===styles.LAYERS.trees).length;
out({yards,inHouse,avenues:avenues.length/3,wet,onOld,treeLayer});
""")
    assert result['yards'] > 100 and result['inHouse'] == 0, result
    # The old town keeps its high streets bare.
    assert result['avenues'] > 20 and result['wet'] == 0 and result['onOld'] == 0, result


def test_a_castles_keep_has_turrets_its_towers_are_d_shaped_and_its_roofs_battlemented():
    result = run("""
const castle=await import('./web/city-castle.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const rows={};
for(const style of ['keep','concentric','motte']){
 const recipe=castle.castleRecipe(recipeFor(200,{seed:7}),{style,moat:'dry'});
 const made=await castle.castleCity({recipe});
 const c=doc.decodeChunk(made.chunks.get('d1')),kinds=c.enums['buildings.kind'],shapes={};
 for(let i=0;i<c.buildings.count;i++){const k=kinds[c.buildings.kind[i]];(shapes[k]||(shapes[k]=[])).push(c.buildings.offsets[i+1]-c.buildings.offsets[i]);}
 const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
 const {ops}=tiles.opsForBox(view,[-120,-120,120,120],.1,'plan',{labels:false,relief:false});
 const merlons=ops.filter(o=>o.layer===styles.LAYERS.roofDetail&&o.kind==='polygons'&&o.source.rings).reduce((n,o)=>n+o.source.rings.length,0);
 rows[style]={keep:shapes.keep,towers:shapes.tower,merlons};
}
out(rows);
""")
    # A stone keep clasps a turret at each corner (20 corners), a concentric castle's is round.
    assert result['keep']['keep'] == [20] and result['concentric']['keep'] == [20]
    # A timber keep on its motte stays a plain square tower.
    assert result['motte']['keep'] == [4]
    # Wall towers are D-shaped (11 points), and two drum towers flank a stone gatehouse.
    assert result['keep']['towers'].count(11) >= 4 and result['keep']['towers'].count(12) >= 2
    assert result['keep']['merlons'] > 100 and result['concentric']['merlons'] > 100


def test_by_night_the_houses_windows_and_the_street_lamps_are_lit():
    result = run(LOADED + """
const lit=style=>{const ops=closeOps(style),night=styles.styleFor(style).night;
 return {panes:ops.filter(o=>night&&o.fill===night.window).reduce((n,o)=>n+(o.source.rings?.length||0),0),
  lamps:ops.filter(o=>night&&o.fill===night.lamp).reduce((n,o)=>n+(o.source.points?.length||0)/3,0),
  pools:ops.filter(o=>night&&o.fill===night.glow&&o.kind==='circles')
    .map(o=>[o.source.points[2],o.alpha]),
  dark:styles.styleFor(style).paper};};
const far=tiles.tileOps(view,1,...centre(1),'night').ops.filter(o=>o.fill===styles.styleFor('night').night.window).length;
out({night:lit('night'),plan:lit('plan'),far,featured:styles.FEATURED_STYLES.includes('night')});
""")
    assert result['night']['panes'] > 20 and result['night']['lamps'] > 5, result
    assert result['plan']['panes'] == 0 and result['plan']['lamps'] == 0
    # At one lamp, compose the concentric samples outside-in. No
    # visible jump at the edge or within the falloff to the centre.
    pools = result['night']['pools']
    assert pools and not result['plan']['pools']
    radius = pools[0][0]
    opacity = 0
    for r, alpha in pools:
        if r > radius:
            break  # next chunk
        previous, radius = opacity, r
        opacity += (1 - opacity) * alpha
        assert 0 < opacity - previous < .02
    assert .22 < opacity < .25
    assert result['featured']


def test_the_old_map_is_lettered_by_hand_and_framed_with_a_decorative_border():
    result = run(LOADED + """
const furniture=await import('./web/cartovox-city-furniture.js');
const spec={show:{title:true,scale:true},title:'Testford',subtitle:''};
const old=furniture.furnitureOps(spec,'old-map',1200,800,2),plain=furniture.furnitureOps(spec,'plan',1200,800,2);
const titleAt=ops=>Math.min(...ops.filter(o=>o.kind==='text').flatMap(o=>o.items.map(i=>i.y)));
const unframed=furniture.furnitureOps({...spec,show:{...spec.show,border:false}},'old-map',1200,800,2);
const boxes=furniture.furnitureBoxes(old);
out({frames:old.filter(o=>o.frame).length,plainFrames:plain.filter(o=>o.frame).length,unframed:unframed.filter(o=>o.frame).length,
 whole:boxes.some(b=>b[2]-b[0]>1000),titleOld:titleAt(old),titlePlain:titleAt(plain),
 family:styles.styleFor('old-map').type.family,available:styles.STYLE_IDS.includes('old-map'),
 paints:closeOps('old-map').length>0});
""")
    assert result['frames'] >= 5 and result['plainFrames'] == 0 and result['unframed'] == 0
    # The frame is no furniture a name must keep clear of; the title stands inside it.
    assert not result['whole'] and result['titleOld'] > result['titlePlain']
    # Lettered in the app's own script face, the same on every system (no system chancery).
    assert result['family'].startswith("'CartoVox Script'") and 'Chancery' not in result['family'] and result['available'] and result['paints']


def test_a_city_sheet_can_be_drawn_in_each_season_and_summer_is_as_before():
    """Every hand-drawn and palette style has spring, autumn and winter (Delta V16):
    winter lays snow on the ground and the roofs, strips the trees and freezes the ponds
    and small lakes; autumn turns the woods; summer is the style exactly as it was."""
    result = run("""
const styles=await import('./web/cartovox-city-art-styles.js');
const tiles=await import('./web/cartovox-city-tiles.js');
const made=await city.generateCity(inputFor(1500,{seed:61,waterSystem:{version:1,basis:'authored',surface:'lake',bearingDeg:60}}));
const view=tiles.loadDocView(made.header,{terrain:{height:made.terrainFiles.height,water:made.terrainFiles.water},chunks:Object.fromEntries(made.chunks)});
const light=c=>styles.parseColour(c).slice(0,3).reduce((a,b)=>a+b,0);
const [ex,ey,ew,eh]=made.header.frame.extent;
const ops=style=>{for(const c of view.chunks.values())c.art={};view.cache={};return tiles.opsForBox(view,[ex,ey,ex+ew,ey+eh],2,style,{labels:false}).ops;};
const summer=JSON.stringify(ops('plan')),winter=ops('plan@winter');
const base=styles.styleFor('plan'),snow=styles.styleFor('plan@winter'),fall=styles.styleFor('plan@autumn');
out({ids:styles.STYLE_IDS.some(id=>id.includes('@')),seasons:styles.SEASONS,
 same:summer===JSON.stringify(ops('plan')),differs:summer!==JSON.stringify(winter),
 ice:winter.some(o=>o.fill===snow.ice),
 lighter:[light(snow.land)>light(base.land),light(snow.materials.tile.base)>light(base.materials.tile.base)],
 autumn:fall.tree!==base.tree,survey:styles.withSeason('survey','winter'),round:styles.seasonOf(styles.withSeason('old-map','winter')),
 summerId:styles.withSeason('plan','summer')});
""")
    assert not result['ids'] and result['seasons'] == ['spring', 'summer', 'autumn', 'winter']
    assert result['same'] and result['differs']
    assert result['ice'], 'the lake beside the town is frozen in winter'
    assert result['lighter'] == [True, True]
    assert result['autumn']
    assert result['survey'] == 'survey' and result['round'] == ['old-map', 'winter'] and result['summerId'] == 'plan'


def test_a_printed_key_lines_up_merges_like_grounds_and_no_street_name_crosses_a_wall():
    """Round fourteen's look at the sheets at print size: the key's words began a few
    points apart down a column (centred on a width the font did not keep); its pale ward
    swatches could not be told apart; and a ring street under a town wall had its name
    written across the wall."""
    result = run("""
const furn=await import('./web/cartovox-city-furniture.js'),styles=await import('./web/cartovox-city-art-styles.js');
const labels=await import('./web/cartovox-city-labels.js'),tiles=await import('./web/cartovox-city-tiles.js'),works=await import('./web/cartovox-city-art-works.js');
const style=styles.styleFor('old-map');
const entries=[{key:'arterials',label:'High roads'},{key:'streets',label:'Streets'},{key:'ward:market',label:'Market'},{key:'ward:temple',label:'Temple ground'},{key:'ward:docks',label:'Docks'}];
const key=furn.legend({x:800,y:600,entries,heading:'Map key',style,family:'serif',unit:1});
const words=key.ops.filter(op=>op.kind==='text').flatMap(op=>op.items).filter(i=>i.align==='left');
const recipe=recipeFor(60000,{seed:206,waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:160,riverWidthM:90,riverForm:'braided'}});
Object.assign(recipe.settlement,{port:true,roadBearings:[0,120,240]});
const g=await city.generateCity({version:1,recipe});
const view=tiles.loadDocView(g.header,{terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)});
const placed=labels.placeLabels(view,1,'engraved');
const walls=works.wallLines(g.header);
const seg=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const onWall=placed.filter(l=>l.kind==='street'&&walls.some(w=>{const pts=w.closed?[...w.points,w.points[0]]:w.points;return pts.some((p,k)=>k>0&&seg([l.x,l.y],pts[k-1],p)<w.width/2);}));
out({labels:words.map(i=>i.text),xs:[...new Set(words.map(i=>Math.round(i.x)))],streets:placed.filter(l=>l.kind==='street').length,walls:walls.length,onWall:onWall.length});
""", timeout=300)
    # Market and temple ground are one colour on the old map: one row, both names (on two
    # lines, the key's other words being short: test_a_long_merged_key_row_wraps...).
    assert result['labels'][2:4] == ['Market,', 'Temple ground'] and len(result['labels']) == 5, result
    assert len(result['xs']) == 1, result
    assert result['walls'] and result['streets'] > 5 and result['onWall'] == 0, result


def test_a_long_merged_key_row_wraps_within_the_keys_width():
    result = run("""
const furn=await import('./web/cartovox-city-furniture.js'),styles=await import('./web/cartovox-city-art-styles.js');
const style=styles.styleFor('plan'),base=[{key:'arterials',label:'High roads'},{key:'streets',label:'Streets'},{key:'buildings',label:'Buildings'}];
// Four grounds the plan style draws in one colour, as one row with all their names.
const pale={...style,wards:{...style.wards,manor:style.wards.gentry,townhouse:style.wards.gentry,slum:style.wards.gentry}};
const like=[{key:'ward:gentry',label:'Wealthy houses'},{key:'ward:manor',label:'Manors'},{key:'ward:townhouse',label:'Town houses'},{key:'ward:slum',label:'Poor quarter'}];
const width=entries=>{const k=furn.legend({x:800,y:600,entries,heading:'Map key',style:pale,family:'serif',unit:1});return {w:k.width,h:k.height,
 words:k.ops.filter(op=>op.kind==='text').flatMap(op=>op.items).filter(i=>i.align==='left')};};
// The key with the longest of those names alone: a name is never broken.
const alone=width([...base,like[0]]),merged=width([...base,...like]);
const frame=[800-merged.w,600-merged.h,800,600];
out({alone:alone.w,merged:merged.w,tall:[alone.h,merged.h],lines:merged.words.map(i=>i.text),
 inside:merged.words.every(i=>i.x>=frame[0]&&i.x+i.width<=frame[2]&&i.y>=frame[1]&&i.y<=frame[3])});
""")
    # On one line, "Wealthy houses, Manors, Town houses, Poor quarter" widened the key to
    # half again its width; now its names wrap between them within the key's own width.
    # (as wide as that name and its comma)
    assert result['merged'] <= result['alone'] + 5, result
    assert result['tall'][1] > result['tall'][0], result
    wrapped = [line for line in result['lines'] if line not in ('High roads', 'Streets', 'Buildings')][-4:]
    assert len(wrapped) >= 2 and ' '.join(wrapped).replace(',', '') == 'Wealthy houses Manors Town houses Poor quarter', result
    assert result['inside'], result


def test_a_river_too_narrow_for_its_name_is_named_along_its_course():
    """A river town seen whole (a laptop's window fits a town of 30,000 at about 4.5 m a
    pixel) had no name on it at all: the river, drawn by its banks, was named only where
    its name fitted between them, and the quarters' names were wider than their ground.
    The river's name now runs along its course, and finds a free stretch of it when the
    map's furniture covers its usual places."""
    result = run("""
const labels=await import('./web/cartovox-city-labels.js'),tiles=await import('./web/cartovox-city-tiles.js');
const g=await city.generateCity(inputFor(30000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}}));
const files={terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)};
const water=placed=>placed.filter(l=>l.kind==='water');
const view=tiles.loadDocView(g.header,files);
const whole=water(labels.placeLabels(view,4.5,'plan'));
// Furniture over the first place the name took: it moves along the river.
const first=whole[0];
const box=first?[first.x-200,first.y-200,first.x+200,first.y+200]:[0,0,0,0];
const moved=water(labels.placeLabels(tiles.loadDocView(g.header,files),4.5,'plan',{avoid:[box]}));
out({kinds:view.field.water.map(b=>b.kind+':'+!!b.polygon),whole:whole.length,moved:moved.length,
 clear:moved.every(l=>!labels.labelCovered(l,[box]))});
""", timeout=300)
    assert 'river:true' in result['kinds'], result
    assert result['whole'] >= 1 and result['moved'] >= 1 and result['clear'], result


def test_a_generated_lake_is_named_not_called_lake():
    """A lake the site drew with no name of its own was labelled lowercase "lake" (the
    site's word for its kind). It now has no stored name, so the city's tongue names it
    (a small one as a pond); until then the map gives it a proper placeholder."""
    result = run("""
const labels=await import('./web/cartovox-city-labels.js'),tiles=await import('./web/cartovox-city-tiles.js'),names=await import('./web/city-names.js');
const g=await city.generateCity(inputFor(3000,{waterSystem:{version:1,basis:'authored',surface:'lake',bearingDeg:30}}));
const files={terrain:{height:g.terrainFiles.height,water:g.terrainFiles.water},chunks:Object.fromEntries(g.chunks)};
const view=tiles.loadDocView(g.header,files);
const lake=view.field.water.find(b=>b.kind==='lake');
const shown=[2,1,.5].flatMap(mpp=>labels.placeLabels(tiles.loadDocView(g.header,files),mpp,'plan').filter(l=>l.kind==='water').map(l=>l.text));
const asked=names.namedFeatures({header:g.header,chunks:g.chunks,terrainFiles:g.terrainFiles}).filter(f=>f.kind==='water');
out({stored:lake?.name??null,shown,asked,pond:labels.waterClass({kind:'lake',polygon:[[0,0],[100,0],[100,100],[0,100]]}),
 lakeClass:labels.waterClass({kind:'lake',polygon:[[0,0],[300,0],[300,300],[0,300]]}),pondName:labels.placeholderName('water','x','pond')});
""", timeout=300)
    assert result['stored'] is None, result
    assert result['shown'] and all(text[0].isupper() and text.lower() != 'lake' for text in result['shown']), result
    assert any(row['class'] in ('lake', 'pond') for row in result['asked']), result
    assert result['pond'] == 'pond' and result['lakeClass'] == 'lake' and result['pondName'].endswith(' Pond'), result


def test_a_narrow_view_keeps_the_key_whole_and_the_compass_off_the_title():
    result = run("""
const furn=await import('./web/cartovox-city-furniture.js');
const legend=[{key:'arterials',label:'High roads'},{key:'streets',label:'Streets'},{key:'ward:manor',label:'Manors'},{key:'ward:slum',label:'Poor quarter'},{key:'ward:guild',label:'Guild halls'}];
// A phone-width view with most of it reserved for a panel: before, the key ran off the
// left edge and the rose sat on the cartouche.
const spec={show:{title:true,legend:true,compass:true,scale:true},title:'Longburgh-upon-Mere',subtitle:'A market town',legend,legendHeading:'Map key',clearRight:300,unit:1};
const ops=furn.furnitureOps(spec,'plan',390,700,2);
const frame=ops.find(o=>o.kind==='polygons'&&o.alpha===.94).source.rings[0];
const words=ops.filter(o=>o.kind==='text').flatMap(o=>o.items).filter(i=>i.align==='left');
const rose=ops.find(o=>o.kind==='circles'&&o.alpha===.82).source.points;
const title=ops.filter(o=>o.kind==='polygons'&&o.alpha===.96)[0].source.rings[0];
out({key:[[Math.min(...frame.map(p=>p[0])),0,Math.max(...frame.map(p=>p[0]))],...words.map(i=>[i.x,i.y,i.x+i.width])],rose:[...rose],titleBottom:Math.max(...title.map(p=>p[1])),titleRight:Math.max(...title.map(p=>p[0]))});
""")
    assert all(x0 >= 0 and x1 <= 390 for x0, _, x1 in result['key']), result
    cx, cy, r = result['rose']
    # The rose stands clear of the cartouche: beside it or under it.
    assert cx - r >= result['titleRight'] or cy - r >= result['titleBottom'], result


def test_close_shade_follows_roof_planes_and_feathers_out_from_the_footprint():
    result = run(LOADED + """
const inspect=enabled=>{
 tiles.setLight(view,{sun:301,shadows:enabled});
 const ops=tiles.opsForBox(view,[-170,-170,170,170],.12,'adventure',{labels:false,relief:false}).ops;
 const shadows=ops.filter(o=>o.layer===styles.LAYERS.shadows&&o.source?.cls==='buildings');
 const grades=new Set(ops.filter(o=>o.layer===styles.LAYERS.roofs&&o.fill).map(o=>o.fill));
 return {grades:grades.size,foot:shadows.some(o=>o.stroke&&!o.offset),
  weights:[...new Set(shadows.filter(o=>o.offset).map(o=>o.alpha))]};
};
out([inspect(true),inspect(false)]);
""")
    on, off = result
    assert on["grades"] > 5
    assert on["foot"] and len(on["weights"]) == 3
    assert not off["foot"] and not off["weights"]
