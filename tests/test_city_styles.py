"""City styles (CB1 Phase A): named presets over the planner's own knobs."""
import json

import pytest

from city_node import run

STYLE_IDS = ['as-grown', 'star-fort', 'walled-medina', 'castle-town',
             'roman-castrum', 'grid-capital']


def test_every_style_is_a_known_recipe_bundle_and_as_grown_changes_nothing():
    result = run("""
const styles=await import('./web/cartovox-city-styles.js');
const base=recipeFor(80000);
out(styles.CITY_STYLES.map(row=>({id:row.id,name:row.name,note:row.note,
 recipe:row.recipe?styles.styledRecipe({...base,cityStyle:row.id}):null,
 asGrown:styles.styledRecipe({...base,cityStyle:'as-grown'})})));
""")
    assert [row['id'] for row in result] == STYLE_IDS
    by = {row['id']: row for row in result}
    assert by['as-grown']['recipe'] is None
    # As grown is the recipe it was given: nothing new, so a city without a
    # style plans exactly as it did before styles existed.
    assert by['as-grown']['asGrown']['cityStyle'] == 'as-grown'
    assert 'layout' not in by['as-grown']['asGrown']
    assert 'townPlan' not in by['as-grown']['asGrown']

    star = by['star-fort']['recipe']
    assert star['layout'] == 'grid' and star['shape'] == 'round'
    assert star['settlement']['walls'] is True
    assert star['settlement']['wallMoat'] == 'wet'
    assert star['settlement']['roadCount'] == 4
    assert star['settlement']['citadel'] is True
    assert star['settlement']['urbanDensity'] == 14
    assert star['townPlan']['lotScale'] < 1

    medina = by['walled-medina']['recipe']
    assert medina['layout'] == 'organic'
    assert medina['settlement']['wallMoat'] == 'none'
    assert medina['settlement']['roadCount'] == 2
    assert medina['townPlan']['irregularity'] > 2

    castle = by['castle-town']['recipe']
    assert castle['settlement']['walls'] is False
    assert castle['settlement']['wallMoat'] == 'none'
    assert castle['settlement']['citadelMoat'] == 'wet'

    castrum = by['roman-castrum']['recipe']
    assert castrum['shape'] == 'rectangular'
    assert castrum['settlement']['walls'] is True
    assert castrum['settlement']['wallMoat'] == 'dry'
    assert castrum['settlement']['citadel'] is False
    assert castrum['settlement']['capital'] is False

    capital = by['grid-capital']['recipe']
    assert capital['settlement']['wallMoat'] == 'wet'
    # The palace precinct is the capital's stronghold; no separate citadel.
    assert capital['settlement']['citadel'] is False
    assert capital['settlement']['capital'] is False
    assert capital['townPlan']['blockScale'] > 1


def test_each_style_plans_the_signature_its_name_promises():
    result = run("""
const styles=await import('./web/cartovox-city-styles.js');
const rows=[];
for(const style of styles.CITY_STYLES){
 const made=plan.planCity({version:1,recipe:recipeFor(80000,style.id==='as-grown'?{}:{cityStyle:style.id})});
 const layout=made.layout;
 const townWalls=(layout?.walls||[]).filter(w=>!w.citadel);
 rows.push({id:style.id,style:made.input.recipe.cityStyle||null,
  districts:layout?.districts?.length??0,townWalls:townWalls.length,
  gates:townWalls.reduce((sum,w)=>sum+(w.gates||[]).length,0),
  moat:layout?.moat?.kind||'none',citadel:layout?.citadel?.moat||null,
  kasbah:(layout?.walls||[]).some(w=>w.kasbah),
  plazas:made.intent.plazas.length,landmarks:made.intent.landmarks.map(m=>m.kind),
  arterials:made.intent.arterials.map(a=>({class:a.class,width:a.width})),
  notes:layout?.diagnostics||[],eras:made.intent.eras.length,
  star:(layout?.walls||[]).find(w=>w.id==='style-star-fort-wall')?{
   trace:(layout.walls.find(w=>w.id==='style-star-fort-wall').trace||null),
   bastions:(layout.walls.find(w=>w.id==='style-star-fort-wall').bastions||[]).length,
   ravelins:(layout.walls.find(w=>w.id==='style-star-fort-wall').ravelins||[]).length,
   curtains:(layout.walls.find(w=>w.id==='style-star-fort-wall').curtains||[]).length}:null});
}
out(rows);
""")
    by = {row['id']: row for row in result}
    grown = by['as-grown']
    assert grown['style'] is None and grown['moat'] == 'none'
    assert grown['plazas'] == 0 and grown['landmarks'] == []

    star = by['star-fort']
    assert star['style'] == 'star-fort'
    assert (star['townWalls'], star['gates'], star['moat']) == (1, 4, 'wet')
    assert star['citadel'] is not None
    assert star['star']['trace'] == 'bastioned'
    assert 5 <= star['star']['bastions'] <= 8
    assert star['star']['bastions'] == star['star']['curtains']
    assert star['star']['ravelins'] == 4

    medina = by['walled-medina']
    assert medina['style'] == 'walled-medina'
    assert (medina['townWalls'], medina['gates'], medina['moat']) == (2, 3, 'none')
    assert medina['citadel'] is None and medina['kasbah'] is True
    assert 'temple' in medina['landmarks']
    assert any(line['class'] == 'avenue' for line in medina['arterials'])

    castle = by['castle-town']
    assert castle['style'] == 'castle-town'
    assert castle['townWalls'] == 0 and castle['gates'] == 0
    assert castle['moat'] == 'none'
    assert castle['citadel'] == 'wet'
    assert 'barracks' in castle['landmarks'] and 'temple' in castle['landmarks']

    castrum = by['roman-castrum']
    assert castrum['style'] == 'roman-castrum'
    assert (castrum['townWalls'], castrum['gates'], castrum['moat']) == (1, 4, 'dry')
    assert castrum['citadel'] is None
    assert 'temple' in castrum['landmarks']

    capital = by['grid-capital']
    assert capital['style'] == 'grid-capital'
    # The city wall and the palace precinct's own wall; the four city gates
    # plus the palace wall's gates.
    assert (capital['townWalls'], capital['moat']) == (2, 'wet')
    assert capital['gates'] >= 4
    # The palace precinct is the capital's stronghold; no separate citadel.
    assert capital['citadel'] is None
    assert 'palace' in capital['landmarks']
    assert [line['class'] for line in capital['arterials']] == ['high', 'high']

    # Every named style says in the plan notes what Phase A approximates; As
    # grown has no note because nothing about it is approximate.
    for row in result:
        if row['id'] == 'as-grown':
            assert row['notes'] == []
        else:
            assert row['notes']


def test_the_castrum_has_four_gates_and_its_main_streets_leave_the_forum_at_right_angles():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(80000,{cityStyle:'roman-castrum'})});
const layout=made.layout;
const centre=layout.arterials.nodes.find(n=>n.id==='centre')?.point||[0,0];
const radial=layout.arterials.edges.filter(e=>e.kind==='radial');
const through=radial.filter(e=>e.points.some(p=>Math.hypot(p[0]-centre[0],p[1]-centre[1])<1));
const gates=(layout.walls||[]).filter(w=>!w.citadel).flatMap(w=>w.gates||[]).map(g=>g.point);
// The cardo and decumanus leave the forum at right angles and run out to the gates.
const roads=radial.map(e=>{const a=e.points[0],b=e.points.at(-1);const p=Math.hypot(a[0]-centre[0],a[1]-centre[1])>Math.hypot(b[0]-centre[0],b[1]-centre[1])?a:b;
 return {dir:Math.round(Math.atan2(p[1]-centre[1],p[0]-centre[0])*180/Math.PI),gate:Math.min(...gates.map(g=>Math.hypot(g[0]-p[0],g[1]-p[1])))};
});
out({centre,radial:radial.length,through:through.length,roads,
 forum:made.intent.plazas[0]?.point||null,gates:gates.length,forumRing:made.layout.squares?.[0]?.ring||null});
""")
    assert result['gates'] == 4
    assert result['forum'] == [0, 0]
    assert result['through'] == 0
    assert result['radial'] >= 4
    assert all(road['gate'] <= 1 for road in result['roads']), result['roads']
    axes = sorted({(round(road['dir'] / 90) * 90) % 360 for road in result['roads']})
    assert axes == [0, 90, 180, 270], result['roads']


def test_same_settlement_seed_and_style_make_the_same_city():
    result = run("""
const styles=await import('./web/cartovox-city-styles.js');
const hashDoc=made=>{
 const enc=new TextEncoder();
 let h=0x811c9dc5;
 const add=bytes=>{h=parseInt(plan.bytesHash(bytes,h),16);};
 add(enc.encode(JSON.stringify(made.header)));
 for(const raw of made.chunks.values())add(raw);
 add(new Uint8Array(made.terrainFiles.height.buffer,made.terrainFiles.height.byteOffset,made.terrainFiles.height.byteLength));
 add(enc.encode(JSON.stringify(made.terrainFiles.water)));
 add(enc.encode(JSON.stringify(made.names||null)));
 return h.toString(16).padStart(8,'0');
};
const rows=[];
for(const style of styles.CITY_STYLES){
 const recipe=recipeFor(8000,style.id==='as-grown'?{}:{cityStyle:style.id});
 const first=await city.generateCity({version:1,recipe});
 const again=await city.generateCity({version:1,recipe});
 rows.push({id:style.id,style:first.header.recipe.cityStyle||null,same:hashDoc(first)===hashDoc(again),
  note:first.header.recipe.cityStyle? (first.header.diagnostics||[]).length>0 : (first.header.diagnostics||[]).length===0});
}
out(rows);
""", timeout=300)
    for row in result:
        assert row['same'] is True, row
    by = {row['id']: row for row in result}
    assert by['as-grown']['style'] is None
    assert by['as-grown']['note'] is True
    for style_id in STYLE_IDS[1:]:
        assert by[style_id]['style'] == style_id, style_id


def test_a_saved_style_city_keeps_its_style_and_plans_the_same_plan():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(8000,{cityStyle:'walled-medina'})});
const saved=commands.cityInput(made);
const again=await city.generateCity(saved);
const planOf=doc=>({walls:(doc.header.plan.walls||[]).length,
 gates:(doc.header.plan.walls||[]).reduce((n,w)=>n+(w.gates||[]).length,0),
 moat:doc.header.plan.moat?.kind||'none',
 plazas:doc.header.intent.plazas.length,landmarks:doc.header.intent.landmarks.length,
 style:doc.header.recipe.cityStyle||null});
out({savedStyle:saved.recipe.cityStyle,first:planOf(made),again:planOf(again)});
""", timeout=300)
    assert result['savedStyle'] == 'walled-medina'
    assert result['again'] == result['first']
    assert result['first']['moat'] == 'none' and result['first']['gates'] == 3


def test_an_unknown_style_is_refused():
    result = run("""
try{plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'watch-the-skies'})});out('accepted');}
catch(error){out(String(error.message||error));}
""")
    assert 'supported city style' in result


def test_rectangular_styles_fill_the_walled_rectangle():
    result = run("""
const area=ring=>Math.abs(ring.reduce((sum,p,i)=>{const q=ring[(i+1)%ring.length];return sum+p[0]*q[1]-q[0]*p[1];},0))/2;
const centre=ring=>[ring.reduce((sum,p)=>sum+p[0],0)/ring.length,ring.reduce((sum,p)=>sum+p[1],0)/ring.length];
const inRect=(p,ring)=>{const xs=ring.map(q=>q[0]),ys=ring.map(q=>q[1]);return p[0]>=Math.min(...xs)&&p[0]<=Math.max(...xs)&&p[1]>=Math.min(...ys)&&p[1]<=Math.max(...ys);};
const rows=[];
for(const style of ['roman-castrum','grid-capital']){
 const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:style})});
 const p=made.header.plan;
 const outer=p.walls.find(w=>w.id===`style-${style}-wall`);
 const wallArea=area(outer.ring);
 const footArea=p.footprint.reduce((sum,ring)=>sum+Math.abs(area(ring)),0);
 let blockArea=0;const centroids=[];
 for(const bytes of made.chunks.values()){
  const chunk=doc.decodeChunk(bytes);
  for(let i=0;i<chunk.blocks.count;i++){
   const ring=doc.ringOf(chunk,'blocks',i);
   blockArea+=area(ring);centroids.push(centre(ring));
  }
 }
 const xs=outer.ring.map(q=>q[0]),ys=outer.ring.map(q=>q[1]);
 const cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2;
 const quad=[0,0,0,0];
 for(const [x,y] of centroids)quad[(x>=cx?1:0)+(y>=cy?2:0)]++;
 const nodes=p.arterials.nodes,point=nodes.find(n=>n.id==='centre')?.point||[0,0];
 const forum=made.header.intent.plazas[0]?.point||[0,0];
 const radial=p.arterials.edges.filter(e=>e.kind==='radial');
 const through=radial.filter(e=>e.points.some(q=>Math.hypot(q[0]-point[0],q[1]-point[1])<1));
 const palaceWall=p.walls.find(w=>w.id===`style-${style}-palace-wall`);
 const palace=made.header.intent.landmarks.find(mark=>mark.kind==='palace');
 const avenues=made.header.intent.arterials.map(a=>({class:a.class,points:a.points}));
 rows.push({style,footShare:footArea/wallArea,blockShare:blockArea/wallArea,quad,
  outerGates:(outer.gates||[]).length,meeting:Math.hypot(point[0]-forum[0],point[1]-forum[1]),through:through.length,
  palaceWall:palaceWall?{points:palaceWall.ring.length,gates:(palaceWall.gates||[]).length}:null,
  palaceInside:!!palace&&!!palaceWall&&inRect(palace.point,palaceWall.ring),
  square:made.header.intent.plazas[0]?.point||null,
  squareInPalace:!!p.walls.find(w=>w.id.endsWith('palace-wall'))&&inRect(made.header.intent.plazas[0]?.point||[0,0],p.walls.find(w=>w.id.endsWith('palace-wall')).ring),
  citadel:!!p.citadel,
  avenues});
}
out(rows);
""", timeout=300)
    by = {row['style']: row for row in result}
    for style in ('roman-castrum', 'grid-capital'):
        row = by[style]
        # The town fills its walled rectangle, not a circle with four fields in the corners.
        assert row['footShare'] > 0.7, row
        assert all(count > 0 for count in row['quad']), row
        assert row['outerGates'] == 4, row
        assert row['through'] == (0 if style == 'roman-castrum' else row['through']), row
        if style != 'roman-castrum': assert row['through'] >= 2, row
    # The castrum's two through streets meet at the forum, within a few metres.
    assert by['roman-castrum']['meeting'] < 10, by['roman-castrum']
    assert by['grid-capital']['palaceWall'] is not None
    assert by['grid-capital']['palaceWall']['points'] == 4
    assert by['grid-capital']['palaceWall']['gates'] >= 1
    assert by['grid-capital']['palaceInside'] is True
    # The central square sits south of the palace gate, clear of the precinct.
    assert by['grid-capital']['square'] is not None
    assert by['grid-capital']['squareInPalace'] is False
    assert any(line['class'] == 'high' and all(p[0] == 0 for p in line['points'])
               for line in by['grid-capital']['avenues'])
    # The palace precinct is the stronghold; no separate citadel.
    assert by['grid-capital']['citadel'] is False
    assert by['roman-castrum']['palaceWall'] is None
