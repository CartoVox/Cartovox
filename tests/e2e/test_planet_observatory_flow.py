"""Saved-climate diagnostics and authored sky scenarios through the real UI."""
import json
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open(atlas_page):
    from environment_atlas_helpers import _environment_fields
    before = _environment_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page = atlas_page.page
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=circulation]')")
    page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('')
    page.wait_for_function("document.querySelector('#sky-map').naturalWidth === 360")
    return page, before


def test_diagnostics_sky_authoring_animation_and_reload(atlas_page, tmp_path):
    page, before = _open(atlas_page)
    host = page.locator('#sky-observatory')
    for theme in ('light', 'dark'):
        atlas_page.set_theme(theme)
        assert host.evaluate('e=>e.scrollWidth <= e.clientWidth+1')
        assert host.bounding_box()['width'] <= atlas_page.viewport['width']
        if atlas_page.viewport['name']=='desktop':
            output=tmp_path/'captures'
            output.mkdir(parents=True,exist_ok=True)
            host.screenshot(path=str(output/f'sky-{theme}.png'))
    page.locator('#sky-layer').select_option('stars')
    expect(page.locator('#sky-stars')).to_be_visible()
    expect(page.locator('#sky-status')).to_have_text('')
    page.locator('#sky-play').click()
    page.wait_for_function("Number(document.querySelector('#sky-hour').value)>0")
    page.locator('#sky-play').click()
    expect(page.locator('#sky-play')).to_have_attribute('aria-pressed','false')
    host.locator('#sky-setup-section > summary').click()
    page.locator('[data-sky-add=moons]').click()
    page.locator('[data-sky-kind=moons] [data-sky-body=name]').fill('The Silver Moon')
    page.locator('[data-sky-kind=moons] [data-sky-body=distance_km]').fill('100')
    page.locator('[data-sky-add=impacts]').click()
    page.locator('#sky-constellation-names').fill('The River Treaty')
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    expect(page.locator('#sky-warnings')).to_contain_text('Roche')
    expect(page.locator('#sky-report')).to_contain_text('geometry unavailable')
    with page.expect_download() as result:
        page.locator('#sky-export').click()
    path=tmp_path/'sky.json';result.value.save_as(path)
    exported=json.loads(path.read_text())
    assert len(exported['catalogue'])==480
    assert exported['setup']['moons'][0]['name']=='The Silver Moon'
    assert exported['setup']['constellation_names']==['The River Treaty']
    page.locator('#sky-play').click()
    host.get_by_role('button',name='Close sky & planet',exact=True).click()
    expect(host).not_to_be_visible()
    old_hour=page.locator('#sky-hour').input_value()
    page.locator('#weather-year-layer').select_option('hydrography')
    page.locator('#weather-year-cloud').check()
    page.locator('#weather-year-drift').check()
    page.wait_for_function("document.querySelector('#weather-year-canvas').getContext('2d').getImageData(10,10,1,1).data[3]===255")
    assert page.locator('#sky-hour').input_value()==old_hour
    page.locator('#btn-close-weather-year').click()
    atlas_page.reload();atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year');page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('')
    host.locator('#sky-setup-section > summary').click()
    expect(page.locator('[data-sky-kind=moons] [data-sky-body=name]')).to_have_value('The Silver Moon')
    expect(page.locator('#sky-constellation-names')).to_have_value('The River Treaty')
    host.get_by_role('button',name='Close sky & planet',exact=True).click()
    page.locator('#btn-close-weather-year').click()
    assert (atlas_page.server.world_dir/'world_data.npz').read_bytes()==before
    from environment_atlas_helpers import _open as open_map
    open_map(atlas_page,'waterways','water_air')
    open_map(atlas_page,'settlement_distribution','life_society')


def test_a_refresh_does_not_make_an_old_sky_draft_safe_to_overwrite(atlas_page):
    page, _ = _open(atlas_page)
    host=page.locator('#sky-observatory')
    host.locator('#sky-setup-section > summary').click()
    page.locator('#sky-constellation-names').fill('My unsaved draft')
    from world import sky_observatory as sky
    directory=str(atlas_page.server.world_dir)
    sky.save(directory, {'revision':sky.revision(directory), 'setup':{'constellation_names':['Other window']}})
    # A date refresh must retain the draft's original revision, not silently
    # authorize overwriting a newer setup that was read in the background.
    with page.expect_response(lambda r:'/observatory?' in r.url):
        page.locator('#sky-hour').evaluate(
            "el => { el.value = '3'; el.dispatchEvent(new Event('change', {bubbles: true})); }")
    expect(page.locator('#sky-status')).to_have_text('')
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_contain_text('changed')
    expect(page.locator('#sky-constellation-names')).to_have_value('My unsaved draft')
    assert sky.load(directory)['constellation_names']==['Other window']
    expected='Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected)==1
    atlas_page.failures.console_errors.remove(expected)


def test_typing_during_a_save_keeps_the_newer_form_edit(atlas_page):
    page, _ = _open(atlas_page)
    page.locator('#sky-setup-section > summary').click()
    page.locator('#sky-constellation-names').fill('Sent snapshot')
    def response_with_newer_input(route):
        if route.request.method!='PATCH':
            route.continue_();return
        response=route.fetch()
        page.locator('#sky-constellation-names').fill('Typed while saving')
        route.fulfill(response=response)
    pattern='**/api/worlds/*/observatory'
    page.route(pattern,response_with_newer_input)
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Unsaved form edits')
    expect(page.locator('#sky-constellation-names')).to_have_value('Typed while saving')
    from world import sky_observatory as sky
    assert sky.load(str(atlas_page.server.world_dir))['constellation_names']==['Sent snapshot']
    page.unroute(pattern,response_with_newer_input)
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    assert sky.load(str(atlas_page.server.world_dir))['constellation_names']==['Typed while saving']


def test_a_large_system_reopens_maps_and_exports(atlas_page, tmp_path):
    from world import sky_observatory as sky

    directory = str(atlas_page.server.world_dir)
    sky.save(directory, {'revision': sky.revision(directory), 'setup': {
        'planets': [{'name': f'Planet {i + 1}', 'distance_au': 1.8 + .25 * i}
                    for i in range(15)],
        'moons': [{'name': f'Moon {i + 1}', 'distance_km': 50000 + 22000 * i,
                   'mass_lunar': .0001, 'radius_km': 20} for i in range(7)],
        'belt_inner_au': 3., 'belt_outer_au': 3.2,
    }})
    page, _ = _open(atlas_page)
    page.locator('#sky-setup-section > summary').click()
    for kind, count, name in [('planets', 16, 'Outermost planet'), ('moons', 8, 'Eighth moon')]:
        add = page.locator(f'[data-sky-add={kind}]')
        add.click()
        expect(add).to_be_disabled()
        rows = page.locator(f'[data-sky-kind={kind}]')
        expect(rows).to_have_count(count)
        rows.last.locator('[data-sky-body=name]').fill(name)
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')

    atlas_page.reload()
    page, _ = _open(atlas_page)
    page.locator('#sky-orrery > summary').click()
    expect(page.locator('.sky-orrery-legend')).to_contain_text('Outermost planet')
    page.locator('[data-orrery-paper]').select_option('a4')
    page.locator('[data-orrery-format]').select_option('svg')
    with page.expect_download() as received:
        page.locator('[data-orrery-download]').click()
    assert received.value.suggested_filename == 'orrery.svg'
    destination = tmp_path / 'orrery.svg'
    received.value.save_as(destination)
    chart = destination.read_text()
    assert 'Outermost planet' in chart and 'Eighth moon' in chart
    assert page.locator('#sky-observatory').evaluate('e => e.scrollWidth <= e.clientWidth + 1')

    page.locator('#sky-body-maps').click()
    bodies = page.locator('#sky-bm-body')
    expect(bodies.locator('option[value="moon-8"]')).to_have_text('Eighth moon')
    expect(bodies.locator('option[value="planet-16"]')).to_have_text('Outermost planet')
    bodies.select_option('planet-16')
    expect(page.locator('#sky-bm-title')).to_have_text('Outermost planet', timeout=120000)
    page.locator('[data-bm-view=globe]').click()
    expect(page.locator('[data-bm-view=globe]')).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#sky-bm-canvas')).to_be_visible()


def test_recurring_solstice_eclipse_survives_reopening(atlas_page):
    page, _ = _open(atlas_page)
    page.locator('#sky-setup-section > summary').click()
    expect(page.locator('#sky-setup')).to_contain_text('Eclipse seasons drift')
    northern_solstice = page.get_by_role('radio', name='Northern summer solstice')
    northern_solstice.check()
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    page.locator('#sky-layer').select_option('eclipse')
    expect(page.locator('#sky-authored-eclipse')).to_contain_text(
        'Authored solar eclipse every year: Northern summer solstice')
    expect(page.locator('#sky-authored-eclipse button')).to_have_count(0)

    atlas_page.reload()
    page, _ = _open(atlas_page)
    page.locator('#sky-setup-section > summary').click()
    expect(northern_solstice).to_be_checked()
    page.locator('#sky-layer').select_option('eclipse')
    page.get_by_role('radio', name='Modeled eclipses only').check()
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    expect(page.locator('#sky-authored-eclipse')).to_be_hidden()


def test_sky_setup_follows_a_language_switch(atlas_page):
    """Sky setup's Saved and its annual-eclipse choices were left in English
    after a switch until the page reloaded."""
    page, _ = _open(atlas_page)
    page.locator('#sky-setup-section > summary').click()
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    page.evaluate("() => { void window.__atlasInterfaceLanguage.set('de'); }")
    expect(page.locator('#sky-status')).to_have_text('Gespeichert')
    expect(page.locator('#sky-setup')).to_contain_text('Jährliche Sonnenfinsternis')
    expect(page.locator('#sky-setup')).to_contain_text('Sommersonnenwende im Norden')
    page.evaluate("() => { void window.__atlasInterfaceLanguage.set('en'); }")
    expect(page.locator('#sky-status')).to_have_text('Saved')
    expect(page.get_by_role('radio', name='Northern summer solstice')).to_be_visible()


def test_orrery_live_edits_undo_save_and_climate_confirmation(atlas_page, tmp_path):
    import hashlib
    root = atlas_page.server.world_dir
    config = root / "world_config.json"
    config.write_text(json.dumps({**json.loads(config.read_text()), "seed": 973}))
    page, _ = _open(atlas_page)
    def hashes():
        return [hashlib.sha256((root / name).read_bytes()).digest()
                for name in ("world_data.npz", "world_config.json")]
    before = hashes()
    if atlas_page.viewport["name"] == "desktop":
        page.set_viewport_size({"width":1440, "height":900})
    minimum = atlas_page.viewport["name"] == "minimum"
    atlas_page.set_theme("dark" if minimum else "light")
    if minimum:
        page.evaluate("() => window.__atlasInterfaceLanguage.set('de')")
    page.locator("#sky-orrery > summary").click()
    launch = page.locator("#sky-edit-system")
    launch.click()
    editor = page.locator("#sky-system-editor")
    def button(key):
        return editor.locator(f'[data-system-action="{key}"]')
    def field(key):
        return editor.locator(f'[data-system-field="{key}"]').first
    def check(label):
        assert editor.evaluate("e=>e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1")
        assert editor.locator(".system-controls").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        page.screenshot(path=str(tmp_path / (label + ".png")))
    field("name").fill("Mira")
    field("class").select_option("K")
    expect(field("temperature_k")).to_have_value("4500")
    check("primary")
    if atlas_page.viewport["name"] == "laptop":
        page.emulate_media(reduced_motion="reduce")
        for language in ["fr", "pl", "pt", "es", "en"]:
            page.evaluate("code => window.__atlasInterfaceLanguage.set(code)", language)
            expect(button("save")).to_have_text(page.evaluate(
                "() => window.AtlasInterfaceLanguage.t('Save system')"))
            expect(field("name")).to_have_value("Mira")
            check(language)
    editor.locator("[data-orrery-play]").click()
    button("companion").click()
    field("name").fill("Mira B")
    button("planet").click()
    field("name").fill("Arden")
    field("type").select_option("ice")
    field("rings").check()
    period = editor.locator("[data-system-period]")
    old = period.inner_text()
    field("distance_au").fill("3.8")
    expect(period).not_to_have_text(old)
    button("moon").click()
    button("remove-0").click()
    button("undo").click()
    expect(field("distance_km")).to_be_visible()
    expect(editor.locator("[data-orrery-play]")).to_have_attribute("aria-pressed", "true")
    check("planet")
    button("save").click()
    expect(button("save")).to_be_disabled()
    button("back").click()
    expect(page.locator(".sky-orrery-legend")).to_contain_text("Arden")
    launch.click()
    expect(field("name")).to_have_value("Mira")
    picker = editor.locator("[data-system-pick]")
    picker.select_option(label="Arden")
    expect(field("rings")).to_be_checked()
    expect(field("type")).to_have_value("ice")
    expect(field("distance_km")).to_be_visible()
    picker.select_option("home")
    field("axial_tilt_deg").fill("32")
    check("home")
    button("moon").click()
    assert not json.loads((root / "sky_scenario.json").read_text())["moons"]
    with page.expect_response("**/climate-apply") as reply:
        button("review").click()
    assert reply.value.request.post_data_json["preview"] is True
    assert reply.value.ok, reply.value.text()
    assert reply.value.json()["changed"]["moons"]["to"][0]["distance_km"] == 200000
    confirm = page.locator("#text-input-modal")
    expect(confirm).to_be_visible()
    if minimum:
        expect(confirm).not_to_contain_text("Made with an earlier")
    page.screenshot(path=str(tmp_path / "review.png"))
    confirm.locator("[data-cancel-text-input]").last.click(timeout=3000)
    button("undo").click()
    expect(button("review")).to_be_visible()
    button("undo").click()
    expect(button("review")).to_be_hidden()
    assert not json.loads((root / "sky_scenario.json").read_text())["moons"]
    page.keyboard.press("Escape")
    expect(editor).to_be_hidden()
    expect(launch).to_be_visible()
    assert before == hashes()


def test_stellar_neighbourhood_map_edits_sky_and_print(atlas_page, tmp_path):
    import xml.etree.ElementTree as ET
    from PIL import Image
    page, _ = _open(atlas_page)
    window = atlas_page.viewport["name"]
    if window == "desktop":
        page.set_viewport_size({"width":1440, "height":900})
    atlas_page.set_theme("dark" if window == "minimum" else "light")
    if window == "minimum":
        page.evaluate("() => window.__atlasInterfaceLanguage.set('de')")
    launch = page.locator("#sky-open-neighbours")
    launch.click()
    panel = page.locator("#sky-neighbourhood")
    canvas = panel.locator("canvas")
    picker = panel.locator("[data-near-pick]")
    def button(key):
        return panel.locator(f'[data-near="{key}"]')
    def field(key):
        return panel.locator(f'[data-near-field="{key}"]')
    def check(name):
        assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1")
        assert panel.locator(".system-controls").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        page.screenshot(path=str(tmp_path / (name+".png")))
    expect(canvas).to_be_visible()
    check("space")
    if window == "laptop":
        for lang in ("es","pt","pl","fr","en"):
            page.evaluate("code=>window.__atlasInterfaceLanguage.set(code)",lang)
            check(lang)
    panel.locator("[data-select-near]").first.click()
    expect(field("name")).to_be_visible()
    picker.select_option("home")
    assert 21 <= picker.locator("option").count() <= 61
    initial = canvas.evaluate("e=>e.toDataURL()")
    box = canvas.bounding_box()
    page.mouse.move(box["x"]+50, box["y"]+100)
    page.mouse.down()
    page.mouse.move(box["x"]+190, box["y"]+90, steps=5)
    page.mouse.up()
    assert canvas.evaluate("e=>e.toDataURL()") != initial
    button("in").click()
    button("fit").click()
    button("mode").click()
    check("flat")
    # Direct hit on the central system returns to the orrery card.
    picker.select_option(index=1)
    canvas.click(position={"x":box["width"]/2,"y":box["height"]/2})
    expect(button("home")).to_be_visible()
    picker.select_option(index=1)
    field("name").fill("Cairn")
    field("inhabited").check()
    field("note").fill("An old sea.")
    button("remove").click()
    button("undo").click()
    expect(field("name")).to_have_value("Cairn")
    expect(field("inhabited")).to_be_checked()
    button("add").click()
    field("name").fill("Bell & Finch")
    field("kind").select_option("F")
    field("companion").select_option("K")
    field("ly").fill("12")
    check("card")
    button("save").click()
    expect(button("save")).to_be_disabled()
    button("back").click()
    launch.click()
    picker.select_option("a1")
    expect(field("name")).to_have_value("Bell & Finch")
    stem = "Sternennachbarschaft" if window == "minimum" else "stellar-neighbourhood"
    for fmt in ("svg", "png"):
        with page.expect_download() as download:
            button(fmt).click()
        name = f"{stem}.{fmt}"
        assert download.value.suggested_filename == name
        download.value.save_as(tmp_path / name)
    chart = ET.parse(tmp_path / f"{stem}.svg").getroot()
    assert {"Bell & Finch","Cairn"} <= {el.text for el in chart.findall(".//{*}text")}
    assert len(chart.findall(".//{*}circle")) == picker.locator("option").count()+5
    assert Image.open(tmp_path / f"{stem}.png").size == (2020,1320)
    with page.expect_response("**/observatory?*neighbours=1*") as response:
        button("sky").click()
    expect(page.locator("#sky-neighbour-check")).to_be_checked()
    assert any(s.get("name") == "Bell & Finch" and s.get("nearby")
               for s in response.value.json()["catalogue"])
    expect(page.locator("#sky-stars")).to_be_visible()
    launch.click()
    button("home").click()
    expect(page.locator("#sky-system-editor")).to_be_visible()
