"""A disc world, from Create to its home map (docs/design/disc-worlds.md).

Create › A disc world: 2,000 km across at Standard detail, with the words "a
flat disc world with an icy rim". The words choose the sun over the hub (an
icy rim is far from it). Make the disc builds its hidden globe and shows the
one disc on it; Build makes it the world's home map. The disc opens as the
world: no "Show the planet", no projections but its own plane, Esc stays on
it; its grid is rings in km round the hub and spokes; a click reads how far
from the hub a place is; the World tools read the disc itself (the Coast Lab's
depth view, Deposits on its map, the Climate panel's rings, the Advisor's
question); the Library card says it is a disc world.
"""
import json
import os
import shutil

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from tests.e2e.map_shell import choose_view, press, GRID

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e

#: Where the journey's pictures go when asked for (the lead's review).
SHOTS = os.environ.get("CARTOVOX_DISC_SHOTS")


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, f"{name}.png"))


def _stage_ready(page, view=None):
    page.wait_for_function("""view => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false' && (!view || stage.dataset.view === view);
    }""", arg=view, timeout=90_000)


def _tools_read_the_disc(atlas_page):
    """The World tools read and draw the disc itself, never its hidden globe
    (docs/design/disc-worlds.md §2, round three)."""
    page = atlas_page.page
    for name in ("btn-director-audit", "btn-erosion-lab", "btn-coast-lab", "btn-climate-lab",
                 "btn-lore-overlay", "btn-deposits"):
        assert page.locator(f"#{name}").get_attribute("aria-disabled") != "true", name
    # The Coast Lab's depth view is a square of the disc's own plane.
    atlas_page.open_world_tool("#btn-coast-lab")
    page.wait_for_function("""() => {
      const image = document.getElementById('coast-lab-depth');
      return image && image.complete && image.naturalWidth > 0 && image.src.includes('span_km=');
    }""", timeout=60_000)
    width, height = page.evaluate("""() => {
      const image = document.getElementById('coast-lab-depth');
      return [image.naturalWidth, image.naturalHeight];
    }""")
    assert width == height, (width, height)
    _shot(page, "03c-disc-coast-lab")
    page.locator("#btn-close-coast-lab").click()
    # Deposits are pinned on the disc itself (Tools › Inspect since the UI audit).
    atlas_page.open_world_tool("#btn-deposits")
    page.locator("#deposits-summary").filter(has_text="deposit").wait_for(timeout=60_000)
    if "Showing 0 " not in page.locator("#deposits-summary").inner_text() \
            and "holds no deposit" not in page.locator("#deposits-summary").inner_text():
        page.wait_for_function("""() => Number(document.getElementById('continent-stage')
          .dataset.toolPoints || 0) > 0""")
    _shot(page, "03d-disc-deposits")
    page.locator("#btn-close-deposits").click()
    # The Climate panel moves the disc's rings; under a sun over the hub only
    # its warm band, since that sun always warms the hub.
    atlas_page.open_world_tool("#btn-climate-lab")
    page.locator("#climate-adjust-disc").wait_for(state="visible")
    assert page.locator("#climate-adjust-disc-warm").get_attribute("aria-disabled") == "true"
    page.locator("#climate-adjust-disc-band").select_option("narrow")
    assert page.locator("#btn-climate-adjust-apply").is_enabled()
    page.locator("#btn-climate-adjust-reset").click()
    page.locator("#btn-close-climate-lab").click()
    # The Advisor asks of the disc's rings, not of its latitudes.
    atlas_page.open_world_tool("#btn-planet-advisor")
    page.locator('#planet-advisor-body [data-tip*="distance from the hub"]').first.wait_for(
        state="attached", timeout=30_000)
    page.locator("#btn-close-planet-advisor").click()


def _tools_and_status_line_fit_the_disc(page):
    """A disc puts the globe's closer maps away: their lines and their
    heading go with them. The status line reads in the readout stack at the
    bottom left, clear of the key, the scale and the dock, not over the
    middle of the map."""
    page.locator("#map-tools-menu > summary").click()
    sections = page.evaluate("""() => [...document.querySelectorAll('#map-tools-menu .world-tool-section')]
      .map(section => ({
        title: section.querySelector('.world-tool-group').textContent.trim(),
        shown: section.checkVisibility(),
        tiles: [...section.querySelectorAll('.world-task-action')].filter(tile => tile.checkVisibility()).length,
        orphans: [...section.querySelectorAll('.world-task-note')].filter(note =>
          note.checkVisibility() && !note.previousElementSibling.checkVisibility()).length,
      }))""")
    for row in sections:
        assert row["orphans"] == 0 and row["shown"] == bool(row["tiles"]), row
    assert not next(row for row in sections if row["title"] == "Closer maps")["shown"], sections
    _shot(page, "03a-disc-tools")
    page.locator("#map-tools-menu > summary").click()
    page.locator("#continent-note").filter(has_text="cells").wait_for(state="visible")
    assert page.locator("#map-dock-readout > #continent-note").count() == 1
    boxes = page.evaluate("""() => Object.fromEntries(['continent-note', 'map-layer-legend',
        'world-readout-line', 'map-dock'].map(id => {
      const node = document.getElementById(id);
      const box = node?.checkVisibility() ? node.getBoundingClientRect() : null;
      return [id, box && [box.left, box.top, box.right, box.bottom]];
    }))""")
    note = boxes.pop("continent-note")
    assert note[0] < page.viewport_size["width"] / 3, note
    for name, box in boxes.items():
        if box:
            apart = note[2] <= box[0] or note[0] >= box[2] or note[3] <= box[1] or note[1] >= box[3]
            assert apart, (name, note, box)


@pytest.mark.viewports('desktop', reason='a real disc build is the point; one viewport is enough')
def test_a_disc_world_is_described_built_and_opened_as_the_world(atlas_page, monkeypatch):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page, monkeypatch)
    finally:
        # The disc's globe and its region are this journey's own.
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _journey(atlas_page, monkeypatch):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.locator("#create-start-question").filter(
        has_text="How do you want to begin?").wait_for(state="visible")
    # A disc opens on its own sheet: no purpose is asked (d1505f1db).
    page.get_by_role("button", name="A disc world").first.click()

    # Describe: the region's sheet in its disc shape.
    sheet = page.locator("#create-region")
    sheet.wait_for(state="visible")
    assert sheet.get_attribute("data-region-shape") == "disc"
    assert page.locator("#create-workspace").is_hidden()
    assert page.locator("#region-latitude").is_hidden() and page.locator("#region-coast").is_hidden()
    assert page.locator("#region-size-50mi").is_hidden()
    page.locator('#disc-size-options input[value="2000km"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    assert page.locator("#disc-sun-rim").is_checked()
    # Under a sun circling over the rim the warmest ring is placed, and the
    # sheet says what the disc's climate becomes.
    assert page.locator("#disc-warm").is_visible()
    page.locator("#disc-warm").select_option("middle")
    page.locator("#disc-climate-note").filter(has_text="a warm ring halfway").wait_for()
    page.locator("#disc-warm").select_option("rim")
    # The words choose the disc's settings: an icy rim is far from the sun.
    page.locator("#region-words summary").click()
    page.locator("#region-brief").fill("a flat disc world with an icy rim")
    page.locator("#region-reading").filter(has_text="The sun stands over the hub").wait_for(state="visible")
    page.wait_for_function("() => document.getElementById('disc-sun-hub').checked")
    # A sun standing over the hub always warms the hub.
    page.locator("#disc-warm-field").wait_for(state="hidden")
    standard = page.locator('#region-level-options [data-level="standard"]')
    standard.locator(".region-level-estimate").filter(has_text="on disk").wait_for()
    assert "globe" in page.locator("#region-host-note").inner_text()
    _shot(page, "01-describe")

    # Use a repeatable globe for the reference while exercising the real
    # host build and all of the disc's own rendering and inspection paths.
    def pin_host(route):
        body = route.request.post_data_json
        route.continue_(post_data=json.dumps({**body, "seed": 760038990}))

    page.route("**/api/region-world/host", pin_host, times=1)
    # The disc: its globe is built, then the one disc on it.
    page.locator("#btn-region-find").click()
    card = page.locator("#region-candidates .region-candidate")
    card.first.wait_for(state="visible", timeout=400_000)
    assert card.count() == 1
    said = card.first.inner_text()
    assert "at the hub" in said and "at the rim" in said, said
    page.wait_for_function("""() => [...document.querySelectorAll('#region-candidates img')]
      .every(img => img.complete && img.naturalWidth > 0)""")
    assert page.locator("#btn-disc-another").is_visible()
    _shot(page, "02-your-disc")

    card.first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    assert "A disc 2,000 km across" in page.locator("#region-build-facts").inner_text()
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true", timeout=600_000)
    _stage_ready(page)

    # The disc is the world: its globe is never offered.
    disc = page.evaluate("() => AtlasContinentMaps.instance.current().disc")
    assert disc["sun"] == "hub" and disc["diameter_km"] == 2000
    assert page.locator("#continent-scope-world").is_hidden()
    assert page.locator("#continent-projection-select").is_hidden()
    _tools_and_status_line_fit_the_disc(page)
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    assert page.evaluate("() => AtlasContinentMaps.instance.isOpen()")
    choose_view(page, "natural_colour")
    _stage_ready(page, "natural_colour")
    # Under a loaded machine the open can outlast its notice delay, and a
    # held "Still opening …" notice would sit over the stage in the picture.
    page.wait_for_function("""() => ![...document.querySelectorAll('#interaction-notices > *')]
      .some(note => note.checkVisibility() && /Still opening/.test(note.textContent))""",
                           timeout=60_000)
    _shot(page, "03-disc-natural")
    compare_feature(atlas_page, "world-disc-natural", locator=page.locator("#continent-stage"))

    # Day and night is drawn on the disc: under a sun over the hub it is
    # always day, and the explorer says so beside the disc's own picture.
    atlas_page.open_world_tool("#btn-day-night")
    page.locator("#sky-stage.is-disc").wait_for(state="visible")
    page.locator("#sky-disc-note").filter(has_text="always day").wait_for(state="visible")
    assert page.locator("#sky-position").is_hidden()
    # Under a sun standing over the hub the date names no season.
    date = page.locator("#sky-day-label").inner_text()
    assert date and "Northern" not in date and "hub" not in date, date
    _shot(page, "03b-disc-day-night")
    page.locator("#sky-observatory .sky-close").click()
    _tools_read_the_disc(atlas_page)

    # Its grid: rings round the hub in km, and spokes.
    press(page, GRID)
    page.wait_for_function("""() => Number(document.getElementById('continent-stage')
      .dataset.gridLines || 0) > 12""")
    options = page.locator("#continent-grid-size option").all_inner_texts()
    assert options and all(text.endswith(" km") for text in options), options
    _shot(page, "04-disc-grid")

    # A reading says how far from the hub a place is.
    box = page.locator("#continent-canvas").bounding_box()
    for fx, fy in ((0.5, 0.5), (0.45, 0.6), (0.6, 0.4), (0.35, 0.35), (0.65, 0.65)):
        page.mouse.dblclick(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        try:
            page.wait_for_function(
                "() => document.getElementById('cell-inspector-body')?.dataset.continentCell",
                timeout=8_000)
            break
        except PlaywrightTimeout:
            page.keyboard.press("Escape")
    else:
        raise AssertionError("No click on the disc read a fine cell")
    reading = page.locator("#cell-inspector-body").inner_text()
    assert "km from the hub, bearing" in reading, reading
    assert "°N" not in reading and "°S" not in reading, reading

    # The Library card says it is a disc world.
    world_id = page.evaluate("() => state.activeWorldId")
    atlas_page.open_workspace("home", "archive")
    # Grid cards show only the map, title and save time since the Library
    # redesign (1d0ddfe0f); the list view keeps each world's details.
    page.locator('[data-library-layout=list]').click()
    page.locator('#archive-grid.is-list').wait_for()
    library_card = page.locator(".world-card").filter(
        has=page.locator(f'[data-world-id="{world_id}"]')).first
    library_card.locator(".card-region").filter(has_text="Disc world · 2,000 km across").wait_for(state="attached")
    page.locator('[data-library-layout=cards]').click()

    # Even the smallest display-cache budget must leave the saved disc ready
    # when the Library next starts. Watch the actual job requests on each open.
    from world import storage
    policy = {**storage.read_policy(str(atlas_page.server.data_root)),
              "cache_max_bytes": storage.MIN_CACHE_MAX_BYTES}
    monkeypatch.setattr(storage, "read_policy", lambda *args, **kwargs: policy)
    starts = []
    page.on("request", lambda req: starts.append(req.url)
            if req.method == "POST" and "/region-maps/" in req.url and req.url.endswith("/generate")
            else None)
    for _ in range(2):
        monkeypatch.setattr(storage, "_LAST_RETENTION_RUN", 0)
        atlas_page.reload(wait_for_settled=False)
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
        page.locator("#tab-studio.active").wait_for(state="visible")
        _stage_ready(page)
        assert page.evaluate("() => AtlasContinentMaps.instance.current()?.home === true")
        assert not starts


@pytest.mark.viewports('desktop', reason='the Disc detail estimates use the same Create controls at every viewport')
def test_disc_estimates_explain_tile_memory_and_procedural_detail(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    page.get_by_role('button', name='A disc world').first.click()
    page.locator('#disc-size-options input[value="3000km"]').check(force=True)
    page.get_by_text('Peak memory depends on how many tiles are built together.', exact=False).wait_for(state='visible')
    estimates = page.locator('#region-level-options .region-level-estimate')
    for level in estimates.all():
        level.filter(has_text='memory').wait_for(state='visible')
