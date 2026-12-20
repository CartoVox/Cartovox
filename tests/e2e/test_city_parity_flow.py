"""What Settlement Studio gave city builders, in the city builder (Delta V15): a city
saved as a Scene Studio scene whose buildings can be stepped inside, a castle or keep on
its own, the illustrated sheet, food and fields, the water network, and how the city grew
through its eras with their walls."""
import json

import pytest
from canvas_desk import city_settings, city_tab
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, status, tiles_settled
from test_city_builder_tools import generate, open_builder
from test_standalone_scene_flow import navigating
from world import looks, map_documents as documents

pytestmark = pytest.mark.e2e

PANELS = f'{BUILDER}.panels'


def phone_scan(page):
    """Nothing clipped at desktop and at phone width."""
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 390, 'height': 844})
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 1440, 'height': 900})


def note(page, prefix, timeout=120000):
    """Wait for the sheet's note to settle (not a "…" progress line), then read it."""
    page.wait_for_function('()=>{const t=document.getElementById("city-sheet-note").textContent;return !!t&&!t.endsWith("…")}',
                           timeout=timeout)
    text = page.locator('#city-sheet-note').inner_text()
    assert text.startswith(prefix), text


@pytest.mark.viewports('desktop', 'minimum', reason='the same look from the city into its inn at both desk sizes')
def test_a_city_saved_as_a_scene_and_a_building_stepped_inside(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 4000, water='river')
    page.locator('#city-looks').click()
    page.locator('#city-style').select_option('old-map')
    page.locator('#city-look-apply').click()
    city_settings(page)
    page.locator('#city-sheets').scroll_into_view_if_needed()
    page.get_by_role('button', name='Save as a scene', exact=True).click()
    note(page, 'Saved Saltmere as a scene.')
    # The city was saved first, so the scene can open it again at this view.
    city_id = page.evaluate(f'{BUILDER}.state.doc.header.id')
    assert city_id.startswith('city_')
    scene_id = page.locator('#city-scene-open').get_attribute('href').split('scene=')[1]
    folder = atlas_page.server.data_root / 'scenes' / scene_id
    meta = json.loads((folder / 'scene.json').read_text())
    assert meta['city']['city_id'] == city_id and meta['settlement_source'] is True
    assert len(meta['city']['viewport']['centre']) == 2
    source = json.loads((folder / 'settlement-source.json').read_text())
    kinds = {f['properties']['kind'] for f in source['geojson']['features']}
    assert {'house', 'road', 'water'} <= kinds

    # A building chosen on the map: the scene of its street, and of its rooms inside.
    assert source['geojson']['metadata']['look'] == 'old-map'
    # Ward serials are stable ids. An inn may occupy an ordinary house.
    building = next(f['id'] for f in source['geojson']['features'] if f['properties']['kind'] == 'inn')
    page.evaluate(f"(id)=>{BUILDER}.editor.select({{kind:'feature',id}})", building)
    page.get_by_role('button', name='Step inside a building', exact=True).click()
    note(page, 'Made Inside ')
    inside = page.locator('#city-scene-open').get_attribute('href').split('scene=')[1]
    appearance = documents.read_document(atlas_page.server.data_root / 'scenes' / inside, 'composition')['settings']['appearance']
    grid = appearance['scene']
    assert (grid['grid'], grid['cell_size'], grid['unit']) == ('square', 5, 'ft')
    style = looks.resolve('old-map')
    assert grid['background'] == style['paper']
    assert appearance['map_style'] == 'vintage'
    objects = appearance['objects']
    assert next(o for o in objects if o['name'] == 'Walls')['stroke'] == style['ink']
    floors = [o for o in objects if o['name'] == 'Floor']
    assert len(floors) >= 2  # an inn has guest rooms upstairs
    planks, = appearance['assets']
    assert planks['id'] == 'scene-texture-planks-old-map'
    assert all(o['texture'] == planks['id'] and o['texture_tile'] == pytest.approx(
        min(100, 800/grid['columns']), abs=.0001) for o in floors)
    assert {'Floor', 'Walls', 'Door'} <= {item['name'] for item in objects}
    page.wait_for_function(f"()=>{BUILDER}.state.saved")
    linked = page.evaluate(f"Object.values({BUILDER}.editor.doc.header.author.buildings).map(b=>b.scenes?.plans)")
    assert inside in linked
    with navigating(atlas_page):
        page.get_by_role('button', name='Open floor plans', exact=True).click()
    page.locator('#scene-title').get_by_text('Inside ', exact=False).wait_for(timeout=60000)
    expect(page.locator('#scene-ancestors')).to_contain_text('Saltmere', timeout=30000)

    # The street's scene opens its city again, where the scene looks.
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/scene-studio.html?scene={scene_id}')
    row = page.locator('#scene-city-row a').first
    row.wait_for(state='attached', timeout=60000)
    href = row.get_attribute('href')
    assert f'city={city_id}' in href and 'view=' in href


def test_a_castle_on_its_own_is_planned_drawn_planned_again_and_saved(atlas_page):
    page = open_builder(atlas_page)
    assert page.locator('#city-castle-options').is_hidden()
    page.locator('#city-expert summary').click()
    page.locator('#city-kind').select_option('castle')
    page.locator('#city-castle-options').wait_for()
    page.locator('#city-castle-style').select_option('concentric')
    page.locator('#city-castle-moat').select_option('wet')
    page.locator('#city-name').fill('Ravensgarth')
    page.locator('#city-population').fill('200')
    page.get_by_role('button', name='Generate castle', exact=True).click()
    status(page, 'Planned Ravensgarth, a castle of 200 people.')
    tiles_settled(page)
    drawn = page.evaluate(f"""()=>{{const h={BUILDER}.state.doc.header;
      return {{type:h.plan.districts[0].type,walls:h.plan.walls.length,castle:h.plan.castle,recipe:h.recipe.castle,
       moat:{BUILDER}.state.doc.terrain.water.filter(w=>w.source==='castle').length,buildings:h.stats.buildings}};}}""")
    assert drawn['type'] == 'castle' and drawn['walls'] >= 2 and drawn['moat'] == 1 and drawn['buildings'] >= 20, drawn
    assert drawn['castle'] == {'style': 'concentric', 'moat': 'wet', 'scale': pytest.approx(.592 ** .5)}
    assert drawn['recipe'] == {'style': 'concentric', 'moat': 'wet', 'town': False}
    if page.locator('#city-settings-panel').is_hidden():
        page.locator('#city-settings-toggle').click()
    stats = page.locator('#city-stats')
    expect(stats.locator('dt').first).to_have_text('Castle')
    expect(stats.locator('dd').first).to_have_text('Concentric castle · Wet moat')
    # Planned from its walls inward: the city's drawing tools do not reach it.
    assert page.locator('[data-tool="district"]').is_disabled() and page.locator('[data-tool="select"]').is_enabled()

    # Planned again as a motte, and back with undo.
    page.locator('#city-castle-plan-style').select_option('motte')
    page.locator('#city-castle-plan-moat').select_option('dry')
    page.get_by_role('button', name='Plan the castle again', exact=True).click()
    status(page, 'Plan the castle again.')
    assert page.evaluate(f'{BUILDER}.state.doc.header.plan.castle.style') == 'motte'
    page.locator('#city-undo').click()
    status(page, 'Undid: Plan the castle again')
    assert page.evaluate(f'{BUILDER}.state.doc.header.plan.castle') == drawn['castle']

    # Saved and drawn as an illustrated sheet from the castle planner's own parts.
    page.get_by_role('button', name='Save city', exact=True).click()
    status(page, 'Saved Ravensgarth.')
    city_settings(page)
    page.locator('#city-sheet-area').select_option('city')
    with page.expect_download(timeout=120000) as event:
        page.get_by_role('button', name='Illustrated SVG', exact=True).click()
    svg = event.value.path().read_text()
    assert svg.startswith('<svg') and 'data-asset="keep"' in svg and 'data-asset="gatehouse"' in svg
    phone_scan(page)


@pytest.mark.viewports('desktop', reason='readings of one town; the phone layout is scanned inside the journey')
def test_the_illustrated_sheet_food_and_fields_and_water_network_of_a_town(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 4000, water='river')
    page.locator('#city-looks').click()
    page.locator('#city-style').select_option('engraved')
    page.locator('#city-look-apply').click()
    city_settings(page)
    page.locator('#city-sheet-area').select_option('city')
    page.locator('#city-sheet-perspective').uncheck()
    with page.expect_download(timeout=120000) as event:
        page.get_by_role('button', name='Illustrated SVG', exact=True).click()
    svg = event.value.path().read_text()
    assert 'data-building-id' in svg and 'data-map-feature' in svg
    assert 'data-asset="house"' not in svg
    assert looks.resolve('engraved')['paper'] in svg
    with page.expect_download(timeout=120000) as event:
        page.get_by_role('button', name='Illustrated PNG', exact=True).click()
    png = event.value.path().read_bytes()
    assert png[:8] == b'\x89PNG\r\n\x1a\n'
    note(page, 'Saved ')

    # Food and fields: the land budget, with the fields it counts on the map.
    city_tab(page, 'layers')
    page.locator('#city-food > summary').click()
    page.wait_for_function("document.getElementById('city-food-stats').textContent.includes('Fields needed')")
    food = page.locator('#city-food-stats').inner_text()
    assert 'Fed from the wider region' in food and 'Granaries it needs' in food
    budget = page.evaluate(f'{PANELS}.food.land')
    assert budget['required_hectares'] > budget['drawn_hectares'] > 0
    assert budget['estimated_supported_people'] + budget['regional_supply_people'] == budget['population']
    page.locator('#city-food-show').check()
    page.locator('.city-supply-layer [data-supply="fields"]').wait_for(state='attached')

    # The water network: its sources and fountains, and on the map.
    page.locator('#city-water-network > summary').click()
    page.wait_for_function("document.getElementById('city-water-stats').textContent.includes('Public fountains')")
    report = page.evaluate(f'{PANELS}.water.report')
    assert report['outlets_needed'] >= 1 and report['fountains'] + report['square_wells'] >= 1, report
    page.locator('#city-water-show').check()
    page.locator('.city-supply-layer .city-supply-mark').first.wait_for(state='attached')
    phone_scan(page)


@pytest.mark.viewports('desktop', reason='one export of the whole city; the phone layout is scanned in the castle journey')
def test_an_illustrated_png_past_one_canvas_is_drawn_in_bands_to_the_bottom(atlas_page):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    page = open_builder(atlas_page)
    generate(page, 25000, water='river')
    city_settings(page)
    page.locator('#city-sheet-area').select_option('city')
    with page.expect_download(timeout=300000) as event:
        page.get_by_role('button', name='Illustrated PNG', exact=True).click()
    note(page, 'Saved ', timeout=300000)
    side = int(page.locator('#city-sheet-note').inner_text().split(', ')[-1].split(' ')[0].replace(',', ''))
    picture = Image.open(event.value.path())
    # A whole town of this size is wider than one canvas holds, so it came in bands.
    assert picture.size == (side, side) and side > 4096
    small = picture.convert('RGB').resize((64, 64))
    # Every band was drawn: the lowest rows hold the town's drawing, not bare paper.
    rows = [len(small.crop((0, y, 64, y + 1)).getcolors(64)) for y in range(64)]
    assert min(rows[8:56]) > 4, rows


@pytest.mark.viewports('desktop', 'minimum', reason='a view of the map, read at the smallest desktop window too')
def test_the_city_grows_through_its_stages_from_a_hamlet_with_their_walls(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 80000)
    city_tab(page, 'history')
    growth = page.locator('#city-growth')
    growth.wait_for()
    page.wait_for_function(f'{PANELS}.growth && {PANELS}.growth.kind==="stages"')
    steps = page.evaluate(f'{PANELS}.growth.steps.length')
    names = page.evaluate(f'{PANELS}.growth.steps.map(s=>s.title)')
    assert names[:2] == ['Hamlet', 'Market town'] and names[-2:] == ['Faubourgs', 'Suburbs'], names
    page.locator('#city-growth-title').filter(has_text=f'{steps} of {steps}').wait_for()
    assert page.locator('#city-growth-keep').is_hidden()
    # The first stage: a hamlet where the town began, no wall yet, the rest open country.
    page.locator('#city-growth-step').fill('1')
    page.locator('#city-growth-title').filter(has_text=f'1 of {steps} · Hamlet').wait_for()
    assert 'It began as a hamlet' in page.locator('#city-growth-note').inner_text()
    assert page.locator('.city-growth-mask [data-growth="later"]').count() == 1
    assert page.locator('.city-growth-mask [data-growth="walls"]').count() == 0
    assert page.evaluate(f'{BUILDER}.editor.eraView') == 0
    # Stepping through: each stage's title, more standing each time, the walls as their
    # eras close; everything readable in the panel at this window size.
    standing = page.evaluate(f'{PANELS}.growth.steps.map(s=>s.buildings)')
    assert all(a < b for a, b in zip(standing, standing[1:])) and standing[0] < 0.02 * standing[-1]
    markets = 0
    for k in range(1, steps):
        page.locator('#city-growth-step').fill(str(k + 1))
        page.locator('#city-growth-title').filter(has_text=f'{k + 1} of {steps} · {names[k]}').wait_for()
        walls = page.evaluate(f'{PANELS}.growth.steps[{k}].walls.length')
        if k < steps - 1:
            assert page.locator('.city-growth-mask [data-growth="walls"]').count() == walls
            count = page.evaluate(f'{PANELS}.growth.marketsAt({k}).length')
            assert page.locator('.city-growth-mask [data-growth="market"]').count() == count
            markets += count
        title = page.locator('#city-growth-title')
        assert title.evaluate('e=>e.scrollWidth<=e.clientWidth+1'), names[k]
    assert markets > 0
    assert page.evaluate(f'{PANELS}.growth.steps.at(-2).walls.length') >= 1
    page.locator('#city-growth-step').fill('1')
    assert page.locator('#city-growth-keep').is_visible()
    # Played through to the city today.
    page.get_by_role('button', name='Play', exact=True).click()
    page.locator('#city-growth-title').filter(has_text=f'{steps} of {steps}').wait_for(timeout=60000)
    page.wait_for_function("document.querySelector('.city-growth-mask').hidden")

    # A town planned whole grows through four phases read out of its plan.
    city_settings(page)
    page.locator('#city-population').fill('4000')
    page.locator('#city-generate').click()
    page.locator('#city-replan [value=replace]').click()
    status(page, 'Planned ')
    city_tab(page, 'history')
    page.wait_for_function(f'{PANELS}.growth && {PANELS}.growth.kind==="phases"')
    page.locator('#city-growth-step').fill('1')
    page.locator('#city-growth-title').filter(has_text='1 of 4 · The first settlement').wait_for()
    assert 'Not simulated' in page.locator('#city-growth-note').inner_text()
    assert page.locator('.city-growth-mask [data-growth="later"]').count() == 1


@pytest.mark.viewports('desktop', reason='one world place; the phone layout is scanned in the castle journey')
def test_a_world_place_planned_as_its_castle_and_saved_as_a_linked_scene(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir.name
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?world_id={world}&place=C1')
    status(page, 'Planned ', timeout=180000)
    city_settings(page)
    # The castle alone, on the place's own ground.
    page.locator('#city-expert summary').click()
    page.locator('#city-kind').select_option('castle')
    page.locator('#city-generate').click()
    page.locator('#city-replan [value=replace]').click()
    status(page, 'Planned ', timeout=120000)
    city_settings(page)
    header = page.evaluate(f'{BUILDER}.state.doc.header')
    assert header['recipe']['engine'] == 'castle' and header['plan']['districts'][0]['type'] == 'castle'
    assert header['frame']['site']['place_id'] == 'C1'
    tiles_settled(page)
    # Saved into the world, then as a scene linked to the place, which opens the city again.
    page.get_by_role('button', name='Save as a scene', exact=True).click()
    note(page, 'Saved ')
    scene_id = page.locator('#city-scene-open').get_attribute('href').split('scene=')[1]
    meta = json.loads((atlas_page.server.data_root / 'scenes' / scene_id / 'scene.json').read_text())
    assert meta['link']['world_id'] == world and meta['link']['feature_id'] == 'C1', meta.get('link')
    assert 'city_id' not in meta['city'] and meta['city']['viewport']['mpp'] > 0



@pytest.mark.viewports('desktop', 'minimum', reason='building actions in both arrangements of the Inspector')
def test_a_tavern_has_a_cellar_and_an_editable_street_after_replanning(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 8000)
    # Pick a real two-storey footprint large enough for separate stairwells.
    place = page.evaluate("""async () => {
      const {decodeChunk,buildingPlace,featureId,ringOf}=await import('/cartovox-city-doc.js');
      const {useColumns}=await import('/cartovox-city-premises.js');
      const {editor}=window.CartoVoxCityBuilder,doc=editor.doc;
      const candidates=[];
      for(const ward of doc.header.plan.districts){
        if(!doc.chunks.has(ward.id))continue;
        const c=decodeChunk(doc.chunks.get(ward.id)),u=useColumns(c),b=c.buildings;
        if(!u)continue;
        for(let i=0;i<b.count;i++){
          if(b.storeys[i]!==2||!(u.flags[i]&2))continue;
          const r=ringOf(c,'buildings',i);
          if(r.length!==4)continue;
          const size=Math.min(...r.map(([x,y],j)=>Math.hypot(x-r[(j+1)%4][0],y-r[(j+1)%4][1])));
          candidates.push({...buildingPlace(c,i),size,ward:ward.id,seed:ward.seed,
            id:featureId(ward.id,'buildings',b.serial[i])});
        }
      }
      const place=candidates.sort((a,b)=>b.size-a.size)[0];
      editor.select({kind:'feature',id:place.id});
      return place;
    }""")
    if page.locator('#city-inspection-panel').is_hidden():
        page.locator('#city-inspection-toggle').click()
    page.locator('#city-tab-inspect').click()
    page.locator('[name=building-use]').select_option('tavern')
    page.wait_for_function(f"()=>!{BUILDER}.editor.busy")
    page.get_by_role('button', name='People here', exact=True).click()
    card = page.locator('.city-people-sheet')
    expect(card).to_be_visible(timeout=30000)
    expect(card).to_contain_text('Food and drink')
    expect(card).to_contain_text('a private room for the night')
    keeper = card.locator('[data-person=innkeeper]')
    keeper.get_by_role('button', name='Edit', exact=True).click()
    keeper.get_by_label('Name', exact=True).fill('Ivy Turnstone')
    keeper.get_by_label('Age', exact=True).fill('42')
    keeper.get_by_role('button', name='Save person', exact=True).click()
    expect(keeper).to_contain_text('Ivy Turnstone', timeout=30000)
    with page.expect_download(timeout=30000) as pending:
        card.get_by_role('link', name='Handout (PDF)').click()
    assert pending.value.suggested_filename == f"people-{place['anchor']}.pdf"
    assert pending.value.path().read_bytes().startswith(b'%PDF')
    page.keyboard.press('Escape')
    expect(card).to_have_count(0)
    page.get_by_role('button', name='Step inside a building', exact=True).click()
    plans = page.get_by_role('button', name='Open floor plans', exact=True)
    expect(plans).to_be_visible(timeout=60000)
    page.wait_for_function(f"()=>{BUILDER}.state.saved && !{BUILDER}.state.busy")
    page.get_by_role('button', name='Street battle map here', exact=True).click()
    expect(page.get_by_role('button', name='Open street map', exact=True)).to_be_visible(timeout=60000)
    page.wait_for_function(f"()=>{BUILDER}.state.saved && !{BUILDER}.state.busy")
    links = page.evaluate(f"{BUILDER}.editor.doc.header.author.buildings['{place['anchor']}'].scenes")
    folder = atlas_page.server.data_root / 'scenes'
    plans_doc = documents.read_document(folder / links['plans'], 'composition')['settings']['appearance']
    assert sorted(layer['level'] for layer in plans_doc['object_layers']) == [-1, 0, 1]
    assert sum(bool(o.get('stair_to')) for o in plans_doc['objects']) == 4
    table = json.loads((folder / links['plans'] / 'tabletop.json').read_text(encoding='utf-8'))
    tokens = table['maps']['composition@0']['tokens']
    assert tokens[0]['name'] == 'Ivy Turnstone'
    assert tokens and all(token['kind'] == 'npc' and not token['visible'] for token in tokens)
    street = documents.read_document(folder / links['street'], 'composition')['settings']['appearance']
    assert not street.get('reference')
    assert street['scene']['columns'] == 40 and street['scene']['cell_size'] == 5
    assert {'Wall', 'Door', 'Street', 'Plot'} <= {o['name'] for o in street['objects']}
    await_rebuild = """async place=>{
      const {editor}=window.CartoVoxCityBuilder;
      await editor.run({type:'district.regenerate',id:place.ward,seed:place.seed},'Rebuild');
      const {decodeChunk,buildingPlace,featureId}=await import('/cartovox-city-doc.js');
      const c=decodeChunk(editor.doc.chunks.get(place.ward));
      for(let i=0;i<c.buildings.count;i++){
        const row=editor.doc.header.author.buildings[buildingPlace(c,i).anchor];
        if(row?.scenes?.plans){
          editor.select({kind:'feature',id:featureId(place.ward,'buildings',c.buildings.serial[i])});
          return row.scenes;
        }
      }
    }"""
    assert page.evaluate(await_rebuild, place) == links
    expect(plans).to_be_visible()
    page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    page.get_by_role('button', name='Menschen hier', exact=True).click()
    expect(keeper).to_contain_text('Ivy Turnstone', timeout=30000)
    expect(keeper).to_contain_text('42')
    expect(card).to_contain_text('Speisen und Getränke')
    assert card.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    assert not scan(page), format_rows(scan(page))
    card.get_by_role('button', name='Schließen', exact=True).click()
