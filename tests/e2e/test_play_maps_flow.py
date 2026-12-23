"""Play-facing maps: hotspot areas, hotspots on regional maps, and the
interactive page that carries them."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def _archive(world: Path) -> None:
    (world / 'codex').mkdir(exist_ok=True)
    (world / 'codex' / 'The Salt Archive.md').write_text(
        '# The Salt Archive\n\nKept under the harbour, below the tide line.\n', encoding='utf-8')


def _click_map(page, fx, fy):
    """Click the map at a fraction of the largest part the place card leaves showing."""
    image = page.locator('#active-map-img')
    image.scroll_into_view_if_needed()
    # The overlay is laid exactly over the drawn sheet once it shows; before
    # that the image's own box is the best guess.
    plate = page.locator('#lore-map-overlay')
    box = plate.bounding_box() if plate.is_visible() else image.bounding_box()
    view = page.viewport_size
    left, top = max(box['x'], 0), max(box['y'], 0)
    right = min(box['x'] + box['width'], view['width'])
    bottom = min(box['y'] + box['height'], view['height'])
    free = (left, top, right, bottom)
    card = page.locator('#lore-feature-card')
    if card.is_visible():
        c = card.bounding_box()
        sides = [(left, top, min(right, c['x'] - 4), bottom),
                 (max(left, c['x'] + c['width'] + 4), top, right, bottom),
                 (left, top, right, min(bottom, c['y'] - 4)),
                 (left, max(top, c['y'] + c['height'] + 4), right, bottom)]
        free = max(sides, key=lambda r: max(0, r[2] - r[0]) * max(0, r[3] - r[1]))
    x0, y0, x1, y1 = free
    page.mouse.click(x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy)


def test_an_area_hotspot_is_outlined_on_the_world_map_and_opens_from_inside(atlas_page):
    world = atlas_page.server.world_dir
    _archive(world)
    atlas_page.open_fixture_world()
    page = atlas_page.page
    atlas_page.open_world_tool('#btn-add-hotspot')
    page.wait_for_function('document.querySelector("#btn-add-hotspot")?.getAttribute("aria-pressed")==="true"')
    _click_map(page, .20, .40)
    page.locator('#hotspot-editor').wait_for()
    page.locator('#hotspot-label').fill('Salt flats')
    page.locator('#hotspot-shape').select_option('area')
    expect(page.locator('#hotspot-area-count')).to_have_text('1 point')
    expect(page.locator('#hotspot-area-draw')).to_have_attribute('aria-pressed', 'true')
    # The card folded to its drawing tools, so the map it left showing
    # changed: start the outline again there, clear of the planet inset.
    page.locator('#hotspot-area-undo').click()
    expect(page.locator('#hotspot-area-count')).to_have_text('0 points')
    for fx, fy in ((.20, .40), (.45, .40), (.45, .60), (.20, .60)):
        _click_map(page, fx, fy)
    expect(page.locator('#hotspot-area-count')).to_have_text('4 points')
    # While drawing, the form is folded to its drawing tools.
    expect(page.locator('#hotspot-label')).to_be_hidden()
    # The outline shows while it is drawn, and a slip can be taken back.
    expect(page.locator('.lore-hotspot-draft polygon')).to_have_count(1)
    _click_map(page, .30, .70)
    page.locator('#hotspot-area-undo').click()
    expect(page.locator('#hotspot-area-count')).to_have_text('4 points')
    page.locator('#hotspot-area-draw').click()
    # The label typed before drawing survived every redraw of the form.
    expect(page.locator('#hotspot-label')).to_have_value('Salt flats')
    page.locator('#hotspot-kind').select_option('article')
    page.locator('#hotspot-target').select_option(label='The Salt Archive')
    page.locator('#hotspot-editor button[type="submit"]').click()
    area = page.locator('.lore-hotspot-area')
    area.wait_for()
    expect(page.locator('.lore-hotspot-draft')).to_have_count(0)
    saved = json.loads((world / 'world_hotspots.json').read_text())['pins'][0]
    assert len(saved['area']) == 4 and 'map' not in saved
    lons = [point[0] for point in saved['area']]
    lats = [point[1] for point in saved['area']]
    assert min(lons) < saved['lon'] < max(lons) and min(lats) < saved['lat'] < max(lats)
    # A double-click anywhere inside the outline opens it, not only on its pin.
    box = area.bounding_box()
    page.mouse.dblclick(box['x'] + box['width'] * .25, box['y'] + box['height'] * .5)
    card = page.locator('#lore-feature-card')
    card.get_by_role('button', name='Open article', exact=True).wait_for()
    artifact = Path('out/test-artifacts/play-maps'); artifact.mkdir(parents=True, exist_ok=True)
    page.locator('#map-container').screenshot(path=str(artifact / f'area-{atlas_page.viewport["name"]}.png'))


@pytest.mark.viewports('laptop', 'minimum', reason='longer German words must fit the editor and the card')
def test_the_hotspot_editor_speaks_the_chosen_language(atlas_page):
    _archive(atlas_page.server.world_dir)
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-add-hotspot')
    page.wait_for_function('document.querySelector("#btn-add-hotspot")?.getAttribute("aria-pressed")==="true"')
    _click_map(page, .20, .40)
    editor = page.locator('#hotspot-editor')
    editor.wait_for()
    assert page.locator('#hotspot-shape option').all_text_contents() == ['Eine Markierung', 'Eine Fläche']
    assert 'Kompendium-Artikel' in page.locator('#hotspot-kind option').all_text_contents()
    expect(editor).to_contain_text('Notiz (optional)')
    page.locator('#hotspot-shape').select_option('area')
    page.locator('#hotspot-area-draw').click()
    expect(page.locator('#hotspot-area-draw')).to_have_text('Punkte hinzufügen')
    page.locator('#hotspot-shape').select_option('pin')
    page.locator('#hotspot-label').fill('Salz')
    page.locator('#hotspot-kind').select_option('article')
    page.locator('#hotspot-target').select_option(label='The Salt Archive')
    editor.locator('button[type="submit"]').click()
    expect(editor).to_be_hidden()
    # The card a kept hotspot is read in, as a working map shows it.
    page.route('**/api/worlds/x/hotspots', lambda route: route.fulfill(json={'revision': '1', 'choices': {}, 'pins': [
        {'id': 'a', 'label': 'Salz', 'map': 'm', 'available': False, 'area': [[0, 0], [1, 0], [1, 1]],
         'target': {'kind': 'chapter', 'name': 'Eins'}}]}))
    card = page.evaluate("""async () => {
      const host = document.createElement('div');
      const spots = AtlasWorldHotspots.create({state: {activeWorldId: 'x'}, document});
      await spots.show('a', host);
      return [...host.querySelectorAll('p, button')].map(row => row.textContent);
    }""")
    assert card == ['Fläche auf dieser Arbeitskarte', 'Öffnet Eins.',
                    'Sein Ziel existiert nicht mehr. Bearbeite den Hotspot, um ein anderes zu wählen.',
                    'Kapitel öffnen', 'Hotspot bearbeiten', 'Schließen']


def test_a_hotspot_on_a_regional_map_stays_on_that_map(atlas_page):
    world = atlas_page.server.world_dir
    _archive(world)
    (world / 'regional_projects.json').write_text(json.dumps({'active_id': 'regional_salt', 'projects': [{
        'id': 'regional_salt', 'title': 'Salt coast', 'center': {'lat': 5, 'lon': -60}, 'radius_km': 1500}]}))
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/?scene_world=world_professionalization&scene_region=regional_salt')
    page.locator('#tab-region-project.active').wait_for()
    page.get_by_text('Choose Add hotspot, then click the map.').wait_for()
    page.get_by_role('button', name='Add hotspot', exact=True).click()
    overlay = page.locator('#region-project-overlay')
    box = overlay.bounding_box()
    page.mouse.click(box['x'] + box['width'] * .3, box['y'] + box['height'] * .3)
    editor = page.locator('#region-hotspot-editor #hotspot-editor')
    editor.wait_for()
    page.locator('#hotspot-label').fill('Tide caves')
    page.locator('#hotspot-shape').select_option('area')
    # The editor was scrolled into view; the map is found again where it now is.
    overlay.scroll_into_view_if_needed()
    box = overlay.bounding_box()
    for fx, fy in ((.5, .3), (.5, .6)):
        page.mouse.click(box['x'] + box['width'] * fx, box['y'] + box['height'] * fy)
    expect(page.locator('#hotspot-area-count')).to_have_text('3 points')
    expect(page.locator('#region-project-overlay .lore-hotspot-draft polygon')).to_have_count(1)
    page.locator('#hotspot-area-draw').click()
    page.locator('#hotspot-kind').select_option('article')
    page.locator('#hotspot-target').select_option(label='The Salt Archive')
    page.locator('#hotspot-note').fill('Only at low water.')
    editor.locator('button[type="submit"]').click()
    shape = page.locator('#region-project-overlay .regional-hotspot-area')
    shape.wait_for()
    saved = json.loads((world / 'world_hotspots.json').read_text())['pins'][0]
    assert saved['map'] == 'regional_salt' and len(saved['area']) == 3
    # It is listed with the map's pins and routes, and opens from the map.
    page.locator('#region-project-hotspots').get_by_role('button', name='Tide caves').wait_for()
    shape.scroll_into_view_if_needed()
    shape_box = shape.bounding_box()
    page.mouse.click(shape_box['x'] + shape_box['width'] * .55, shape_box['y'] + shape_box['height'] * .5)
    card = page.locator('#region-hotspot-editor .hotspot-card')
    expect(card).to_have_count(0)
    expect(page.locator('#region-project-status')).to_contain_text('Double-click to open')
    assert 'is-selected' in (shape.get_attribute('class') or '')
    shape.focus()
    page.keyboard.press('Enter')
    card.get_by_text('Only at low water.').wait_for()
    card.get_by_role('button', name='Close', exact=True).click()
    expect(card).to_have_count(0)
    shape.scroll_into_view_if_needed()
    shape_box = shape.bounding_box()
    page.mouse.dblclick(shape_box['x'] + shape_box['width'] * .55, shape_box['y'] + shape_box['height'] * .5)
    card.get_by_text('Only at low water.').wait_for()
    artifact = Path('out/test-artifacts/play-maps'); artifact.mkdir(parents=True, exist_ok=True)
    page.locator('#tab-region-project').screenshot(path=str(artifact / f'regional-{atlas_page.viewport["name"]}.png'))
    card.get_by_role('button', name='Open article', exact=True).click()
    page.get_by_text('Kept under the harbour, below the tide line.').first.wait_for()
    # Not on the World map: that map shows only its own hotspots.
    atlas_page.open_workspace('world', 'studio')
    assert page.locator('.lore-marker[aria-label="Tide caves"]').count() == 0


def test_the_interactive_page_opens_a_hotspot_area_to_its_article(atlas_page):
    world = atlas_page.server.world_dir
    _archive(world)
    (world / 'projection_sources').mkdir(exist_ok=True)
    shutil.copyfile(world / '01_relief.png', world / 'projection_sources' / '01_relief.png')
    (world / 'world_hotspots.json').write_text(json.dumps({'version': 1, 'revision': 1, 'pins': [{
        'id': 'salt', 'label': 'Salt flats', 'lat': 10.0, 'lon': -40.0,
        'area': [[-60.0, 0.0], [-20.0, 0.0], [-20.0, 20.0], [-60.0, 20.0]],
        'target': {'kind': 'article', 'title': 'The Salt Archive', 'path': 'codex/The Salt Archive.md'}}]}))
    page = atlas_page.page
    atlas_page.open_fixture_world()
    response = page.request.get(atlas_page.server.url.rstrip('/')
                                + '/api/worlds/world_professionalization/export/interactive?source=relief')
    assert response.ok
    html = response.text()
    viewer = page.context.new_page()
    viewer.set_content(html)
    viewer.locator('#areas polygon').wait_for()
    box = viewer.locator('#areas polygon').bounding_box()
    viewer.mouse.click(box['x'] + box['width'] * .25, box['y'] + box['height'] * .25)
    detail = viewer.locator('#detail')
    expect(detail.locator('h2')).to_have_text('Salt flats')
    expect(detail.locator('.opens h3')).to_have_text('Compendium article: The Salt Archive')
    expect(detail.locator('.opens')).to_contain_text('Kept under the harbour, below the tide line.')
    viewer.close()


def _plateable(world: Path) -> None:
    """Give the fixture what drawing its atlas again needs: the magic map, the
    canopy and the atlas's saved places, with one secret place of power."""
    import numpy as np
    with np.load(world / 'world_data.npz') as saved:
        fields = {key: saved[key] for key in saved.files}
    fantasy = np.zeros(fields['land'].shape, dtype=np.int16)
    fantasy[14:18, 20:26] = 3
    fields['fantasy_id'] = fantasy
    fields['canopy'] = np.zeros(fields['land'].shape, dtype=np.float32)
    np.savez_compressed(world / 'world_data.npz', **fields)
    summary = json.loads((world / 'world_summary.json').read_text())
    west, east = summary['cradles'][0], summary['secondary_centres'][0]
    (world / 'atlas_source.json').write_text(json.dumps({
        'schema_version': 2, 'hydrology': {}, 'settlement': {},
        'civilization': {'cradles': [west], 'secondary': [east], 'towns': []},
        'fantasy': {'regions': [{'kind': 'fungal', 'fantasy_id': 3, 'name': 'Fungal forest',
                                 'lat': -71.25, 'lon': 7.5, 'area_km2': 4e6, 'radius_km': 700}],
                    'leylines': []}}))
    summary['names']['powers'] = {'P1': 'The Sunken Crown'}
    (world / 'world_summary.json').write_text(json.dumps(summary))
    campaigns = json.loads((world / 'campaigns.json').read_text())
    # Both towns are capitals as well as ports, and a capital is mapped as a
    # capital (9f25e503); the fog, not the category, hides Eastmere.
    campaigns['campaigns'][0].update(
        visible_lore_categories=['capitals', 'ports'], revealed_feature_ids=[],
        fog={'enabled': True, 'steps': [{'op': 'reveal', 'kind': 'circle',
                                         'points': [[west['lon'], west['lat']]], 'radius_km': 1500}]})
    (world / 'campaigns.json').write_text(json.dumps(campaigns))


def test_the_player_atlas_is_drawn_with_only_what_the_party_knows(atlas_page, monkeypatch):
    from world.labels import LabelPlacer
    pypdf = pytest.importorskip('pypdf')
    world = atlas_page.server.world_dir
    _plateable(world)
    # The server runs in this process: every label a plate is offered is seen.
    offered = []
    for method in ('point', 'area', 'curve'):
        original = getattr(LabelPlacer, method)

        def record(self, first, text, *args, _original=original, **kwargs):
            offered.append(str(text))
            return _original(self, first, text, *args, **kwargs)
        monkeypatch.setattr(LabelPlacer, method, record)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    atlas_page.open_campaign_exports()
    button = page.locator('#campaign-atlas')
    expect(button).to_be_enabled()
    # Nothing is drawn yet, so the click starts the background job: the build
    # window and the dock follow it plate by plate, and it can be left to run.
    button.click()
    expect(page.locator('#generation-dock')).to_be_visible()
    expect(page.locator('#generation-subtitle')).to_contain_text('player atlas')
    page.locator('#btn-work-elsewhere').click()
    expect(page.locator('#generation-modal')).to_be_hidden()
    expect(page.locator('#dock-title')).to_have_text('Player atlas ready', timeout=120_000)
    link = page.locator('#campaign-atlas-download')
    expect(link).to_have_text('Download the player atlas')
    with page.expect_download(timeout=60_000) as download:
        link.click()
    assert download.value.suggested_filename.endswith('player_atlas_a4.pdf')
    reader = pypdf.PdfReader(str(download.value.path()))
    text = '\n'.join(sheet.extract_text() for sheet in reader.pages)
    assert 'The Known Meridian' in text
    # Eastmere lies under the fog and the Sunken Crown was never revealed.
    for secret in ('Eastmere', 'The Sunken Crown'):
        assert secret not in text and secret not in offered
    assert 'Westhaven' in offered
    record = json.loads((world / 'exports' / 'player-atlas' / 'campaign_fixture' / 'plates.json').read_text())
    assert record['fogged'] and record['state'] == 'complete'
    assert [row['kind'] for row in record['plates']] == ['world']
    # The plates are current now: the button downloads at once, no job.
    offered.clear()
    atlas_page.open_campaign_exports()
    with page.expect_download(timeout=30_000) as again:
        button.click()
    assert again.value.suggested_filename.endswith('player atlas.pdf') and offered == []
    page.locator('#campaign-status').filter(has_text='Player atlas downloaded').wait_for()


def test_a_character_revealed_on_the_campaign_page_reaches_the_token_sheet(atlas_page, monkeypatch):
    from world import token_sheets
    world = atlas_page.server.world_dir
    people = world / 'codex' / 'characters'
    people.mkdir(parents=True, exist_ok=True)
    (people / 'Mira Vell.md').write_text('---\nname: Mira Vell\n---\n# Mira Vell\n\nSecretly the heir.\n')
    printed = []
    original = token_sheets._Sheet.text

    def record(self, value):
        printed.append(value)
        return original(self, value)
    monkeypatch.setattr(token_sheets._Sheet, 'text', record)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('summary', has_text='Characters players know').click()
    row = page.locator('.campaign-character-reveal', has_text='Mira Vell')
    expect(row).to_contain_text('Not met yet')
    row.get_by_role('button', name='Reveal to players').click()
    expect(row.get_by_role('button', name='Hide from players')).to_be_visible()
    expect(row).to_contain_text('Revealed to players')
    saved = json.loads((world / 'campaigns.json').read_text())['campaigns'][0]
    assert 'characters:Mira Vell' in saved['revealed_feature_ids']
    # Saving the profile keeps her revealed.
    page.get_by_role('button', name='Save campaign profile', exact=True).click()
    page.locator('#campaign-status').filter(has_text='Campaign profile saved.').wait_for()
    saved = json.loads((world / 'campaigns.json').read_text())['campaigns'][0]
    assert 'characters:Mira Vell' in saved['revealed_feature_ids']
    with page.expect_download(timeout=120_000):
        atlas_page.open_campaign_exports()
        page.locator('#campaign-token-sheet').click()
    assert 'Mira Vell' in printed
    row.get_by_role('button', name='Hide from players').click()
    expect(row.get_by_role('button', name='Reveal to players')).to_be_visible()
    printed.clear()
    with page.expect_download(timeout=120_000):
        atlas_page.open_campaign_exports()
        page.locator('#campaign-token-sheet').click()
    assert 'Mira Vell' not in printed


def test_the_token_sheet_keeps_to_the_players_view(atlas_page, monkeypatch):
    from world import token_sheets
    pypdf = pytest.importorskip('pypdf')
    world = atlas_page.server.world_dir
    people = world / 'codex' / 'characters'
    people.mkdir(parents=True, exist_ok=True)
    (people / 'Mira Vell.md').write_text('---\nname: Mira Vell\n---\n# Mira Vell\n\nSecretly the heir.\n')
    (people / 'Brannoc.md').write_text('---\nname: Brannoc\naliases: Old Brannoc\n---\n# Brannoc\n')
    campaigns = json.loads((world / 'campaigns.json').read_text())
    campaigns['campaigns'][0].update(visible_lore_categories=['ports'], tokens=[
        {'id': 'a', 'name': 'Old Brannoc', 'kind': 'party', 'colour': '#3a7bd5', 'lat': 0, 'lon': -160,
         'player_visible': True},
        {'id': 'b', 'name': 'Black Host', 'kind': 'army', 'colour': '#b3352b', 'lat': 0, 'lon': -150,
         'player_visible': False}])
    (world / 'campaigns.json').write_text(json.dumps(campaigns))
    # The server runs in this process: every word printed on a sheet is seen.
    printed = []
    original = token_sheets._Sheet.text

    def record(self, value):
        printed.append(value)
        return original(self, value)
    monkeypatch.setattr(token_sheets._Sheet, 'text', record)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    atlas_page.open_campaign_exports()
    button = page.locator('#campaign-token-sheet')
    expect(button).to_be_enabled()
    option = page.get_by_label("Include unmet characters")
    expect(option).not_to_be_checked()
    with page.expect_download(timeout=120_000) as download:
        button.click()
    assert download.value.suggested_filename.endswith('— tokens.pdf')
    page.locator('#campaign-status').filter(has_text='Token sheet downloaded').wait_for()
    data = download.value.path().read_bytes()
    reader = pypdf.PdfReader(str(download.value.path()))
    assert len(reader.pages) >= 1 and 'The Known Meridian' in str(reader.metadata.title)
    assert b'Black Host' not in data
    # Brannoc stands on the table; Mira has not been met.
    assert 'Brannoc' in printed and 'Mira Vell' not in printed and 'Black Host' not in printed
    printed.clear()
    atlas_page.open_campaign_exports()
    option.check()
    with page.expect_download(timeout=120_000) as download:
        button.click()
    assert download.value.suggested_filename.endswith('every character.pdf')
    page.locator('#campaign-status').filter(has_text='keep it off the table').wait_for()
    assert 'Mira Vell' in printed and 'Black Host' not in printed
