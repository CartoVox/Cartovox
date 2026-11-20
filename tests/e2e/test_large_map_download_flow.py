"""Every finished large map offers its file (owner's report on a disc world,
Delta V16: "the export button building map and showing in the app, no option
to download").

The build dock said "Saved. Open it now, or later from the Library." beside
Open the map, which opened the world again, and the panel dropped the file
when it had been closed, reopened or replaced while the job ran. A continent
map shares the disc's code (continent-maps.js, large-map-export.js), so the
journey drives one: finished with the panel open, the panel links the file
and the dock's Download saves it, with the map left as it was; closed while
the job runs, the dock's Download saves the file and the panel, reopened,
links it; Render Studio's sheet of the same map and the panel after a
reload offer the last file too.
"""
import shutil
from urllib.parse import parse_qs, urlsplit

import pytest
from tests.e2e.map_shell import press, EXPORT
from tests.e2e.test_large_map_export_flow import _build_world, WORLD_NAME

pytestmark = pytest.mark.e2e

DOCK_DONE = """exportId => {
  const dock = document.getElementById('generation-dock');
  const url = document.getElementById('generation-modal').dataset.jobFileUrl;
  return dock.dataset.jobKind === 'large_map_export'
    && dock.dataset.interactionState === 'completed'
    && url && new URL(url, location.href).searchParams.get('id') === exportId;
}"""


def _open_continent(page, number):
    page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)


def _open_panel(page):
    press(page, EXPORT)
    page.get_by_role("menuitem", name="Large map", exact=True).click()
    page.locator("#continent-export").wait_for(state="visible")


def _start_small(page):
    """Export the smallest picture the panel allows, as quick as one gets."""
    size = page.locator("#large-map-size")
    if size.input_value() != "custom":
        assert size.evaluate("""select => {
          select.value = 'custom';
          select.dispatchEvent(new Event('change', {bubbles: true}));
          return select.closest('#continent-export').dataset.plan === 'pending'
            && document.getElementById('large-map-start').disabled;
        }"""), "Changing the size immediately invalidates the previous plan"
    page.locator("#large-map-custom").fill("1024")
    page.wait_for_function(
        "() => document.getElementById('continent-export')?.dataset.plan === 'fits'"
        " && !document.getElementById('large-map-start').disabled", timeout=120_000)
    # The panel can still show the previous completion as the new export
    # starts. Follow the new job's file even when both downloads share a name.
    with page.expect_response(
        lambda reply: reply.request.method == "POST"
        and urlsplit(reply.url).path.endswith("/large-map/export")
    ) as started:
        page.locator("#large-map-start").click()
    assert started.value.ok
    assert started.value.request.post_data_json["size"] == "1024"
    export_id = started.value.json()["export_id"]
    assert export_id
    return export_id


def _panel_download_id(page):
    href = page.locator("#large-map-download").get_attribute("href")
    return parse_qs(urlsplit(href).query)["id"][0]


def _dock_download(page):
    """The dock's Download saves the file through the page's own download."""
    button = page.locator("#btn-dock-open")
    assert button.is_visible() and button.inner_text().strip() == "Download"
    assert "Download it here" in page.locator("#dock-reassurance").inner_text()
    with page.expect_download() as caught:
        button.click()
    name = caught.value.suggested_filename
    assert name.endswith(".png"), name
    return name


@pytest.mark.viewports('desktop', reason='two real exports are the point; one viewport is enough')
def test_a_finished_large_map_is_offered_in_the_panel_the_dock_and_after_a_reload(atlas_page):
    page = atlas_page.page
    world_dir, smallest = _build_world()
    try:
        atlas_page.reload()
        page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
        page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
        atlas_page.wait_for_map_ready()
        _open_continent(page, smallest["number"])

        # Finished with the panel open: the panel links it, the dock saves
        # it, and the map is left open as it was.
        _open_panel(page)
        first_id = _start_small(page)
        page.wait_for_function(DOCK_DONE, arg=first_id, timeout=600_000)
        page.wait_for_function(
            "() => document.getElementById('continent-export')?.dataset.export === 'completed'")
        link = page.locator("#large-map-download")
        assert link.get_attribute("download", timeout=1000).endswith(".png")
        assert _panel_download_id(page) == first_id
        assert smallest["name"] in _dock_download(page)
        assert page.evaluate("AtlasContinentMaps.instance.isOpen()")
        assert page.locator("#continent-export").is_visible()

        # Closed while it runs: the dock still offers the file, and the
        # panel reopened on the map links it.
        second_id = _start_small(page)
        assert second_id != first_id
        page.locator("[data-large-map-close]").click()
        page.locator("#continent-export").wait_for(state="hidden")
        page.wait_for_function(DOCK_DONE, arg=second_id, timeout=600_000)
        second = _dock_download(page)
        _open_panel(page)
        page.locator("#large-map-download").wait_for(state="visible")
        assert page.locator("#large-map-download").get_attribute("download") == second
        assert _panel_download_id(page) == second_id

        # Render Studio's sheet of the same map offers the last file too.
        page.evaluate("AtlasContinentMaps.instance.openLargeMap({studio: true})")
        page.locator("#large-map-preview").wait_for(state="visible")
        page.locator("#large-map-download").wait_for(state="visible")
        assert _panel_download_id(page) == second_id
        assert page.locator("#large-map-start").inner_text().strip() == "Render this sheet"

        # After a reload the server's export cache still offers it.
        atlas_page.reload()
        page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
        page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
        atlas_page.wait_for_map_ready()
        _open_continent(page, smallest["number"])
        _open_panel(page)
        page.locator("#large-map-download").wait_for(state="visible")
        assert page.locator("#large-map-download").get_attribute("download") == second
        assert _panel_download_id(page) == second_id
        assert "Your last large map is kept." in page.locator("#large-map-result").inner_text()
    finally:
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)
