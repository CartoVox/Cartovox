"""Living History: run a century, scrub it, ask why a border is there, pin a realm and run again."""
import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import _build_saved_fixture, _remove_fixture_tree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import living_history_world  # noqa: E402

pytestmark = pytest.mark.e2e

WORLD_ID = "world_living_history_fixture"


@pytest.fixture
def history_page(atlas_page, tmp_path):
    """The Meridian fixture carrying the Living History test world's ground, realms and towns."""
    from world.biomes import BIOME_INDEX
    from world.manager import rebuild_index
    path = atlas_page.server.data_root / "worlds" / WORLD_ID

    def remove():
        if path.exists():
            _remove_fixture_tree(path)
        rebuild_index()

    remove()
    try:
        _build_saved_fixture(WORLD_ID, "Living History World", "Living History fixture baseline")
        ground = living_history_world.build(tmp_path / "ground")
        with np.load(ground / "world_data.npz") as data:
            fields = dict(data)
        fields["biome_id"] = np.where(fields["land"], BIOME_INDEX["temperate_forest"],
                                      BIOME_INDEX["ocean"]).astype(np.int16)
        np.savez_compressed(path / "world_data.npz", **fields)
        summary = json.loads((path / "world_summary.json").read_text())
        made = json.loads((ground / "world_summary.json").read_text())
        summary["planet"] = {**summary.get("planet", {}), **made["planet"]}
        for key in ("cradles", "secondary_centres", "towns"):
            summary[key] = made[key]
        summary.setdefault("names", {}).update(made["names"])
        (path / "world_summary.json").write_text(json.dumps(summary))
        lore = json.loads((path / "world_lore.json").read_text())
        lore["realms"] = json.loads((ground / "world_lore.json").read_text())["realms"]
        (path / "world_lore.json").write_text(json.dumps(lore))
        # The realms sheet is drawn from the saved fields, which are now the
        # history ground's rather than the fixture's; keep a drawn one.
        shutil.copyfile(path / "styles" / "style_modern.png", path / "styles" / "style_realms.png")
        atlas_page.reload()
        yield atlas_page
    finally:
        remove()


def _open_chronicle(history_page, *, has_run=False):
    page = history_page.page
    page.get_by_role("button", name="Open Living History World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Living History World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    # The world has finished opening (it lands on its map) before the Chronicle is asked for.
    page.locator("#world-dashboard .eyebrow[data-active-revision^='r']").wait_for(state="attached")
    history_page.open_workspace("write", "dossier")
    history_page.open_tab("chronicle")
    # The Chronicle opens on Read; the run is reached from its own entry.
    expect(page.locator("#chronicle-context-read")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#chronicle-history-run")).to_be_hidden()
    history_page.open_chronicle_context("run")
    expect(page.locator("#chronicle-history-summary")).to_contain_text(
        "standing at the end" if has_run else "Nothing has been run")
    expect(page.locator("#chronicle-history-consequences")).to_contain_text(
        "Your own edits stay")
    return page


def _wait_for_the_run(page):
    progress = page.locator("#chronicle-history-progress")
    expect(progress).not_to_have_class("chronicle-history-progress is-running", timeout=60_000)
    expect(page.locator("#chronicle-history-summary")).to_contain_text("standing at the end", timeout=60_000)


def test_saved_growing_evidence_is_visible_in_history_conditions(history_page, tmp_path):
    from world.biomes import BIOME_INDEX
    from world.decision_maps import SEASONS
    world = history_page.server.data_root / 'worlds' / WORLD_ID
    path = world / 'world_data.npz'
    with np.load(path) as data:
        fields = dict(data)
    shape = fields['land'].shape
    for key, value in {'soil_fertility': .8, 'soil_depth_m': 1.5, 'soil_drainage': .65,
                       'soil_rockiness': .1, 'groundwater_storage_mm': 1500.,
                       # Warm enough to farm: the food ceiling reads the polar line.
                       'temp_warmest': 24.}.items():
        fields[key] = np.full(shape, value, np.float32)
    fields['biome_id'] = np.full(shape, BIOME_INDEX['temperate_forest'], np.int16)
    fields['is_river'] = fields['drainage_km2'] > 80000.
    for season in SEASONS:
        fields[f'season_{season}_temperature'] = np.full(shape, 20., np.float32)
        fields[f'season_{season}_precip_raw'] = np.ones(shape, np.float32)
    np.savez_compressed(path, **fields)
    page = _open_chronicle(history_page)
    # Finish loading the initial map before checking what the run requests.
    page.wait_for_function("id => state.historicalMapData?.worldId === id", arg=WORLD_ID)
    image = page.locator('#chronicle-map-image')
    image.evaluate('(image) => image.decode()')
    page.locator('#chronicle-history-span').fill('100')
    realms_requests = []
    run_requested = False

    def record_run_requests(request):
        nonlocal run_requested
        if request.method == 'POST' and request.url.endswith(f'/api/worlds/{WORLD_ID}/history/run'):
            run_requested = True
        if run_requested and f'/api/worlds/{WORLD_ID}/styles/realms?' in request.url:
            realms_requests.append(request.url)

    page.on('request', record_run_requests)
    page.locator('#chronicle-history-run').click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)
    expect(page.locator('#chronicle-map-overlay .history-political')).to_have_count(1)
    image.evaluate('(image) => image.decode()')
    assert '/file/01_relief.png?' in image.get_attribute('src')
    assert run_requested
    assert not realms_requests
    conditions = page.locator('.history-starting-conditions')
    conditions.locator(':scope > summary').click()
    conditions.get_by_text('Ground and capacity', exact=True).click()
    expect(conditions).to_contain_text('Local agrarian food ceiling')
    expect(conditions).to_contain_text('Residents may still use reachable imported food')
    expect(conditions).to_contain_text('foraging, fisheries, livestock, technology')
    expect(conditions).to_contain_text('History adds food beyond the fields. Fisheries: water within 60 km')
    paragraph = conditions.get_by_text('Local agrarian food ceiling is cell area', exact=False)
    paragraph.scroll_into_view_if_needed()
    expect(paragraph).to_be_visible()
    assert conditions.evaluate('el => el.scrollWidth <= el.clientWidth + 2')
    page.screenshot(path=str(tmp_path/'history-growing-evidence.png'))
    conditions.get_by_text('Ground and capacity', exact=True).click()
    conditions.get_by_text('Starting population', exact=True).click()
    expect(conditions).to_contain_text('Desired residents use 80%')
    expect(conditions).to_contain_text('reference residents, including')
    expect(conditions).to_contain_text('not a maximum population or a forecast')
    population_note = conditions.get_by_text('Desired residents use 80%', exact=False)
    population_note.scroll_into_view_if_needed()
    expect(population_note).to_be_visible()
    assert conditions.evaluate('el => el.scrollWidth <= el.clientWidth + 2')
    page.screenshot(path=str(tmp_path/'history-population-evidence.png'))
    conditions.get_by_text('Starting population', exact=True).click()
    conditions.get_by_text('Political reach', exact=True).click()
    reach_note = conditions.get_by_text('Shortest paths through', exact=False)
    reach_note.scroll_into_view_if_needed()
    expect(reach_note).to_be_visible()
    expect(conditions).to_contain_text('foreign or unclaimed corridors do not')
    expect(conditions).to_contain_text('residents can still defend locally')
    assert conditions.evaluate('el => el.scrollWidth <= el.clientWidth + 2')
    page.screenshot(path=str(tmp_path/'history-reach-evidence.png'))
    conditions.get_by_text('Political reach', exact=True).click()
    conditions.get_by_text('Food and granaries', exact=True).click()
    expect(conditions).to_contain_text('local agrarian food ceiling')
    expect(conditions).to_contain_text('Every province starts with a quarter-year food stock once, claimed or not')
    expect(conditions).to_contain_text("go to the parcel's fisheries, herds and wild food")
    expect(conditions.locator('.history-food-ledger')).to_contain_text('Of the harvest: fields')
    run = json.loads((world/'history_run.json').read_text())
    assert run['model']['ground']['food_capacity']['method'] == 'shared_growing_window_ceiling'
    assert run['model']['food']['version'] == 4
    # 9188f256 (biogeographic realms) made the wild food model version 2.
    assert run['model']['ground']['wild_food']['version'] == 2
    assert run['model']['population']['version'] == 1
    assert run['model']['reach']['version'] == 1


def test_a_century_is_run_scrubbed_traced_and_pinned(history_page, tmp_path):
    page = _open_chronicle(history_page)
    page.locator("#chronicle-history-span").fill("100")
    page.locator("#chronicle-history-tempo").select_option("turbulent")
    page.locator("#chronicle-history-run").click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)

    # The Chronicle now reads by year across the run, over the run's own map.
    timeline = page.locator("#chronicle-timeline")
    expect(timeline).to_have_attribute("min", "0")
    expect(timeline).to_have_attribute("max", "99")
    overlay = page.locator("#chronicle-map-overlay")
    expect(overlay.locator(".history-political")).to_have_count(1)
    expect(page.locator(".chronicle-growth-controls")).to_be_hidden()
    expect(page.locator("#chronicle-history-health")).to_contain_text("checks pass")
    conditions = page.locator(".history-starting-conditions")
    conditions.locator(":scope > summary").click()
    expect(conditions).to_contain_text("scenario estimates")
    conditions.get_by_text("Ground and capacity", exact=True).click()
    expect(conditions).to_contain_text("A scenario capacity proxy")
    expect(conditions).to_contain_text("Insufficient saved growing evidence")
    expect(conditions).to_contain_text("seasonal rainfall")
    assert 'resource_development_potential' not in conditions.inner_text()
    conditions.get_by_text("Ground and capacity", exact=True).click()
    conditions.get_by_text("Food and granaries", exact=True).click()
    expect(conditions).to_contain_text("annual food balance")
    expect(conditions).to_contain_text("person-years of food")
    expect(conditions).to_contain_text("Unmet need:")
    ledger = conditions.locator('.history-food-ledger')
    ledger.scroll_into_view_if_needed()
    expect(ledger).to_be_visible()
    assert ledger.evaluate('el => el.scrollWidth <= el.clientWidth + 2')
    page.screenshot(path=str(tmp_path / 'living-history-food-ledger.png'))
    conditions.get_by_text("Food and granaries", exact=True).click()
    conditions.get_by_text("Political starting assumptions", exact=True).click()
    expect(conditions).to_contain_text("Unverified legacy · Rivals")
    assert conditions.evaluate("el => el.scrollWidth <= el.clientWidth + 2")
    conditions.screenshot(path=str(tmp_path / "living-history-starting-conditions.png"))
    conditions.locator(":scope > summary").click()
    world = history_page.server.data_root / "worlds" / WORLD_ID
    run = json.loads((world / "history_run.json").read_text())
    # The fixture road is dated Year 1; read a run event from a year that
    # holds it too, so the author's road and the run share the page.
    told = next(row for row in run["events"] if row["prominence"] >= 2 and row["year"] >= 1)
    timeline.fill(str(told["year"]))
    expect(overlay.locator(".history-political")).to_have_attribute("data-year", str(told["year"]))
    # Reading the year: its events, each saying where it came from, and no
    # editing control in view.
    history_page.open_chronicle_context("read")
    events = page.locator("#chronicle-events")
    expect(events).to_be_visible()
    chosen = f'lh_{told["id"]}'
    run_row = events.locator(f'[data-chronicle-edit-event="{chosen}"]')
    expect(run_row.locator(".chronicle-provenance")).to_have_text("From your history run")
    # The fixture's own road is the author's, and says so in the same place.
    expect(events.get_by_role("button", name="Meridian Road opened").locator(
        ".chronicle-provenance")).to_have_text("Your event")
    read = page.locator("#chronicle-read")
    assert read.locator("input:visible, select:visible, textarea:visible").count() == 0
    expect(page.locator("#chronicle-save-event")).to_be_hidden()
    expect(page.locator("#chronicle-branch")).to_be_hidden()
    page.locator(".chronicle-stage").screenshot(path=str(tmp_path / "living-history-year.png"))

    # Choosing an event reads it first: its account, with Edit event by its
    # title. Edit opens the editor, which says where it came from; Escape
    # returns to Read and to the event that was chosen.
    first = run_row
    first.click()
    expect(page.locator("#chronicle-connection-heading")).to_have_text(told["title"])
    expect(page.locator("#chronicle-context-read")).to_have_attribute("aria-selected", "true")
    expect(first.locator("xpath=..")).to_have_class(re.compile(r"\bis-selected\b"))
    page.locator("#chronicle-connections [data-connection-edit]").click()
    expect(page.locator("#chronicle-context-edit")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#chronicle-event-title")).to_be_focused()
    expect(page.locator("#chronicle-event-provenance")).to_contain_text("From your history run.")
    expect(page.locator("#chronicle-delete-event")).to_be_visible()
    page.keyboard.press("Escape")
    expect(read).to_be_visible()
    expect(events.locator(f'[data-chronicle-edit-event="{chosen}"]')).to_be_focused()

    # Unsaved work survives leaving Edit, and Read says it is there.
    first.click()
    page.locator("#chronicle-connections [data-connection-edit]").click()
    page.locator("#chronicle-event-description").fill("Told again by the author.")
    page.locator("#chronicle-context-read").click()
    expect(page.locator("#chronicle-draft-note")).to_contain_text("Unsaved changes to the event")
    expect(page.locator("#chronicle-draft-dot")).to_be_visible()
    page.locator("#chronicle-draft-resume").click()
    expect(page.locator("#chronicle-event-description")).to_have_value("Told again by the author.")
    page.locator("#chronicle-cancel-event").click()
    page.get_by_role("dialog").get_by_role("button", name="Discard changes", exact=True).click()
    expect(page.locator("#chronicle-draft-dot")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(read).to_be_visible()

    # Why is this border here? Click the start of the first border drawn.
    point = page.evaluate("""() => {
      const d = document.querySelector('.history-borders')?.getAttribute('d') || '';
      const m = d.match(/M([\\d.]+),([\\d.]+)/);
      return m ? [Number(m[1]), Number(m[2])] : null;
    }""")
    assert point, "a turbulent century leaves at least one border between realms"
    box = overlay.bounding_box()
    # The fixture has no whole-world base map, so its empty-state card lies
    # over the sheet; the click is handed to the overlay directly.
    overlay.dispatch_event("pointerdown", {"clientX": box["x"] + box["width"] * point[0] / 1000,
                                           "clientY": box["y"] + box["height"] * point[1] / 500})
    why = page.locator("#chronicle-why")
    expect(why).to_be_visible()
    expect(why).to_contain_text("The line itself")
    expect(why).to_contain_text("terrain alone does not establish why the border formed")
    expect(overlay.locator(".history-why-edge")).to_have_count(1)
    why.screenshot(path=str(tmp_path / "living-history-why.png"))
    why.locator('.history-why-ground').scroll_into_view_if_needed()
    expect(why.locator('.history-why-ground')).to_be_visible()
    assert why.evaluate('el => el.scrollWidth <= el.clientWidth + 2')
    page.screenshot(path=str(tmp_path / "history-border-evidence.png"))
    page.locator("#chronicle-why-close").click()
    expect(why).to_be_hidden()

    # Pin a realm, run again: the pin is reported, and the edited history keeps it.
    history_page.open_chronicle_context("run")
    page.locator(".chronicle-history-pins summary").click()
    page.locator("#chronicle-pin-kind").select_option("realm_endures")
    page.locator("#chronicle-pin-realm").select_option("realm_2")
    page.locator("#chronicle-pin-add").click()
    pins = page.locator("#chronicle-history-pins")
    expect(pins).to_contain_text("Realm B never falls")
    expect(page.locator("#chronicle-history-summary")).to_contain_text("your pins changed")
    page.locator("#chronicle-history-run").click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)
    expect(pins).to_contain_text(r"held")
    rerun = json.loads((world / "history_run.json").read_text())
    assert rerun["pins"][0]["status"] in {"held", "held_by_pin"}
    assert next(row for row in rerun["realms"] if row["id"] == "realm_2")["ended"] is None
    page.locator(".chronicle-controls").screenshot(path=str(tmp_path / "living-history-panel.png"))

    # Rainfall affects harvest risk without changing realms or suitability.
    # Reopening must expose the outdated history, while preserving its log.
    before = (world / "history_run.json").read_bytes()
    with np.load(world / "world_data.npz") as data:
        fields = dict(data)
    fields["precip_annual"] *= .5
    np.savez_compressed(world / "world_data.npz", **fields)
    history_page.reload()
    _open_chronicle(history_page, has_run=True)
    expect(page.locator("#chronicle-history-summary")).to_contain_text(
        "Out of date: the world changed since this run")
    assert (world / "history_run.json").read_bytes() == before
