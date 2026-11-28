"""A closer map's exports arrive as downloads (Delta V16, "choose the folder").

A disc world, a continent and a region share one map and one Export menu
(web/continent-maps.js). Each file from it must reach the window as a real
download under a sensible name -- the desktop window's save dialog, or the
folder the author chose in Settings, takes it from there
(desktop/downloads.py) -- never as a page the window navigates to, a new
window, or a file written beside the world only. On a Sketch world's
smallest continent: Export › Heightmap (16-bit PNG) and a plate from Export ›
Atlas plates each download, and the map stays open.
"""
import pytest

from tests.e2e.test_continent_map_flow import WORLD_NAME, _build_world
from tests.e2e.map_shell import press, EXPORT

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='the download path is the same at every size')
def test_a_closer_maps_heightmap_and_plates_download_without_leaving_the_map(atlas_page):
    from world import continent_generation as gen
    from world import continents as cn
    page = atlas_page.page
    world_dir = _build_world()
    rows = cn.analyse(str(world_dir))["continents"]
    number = min(rows, key=lambda c: c["frames"]["standard"].frame.w
                 * c["frames"]["standard"].frame.h)["number"]
    if cn.continent_record(str(world_dir), number).get("status") != "generated":
        gen.generate(str(world_dir), number, workers=1)
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    assert page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false'; }""", timeout=120_000)
    address = page.url
    press(page, EXPORT)
    page.locator('[data-continent-export="field-plate"]').click()
    scope = page.locator("#props-studio-scope")
    page.wait_for_function("n => document.querySelector('#props-studio-scope')?.value === 'continent:' + n", arg=number)
    assert scope.is_visible()
    page.locator("#props-studio-show").click()
    page.wait_for_function("""() => {
        const image = document.querySelector('#props-studio-preview');
        return image && !image.hidden && image.complete && image.naturalWidth > 0; }""", timeout=120_000)
    page.locator("#props-studio [data-panel-close]").click()
    from urllib.parse import urljoin
    base = urljoin(page.url, "/")
    sheets = page.request.get(f"{base}api/worlds/{world_dir.name}/story-canvases").json()["maps"]
    assert any(row["file"] == f"closer-maps/continent:{number}" for row in sheets)
    picture = page.request.get(f"{base}api/worlds/{world_dir.name}/story-canvases?sheet=continent:{number}")
    assert picture.ok and picture.body().startswith(b"\x89PNG")

    press(page, EXPORT)
    with page.expect_download(timeout=120_000) as heightmap:
        page.locator('[data-continent-export="heightmap"]').evaluate("node => node.click()")
    assert heightmap.value.suggested_filename.endswith("_heightmap_16bit.png")
    assert heightmap.value.failure() is None

    press(page, EXPORT)
    page.locator('[data-continent-export="plates"]').evaluate("node => node.click()")
    plate = page.locator("#continent-plates .continent-plate").first
    plate.wait_for(state="visible", timeout=180_000)
    title = plate.locator(".continent-plate-title").inner_text().strip()
    with page.expect_download(timeout=180_000) as saved:
        plate.click()
    assert saved.value.suggested_filename == f"{title}.png"
    assert saved.value.failure() is None
    # Nothing navigated or opened a window: the map is still open here.
    assert page.url == address and len(page.context.pages) == 1
    assert not page.locator("#continent-stage").is_hidden()
