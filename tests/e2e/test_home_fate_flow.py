"""Create offers a ruined or recovering home, and a saved world can quote a copy."""
import pytest
import re
from playwright.sync_api import expect

from clipped_text import CANDIDATES, SCAN, format_rows
from e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e

LIVING = (
    ("en", "Living world"),
    ("de", "Lebendige Welt"),
    ("fr", "Monde vivant"),
    ("es", "Mundo vivo"),
    ("pt", "Mundo vivo"),
    ("pl", "Żywy świat"),
)


def check_controls(page, scope):
    candidates = f":is({scope}), :is({scope}) :is({CANDIDATES}, p)"
    rows = page.evaluate(SCAN, {"candidates": candidates, "userText": []})
    assert not rows, format_rows(rows)


def test_ruined_home_is_a_create_preset_and_a_quoted_copy(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.emulate_media(reduced_motion="reduce")
    open_create(atlas_page)
    page.locator("#brief-tab-planet").click()
    pills = page.locator("#home-fate-pills")
    expect(pills).to_be_visible()
    expect(pills.locator("[data-home-fate='ruined']")).to_be_visible()
    expect(pills.locator("[data-home-fate='recovering']")).to_be_visible()
    for language, living in LIVING:
        atlas_page.set_theme("light" if language in ("de", "es", "pl") else "dark")
        page.evaluate("lang => { void __atlasInterfaceLanguage.set(lang); }", language)
        expect(pills.locator("[data-home-fate='']")).to_have_text(living, timeout=30_000)
        tips = pills.locator("[data-home-fate]").evaluate_all(
            "els => els.map(el => (el.title || el.dataset.tip || '').trim())")
        assert len(tips) == 3 and all(tips), (language, tips)
        check_controls(page, "#home-fate-pills, #home-fate-note")
    page.evaluate("lang => { void __atlasInterfaceLanguage.set(lang); }", "en")

    atlas_page.open_workspace("home", "archive")
    atlas_page.open_fixture_world()
    page.evaluate("AtlasSurfaceDepth.instance.set('essentials')")
    page.locator("#map-tools-menu > summary").click()
    reveal = page.locator('[data-depth-more="tools"]')
    if not page.locator("#btn-ruin-home").is_visible():
        reveal.click()
    page.locator("#btn-ruin-home").click()
    panel = page.locator("#home-fate-panel")
    expect(panel).to_be_visible()
    expect(page.locator("#home-fate-epoch-row")).to_be_hidden()
    expect(page.locator("#home-fate-line")).to_contain_text("still living")
    with page.expect_response(lambda response: response.request.method == "POST"
                              and response.url.endswith("/home-fate")
                              and response.request.post_data
                              and "quote" in response.request.post_data) as quoted:
        page.locator("#btn-home-fate-quote").click()
    assert quoted.value.ok
    body = quoted.value.json()
    assert body.get("cost", {}).get("peak_bytes", 0) > 0
    still = page.evaluate("""async () => {
      const response = await fetch('/api/worlds/' + encodeURIComponent(state.activeWorldId) + '/home-fate', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: 'read'})});
      return response.json();
    }""")
    assert still["present"] is False
    for language, _living in LIVING:
        page.evaluate("lang => { void __atlasInterfaceLanguage.set(lang); }", language)
        check_controls(page, "#home-fate-panel")
    page.evaluate("() => __atlasInterfaceLanguage.set('en')")
    assert panel.locator("#btn-home-fate-apply").evaluate("el => Boolean(el.title || el.dataset.tip)")
    panel.locator("#btn-home-fate-apply").click()
    expect(panel.locator("#home-fate-status")).to_contain_text("Open the new world", timeout=120_000)
    expect(panel.locator("#home-fate-line")).to_contain_text("still living")


def test_author_moves_a_recovering_home_from_map_and_sky(atlas_page, atlas_server):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-ruin-home")
    panel = page.locator("#home-fate-panel")
    panel.locator('[name=home-fate-kind][value=recovering]').check()
    panel.locator('[name=home-fate-destination][value=overwrite]').check()
    expect(panel.locator('#home-fate-destination-note')).to_contain_text("original")
    panel.locator("#btn-home-fate-apply").click()
    slider = panel.locator("#home-fate-epoch")
    expect(slider).to_be_visible(timeout=60_000)
    slider.focus()
    with page.expect_response(lambda r: r.url.endswith("/home-fate") and "epoch" in (r.request.post_data or ""), timeout=60_000) as changed:
        slider.press("End")
    assert changed.value.ok, changed.value.text()
    expect(slider).to_have_attribute("aria-valuetext", "Recovered")
    expect(panel.locator("#home-fate-line")).to_contain_text("400 years")
    panel.locator("#btn-close-home-fate").click()
    atlas_page.open_world_tool("#btn-weather-year")
    page.locator("#btn-sky-observatory").click()
    sky = page.locator("#sky-observatory")
    other = sky.locator("#sky-home-epoch")
    expect(other).to_have_value("3")
    other.focus()
    with page.expect_response(lambda r: r.url.endswith("/home-fate") and "epoch" in (r.request.post_data or ""), timeout=60_000) as changed:
        other.press("Home")
    assert changed.value.ok, changed.value.text()
    expect(sky.locator("#sky-home-line")).to_contain_text("20 years")
    expect(sky.locator("#sky-home-picture")).to_be_visible()
    page.wait_for_function("document.querySelector('#sky-home-picture').naturalWidth > 0")
    sky.locator(".sky-close").click()
    atlas_page.open_world_tool("#btn-ruin-home")
    expect(slider).to_have_attribute("aria-valuetext", "Wasteland")
    source_id = page.evaluate("state.activeWorldId")
    panel.locator("#btn-home-fate-ring").click()
    workshop = page.locator("#ringworld-variant-dialog")
    expect(workshop).to_be_visible()
    expect(workshop.locator("[name=flat_width_km]")).to_have_value("36000")
    expect(workshop.locator("[name=ring_globe]")).to_have_value(source_id)


@pytest.mark.viewports("desktop", reason="one linked ring build; the home controls run at every layout")
def test_a_colonist_sets_the_return_date_from_the_rings_sky(atlas_page, atlas_server):
    from conftest import _remove_fixture_tree
    from world.config import PlanetConfig
    from world.flat_world import build
    from world.home_fate import apply_in_place, load
    from world.manager import register_world
    from world.manifest import record_revision

    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    home = atlas_server.world_dir
    apply_in_place(str(home), kind="recovering")
    colony = home.parent / "k12-backup-colony"
    try:
        cfg = PlanetConfig(width=120, height=60, world_shape="flat", flat_edge="ring", seed=29,
                           flat_width_km=36000, flat_height_km=1600, ring_globe=home.name,
                           ring_globe_land_mode="exact", ring_light_source="orbital", out_dir=str(colony))
        build(cfg)
        register_world(colony.name, seed=29, name="Backup colony", preset="ringworld", stats={})
        record_revision(str(colony), kind="generation", label="Backup colony")
        atlas_page.reload()
        atlas_page.open_workspace("home", "archive")
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{colony.name}"]').click()
        page.wait_for_function("id => state.activeWorldId === id", arg=colony.name)
        atlas_page.open_world_tool("#btn-weather-year")
        page.locator("#btn-sky-observatory").click()
        sky = page.locator("#sky-observatory")
        slider = sky.locator("#sky-home-epoch")
        expect(slider).to_have_value("1", timeout=30_000)
        expect(sky.locator("#sky-home-picture")).to_have_attribute("src", re.compile(re.escape(home.name)))
        slider.focus()
        with page.expect_response(lambda r: r.url.endswith(f"/{home.name}/home-fate"), timeout=60_000) as moved:
            slider.press("End")
        assert moved.value.ok, moved.value.text()
        expect(sky.locator("#sky-home-line")).to_contain_text("400 years", timeout=30_000)
        sky.locator(".sky-close").click()
        atlas_page.open_workspace("write", "chronicle")
        expect(page.locator("#chronicle-home-fate")).to_contain_text("400 years", timeout=30_000)
        assert load(str(home))["epoch"] == "recovered" and load(str(colony)) is None
    finally:
        _remove_fixture_tree(colony)
