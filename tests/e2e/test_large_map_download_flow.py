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

import pytest
from tests.e2e.map_shell import press, EXPORT
from tests.e2e.test_large_map_export_flow import _build_world, WORLD_NAME

pytestmark = pytest.mark.e2e

DOCK_DONE = """() => {
  const dock = document.getElementById('generation-dock');
  return dock.dataset.jobKind === 'large_map_export'
    && ['completed', 'failed', 'deferred'].includes(dock.dataset.interactionState);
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
    page.locator("#large-map-size").select_option("custom")
    page.locator("#large-map-custom").fill("1024")
    page.locator("#large-map-custom").dispatch_event("input")
    page.wait_for_function(
        "() => document.getElementById('continent-export')?.dataset.plan === 'fits'"
        " && !document.getElementById('large-map-start').disabled", timeout=120_000)
    page.locator("#large-map-start").click()
    page.wait_for_function(
        "() => ['running', 'completed'].includes(document.getElementById('continent-export')?.dataset.export)",
        timeout=60_000)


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
        _start_small(page)
        page.wait_for_function(DOCK_DONE, timeout=600_000)
        page.wait_for_function(
            "() => document.getElementById('continent-export')?.dataset.export === 'completed'")
        link = page.locator("#large-map-download")
        assert link.get_attribute("download", timeout=1000).endswith(".png")
        assert smallest["name"] in _dock_download(page)
        assert page.evaluate("AtlasContinentMaps.instance.isOpen()")
        assert page.locator("#continent-export").is_visible()

        # Closed while it runs: the dock still offers the file, and the
        # panel reopened on the map links it.
        _start_small(page)
        page.locator("[data-large-map-close]").click()
        page.locator("#continent-export").wait_for(state="hidden")
        page.wait_for_function(DOCK_DONE, timeout=600_000)
        second = _dock_download(page)
        _open_panel(page)
        page.locator("#large-map-download").wait_for(state="visible")
        assert page.locator("#large-map-download").get_attribute("download") == second

        # Render Studio's sheet of the same map offers the last file too.
        page.evaluate("AtlasContinentMaps.instance.openLargeMap({studio: true})")
        page.locator("#large-map-preview").wait_for(state="visible")
        page.locator("#large-map-download").wait_for(state="visible")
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
        assert "Your last large map is kept." in page.locator("#large-map-result").inner_text()
    finally:
        shutil.rmtree(world_dir, ignore_errors=True)
