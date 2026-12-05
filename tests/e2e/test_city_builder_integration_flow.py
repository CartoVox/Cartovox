"""The city builder as every settlement's entry (Delta V15, Phase 2): edits the engine
plans at once with exact undo, names from the world, drawing on blank ground before the
first plan, a world's place opened as its city and back, and a blank city from Make."""
import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, status, tiles_settled
from test_city_builder_tools import generate, idle, lasso, open_builder, view_box

pytestmark = pytest.mark.e2e

INTENT = f'{BUILDER}.editor.intent'
SHAS = f'Object.fromEntries({BUILDER}.state.doc.header.plan.districts.map(d=>[d.id,d.sha256]))'


def phone_scan(page):
    """Nothing clipped at desktop and at phone width."""
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 390, 'height': 844})
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 1440, 'height': 900})


@pytest.mark.viewports('desktop', reason='drawing on the map; the phone layout is scanned inside the journey')
def test_a_painted_district_is_planned_at_once_and_undone_exactly(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 60000, water='coast')
    _box, cx, cy = view_box(page)
    before = page.evaluate(SHAS)
    # The city's names came from the names endpoint: its districts and streets are named.
    page.wait_for_function(f'Object.keys({BUILDER}.state.doc.names.names).length>20')
    assert page.locator('#city-tongue-label').inner_text().startswith('Names in ')

    # Paint docks: the engine plans the districts the outline reaches, and only those.
    page.locator('body').press('d')
    page.locator('#city-tool-options').get_by_role('button', name='Docks', exact=True).click()
    lasso(page, cx + 40, cy + 30, 30)
    status(page, 'Paint Docks district.')
    idle(page)
    after = page.evaluate(SHAS)
    # Districts the outline did not reach keep their chunks byte for byte.
    kept = [k for k in before if after.get(k) == before[k]]
    assert kept and len(kept) < len(before), (kept, before, after)
    assert page.evaluate(f"{BUILDER}.state.doc.header.plan.districts.some(d=>d.type==='docks')")
    # The new districts' streets are named too.
    page.wait_for_function(f"""(()=>{{const doc={BUILDER}.state.doc;
      return doc.header.plan.districts.filter(d=>d.type==='docks').every(d=>doc.names.names[d.id]);}})()""")

    # Undo puts back every chunk byte for byte; redo brings the plan back.
    page.get_by_role('button', name='Undo', exact=True).click()
    page.wait_for_function(f'{INTENT}.districts.length===0')
    idle(page)
    assert page.evaluate(SHAS) == before
    page.get_by_role('button', name='Redo', exact=True).click()
    page.wait_for_function(f'{INTENT}.districts.length===1')
    idle(page)
    assert page.evaluate(SHAS) == after

    # A district renamed by its author keeps the name, and the map's labels read it.
    docks = page.evaluate(f"{BUILDER}.state.doc.header.plan.districts.find(d=>d.type==='docks').id")
    page.evaluate(f"{BUILDER}.editor.select({{kind:'planned',id:'{docks}'}})")
    name = page.locator('#city-inspector').get_by_label('District name', exact=True)
    name.fill('Saltgate Wharves')
    name.press('Enter')
    page.wait_for_function(f"{BUILDER}.state.doc.names.names['{docks}']==='Saltgate Wharves'")
    assert docks in page.evaluate(f'{BUILDER}.state.doc.names.locked')

    # Regenerate one district: only its chunk changes.
    shas = page.evaluate(SHAS)
    page.locator('#city-inspector').get_by_role('button', name='Regenerate district', exact=True).click()
    status(page, f'Planned district {docks} again')
    tiles_settled(page)
    regenerated = page.evaluate(SHAS)
    assert [k for k in shas if shas[k] != regenerated.get(k)] == [docks]
    phone_scan(page)


@pytest.mark.viewports('desktop', reason='drawing on the map; the phone layout is scanned inside the journey')
def test_drawing_a_peninsula_on_blank_ground_then_generating_three_hundred_thousand(atlas_page):
    page = open_builder(atlas_page)
    page.locator('#city-name').fill('Spurhaven')
    page.locator('#city-population').fill('300000')
    page.get_by_role('button', name='Draw the ground first', exact=True).click()
    status(page, 'Draw the ground first')
    assert page.locator('#city-sketch-note').is_visible()
    assert page.locator('#city-save').is_disabled()
    page.wait_for_function(f"{BUILDER}.editor.tool==='terrain'")
    _box, cx, cy = view_box(page)
    options = page.locator('#city-tool-options')

    # The sea round three sides: a ring drawn corner by corner.
    options.get_by_role('button', name='Cut water', exact=True).click()
    options.get_by_role('button', name='Sea', exact=True).click()
    for dx, dy in ((-330, -300), (330, -300), (330, 300), (-330, 300)):
        page.mouse.click(cx + dx, cy + dy)
    page.keyboard.press('Enter')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    # The land of the spit, reaching out into it from the north.
    options.get_by_role('button', name='Add land', exact=True).click()
    for dx, dy in ((-90, -300), (90, -300), (70, 160), (-70, 160)):
        page.mouse.click(cx + dx, cy + dy)
    page.keyboard.press('Enter')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===2')
    edits = page.evaluate(f'{INTENT}.terrainEdits')
    assert [e['op'] for e in edits] == ['water', 'land'] and edits[0]['kind'] == 'sea'
    # The sketch's own ground shows the drawn sea before anything is planned.
    assert page.evaluate(f"{BUILDER}.state.doc.terrainFiles.water.bodies.some(b=>b.kind==='sea'&&b.source==='authored')")
    # Undo and redo work on the sketch too.
    page.keyboard.press('Control+z')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    page.keyboard.press('Control+Shift+z')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===2')
    phone_scan(page)

    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ', timeout=180000)
    tiles_settled(page)
    header = page.evaluate(f'{BUILDER}.state.doc.header')
    assert header['population']['target'] == 300000 and header['population']['placed'] > 200000
    assert [e['op'] for e in header['intent']['terrainEdits']] == ['water', 'land']
    # Planned on the drawn ground: its sea is the city's water.
    assert page.evaluate(f"{BUILDER}.state.doc.terrainFiles.water.bodies.some(b=>b.source==='authored')")
    assert page.locator('#city-sketch-note').is_hidden()
    assert page.locator('#city-save').is_enabled()


def _builder_frame(atlas_page):
    """The city builder as it runs inside the app window: Settlement's own tab."""
    from test_standalone_scene_flow import studio_frame
    frame = studio_frame(atlas_page, 'settlement')
    frame.wait_for_function(f'!!{BUILDER}')
    return frame


@pytest.mark.viewports('desktop', reason='a world, its map and the builder in one window; the phone layout is scanned inside')
def test_a_world_place_opens_as_its_city_is_edited_saved_and_drawn_back_on_the_map(atlas_page):
    from test_map_town_plans_flow import CENTRE, READY, ZOOM_FOR
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    world = page.evaluate('state.activeWorldId')
    # The place's door, as the dossier, the map and the region maps draw it.
    href = page.evaluate("(id) => AtlasPlaceActions.cityHref({id: 'C1', name: 'C1'}, id)", world)
    assert href.startswith('/city-builder.html?') and 'place=C1' in href
    page.evaluate("""(href) => { const a = document.createElement('a'); a.href = href; a.id = 'journey-open-city';
      a.textContent = 'Open city'; document.body.append(a); }""", href)
    page.locator('#journey-open-city').click()
    frame = _builder_frame(atlas_page)
    status(frame, 'Planned ', timeout=180000)
    frame.wait_for_function(f'{BUILDER}.view.cache.size>0 && {BUILDER}.view.pending.size===0', timeout=60000)
    header = frame.evaluate(f'{BUILDER}.state.doc.header')
    # The real ground of its world, and names in its place's tongue.
    assert header['frame']['site']['world_id'] == world and header['frame']['site']['place_id'] == 'C1'
    frame.wait_for_function(f'Object.keys({BUILDER}.state.doc.names.names).length>5')
    assert frame.locator('#city-tongue-label').inner_text().startswith('Names in ')
    assert frame.locator('#city-back').is_visible()

    # Edit a district: fill the first planned district as a market quarter.
    target = frame.evaluate(f"{BUILDER}.state.doc.header.plan.districts.find(d=>d.type!=='network').id")
    frame.evaluate(f"{BUILDER}.editor.select({{kind:'planned',id:'{target}'}})")
    frame.locator('#city-inspector select').first.select_option('market')
    frame.wait_for_function(f"{INTENT}.districts.some(d=>d.type==='market')")
    frame.wait_for_function(f'!{BUILDER}.editor.busy')
    assert scan(frame) == [], format_rows(scan(frame))

    # Saved into the world, and back to it.
    frame.get_by_role('button', name='Save city', exact=True).click()
    status(frame, 'Saved ')
    assert frame.evaluate(f'{BUILDER}.state.saved')
    frame.locator('#city-back').click()
    page.locator('.tab-view.active:not(#tab-settlement)').first.wait_for()
    index = page.evaluate("""async () => (await (await fetch(`/api/worlds/${state.activeWorldId}/town-plans`)).json())""")
    row = next(plan for plan in index['plans'] if plan['id'] == 'C1')
    assert row['source'] == 'city_document'
    # The city drawn on the World map at deep zoom, from its own districts.
    page.evaluate("() => globalThis.switchTab?.('studio')")
    page.locator('#tab-studio.active').wait_for()
    page.wait_for_function("document.getElementById('active-map-img').getBoundingClientRect().width>0")
    page.wait_for_function(READY, timeout=90_000)
    page.wait_for_function('() => AtlasTownPlans.instance.debug().indexed', timeout=30_000)
    footprint = page.evaluate("""async () => (await (await fetch(
      `/api/worlds/${state.activeWorldId}/town-plans/drawing?plan=city:C1`)).json()).footprint_m""")
    zoom = page.evaluate(ZOOM_FOR, [row['lat'], row['lon'], footprint, 320])
    page.evaluate(CENTRE, [row['lat'], row['lon'], zoom])
    page.locator('.map-town-plan[data-town-plan="C1"][data-source="city_document"].is-shown canvas').wait_for(timeout=30_000)


@pytest.mark.viewports('desktop', 'compact', reason='the Make menu door at a wide and a narrow window')
def test_the_make_menu_opens_the_city_builder_for_a_blank_city(atlas_page):
    from test_make_table_routes_flow import _for_the_table
    page, routes = _for_the_table(atlas_page)
    # Every settlement door of the app leads to the city builder now.
    assert page.evaluate("AtlasEmbeddedPages.PAGES.settlement.path") == '/city-builder.html'
    routes.get_by_role('button', name='Make a town').click()
    page.locator('[data-make-action="town-plan"]').click()
    frame = _builder_frame(atlas_page)
    frame.get_by_text('Generate a city or open a saved one to see it here.', exact=True).wait_for()
    # Opened on the world: its settlements to choose from, or blank ground.
    frame.locator('#city-place option').first.wait_for(state='attached')
    # The chosen settlement is described, but said only once it is what will
    # be planned (754d015d1): beside Blank ground the line stays folded.
    about = frame.locator('#city-place-about')
    about.get_by_text(' people, ', exact=False).wait_for(state='attached')
    expect(about).to_be_hidden()
    assert frame.locator('#city-start-world').is_enabled()
    frame.locator('#city-population').fill('2500')
    frame.get_by_role('button', name='Generate city', exact=True).click()
    status(frame, 'Planned ')
    frame.wait_for_function(f'Object.keys({BUILDER}.state.doc.names.names).length>3')
    assert scan(frame) == [], format_rows(scan(frame))


# Every label the city places at some scales, and every name it may rightly show: its
# own, its world's water names, the names the world gave its features and its citadel's.
LABELS = """async (mpps) => {
  const doc = window.CartoVoxCityBuilder.editor.doc;
  const tiles = await import('./cartovox-city-tiles.js'), labels = await import('./cartovox-city-labels.js');
  const names = await import('./city-names.js');
  const view = tiles.loadDocView(doc.header, {terrain: {height: doc.terrainFiles.height, water: doc.terrainFiles.water},
    chunks: Object.fromEntries(doc.chunks), names: doc.names});
  const bodies = doc.terrainFiles.water.bodies;
  // A capital's citadel is named for its city (89c9f5322): "<city> Castle".
  const given = new Set([doc.header.name, ...Object.values(doc.names.names), ...bodies.map(b => b.name).filter(Boolean),
    doc.header.plan?.citadel?.name].filter(Boolean).map(n => n.toUpperCase()));
  const shown = mpps.flatMap(mpp => labels.placeLabels(view, mpp, 'plan')).map(l => ({kind: l.kind, text: l.text}));
  return {shown, strays: shown.filter(l => !given.has(l.text.toUpperCase())), water: bodies.length,
          nameless: bodies.filter(b => !b.name && !doc.names.names[b.id]).map(b => b.id),
          unnamed: names.toName(names.namedFeatures(doc), doc.names).map(f => f.id).slice(0, 10)};
}"""


@pytest.mark.viewports('desktop', reason='a world city grown from the plan panel; nothing is drawn by hand')
def test_a_world_city_grown_to_more_people_is_named_wholly_in_its_tongue(atlas_page):
    from conftest import FIXTURE_ID
    from test_standalone_scene_flow import navigating
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?world_id={FIXTURE_ID}&place=C1')
    page.wait_for_function(f'!!{BUILDER}')
    # Planned from the place, or opened when a journey before this one saved its city.
    page.wait_for_function('/^(Planned|Opened) /.test(document.getElementById("city-status").textContent)', timeout=180000)
    page.wait_for_function("document.getElementById('city-tongue-label').textContent.length>0")
    first = page.evaluate(f'{BUILDER}.state.timings')
    # People in this city, past what the place's ground holds: the site is read wider and
    # the city planned again on it, with new districts, streets and shore.
    page.locator('#city-target').fill('150000')
    page.locator('#city-target-apply').click()
    page.wait_for_function(f'!{BUILDER}.editor.busy && !{BUILDER}.state.busy && !/…$/.test(document.getElementById("city-status").textContent)',
                           timeout=240000)
    said = page.locator('#city-status').inner_text()
    assert said == 'Plan for 150,000 people.', said
    tiles_settled(page)
    # The grown city is shown as it stands now: the growth view stays on its last era
    # (no district masked as built later), and the form's Population says its people.
    page.wait_for_function(f'{BUILDER}.panels.growth && {BUILDER}.panels.step === {BUILDER}.panels.growth.steps.length - 1')
    assert page.locator('.city-growth-mask [data-growth="later"]').count() == 0
    assert page.locator('#city-population').input_value() == '150000'
    header = page.evaluate(f'{BUILDER}.state.doc.header')
    assert header['population']['placed'] > 100000 and len(header['plan']['districts']) > 3
    result = page.evaluate(LABELS, [header['frame']['extent'][2] / 1200, 2.2, .35])
    # Everything the city names, its water too, has its name from the world: no
    # placeholder quarter, water or street name is left on the map.
    assert not result['unnamed'], result['unnamed']
    assert result['water'] >= 1 and not result['nameless'], result['nameless']
    kinds = {label['kind'] for label in result['shown']}
    assert {'district', 'street'} <= kinds, kinds
    assert not result['strays'], result['strays'][:10]
    # Generated in tells this plan's time, not the first plan's.
    latest = page.evaluate(f'{BUILDER}.state.timings')
    assert latest and (first is None or latest['total'] != first['total'])
    seconds = page.locator('#city-stats').inner_text().split('Generated in')[1].split()[0]
    assert abs(float(seconds) - latest['total'] / 1000) < .01


@pytest.mark.viewports('desktop', reason='which radio a door selects is the same at every width')
def test_new_settlement_from_a_world_starts_on_that_worlds_settlement(atlas_page):
    from conftest import FIXTURE_ID
    from test_standalone_scene_flow import navigating
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/')
    with navigating(atlas_page):
        page.goto(base + f'/scene-studio.html?world_id={FIXTURE_ID}')
    door = page.locator('#scene-settlement-from-world')
    expect_href = f'/city-builder.html?world_id={FIXTURE_ID}&start=world'
    page.wait_for_function('href => document.getElementById("scene-settlement-from-world")'
                           '.getAttribute("href") === href', arg=expect_href)
    with navigating(atlas_page):
        door.click()
    page.wait_for_function(f'!!{BUILDER}')
    page.locator('#city-place option').first.wait_for(state='attached')
    page.wait_for_function("document.getElementById('city-start-world').checked")
    # Once a world town is planned the settlement list stays, so another
    # town of the world can be chosen; it used to be hidden.
    page.get_by_role('button', name='Generate city', exact=True).click()
    page.wait_for_function(f'!{BUILDER}.state.busy && /^(Planned|Opened) /'
                           '.test(document.getElementById("city-status").textContent)', timeout=180000)
    assert page.locator('#city-world-places').is_visible()
    assert page.locator('#city-place option').count() > 0


@pytest.mark.viewports('desktop', reason='the form keeps the same values at every width')
def test_generating_a_world_city_plans_the_people_the_author_set(atlas_page):
    """In world mode Generate city read the place's recipe again and silently put
    its population back in the form; it plans with the people the author set."""
    from conftest import FIXTURE_ID
    from test_standalone_scene_flow import navigating
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?world_id={FIXTURE_ID}&place=C1')
    page.wait_for_function(f'!!{BUILDER}')
    page.wait_for_function('/^(Planned|Opened) /.test(document.getElementById("city-status").textContent)', timeout=180000)
    idle(page)
    page.locator('#city-population').fill('2400')
    page.get_by_role('button', name='Generate city', exact=True).click()
    # Planned again (not the first plan's status): the plan's own target is the form's.
    try:
        page.wait_for_function(f'!{BUILDER}.state.busy && {BUILDER}.state.doc?.header?.population?.target === 2400'
                               ' && /^Planned /.test(document.getElementById("city-status").textContent)', timeout=180000)
    except Exception:
        # Only the sharded gate has seen this wait run out, never a run alone; say
        # where the page stood so the next time explains itself.
        state = page.evaluate(f'''() => ({{busy: {BUILDER}.state.busy, editorBusy: {BUILDER}.editor.busy,
          status: document.getElementById("city-status").textContent,
          target: {BUILDER}.state.doc?.header?.population?.target,
          form: document.getElementById("city-population").value,
          tool: {BUILDER}.editor.tool}})''')
        raise AssertionError(f'the second plan never settled: {state}') from None
    assert page.locator('#city-population').input_value() == '2400'
    assert page.evaluate(f'{BUILDER}.state.doc.header.population.target') == 2400


@pytest.mark.viewports('desktop', reason='drawing on the map')
def test_ground_drawn_after_opening_a_world_place_is_what_generate_plans(atlas_page):
    """Opened on a world's settlement, Draw the ground first used to leave "A settlement
    in a world" chosen, so Generate city planned that place and set the drawing aside."""
    from conftest import FIXTURE_ID
    from test_standalone_scene_flow import navigating
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?world_id={FIXTURE_ID}&place=C1')
    page.wait_for_function(f'!!{BUILDER}')
    page.wait_for_function('/^(Planned|Opened) /.test(document.getElementById("city-status").textContent)', timeout=180000)
    assert page.locator('#city-start-world').is_checked()
    page.locator('#city-population').fill('3000')
    page.get_by_role('button', name='Draw the ground first', exact=True).click()
    status(page, 'Draw the ground first')
    # Drawing is planned as Blank ground, and the form says so.
    assert page.locator('input[name="city-start"][value="blank"]').is_checked()
    assert page.locator('#city-sketch-note').is_visible()
    assert page.locator('#city-sketch-aside').is_hidden()
    _box, cx, cy = view_box(page)
    options = page.locator('#city-tool-options')
    options.get_by_role('button', name='Cut water', exact=True).click()
    options.get_by_role('button', name='Sea', exact=True).click()
    for dx, dy in ((-200, -200), (200, -200), (200, -60), (-200, -60)):
        page.mouse.click(cx + dx, cy + dy)
    page.keyboard.press('Enter')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    # Choosing the world again says what Generate city would do with the drawing.
    page.locator('#city-start-world').check()
    assert page.locator('#city-sketch-aside').is_visible()
    assert page.locator('#city-sketch-note').is_hidden()
    page.locator('input[name="city-start"][value="blank"]').check()
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ', timeout=180000)
    header = page.evaluate(f'{BUILDER}.state.doc.header')
    assert [e['op'] for e in header['intent']['terrainEdits']] == ['water']
    assert page.evaluate(f"{BUILDER}.state.doc.terrainFiles.water.bodies.some(b=>b.source==='authored')")
