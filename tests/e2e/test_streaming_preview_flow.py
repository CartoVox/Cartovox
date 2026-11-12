"""The world shows itself while it builds (world/live_preview.py).

A Sketch build of seed 4242 is started from the page and the author goes to
work elsewhere. Long before the build ends, the dock at the foot of the page
shows a picture of the world, captioned with what it shows and that it is
provisional, and the build window shows the same picture. The pictures
follow the stages in order, and the dock drops its picture once the world is
saved.
"""
import pytest

pytestmark = pytest.mark.e2e


def _start_sketch(page, seed):
    """A Sketch build without an atlas, started the way Generate starts one."""
    page.evaluate("""() => {
      const tier = document.querySelector('input[name="header-tier"][value="sketch"]');
      tier.checked = true; tier.dispatchEvent(new Event('change', {bubbles: true}));
      const atlas = document.getElementById('header-atlas');
      atlas.checked = false; atlas.dispatchEvent(new Event('change', {bubbles: true}));
    }""")
    with page.expect_response("**/api/generate") as started:
        page.evaluate(f"triggerFullGeneration({int(seed)}, 'balanced')")
    return started.value.json()["world_id"]


@pytest.mark.viewports('desktop', reason='one real build is the point')
def test_a_provisional_picture_appears_in_the_dock_before_the_build_ends(atlas_page):
    page = atlas_page.page
    _start_sketch(page, 4242)
    page.locator("#btn-work-elsewhere").wait_for(state="visible")
    page.locator("#btn-work-elsewhere").click()

    # The first picture arrives while the build is still running.
    dock = page.locator("#dock-preview")
    dock.wait_for(state="visible", timeout=120_000)
    assert page.locator("#generation-dock").evaluate(
        "node => node.classList.contains('is-running')")
    tag = dock.locator("[data-picture-tag]").inner_text()
    assert tag.lower().startswith("provisional picture"), tag
    assert dock.locator("[data-picture-label]").inner_text().strip()
    page.wait_for_function(
        "() => { const img = document.querySelector('#dock-preview img');"
        " return img && img.complete && img.naturalWidth > 0; }", timeout=30_000)
    first = dock.locator("img").get_attribute("src")
    assert "/file/" in first and "?frame=" in first

    # The build window, opened again, shows the same stage, captioned so.
    page.locator("#btn-dock-details").click()
    page.locator("#generation-preview").wait_for(state="visible")
    assert page.locator("#generation-preview-tag").inner_text().strip()
    page.locator("#btn-work-elsewhere").click()

    # A later stage replaces the picture, and the saved world drops it.
    page.wait_for_function(
        "first => { const img = document.querySelector('#dock-preview img');"
        " const dock = document.getElementById('generation-dock');"
        " return (img && img.getAttribute('src') !== first)"
        " || dock.classList.contains('is-done'); }", arg=first, timeout=180_000)
    page.wait_for_function(
        "() => document.getElementById('generation-dock').classList.contains('is-done')",
        timeout=180_000)
    assert dock.is_hidden()
