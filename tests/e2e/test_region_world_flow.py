"""A region world, from Create to its home map and its Library card
(docs/region-worlds.md, R2).

Create › A region: 50 × 50 miles at Standard detail, made from the sheet's
menus alone (cold, coastal, fjords, a kingdom), with no words typed.
Find places builds the host planet (a Sketch world) and shows the places on
it that fit, each a preview cut from the planet. Building the first one makes
it the world's home map: the world opens on the region in the continent
viewer, "Planet" in its scope switch, a click reads a fine cell, and the
Library card says "Region · 50 × 50 mi" with the region's own picture.
"""
import shutil

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeout, expect
from tests.e2e.map_shell import choose_view
from tests.e2e.browser_helpers import wait_for_answer

pytestmark = pytest.mark.e2e

#: The menus the region is made from, and nothing typed.
CHOICES = {"region-climate": "cold", "region-coast": "coastal", "region-water": "fjords",
           "region-polity": "kingdom"}


def _nothing_clipped(page, selector):
    """No text cut off in the controls and labels under ``selector``."""
    clipped = page.evaluate("""selector => [...document.querySelectorAll(
        `${selector} button, ${selector} label, ${selector} dd, ${selector} strong`)]
      .filter(node => node.offsetParent && getComputedStyle(node).display !== 'inline'
        && (node.scrollWidth > node.clientWidth + 1
        || node.scrollHeight > node.clientHeight + 1))
      .map(node => node.textContent.trim())""", selector)
    assert clipped == []


@pytest.mark.viewports('desktop', reason='two real builds are the point; one viewport is enough')
def test_a_region_is_described_chosen_built_and_opened_as_the_home_map(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page)
    finally:
        # The host planet and its region are this journey's own: delete them.
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


@pytest.mark.viewports("desktop", reason="checks the owner’s form and no world needs building")
def test_region_brief_fills_menus_and_states_unread_words_in_display_units(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="A region as its own world").click()
    label = page.locator('[data-region-preset-mi="300"]')
    continent = page.locator('#region-continent-size')
    expect(label).to_have_text("483 × 483 km")
    expect(continent).to_have_text("About 3,000 km across")
    page.evaluate("document.documentElement.setAttribute('data-unit-system', 'imperial')")
    expect(label).to_have_text("300 × 300 mi")
    expect(continent).to_have_text("About 1,864 mi across")
    page.evaluate("document.documentElement.setAttribute('data-unit-system', 'metric')")
    expect(label).to_have_text("483 × 483 km")
    # One sentence groups its figures one way.
    page.locator('input[name="region-size"][value="continent"]').check(force=True)
    expect(page.locator("figcaption", has_text="Scale bar")).to_have_text("3,000 × 3,000 km · Scale bar 1,500 km")

    page.locator("#region-words summary").click()
    page.locator("#region-brief").fill(
        "A cold coastal kingdom of fjords and pine forest, with one big river delta in the south")
    for control, value in CHOICES.items():
        expect(page.locator(f"#{control}")).to_have_value(value)
    unread = page.locator("#region-unread")
    expect(unread).to_contain_text("pine forest")
    expect(unread).to_contain_text("river delta")
    expect(unread).to_contain_text("south")

    page.locator("#region-water").select_option("delta")
    expect(unread).to_contain_text("fjords")
    expect(unread).not_to_contain_text("river delta")
    expect(page.locator("#region-water")).to_have_value("delta")


def _edges(body, pixels):
    """Pixel standard deviation and edge energy (mean squared gradient) of a
    picture's luminance at ``pixels`` across."""
    import io

    import numpy as np
    from PIL import Image
    image = Image.open(io.BytesIO(body)).convert("L").resize((pixels, pixels), Image.BICUBIC)
    lum = np.asarray(image, dtype=float)
    gy, gx = np.gradient(lum)
    return float(lum.std()), float((gx ** 2 + gy ** 2).mean())


def _preview_detail(host_dir, created, page):
    import base64

    import numpy as np

    from world import region_worlds as rw
    fields = rw.read_host(str(host_dir))
    size = created["candidates"]["size"]
    sources = page.evaluate("() => [...document.querySelectorAll('#region-candidates img')].map(i => i.src)")
    new, old = [], []
    for row, src in zip(created["candidates"]["candidates"], sources):
        new.append(_edges(base64.b64decode(src.split(",", 1)[1]), rw.PREVIEW_PIXELS))
        old.append(_edges(rw.preview_png(fields, row["lat"], row["lon"], size["width_km"],
                                         size["height_km"], pixels=176), rw.PREVIEW_PIXELS))
    new, old = np.mean(new, axis=0), np.mean(old, axis=0)
    print(f"[previews] std {old[0]:.1f} -> {new[0]:.1f}; edge energy {old[1]:.1f} -> {new[1]:.1f}")
    assert new[1] > 2.0 * old[1], (old, new)


def _one_new_region_card(atlas_page, worlds_before, world_id):
    """The Library shows exactly one card more than before, the region
    world's, whose picture is its region drawn at the card's size."""
    page = atlas_page.page
    page.wait_for_function("""ids => {
      const shown = [...document.querySelectorAll('.world-card [data-world-id]')]
        .map(node => node.dataset.worldId);
      return new Set(shown).size >= ids.length;
    }""", arg=sorted(worlds_before) + [world_id])
    shown = set(page.evaluate("""() => [...document.querySelectorAll('.world-card [data-world-id]')]
      .map(node => node.dataset.worldId)"""))
    assert shown - set(worlds_before) == {world_id}, shown
    image = page.locator(".world-card").filter(
        has=page.locator(f'[data-world-id="{world_id}"]')).first.locator("img").first
    page.wait_for_function("img => img.complete && img.naturalWidth > 0", arg=image.element_handle())
    # Fetched at the size the card is shown at, no smaller than it is drawn.
    assert image.get_attribute("src").startswith(f"/api/worlds/{world_id}/card-picture?size=")
    natural, height, drawn = image.evaluate(
        "img => [img.naturalWidth, img.naturalHeight, img.clientWidth * devicePixelRatio]")
    assert natural == 2 * height and natural in (360, 720) and natural >= drawn, (natural, height, drawn)


def _cancel_the_planet_and_describe_again(atlas_page):
    page = atlas_page.page
    worlds = atlas_page.server.data_root / "worlds"
    page.locator("#btn-region-find").click()
    cancel = page.locator("#btn-region-host-cancel")
    cancel.wait_for(state="visible")
    host_id = page.evaluate("() => AtlasRegionCreate.instance.state().building.worldId")
    # Cancelled once its folder is being written, so there is a folder to delete.
    wait_for_answer(page, """id => fetch(`/api/generate/status?world_id=${encodeURIComponent(id)}&since=999999`)
      .then(r => r.json()).then(job => job.status === 'running' && Number(job.progress) > 0)""", host_id, timeout=120)
    _nothing_clipped(page, "#region-host-progress")
    cancel.click()
    page.locator('[data-region-stage="describe"]').wait_for(state="visible", timeout=120_000)
    page.locator("#region-describe-status").filter(
        has_text="The planet was cancelled.").wait_for(state="visible")
    for select, value in CHOICES.items():
        assert page.locator(f"#{select}").input_value() == value
    assert page.evaluate("() => AtlasRegionCreate.instance.state().host") is None
    assert not (worlds / host_id).exists()
    trash = page.request.get(f"{atlas_page.server.url}/api/trash").json()
    assert trash["entries"] == [], trash
    assert not (worlds / ".trash").exists() or not any((worlds / ".trash").iterdir())


def _journey(atlas_page):
    page = atlas_page.page
    worlds_before = {world["id"] for world in
                     page.request.get(f"{atlas_page.server.url}/api/worlds").json()["worlds"]}
    atlas_page.open_workspace("create", "explorer")
    page.locator("#create-start-question").filter(
        has_text="How do you want to begin?").wait_for(state="visible")
    # A region opens on its own sheet: no purpose is asked (d1505f1db).
    page.get_by_role("button", name="A region as its own world").click()

    # Describe: the sheet replaces the seed search; the size and detail are
    # chosen, each level says what it costs on this machine.
    sheet = page.locator("#create-region")
    sheet.wait_for(state="visible")
    assert page.locator("#create-workspace").is_hidden()
    page.locator('#region-size-options input[value="50mi"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    # What it is like, from the menus alone: every one starts on Any, the
    # words stay folded away and empty.
    for select in CHOICES:
        assert page.locator(f"#{select}").input_value() == "any"
    for select, value in CHOICES.items():
        page.locator(f"#{select}").select_option(value)
    assert page.locator("#region-words").get_attribute("open") is None
    assert page.locator("#region-brief").input_value() == ""
    page.locator("#region-reading").filter(has_text="Climate: Cold").wait_for(state="visible")
    reading = page.locator("#region-reading").inner_text()
    assert "Coast: Coastal" in reading and "Water: Fjords" in reading, reading
    # Remembered for the next visit, as the rest of Create is.
    kept = page.evaluate("() => JSON.parse(localStorage.getItem('cartovox.regionChoices.v1'))")
    assert kept["choices"]["climate"] == "cold" and kept["choices"]["polity"] == "kingdom"
    standard = page.locator('#region-level-options [data-level="standard"]')
    standard.locator(".region-level-estimate").filter(has_text="on disk").wait_for()
    assert "40 m cells" in standard.inner_text()
    assert page.locator('#region-level-options [data-level="ultra"]').inner_text().count("5.0 m")
    _nothing_clipped(page, "#create-region")

    # The planet's build can be cancelled from the sheet: its half-built
    # folder is deleted, not put in the Trash, and the sheet is back on
    # Describe with the choices as they were.
    _cancel_the_planet_and_describe_again(atlas_page)

    # Choose a place: the host planet is built, then the places that fit.
    page.locator("#btn-region-find").click()
    cards = page.locator("#region-candidates .region-candidate")
    cards.first.wait_for(state="visible", timeout=400_000)
    assert 6 <= cards.count() <= 12
    page.wait_for_function("""() => [...document.querySelectorAll('#region-candidates img')]
      .every(img => img.complete && img.naturalWidth > 0)""")
    first = cards.first
    # The checks list the chosen options.
    said = first.inner_text()
    assert "Meets" in said and "Climate: Cold" in said and "Coast: Coastal" in said, said
    assert "% match" not in page.locator("#region-candidates").inner_text()
    _nothing_clipped(page, "#region-candidates")

    # The planet searched is part of the region world to come, not a world
    # of its own: the Library does not list it.
    created = page.evaluate("() => AtlasRegionCreate.instance.state()")
    host_id = created["host"]["worldId"]
    listed = page.request.get(f"{atlas_page.server.url}/api/worlds").json()["worlds"]
    assert host_id not in {world["id"] for world in listed}
    # The previews are drawn at the card's pixels from the ground refined in
    # the window, not cut from the planet's cells: report their detail
    # against the old cut at the same places.
    _preview_detail(atlas_page.server.data_root / "worlds" / host_id, created, page)

    # Build the first: the world opens on its region.
    first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    assert "80 × 80 km" in page.locator("#region-build-facts").inner_text()
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true", timeout=400_000)
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)
    assert page.locator("#continent-scope-world").inner_text() == "Show the planet"
    _nothing_clipped(page, "#continent-scope")

    # The distance scale measures the region's own frame: a 50-mile region
    # fitted to the screen reads a few km, not the planet's thousands.
    page.wait_for_function("""() => {
      const scale = document.getElementById('map-distance-scale');
      return scale && !scale.hidden && Number(scale.dataset.km) > 0;
    }""")
    scale = page.locator("#map-distance-scale")
    fitted = float(scale.get_attribute("data-km"))
    assert 0.5 <= fitted <= 50, fitted
    assert scale.locator(".map-distance-label").inner_text().endswith((" km", " m", " mi", " ft"))
    page.evaluate("() => AtlasContinentMaps.instance.zoomBy(8)")
    page.wait_for_function("""fitted => Number(document.getElementById('map-distance-scale')
      .dataset.km) < fitted / 2""", arg=fitted)

    # The region's surface and life (R3): natural colour from the bar.
    choose_view(page, "natural_colour")
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && stage.dataset.view === 'natural_colour'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)

    # A click reads the fine cell, what of it is simulated, its biome and
    # soil on land, and its world cell.
    # The realm's name stands across the middle and a name opens its card,
    # so the ground is clicked where no name stands.
    box = page.locator("#continent-canvas").bounding_box()
    for fx, fy in ((0.5, 0.5), (0.3, 0.7), (0.7, 0.3), (0.2, 0.2), (0.8, 0.8)):
        page.mouse.dblclick(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        try:
            page.wait_for_function(
                "() => document.getElementById('cell-inspector-body')?.dataset.continentCell",
                timeout=8_000)
            break
        except PlaywrightTimeout:
            page.keyboard.press("Escape")
    else:
        raise AssertionError("No click on the region read a fine cell")
    reading = page.locator("#cell-inspector-body").inner_text()
    assert "region map" in reading and "Height" in reading and "Detail" in reading
    assert "world cell it lies in" in reading.lower()
    if "Land" in reading.split("Height")[0]:
        assert "Soil" in reading

    # Planet shows the host world; the chip goes back to the region.
    page.locator("#continent-scope-world").click()
    page.wait_for_function("() => !AtlasContinentMaps.instance.isOpen()")
    home = page.locator("#region-home-chip")
    assert home.evaluate("b => Boolean(b.dataset.tip || b.title)")
    home.click()
    page.wait_for_function("() => AtlasContinentMaps.instance.current()?.home === true")

    # World overview describes the region, not its hidden host planet: its
    # area, detail, places, realm, waters and year; no continents, no
    # planet's Sketch note, no offer to rebuild the planet finer.
    dashboard = atlas_page.open_world_panel()
    dashboard.locator(".dashboard-region-facts").wait_for()
    said = dashboard.inner_text().lower()
    for term in ("area", "detail", "settlements", "rivers and lakes", "climate"):
        assert term in said, term
    assert "40 m cells" in said and "town" in said
    assert "continent" not in said and "coarse by design" not in said, said
    assert "rebuild at full simulation resolution" not in said, said
    assert page.locator("#world-realms").count() == 0
    assert "sketch" not in said and "441 settlements" not in said, said
    _nothing_clipped(page, "#world-dashboard .dashboard-region-facts")

    # The Library card says it is a region and what it holds: the compact card
    # keeps the lines folded, and they come first in its Details.
    world_id = page.evaluate("() => state.activeWorldId")
    atlas_page.open_workspace("home", "archive")
    card = page.locator(".world-card").filter(
        has=page.locator(f'[data-world-id="{world_id}"]')).first
    card.locator(".card-region").filter(has_text="Region · 50 × 50 mi").wait_for(state="attached")
    # Exactly one new card, the region's, with a sharp picture; no card for
    # the planet it was searched on.
    _one_new_region_card(atlas_page, worlds_before, world_id)
    details = card.locator(".card-details").first.inner_text().lower()
    assert "standard · 40 m cells" in details and "village" in details
    assert "continent" not in details and "m km²" not in details
    # So do its World details, where the Library keeps a world's figures.
    page.locator('#library-continue [data-world-details]').click()
    drawer = page.locator("#library-details")
    drawer.locator(".library-continue-figures").wait_for()
    figures = drawer.locator(".library-continue-figures").inner_text().lower()
    assert "settlements" in figures and "climate" in figures and "continents" not in figures
    assert "sketch" not in drawer.inner_text().lower()
    assert "sketch" not in page.locator("#library-continue").inner_text().lower()
    assert "sketch" not in card.inner_text().lower()
    _nothing_clipped(page, "#library-continue")


@pytest.mark.viewports('desktop', reason='a real region build is the point; one viewport is enough')
@pytest.mark.merge_on_demand
def test_contradicting_choices_are_noted_and_a_wild_region_has_no_towns(atlas_page):
    """Two choices that contradict each other say, as they are picked, which
    wins and why, and Find places still works. A region chosen None/wild
    opens as a wild land: Travel says it has no towns and runs between its
    hamlets, and its overview says it is wild land under no realm."""
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _wild_journey(atlas_page)
    finally:
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _wild_journey(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="A region as its own world").click()
    page.locator("#create-region").wait_for(state="visible")
    page.locator('#region-size-options input[value="50mi"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    notes = page.locator("#region-conflicts")
    assert notes.is_hidden()
    # Fjords with Inland: the note says which wins and why, as it is picked.
    page.locator("#region-water").select_option("fjords")
    page.locator("#region-coast").select_option("inland")
    notes.filter(has_text="Water: Fjords needs a coast, so Coast: Inland is read as Coastal.") \
        .wait_for(state="visible")
    # Arid with Wet, and a Polar climate in a Tropical band, each noted too.
    page.locator("#region-climate").select_option("arid")
    page.locator("#region-wetness").select_option("wet")
    notes.filter(has_text="Wetness: Wet sets the rain, so Climate: Arid does not.").wait_for()
    page.locator("#region-climate").select_option("polar")
    page.locator("#region-latitude").select_option("tropical")
    notes.filter(has_text="so Climate: Polar does not.").wait_for()
    assert notes.locator("li").count() == 2, notes.inner_text()
    # Choices that agree say nothing.
    for select in ("#region-climate", "#region-wetness", "#region-latitude"):
        page.locator(select).select_option("any" if select != "#region-latitude" else "auto")
    page.locator("#region-coast").select_option("coastal")
    notes.wait_for(state="hidden")
    page.locator("#region-polity").select_option("wild")

    page.locator("#btn-region-find").click()
    cards = page.locator("#region-candidates .region-candidate")
    cards.first.wait_for(state="visible", timeout=400_000)
    cards.first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => window.AtlasContinentMaps?.instance?.current()?.home === true", timeout=400_000)

    # The overview says it is wild land under no realm.
    dashboard = atlas_page.open_world_panel()
    dashboard.locator(".dashboard-region-facts").wait_for()
    said = dashboard.locator(".dashboard-region-facts").inner_text()
    assert "Wild land, no towns" in said and "None: no realm rules wild land" in said, said
    assert "town" not in said.replace("no towns", ""), said
    _nothing_clipped(page, "#world-dashboard .dashboard-region-facts")

    # Travel says there are no towns, and From and To are hamlets alone.
    atlas_page.open_tab("travel")
    page.wait_for_function("() => state.travelCatalog?.scope === 'region'", timeout=60_000)
    catalog = page.evaluate("() => state.travelCatalog")
    assert catalog["wild"] is True
    assert {place["class"] for place in catalog["places"]} <= {"hamlet"}, catalog["places"][:3]
    if len(catalog["places"]) > 1:
        # Wait for the first journey to finish before checking the note:
        # the catalogue already supplies the correct wording on its own.
        page.wait_for_function("() => state.travelResult?.scope === 'region'", timeout=60_000)
        route = page.evaluate("() => state.travelResult")
        assert route["start"]["class"] == route["end"]["class"] == "hamlet"
    page.locator("#travel-region-note").filter(has_text="There are no towns in this region").wait_for()
