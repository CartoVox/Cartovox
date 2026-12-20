"""City styles (CB1 Phase A): choose each named plan, read its signature, save it.

The City builder page is the desktop app, so this runs at the minimum window and
the two wider desktops, in German and the light parchment theme: the longest
style names, descriptions and plan notes are the ones that must fit.
"""
import pytest
from canvas_desk import city_settings
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e

BUILDER = 'window.CartoVoxCityBuilder'
STYLES = [
    ('as-grown', 'Gewachsen', 'Der heutige Plan'),
    ('star-fort', 'Sternfestung', 'Die Sternfestung erhält ihre Mauer'),
    ('walled-medina', 'Ummauerte Medina', 'Die Kasbah der Medina'),
    ('castle-town', 'Burgstadt', 'Die Burgstadt legt Burg'),
    ('roman-castrum', 'Römisches Kastell', 'Die Mauer des Kastells'),
    ('grid-capital', 'Rasterhauptstadt', 'Der Palastbezirk der Hauptstadt'),
]


def _open(atlas_page, *, german=True):
    page = atlas_page.page
    # Start the builder in German. Switching the live Library first
    # starts a second preview and workspace downloads during navigation.
    # A caller already on Scene Studio (22fbaa98e) has no Library
    # atlasAppSettings, and its status line is still the English one.
    if german:
        page.evaluate("""() => {
          const prefs = atlasAppSettings.get();
          AtlasAppSettings.write(localStorage, {...prefs, appearance: {
            ...prefs.appearance, language: 'de', theme: 'parchment-light'
          }});
        }""")
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/city-builder.html')
    page.wait_for_function(f'!!{BUILDER}')
    if page.locator('#city-settings-panel').is_hidden():
        page.locator('#city-settings-toggle').click()
    page.locator('#city-expert summary').click()
    return page


def _read_plan(page, style_id):
    page.wait_for_function(
        """(style) => {
          const app = window.CartoVoxCityBuilder;
          if (!app.state.doc || app.state.busy) return false;
          const chosen = app.state.doc.header.recipe.cityStyle || 'as-grown';
          return chosen === style;
        }""", arg=style_id, timeout=120_000)
    return page.evaluate("""() => {
      const header = window.CartoVoxCityBuilder.state.doc.header;
      const plan = header.plan || {};
      const townWalls = (plan.walls || []).filter(wall => !wall.citadel);
      const centre = (plan.arterials?.nodes || []).find(node => node.id === 'centre')?.point || [0, 0];
      const radials = (plan.arterials?.edges || []).filter(edge => edge.kind === 'radial');
      const through = radials.filter(edge => edge.points.some(point =>
        Math.hypot(point[0] - centre[0], point[1] - centre[1]) < 1));
      return {
        style: header.recipe.cityStyle || null,
        districts: plan.districts?.length || 0,
        townWalls: townWalls.length,
        gates: townWalls.reduce((sum, wall) => sum + (wall.gates || []).length, 0),
        moat: plan.moat?.kind || 'none',
        citadel: plan.citadel?.moat || null,
        plazas: header.intent?.plazas?.length || 0,
        landmarks: (header.intent?.landmarks || []).map(mark => mark.kind),
        plazaPoints: (header.intent?.plazas || []).map(plaza => plaza.point),
        arterialClasses: (header.intent?.arterials || []).map(line => line.class),
        diagnostics: header.diagnostics || [],
        squares: (plan.squares || []).map(square => ({id: String(square.id), points: (square.ring || []).length})),
        star: (() => {
          const wall = (plan.walls || []).find(row => row.id === 'style-star-fort-wall');
          return wall ? {trace: wall.trace || null, bastions: (wall.bastions || []).length,
            ravelins: (wall.ravelins || []).length, curtains: (wall.curtains || []).length,
            ringPoints: (wall.ring || []).length} : null;
        })(),
        centre, through: through.length,
      };
    }""")


def _generate(page, style_id, name, population='8000', seed='42'):
    city_settings(page)
    page.locator('#city-plan-style').select_option(style_id)
    page.locator('#city-name').fill(name)
    page.locator('#city-population').fill(population)
    page.locator('#city-seed').fill(seed)
    replacing = page.locator('#city-generate').get_attribute('aria-haspopup') == 'dialog'
    page.locator('#city-generate').click()
    if replacing:
        page.locator('#city-replan [value=replace]').click()
    return _read_plan(page, style_id)


@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_city_styles_choose_each_plan_and_show_its_signature(atlas_page):
    page = atlas_page.page
    _open(atlas_page)

    select = page.locator('#city-plan-style')
    expect(select).to_be_visible()
    expect(select.locator('option')).to_have_count(6)
    expect(select).to_have_value('as-grown')
    expect(select.locator('option:checked')).to_have_text('Gewachsen')
    labels = select.locator('option').all_inner_texts()
    for _id, label, _note in STYLES:
        assert label in labels, (label, labels)
    # The control explains itself, and the note says what the chosen plan does.
    assert page.locator('#city-plan-style-row').get_attribute('data-tip')
    expect(page.locator('#city-plan-style-note')).to_contain_text('Der heutige Plan')
    assert scan(page) == [], format_rows(scan(page))

    # A fort or castle has its own castle styles; the city style belongs to a town.
    page.locator('#city-kind').select_option('castle')
    expect(page.locator('#city-plan-style-row')).to_be_hidden()
    page.locator('#city-kind').select_option('city')
    expect(page.locator('#city-plan-style-row')).to_be_visible()

    for style_id, label, note in STYLES:
        city_settings(page)
        select.select_option(style_id)
        expect(page.locator('#city-plan-style-note')).to_contain_text(note)
        plan = _generate(page, style_id, f'Style {style_id}')
        assert plan['style'] == (None if style_id == 'as-grown' else style_id), plan
        overlay_squares = page.evaluate("""
          () => [...document.querySelectorAll('.city-ov-plaza')].map(n => ({
            id: String(n.dataset.plaza || ''), opacity: n.getAttribute('fill-opacity'),
          }))
        """)
        assert [q['id'] for q in overlay_squares] == [q['id'] for q in plan['squares']], (style_id, overlay_squares, plan['squares'])
        assert all(q['opacity'] == '.16' for q in overlay_squares), overlay_squares
        if style_id == 'as-grown':
            # As grown is today's plan: no style key, no moat, no style places.
            assert plan['moat'] == 'none'
            assert plan['plazas'] == 0 and plan['landmarks'] == []
            assert plan['diagnostics'] == []
        else:
            assert plan['diagnostics'], style_id
        if style_id == 'star-fort':
            assert (plan['townWalls'], plan['gates'], plan['moat']) == (1, 4, 'wet')
            assert plan['citadel'] is not None
            assert plan['star']['trace'] == 'bastioned'
            assert 5 <= plan['star']['bastions'] <= 8
            assert plan['star']['bastions'] == plan['star']['curtains']
            assert plan['star']['ringPoints'] == 5 * plan['star']['curtains']
            assert plan['star']['ravelins'] == 4
            # The on-screen overlay draws the one closed traced wall, without round
            # towers or water chains, and gates as openings in the curtains.
            overlay = page.evaluate("""
              () => ({
                walls: [...document.querySelectorAll('[data-layer=walls] .city-ov-wall')]
                  .map(n => ({wall: n.dataset.wall, closed: n.getAttribute('d').trim().endsWith('Z')})),
                towers: document.querySelectorAll('.city-ov-tower').length,
                chains: document.querySelectorAll('.city-ov-chain').length,
                gates: document.querySelectorAll('.city-ov-gate').length,
                shantyPlans: [...document.querySelectorAll('.city-ov-planned')]
                  .filter(n => String(n.dataset.district || '').startsWith('shanty')).length,
              })
            """)
            assert len(overlay['walls']) == 1 and overlay['walls'][0]['closed'] is True, overlay
            assert overlay['towers'] == 0 and overlay['chains'] == 0, overlay
            assert overlay['gates'] == 4 and overlay['shantyPlans'] == 0, overlay
            # The Inspector names the works the plan carries.
            page.evaluate("() => window.CartoVoxCityBuilder.editor.select({kind:'walls',id:'style-star-fort-wall'})")
            for term in ('Bastions', 'Ravelins', 'Glacis'):
                expect(page.locator('#city-inspection-panel')).to_contain_text(
                    page.evaluate("(term) => AtlasInterfaceLanguage.t(term)", term), timeout=10000)
        elif style_id == 'walled-medina':
            assert (plan['townWalls'], plan['gates'], plan['moat']) == (2, 3, 'none')
            assert 'temple' in plan['landmarks']
            assert plan['arterialClasses'] == ['street']
            assert page.evaluate("() => !!document.querySelector('.city-ov-wall[data-wall=\"style-walled-medina-kasbah-wall\"]')")
        elif style_id == 'castle-town':
            assert plan['townWalls'] == 0 and plan['gates'] == 0
            assert plan['moat'] == 'none'
            assert plan['citadel'] == 'wet'
            assert {'temple', 'barracks'} <= set(plan['landmarks'])
        elif style_id == 'roman-castrum':
            assert (plan['townWalls'], plan['gates'], plan['moat']) == (1, 4, 'dry')
            assert plan['citadel'] is None
            # The forum is a paved square: the high roads stop at its frontage.
            assert plan['through'] == 0
            assert (abs(plan['centre'][0]) + abs(plan['centre'][1])) <= 20, plan['centre']
            assert 'temple' in plan['landmarks']
            assert any(abs(p[0]) <= 1 and abs(p[1]) <= 1 for p in plan['plazaPoints'])
        elif style_id == 'grid-capital':
            assert (plan['townWalls'], plan['moat']) == (2, 'wet')
            assert plan['gates'] >= 4
            assert plan['citadel'] is None
            assert 'palace' in plan['landmarks']
            assert plan['arterialClasses'] == ['high', 'high']
        assert scan(page) == [], format_rows(scan(page))

    # A style is saved with the city and comes back with it: save the medina,
    # reopen it, and the same plan and style are there.
    medina = _generate(page, 'walled-medina', 'Saved Medina')
    page.locator('#city-save').click()
    page.wait_for_function(f'{BUILDER}.state.doc.header.id.startsWith("city_") && !{BUILDER}.state.busy')
    city_id = page.evaluate(f'{BUILDER}.state.doc.header.id')
    expect(page.locator('#city-saved')).to_have_value(city_id)
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?city={city_id}')
    page.wait_for_function(f'!!{BUILDER}')
    page.wait_for_function(f'{BUILDER}.state.doc && !{BUILDER}.state.busy')
    reopened = page.evaluate(f'{BUILDER}.state.doc.header.recipe.cityStyle || null')
    assert reopened == 'walled-medina'
    expect(page.locator('#city-plan-style')).to_have_value('walled-medina')
    saved_plan = _read_plan(page, 'walled-medina')
    assert (saved_plan['townWalls'], saved_plan['gates'], saved_plan['moat']) == (2, 3, 'none')
    assert scan(page) == [], format_rows(scan(page))


@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_a_town_keeps_its_culture_and_names_until_cleared(atlas_page):
    page = atlas_page.page
    _open(atlas_page)
    picker = page.locator('#city-culture')
    expect(picker.locator('option')).to_have_count(16)
    expect(picker.locator('option:checked')).to_have_text('Keine Vorgabe')
    picker.select_option('south-asian')
    expect(picker.locator('option:checked')).to_have_text('Südasiatische Festungsstadt')
    assert scan(page) == [], format_rows(scan(page))
    # Both catalogues can arrive after the form has been built. Refresh
    # the labels without losing either choice.
    plan = page.locator('#city-plan-style')
    plan.select_option('castle-town')
    for language, culture, style in [('en', 'South Asian fort city', 'Castle town'),
                                     ('de', 'Südasiatische Festungsstadt', 'Burgstadt')]:
        page.evaluate('lang => window.__atlasInterfaceLanguage.set(lang)', language)
        expect(picker.locator('option:checked')).to_have_text(culture)
        expect(plan.locator('option:checked')).to_have_text(style)
    _generate(page, 'as-grown', 'Suryapur')
    page.wait_for_function(f"{BUILDER}.state.doc.names?.tongue === 'khorash'")
    assert page.evaluate(f"{BUILDER}.state.doc.header.style.palette").endswith('~south-asian')
    page.locator('#city-save').click()
    page.wait_for_function(f'{BUILDER}.state.doc.header.id.startsWith("city_") && !{BUILDER}.state.busy')
    saved = page.evaluate(f'{BUILDER}.state.doc.header.id')
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?city={saved}')
    page.wait_for_function(f'!!{BUILDER}')
    _read_plan(page, 'as-grown')
    expect(picker).to_have_value('south-asian')
    assert page.evaluate(f'{BUILDER}.state.doc.names.tongue') == 'khorash'
    city_settings(page)
    if not picker.is_visible():
        page.locator('#city-expert summary').click()
    picker.select_option('')
    _generate(page, 'as-grown', 'Vale')
    page.wait_for_function(f"{BUILDER}.state.doc.header.name === 'Vale'")
    header = page.evaluate(f'{BUILDER}.state.doc.header')
    assert 'culture' not in header['recipe']['settlement']
    assert '~south-asian' not in header['style']['palette'] and 'forms' not in header['style']


@pytest.mark.viewports('desktop', 'laptop', 'minimum', reason='the layout defaults and placement palette must fit the settings column')
def test_town_layout_and_placements_survive_reopening(atlas_page):
    from test_city_builder_flow import tiles_settled
    from test_city_builder_tools import idle, view_box

    page = _open(atlas_page)
    page.locator('#city-population-presets').get_by_text('Weiler', exact=True).click()
    expect(page.locator('#city-population')).to_have_value('150')
    page.locator('#city-layout summary').click()
    choices = dict(inside='avenues', outside='mixed', square='octagon', roads='6',
                   blocks='small', density='loose', buildings='round-hut', gardens='more',
                   greenery='more', paving='cobbles', steps='off', scenery='few')
    assert page.locator('#city-layout select').evaluate_all("els => els.every(e => !e.value)")
    for key, value in choices.items():
        page.locator('#city-layout-' + key).select_option(value)
    if page.viewport_size['width'] == 960:
        for lang in ['en', 'es', 'fr', 'pt', 'pl', 'de']:
            page.evaluate('lang => window.__atlasInterfaceLanguage.set(lang)', lang)
            assert not scan(page), format_rows(scan(page))
    page.locator('#city-layout summary').scroll_into_view_if_needed()
    assert not scan(page), format_rows(scan(page))
    _generate(page, 'castle-town', 'Lindenfels')
    tiles_settled(page)
    city_settings(page, False)
    page.locator('body').press('l')
    palette = page.locator('#city-tool-options')
    palette.locator('[data-value=stadium]').click()
    assert not scan(page), format_rows(scan(page))
    _, x, y = view_box(page)
    page.mouse.click(x + 65, y - 60)
    header = f'{BUILDER}.state.doc.header'
    page.wait_for_function(f"{header}.plan.squares.some(s=>s.kind==='stadium')")
    idle(page)
    city_settings(page)
    page.locator('#city-save').click()
    page.wait_for_function(f'{header}.id.startsWith("city_") && !{BUILDER}.state.busy')
    saved = page.evaluate(f'{header}.id')
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/city-builder.html?city={saved}')
    _read_plan(page, 'castle-town')
    assert page.evaluate(f'{header}.recipe.settlement.layoutOptions') == choices
    assert page.evaluate(f"{header}.plan.squares.some(s=>s.kind==='stadium')")
    city_settings(page)
    for key, value in choices.items():
        expect(page.locator('#city-layout-' + key)).to_have_value(value)
