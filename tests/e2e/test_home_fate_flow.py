"""Create offers a ruined or recovering home, and a saved world can quote a copy."""
import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

LIVING = (
    ("en", "Living world"),
    ("de", "Lebendige Welt"),
    ("fr", "Monde vivant"),
    ("es", "Mundo vivo"),
    ("pt", "Mundo vivo"),
    ("pl", "Żywy świat"),
)


def test_ruined_home_is_a_create_preset_and_a_quoted_copy(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.emulate_media(reduced_motion="reduce")
    atlas_page.open_workspace("create", "explorer")
    page.locator("#brief-tab-planet").click()
    pills = page.locator("#home-fate-pills")
    expect(pills).to_be_visible()
    expect(pills.locator("[data-home-fate='ruined']")).to_be_visible()
    expect(pills.locator("[data-home-fate='recovering']")).to_be_visible()
    for language, living in LIVING:
        atlas_page.set_theme("light" if language in ("de", "es", "pl") else "dark")
        page.evaluate("lang => { void __atlasInterfaceLanguage.set(lang); }", language)
        expect(pills.locator("[data-home-fate='']")).to_have_text(living, timeout=30_000)
        clipped = scan(page, "#home-fate-pills, #home-fate-note")
        assert not clipped, format_rows(clipped)
    page.evaluate("lang => { void __atlasInterfaceLanguage.set(lang); }", "en")

    atlas_page.open_workspace("home", "archive")
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-ruin-home")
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
        clipped = [row for row in scan(page, "#home-fate-panel") if not row.get("userText")]
        assert not clipped, format_rows(clipped)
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
