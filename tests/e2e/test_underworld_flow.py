"""The Underworld map view and finding one of its places (world/underworld.py)."""
from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_open_the_underworld_view_and_find_one_of_its_halls(atlas_page):
    page = atlas_page.page
    before = (atlas_page.server.world_dir / "world_data.npz").read_bytes()
    atlas_page.open_fixture_world()
    button = page.locator('[data-layer="underworld"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group("terrain")
    button.click()
    page.wait_for_function("""() => {
      const img = document.querySelector('#active-map-img');
      return img?.complete && img.naturalWidth
        && new URL(img.src).searchParams.get('view') === 'underworld';
    }""")
    legend = page.locator("#map-layer-legend")
    expect(legend).to_be_visible()
    expect(legend).to_contain_text("Underground rivers")
    # The fixture's halls lie under its hot eastern ground, named for the
    # nearest town (the fixture has no tongues of its own).
    show_tasks(page)
    page.locator("#btn-place-finder").click()
    expect(page.locator("#finder-status")).to_contain_text("named places to search", timeout=30000)
    page.locator("#finder-query").fill("Halls of Eastmere")
    page.locator("#finder-query").press("Enter")
    found = page.locator("#finder-results .finder-place", has_text="The Burning Halls of Eastmere")
    expect(found.first).to_be_visible()
    found.first.locator('[data-place-action="dossier"]').click()
    expect(page.locator("#place-finder")).not_to_be_visible()
    # The surface is read, never written.
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before
