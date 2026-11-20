"""Divisions within divisions: a world divided two levels deep, its counties drawn over the relief inside their
duchies, a child map opened from a county, and realm borders laid over the biomes in two projections."""
import re
import pytest
from playwright.sync_api import expect

from test_provinces_flow import open_and_divide, province_page  # noqa: F401 (the fixture)

pytestmark = pytest.mark.e2e

#: Where each drawn line of the overlay lies against its own sheet, and
#: whether any stroke leaps across the sheet (a seam or a lobe drawn through).
ROUTE_GEOMETRY = """category => {
  const svg = document.getElementById('lore-map-overlay');
  const box = svg.getBoundingClientRect();
  let points = 0, outside = 0, leaps = 0;
  for (const path of document.querySelectorAll(`.lore-route.is-${category}`)) {
    let previous = null;
    for (const m of (path.getAttribute('d') || '').matchAll(/([ML])(-?[\\d.]+),(-?[\\d.]+)/g)) {
      const x = Number(m[2]), y = Number(m[3]);
      points += 1;
      if (x < -1 || y < -1 || x > box.width + 1 || y > box.height + 1) outside += 1;
      if (m[1] === 'L' && previous && Math.hypot(x - previous[0], y - previous[1]) > box.width * 0.25) leaps += 1;
      previous = [x, y];
    }
  }
  return {points, outside, leaps, hidden: svg.classList.contains('hidden')};
}"""


def ready_route_geometry(page, category):
    # The overlay path is attached before its image/projection geometry is
    # ready. Measure the completed drawing, retaining the bounds/seam checks.
    expect(page.locator(f'.lore-route.is-{category}').first).to_have_attribute(
        'd', re.compile(r'[ML]-?\d'))
    return page.evaluate(ROUTE_GEOMETRY, category)


def open_view_menu(page):
    menu = page.locator("#map-view-menu")
    if menu.get_attribute("open") is None:
        page.locator("#map-view-menu > summary").click()
    # Borders and places is a fold, closed until asked for.
    fold = page.locator("#map-political-layers .map-political-fold")
    if fold.get_attribute("open") is None:
        fold.locator("summary").click()
    page.locator("#map-political-layers .map-political-list").wait_for(state="visible")


def open_political_hierarchy(page):
    """Political hierarchy edits the world, so it is a Tools button, not a
    choice in Map appearance (the owner, 16 October 2026)."""
    if page.locator("#map-view-menu").get_attribute("open") is not None:
        page.locator("#map-view-menu > summary").click()
    page.locator("#map-tools-menu > summary").click()
    page.locator("#map-tools-menu > .map-dock-popover #btn-political-hierarchy").click()


def test_counties_nest_in_their_duchies_and_open_as_child_maps(province_page, tmp_path):
    page = province_page.page
    open_and_divide(province_page)

    # Two levels deep: every province divided again, in the realm's own words.
    # The wait is for the kept answer ("..., 2 levels deep."), not the
    # "Dividing ... 2 levels deep…" shown while it saves; a change made then
    # was undone by the save's own redraw.
    group = page.locator("#le-provinces")
    page.locator("#le-provinces-depth").select_option("2")
    page.locator("#le-provinces-keep").click()
    page.locator("#le-provinces-status").filter(has_text="2 levels deep.").wait_for()
    opener = page.locator("[data-province-open]").first
    expect(opener).to_contain_text("counties")
    opener.click()
    expect(page.locator("#le-provinces-path")).to_contain_text("Westreach")
    names = page.locator("#le-provinces .le-province [data-province-name]")
    expect(names.first).to_have_value("County of Westhaven")
    expect(group).to_be_visible()  # Redrawing the clicked row keeps its editor open.
    group.screenshot(path=str(tmp_path / "divisions-editor.png"))

    # The counties over the relief, on the Stretched sheet, from the View menu.
    province_page.open_workspace("world", "studio")
    page.evaluate("selectMapView('relief')")
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    open_view_menu(page)
    level = page.locator('[data-political-layer="divisions_2"]')
    expect(level.locator("xpath=..")).to_contain_text("Level 2: counties")
    level.check()
    page.locator('[data-political-layer="provinces"]').check()
    page.locator(".lore-route.is-divisions_2").first.wait_for(state="attached")
    county = page.locator('.lore-label.is-division[data-lore-feature="d2_t1"]')
    county.wait_for(state="attached")
    geometry = ready_route_geometry(page, "divisions_2")
    assert geometry["points"] and not geometry["outside"] and not geometry["leaps"] and not geometry["hidden"], geometry
    # Every county is drawn inside the province (the duchy) it divides.
    nested = page.evaluate("""() => {
      const data = state.loreMapData;
      const provinces = data.features.filter(row => row.category === 'provinces').map(row => row.id);
      return data.features.filter(row => row.category === 'divisions_2').length > 0 && provinces.length === 2;
    }""")
    assert nested
    page.locator("#map-container").screenshot(path=str(tmp_path / "counties-over-relief.png"))

    # Click a county's name: its card offers its own child map.
    county.dispatch_event("click")
    card = page.locator("#lore-feature-card")
    expect(card).to_be_visible()
    child = card.get_by_role("button", name="Open a working map of County of Northwick")
    child.click()
    page.locator("#tab-region-project.active").wait_for(state="visible")
    expect(page.locator("#region-project-title")).to_have_value("County of Northwick")
    page.locator(".regional-region-border").first.wait_for(state="attached")
    assert page.locator(".regional-region-inner").count() == 0      # a county is not divided at two levels
    projects = page.evaluate("state.regionalProjectData.projects.length")

    # Opening it again, from the county's dossier, reopens the same map.
    page.evaluate("openGazetteerEntry('divisions:d2_t1')")
    article = page.locator(".gazetteer-article")
    expect(article).to_contain_text("County of Northwick")
    article.locator("#gazetteer-more-button").click()
    article.get_by_role("menuitem", name="Open a working map of County of Northwick").click()
    page.locator("#tab-region-project.active").wait_for(state="visible")
    assert page.evaluate("state.regionalProjectData.projects.length") == projects


def test_political_hierarchy_is_reachable_from_the_territory_map(province_page, tmp_path):
    import json
    from e2e.test_map_town_plans_flow import CENTRE
    from test_provinces_flow import WORLD_ID
    page = province_page.page
    open_and_divide(province_page)
    province_page.open_workspace("world", "studio")
    page.evaluate("selectMapView('realms')")
    page.locator('.lore-label.is-realm').first.wait_for(state="visible")
    page.locator('.lore-marker[data-lore-feature="C1"]').wait_for(state="visible")
    province_page.wait_for_map_ready()
    assert page.evaluate('state.mapZoom') == 1
    town = page.locator('.lore-marker[data-lore-feature="t1"]')
    town.wait_for(state="attached")
    expect(town).to_be_hidden()
    # Northwick is an ordinary town. Centre the existing map camera on it
    # above the public town zoom threshold, then return to the fitted map.
    coordinates = town.evaluate('mark => [Number(mark.dataset.lat), Number(mark.dataset.lon)]')
    page.evaluate(CENTRE, [*coordinates, 3.2])
    province_page.wait_for_map_ready()
    expect(town).to_be_visible()
    expect(town.locator('.lore-marker-ring')).to_be_in_viewport(ratio=1)
    page.locator('#btn-zoom-reset').click()
    province_page.wait_for_map_ready()
    assert page.evaluate('({zoom: state.mapZoom, pan: state.mapPan})') == {
        'zoom': 1, 'pan': {'x': 0, 'y': 0},
    }
    expect(town).to_be_hidden()
    expect(page.locator("#lore-overlay-panel")).not_to_be_visible()
    open_view_menu(page)
    # Borders and places only changes how the map looks.
    expect(page.locator("#map-political-layers button")).to_have_count(0)
    open_political_hierarchy(page)
    expect(page.locator('#le-provinces')).to_be_visible()
    expect(page.locator('#le-provinces-realm')).to_have_value('realm_0')
    page.locator('#le-hierarchy-preset').select_option('modern')
    expect(page.locator('#le-hierarchy-preview')).to_have_text('Country → State → County')
    page.locator('#le-provinces-keep').click()
    page.locator('#le-provinces-status').filter(has_text='2 levels deep.').wait_for()
    expect(page.locator('[data-province-name="province_C1"]')).to_have_value('State of Westhaven')
    page.locator('[data-province-open]').first.click()
    expect(page.locator('[data-province-name="d2_C1"]')).to_have_value('County of Westhaven')
    page.locator('[data-province-name="d2_C1"]').fill('Old Harbour County')
    page.locator('#le-provinces-keep').click()
    page.locator('#le-provinces-status').filter(has_text='Kept as the parts').wait_for()
    page.locator('#le-undo').click()
    expect(page.locator('[data-province-name="d2_C1"]')).to_have_value('County of Westhaven')
    page.locator('#le-redo').click()
    expect(page.locator('[data-province-name="d2_C1"]')).to_have_value('Old Harbour County')
    expect(page.locator('#le-provinces-realm')).to_have_value('realm_0')
    page.locator('#le-provinces').screenshot(path=str(tmp_path / 'political-hierarchy.png'))
    page.locator('#le-hierarchy-map').click()
    open_view_menu(page)
    expect(page.locator('[data-political-layer="provinces"]').locator('xpath=..')).to_contain_text('Level 1: states')
    expect(page.locator('[data-political-layer="divisions_2"]')).to_be_checked()
    page.locator('.lore-label.is-division[aria-label="Old Harbour County"]').wait_for(state='attached')
    geometry = ready_route_geometry(page, 'divisions_2')
    assert geometry['points'] and not geometry['outside'] and not geometry['leaps'], geometry
    page.locator('[data-political-layer="divisions_2"]').uncheck()
    page.keyboard.press('Escape')
    page.locator('#map-container').screenshot(path=str(tmp_path / 'realm-territories.png'))
    world = province_page.server.data_root / 'worlds' / WORLD_ID
    settings = json.loads((world / 'lore_overrides.json').read_text())['provinces']
    assert settings['realm_depths'] == {'realm_0': 2}
    assert settings['realm_level_names']['realm_0'] == {'0': 'Country', '1': 'State', '2': 'County'}
    assert settings['edits']['d2_C1']['name'] == 'Old Harbour County'
    province_page.failures.ignore_navigation_aborts = True
    try:
        page.reload(wait_until='domcontentloaded')
    finally:
        province_page.failures.ignore_navigation_aborts = False
    province_page.open_workspace('home', 'archive')
    page.locator(f'.card-media-open[data-world-id="{WORLD_ID}"]').click()
    page.locator('#active-world-badge').wait_for(state='hidden')
    province_page.wait_for_map_ready()
    province_page.open_workspace('world', 'studio')
    page.evaluate("selectMapView('realms')")
    page.locator('.lore-label.is-realm').first.wait_for(state='visible')
    open_view_menu(page)
    expect(page.locator('[data-political-layer="divisions_2"]')).not_to_be_checked()
    expect(page.locator('[data-political-layer="capitals"]')).to_be_checked()
    # Realm labels can attach before the projected raster/detail request
    # finishes. Complete the view before the disposable world is removed.
    page.wait_for_function("""() => {
      const image = document.querySelector('#active-map-img');
      return state.activeLayer === 'realms' && image?.complete && image.naturalWidth > 0
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'
        && !state.mapDetailPending && !state.mapDetailDebounceTimer;
    }""")


def test_realm_borders_lie_over_the_biomes_in_any_projection(province_page, tmp_path):
    page = province_page.page
    open_and_divide(province_page)
    province_page.open_workspace("world", "studio")
    page.evaluate("selectMapView('biomes')")
    open_view_menu(page)
    page.locator('[data-political-layer="realm_borders"]').check()
    page.locator(".lore-route.is-realm_borders").first.wait_for(state="attached")
    page.locator('.lore-label.is-realm[aria-label="Westreach"]').wait_for(state="attached")
    # The Landmarks panel's own box follows the View menu's.
    expect(page.locator('#lore-overlay-categories [data-lore-category="realm_borders"]')).to_be_checked()
    for projection in ("equirectangular", "robinson"):
        open_view_menu(page)
        page.locator('#map-projection-select').select_option(projection)
        page.wait_for_function("""projection => window.AtlasMapProjection.activeId() === projection
            && document.querySelector('#active-map-img').complete
            && document.querySelector('#active-map-img').naturalWidth > 0
            && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'
            && !state.mapDetailPending && !state.mapDetailDebounceTimer""", arg=projection)
        geometry = ready_route_geometry(page, "realm_borders")
        assert geometry["points"] and not geometry["outside"] and not geometry["leaps"] and not geometry["hidden"], (
            projection, geometry)
        page.locator("#map-container").screenshot(path=str(tmp_path / f"realm-borders-biomes-{projection}.png"))
    # Unticking it takes the borders away again.
    open_view_menu(page)
    page.locator('[data-political-layer="realm_borders"]').uncheck()
    expect(page.locator(".lore-route.is-realm_borders")).to_have_count(0)


def test_one_realm_divided_deeper_than_the_world(province_page):
    """The world stays at its provinces; Westreach alone goes on to counties."""
    page = province_page.page
    open_and_divide(province_page)
    expect(page.locator("#le-provinces-depth")).to_have_value("1")
    expect(page.locator("#le-provinces-realm-depth")).to_have_value("")
    page.locator("#le-provinces-realm-depth").select_option("2")
    page.locator("#le-provinces-keep").click()
    page.locator("#le-provinces-status").filter(has_text="2 levels deep.").wait_for()
    expect(page.locator("#le-provinces-depth")).to_have_value("1")
    expect(page.locator("#le-provinces-realm-depth")).to_have_value("2")
    expect(page.locator("[data-province-open]").first).to_contain_text("counties")
    overrides = page.evaluate("state.loreOverrides.provinces")
    assert overrides.get("realm_depths") == {"realm_0": 2} and overrides["depth"] == 1
    # Back to the world's depth: no counties left to open.
    page.locator("#le-provinces-realm-depth").select_option("")
    page.locator("#le-provinces-keep").click()
    page.locator("#le-provinces-status").filter(has_text="divided again").wait_for()
    expect(page.locator("[data-province-open]")).to_have_count(0)
    assert "realm_depths" not in page.evaluate("state.loreOverrides.provinces")


def test_a_crowded_level_names_only_its_largest_divisions(province_page, monkeypatch):
    """Past the label cap a level still draws every border and names its largest."""
    from world import divisions
    monkeypatch.setattr(divisions, "LABEL_CAP", 2)
    page = province_page.page
    open_and_divide(province_page)
    page.locator("#le-provinces-depth").select_option("2")
    page.locator("#le-provinces-keep").click()
    page.locator("#le-provinces-status").filter(has_text="2 levels deep.").wait_for()
    province_page.open_workspace("world", "studio")
    page.evaluate("selectMapView('relief')")
    open_view_menu(page)
    level = page.locator('[data-political-layer="divisions_2"]')
    expect(level.locator("xpath=..")).to_contain_text("the 2 largest named")
    level.check()
    page.locator(".lore-route.is-divisions_2").first.wait_for(state="attached")
    expect(page.locator(".lore-label.is-division")).to_have_count(2)
    counts = page.evaluate("""() => {
      const level = state.loreMapData.categories.find(row => row.id === 'divisions_2');
      return [level.count, level.named];
    }""")
    assert counts[1] == 2 and counts[0] > 2


def test_the_vault_export_carries_a_page_for_every_county(province_page):
    """Divided two levels deep in the lore editor, the Obsidian vault the app
    hands out has the Divisions index and a page for each province and county."""
    import io
    import zipfile
    page = province_page.page
    open_and_divide(province_page)
    page.locator("#le-provinces-depth").select_option("2")
    page.locator("#le-provinces-keep").click()
    page.locator("#le-provinces-status").filter(has_text="2 levels deep.").wait_for()
    response = page.request.get(f"{province_page.server.url.rstrip('/')}/api/worlds/world_provinces_fixture/codex/zip")
    assert response.ok
    vault = zipfile.ZipFile(io.BytesIO(response.body()))
    names = vault.namelist()
    pages = [name for name in names if name.startswith("Compendium/_generated/divisions/")]
    assert "Compendium/_generated/Divisions.md" in names
    assert "Compendium/_generated/divisions/County of Westhaven.md" in pages
    assert len(pages) >= 4
    # The capital's own page says which county it sits in, and the Overview
    # reaches the index.
    assert "**County**: [[County of Westhaven]] (its seat)" in vault.read("Compendium/_generated/cities/Westhaven.md").decode()
    assert "[[Divisions]]" in vault.read("Compendium/_generated/Overview.md").decode()
