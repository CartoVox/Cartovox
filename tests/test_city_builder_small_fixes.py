"""City builder small fixes (CartoVox 1.2.1, CN-1 / CR-1 / CS-2): the temples switch
obeyed by every planner path, one "Old" district a city, a blank city's tongue fitted to
its style and climate, a medina's mosques, a castle's ways, a town's own name, roads out
of hamlets and of towns on drawn ground, and the interface's context keys."""
import json
import re
from pathlib import Path

import pytest

from city_node import run
from world.city_names import blank_city_names, default_tongue

ROOT = Path(__file__).resolve().parents[1]

COUNT = """
const D=await import('./web/cartovox-city-doc.js');
const worship=g=>{
 let churches=0,temples=0,abbeys=0,chapels=0,yards=0,districts=0;
 for(const d of g.header.plan.districts){
  if(d.type==='temple')districts++;
  const c=D.decodeChunk(g.chunks.get(d.id)),kinds=c.enums['buildings.kind'],wards=c.enums['blocks.ward'];
  for(let i=0;i<c.buildings.count;i++){const k=kinds[c.buildings.kind[i]];if(k==='church')churches++;if(k==='abbey')abbeys++;if(k==='chapel')chapels++;}
  for(let i=0;i<c.blocks.count;i++)if(wards[c.blocks.ward[i]]==='temple')temples++;
 }
 const marks=(g.header.intent.landmarks||[]).filter(m=>['temple','cathedral','church','abbey','mosque'].includes(m.kind)).length;
 return {churches,temples,abbeys,chapels,districts,marks,placed:g.header.population.placed};
};
const planned=async(population,seed,faith,extra={})=>{
 const settlement={name:'Testford',population,temple:faith!=='none',plaza:true,...(extra.settlement||{})};
 if(faith!=='auto')settlement.faith=faith;
 return city.generateCity({version:1,recipe:{version:1,engine:'auto',seed,settlement,...(extra.recipe||{})}});
};
"""


def test_temples_and_churches_none_and_few_are_obeyed_by_every_path():
    result = run(COUNT + """
const rows=[];
for(const [population,seeds] of [[800,[7,42,99]],[3000,[7,42,99]],[20000,[7,42,99]],[80000,[7,42]]])
 for(const seed of seeds)for(const faith of ['auto','few','none'])
  rows.push({population,seed,faith,...worship(await planned(population,seed,faith))});
out(rows);
""", timeout=600)
    by = {(r['population'], r['seed'], r['faith']): r for r in result}
    for (population, seed, faith), row in by.items():
        auto = by[(population, seed, 'auto')]
        # The same people are housed whatever the faith.
        assert row['placed'] == auto['placed'], row
        if faith == 'none':
            assert row['churches'] == row['temples'] == row['districts'] == row['chapels'] == 0, row
        if faith == 'few':
            assert row['districts'] == 0, row
            assert row['churches'] <= max(1, auto['churches']), row
    for population in (20000, 80000):
        # A city of tens of thousands has many churches as it would; few leaves a handful.
        for seed in (7, 42):
            assert by[(population, seed, 'auto')]['churches'] >= 3
            assert by[(population, seed, 'few')]['churches'] < by[(population, seed, 'auto')]['churches']
    # A village keeps its one church as it would, and with few; none raises it not.
    assert all(by[(800, s, 'auto')]['churches'] == by[(800, s, 'few')]['churches'] == 1 for s in (7, 42, 99))


def test_a_great_city_of_300000_with_no_temples_has_none():
    result = run(COUNT + """
out({auto:worship(await planned(300000,42,'auto')),none:worship(await planned(300000,42,'none')),few:worship(await planned(300000,42,'few'))});
""", timeout=600)
    assert result['auto']['churches'] >= 30 and result['auto']['temples'] >= 30, result
    assert result['none']['churches'] == result['none']['temples'] == result['none']['districts'] == 0, result
    assert 0 < result['few']['churches'] <= 8, result
    assert result['none']['placed'] == result['auto']['placed']


def test_no_temples_drops_a_styles_mosque_an_abbey_and_a_castles_chapel_but_keeps_a_placed_landmark():
    result = run(COUNT + """
const castle=await import('./web/city-castle.js');
const medina={recipe:{cityStyle:'walled-medina'}};
const castleTown={recipe:{cityStyle:'castle-town'}};
const seat={recipe:{worldContext:{version:1,design:{forest_fraction:.2,farm_fraction:.6},faith_seat:{faith:'The Lantern',seat:'Holyford',distance_km:12}}}};
const keep=async faith=>{
 const r=castle.castleRecipe({version:1,engine:'castle',seed:42,settlement:{name:'Keep',population:200,...(faith==='none'?{faith}:{})}},{style:'concentric',moat:'none',people:200});
 const g=await castle.castleCity({recipe:r});
 const c=D.decodeChunk(g.chunks.get('d1'));return c.enums['buildings.kind'].filter((k,i)=>[...c.buildings.kind.slice(0,c.buildings.count)].includes(i));
};
// A cathedral the author placed by hand is built even with none.
const placed=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:42,settlement:{name:'T',population:80000,temple:false,plaza:true,faith:'none'}},
 intent:{landmarks:[{id:'landmark1',point:[0,0],kind:'cathedral'}]}});
out({medina:{auto:worship(await planned(20000,42,'auto',medina)),none:worship(await planned(20000,42,'none',medina)),few:worship(await planned(20000,42,'few',medina))},
 castleTown:{none:worship(await planned(20000,99,'none',castleTown))},
 abbey:{auto:worship(await planned(300,42,'auto',seat)),none:worship(await planned(300,42,'none',seat)),few:worship(await planned(300,42,'few',seat))},
 keep:{auto:await keep('auto'),none:await keep('none')},placed:worship(placed)});
""", timeout=600)
    medina = result['medina']
    assert medina['auto']['marks'] == medina['few']['marks'] == 1
    assert medina['none']['marks'] == 0 and medina['none']['churches'] == medina['none']['temples'] == 0
    assert result['castleTown']['none']['chapels'] == result['castleTown']['none']['churches'] == 0
    assert result['abbey']['auto']['abbeys'] >= 1, result['abbey']
    assert result['abbey']['none']['abbeys'] == result['abbey']['few']['abbeys'] == 0
    assert result['abbey']['none']['churches'] == 0
    assert 'chapel' in result['keep']['auto'] and 'chapel' not in result['keep']['none']
    assert result['placed']['temples'] >= 1


def test_temples_choice_is_validated_and_kept_through_a_district_replan():
    result = run("""
const D=await import('./web/cartovox-city-doc.js');
let bad=null;
try{await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:1,settlement:{name:'T',population:900,faith:'some'}}});}catch(e){bad=e.message;}
const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:42,settlement:{name:'T',population:80000,temple:false,plaza:true,faith:'none'}}});
const district=g.header.plan.districts.find(d=>d.type!=='network');
const {doc:next}=await commands.apply(g,{type:'regenerate-district',district:district.id,seed:7});
let temples=0;
for(const d of next.header.plan.districts){const c=D.decodeChunk(next.chunks.get(d.id)),w=c.enums['blocks.ward'];for(let i=0;i<c.blocks.count;i++)if(w[c.blocks.ward[i]]==='temple')temples++;}
out({bad,faith:next.header.recipe.settlement.faith,temples});
""", timeout=300)
    assert result['bad'] and 'temples' in result['bad']
    assert result['faith'] == 'none' and result['temples'] == 0


def test_a_style_city_has_one_old_district_and_quarters_of_other_kinds():
    result = run("""
const names=await import('./web/city-names.js');
const rows={};
for(const style of ['star-fort','walled-medina','castle-town','roman-castrum','grid-capital'])for(const population of [20000,80000]){
 const g=await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed:42,settlement:{name:'T',population,temple:true,plaza:true},cityStyle:style}});
 const features=names.namedFeatures(g).filter(f=>f.kind==='district');
 rows[style+population]={types:g.header.plan.districts.map(d=>d.type),core:names.oldTownCore(g.header),
  sent:features.map(f=>f.type),features};
}
out(rows);
""", timeout=600)
    varied = 0
    for key, row in result.items():
        # The client asks for at most one old town a city...
        assert row['sent'].count('old town') <= 1, (key, row['sent'])
        assert row['core'] is not None, key
        # ...and the names it is told have one "Old" in them.
        answer = blank_city_names(row['features'], seed=42)
        olds = [name for name in answer['names'].values() if name.startswith('Old ')]
        assert len(olds) <= 1, (key, olds)
        if set(row['types']) - {'old-town', 'network', 'slums', 'green', 'square'}:
            varied += 1
    # A style's quarters are temple, civic, gentry or market quarters too, not only old town.
    assert varied >= 6, result


def test_the_names_endpoint_names_one_old_district_a_request():
    rows = [{'id': f'd{k}', 'kind': 'district', 'type': 'old town'} for k in range(6)]
    names = blank_city_names(rows, seed=3)['names']
    assert sum(name.startswith('Old ') for name in names.values()) == 1, names


def test_a_blank_citys_tongue_fits_its_style_and_climate():
    assert default_tongue('walled-medina')[0] == 'qadir'
    assert default_tongue('castle-town')[0] == 'shen'
    assert default_tongue('roman-castrum')[0] == 'aeloria'
    assert default_tongue(None, 'desert', 24)[0] == 'qadir'
    assert default_tongue(None, 'tropical', 26)[0] == 'motu'
    assert default_tongue(None, 'temperate', 18)[0] == 'aeloria'
    assert default_tongue(None, 'temperate', None)[0] == 'vahlen'
    assert default_tongue('star-fort', 'tundra', 1)[0] == 'vahlen'
    # A tongue the author chose is kept.
    answer = blank_city_names([{'id': 'a', 'kind': 'town'}], seed=1, tongue_id='shen', style='walled-medina')
    assert answer['tongue']['id'] == 'shen' and answer['tongue']['source'] == 'chosen'
    medina = blank_city_names([{'id': 'm', 'kind': 'landmark', 'type': 'great mosque'},
                               {'id': 'n', 'kind': 'landmark', 'type': 'mosque'}], seed=1, style='walled-medina')
    assert medina['tongue']['id'] == 'qadir'
    assert 'Mosque' in medina['names']['m'] and 'Mosque' in medina['names']['n'], medina['names']
    assert 'Shrine' not in medina['names']['m']


def test_a_towns_own_name_is_never_empty_and_each_draw_is_another():
    rows = [{'id': f'city-name:{k}', 'kind': 'town'} for k in range(1, 9)]
    for style in (None, 'walled-medina', 'castle-town'):
        names = blank_city_names(rows, seed=42, style=style)['names']
        assert all(name.strip() for name in names.values())
        assert len(set(names.values())) == len(rows)
        assert not any(' ' in name and name.split(' ')[-1] in ('Street', 'Quarter') for name in names.values())


def test_a_castles_ways_are_no_alleys_and_a_villages_street_no_market_street():
    result = run("""
const names=await import('./web/city-names.js');
const castle=await import('./web/city-castle.js');
const keep=await castle.castleCity({recipe:castle.castleRecipe({version:1,engine:'castle',seed:42,settlement:{name:'Keep',population:200}},{style:'auto',moat:'auto',people:200})});
const hamlet=await city.generateCity(inputFor(60));
out({castle:names.namedFeatures(keep).filter(f=>f.kind==='street'),
 hamlet:names.namedFeatures(hamlet).filter(f=>f.kind==='street').map(f=>f.class)});
""", timeout=300)
    classes = {row['class'] for row in result['castle']}
    assert 'alley' not in classes and 'castle' in classes, result['castle']
    answer = blank_city_names(result['castle'], seed=42)
    assert not any(name.endswith(('Alley', 'Passage', 'Wynd', 'Close')) for name in answer['names'].values()), answer['names']
    assert 'main' not in result['hamlet'] and 'village' in result['hamlet']
    hamlet = blank_city_names([{'id': f's{k}', 'kind': 'street', 'class': 'village'} for k in range(40)], seed=42)
    assert not any('Market' in name for name in hamlet['names'].values())


ROADS = """
const D=await import('./web/cartovox-city-doc.js');
const ed=await import('./web/city-editor.js');
const roads=g=>{
 const [ex,ey,ew,eh]=g.header.frame.extent,out=[],mains=[],approaches=[];
 for(const d of g.header.plan.districts){
  const c=D.decodeChunk(g.chunks.get(d.id)),roles=c.enums['streets.role'];
  for(let i=0;i<c.streets.count;i++)if(roles[c.streets.role[i]]==='main')mains.push(D.ringOf(c,'streets',i));
  for(let i=0;i<c.streets.count;i++){
   if(roles[c.streets.role[i]]!=='approach')continue;
   approaches.push(D.ringOf(c,'streets',i));
  }
 }
 for(const r of approaches){
   const ends=[r[0],r.at(-1)];
   const gap=Math.min(...ends.map(([x,y])=>Math.min(x-ex,ex+ew-x,y-ey,ey+eh-y)));
   const joins=mains.some(m=>m.some(p=>ends.some(q=>Math.hypot(p[0]-q[0],p[1]-q[1])<1)));
   out.push({gap:Math.round(gap),joins});
 }
 return out;
};
"""


def test_a_hamlet_has_a_road_through_and_roads_leave_a_town_on_drawn_ground():
    result = run(ROADS + """
const hamlets=[];
for(const seed of [7,42,99,123])hamlets.push(roads(await city.generateCity({version:1,recipe:{version:1,engine:'auto',seed,settlement:{name:'H',population:60,temple:true,plaza:true}}})));
const recipe={version:1,engine:'auto',seed:42,settlement:{name:'T',population:3000,temple:true,plaza:true}};
const sketch=ed.sketchCity(recipe);
sketch.header.intent.terrainEdits=[{id:'t1',op:'raise',centre:[0,0],radius:450,amount_m:40}];
const hill=roads(await city.generateCity(ed.planInput(sketch,recipe)));
out({hamlets,hill});
""", timeout=300)
    for hamlet in result['hamlets']:
        # Two roads, one each way from the hamlet's street, out to the sheet's edge.
        assert len(hamlet) == 2, hamlet
        assert all(road['joins'] for road in hamlet), hamlet
        assert all(road['gap'] < 30 for road in hamlet), hamlet
    assert len(result['hill']) >= 2, result['hill']
    assert sum(road['gap'] < 30 for road in result['hill']) >= 2, result['hill']


def test_context_keys_are_one_word_and_city_builder_strips_any_context():
    context = re.compile(r'\|[a-z][a-z0-9-]*$')
    plural = re.compile(r'\{([A-Za-z][A-Za-z0-9_]*)\|([^{}]*)\}')
    bad = []
    for line in (ROOT / 'tools/localisation/messages.tsv').read_text(encoding='utf-8').splitlines()[1:]:
        key = line.split('\t')[0]
        bare = plural.sub('', key)
        # A key with a |context ends in one: "Lane|street-rank", never "Lane|street rank".
        if re.search(r'\|[a-z][a-z ]*[a-z]$', bare) and not context.search(bare):
            bad.append(key)
    assert bad == []
    english = json.loads((ROOT / 'web/locales/en.json').read_text(encoding='utf-8'))
    messages = english.get('messages', english)
    assert messages.get('Main street|street-rank') == 'Main street'
    source = (ROOT / 'web/city-builder.js').read_text(encoding='utf-8')
    assert 'street rank' not in source
    assert r".replace(/\|[^|{}]*$/,'')" in source
