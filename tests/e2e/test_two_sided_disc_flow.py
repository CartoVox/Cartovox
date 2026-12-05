"""A two-sided disc, from Create to flipping its faces (docs/design/disc-worlds.md §6).

Create › A disc world: 2,000 km across, Two-sided with the coin-flip light and
the two sides unaware of each other. The candidate card previews both faces;
Build makes the front the world's home map. The face switch turns the map to
the back (its own region, read on its own plane), shows both faces side by
side and the rim unrolled, and turns back to the front.
"""
import json
import shutil

import pytest

pytestmark = pytest.mark.e2e


def _stage_ready(page):
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=90_000)


def _picture_loaded(page):
    page.wait_for_function("""() => {
      const image = document.getElementById('disc-faces-image');
      return !document.getElementById('disc-faces-picture').hidden
        && image.complete && image.naturalWidth > 0;
    }""", timeout=60_000)


@pytest.mark.viewports('desktop', reason='a real two-sided build is the point; one viewport is enough')
def test_a_two_sided_disc_is_built_and_its_faces_flipped(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page)
    finally:
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _journey(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="A disc world").first.click()
    page.locator("#create-region").wait_for(state="visible")
    page.locator('#disc-size-options input[value="2000km"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)

    # Two-sided: the sun and ring controls give way to the faces' light,
    # their climate and the unaware flag.
    page.locator("#disc-face-count").select_option("two")
    page.locator("#disc-light-field").wait_for(state="visible")
    assert page.locator("#disc-lean-field").is_visible()
    assert page.locator("#disc-band-field").is_hidden()
    page.locator("#disc-unaware").check()

    def pin_host(route):
        body = route.request.post_data_json
        assert body["disc"]["faces"] == "two" and body["disc"]["unaware"] is True, body
        route.continue_(post_data=json.dumps({**body, "seed": 760038990}))

    page.route("**/api/region-world/host", pin_host, times=1)
    page.locator("#btn-region-find").click()
    card = page.locator("#region-candidates .region-candidate")
    card.first.wait_for(state="visible", timeout=400_000)
    # The card previews both faces.
    assert card.first.locator(".disc-face-previews img").count() == 2
    page.wait_for_function("""() => [...document.querySelectorAll('#region-candidates img')]
      .every(img => img.complete && img.naturalWidth > 0)""")

    card.first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true", timeout=900_000)
    _stage_ready(page)

    switch = page.locator("#disc-faces")
    switch.wait_for(state="visible", timeout=30_000)
    front = page.evaluate("() => AtlasContinentMaps.instance.current().region")
    assert switch.locator('[data-disc-face="front"]').get_attribute("aria-pressed") == "true"

    # The back is its own map, read on its own plane.
    switch.locator('[data-disc-face="back"]').click()
    page.wait_for_function("front => AtlasContinentMaps.instance.current()?.region !== front",
                           arg=front, timeout=120_000)
    _stage_ready(page)
    assert page.evaluate("() => AtlasContinentMaps.instance.disc()?.face") == "back"
    assert switch.locator('[data-disc-face="back"]').get_attribute("aria-pressed") == "true"

    # Both faces side by side, then the rim unrolled.
    switch.locator('[data-disc-face="both"]').click()
    _picture_loaded(page)
    width, height = page.evaluate("""() => {
      const image = document.getElementById('disc-faces-image');
      return [image.naturalWidth, image.naturalHeight];
    }""")
    assert width > 1.8 * height, (width, height)
    switch.locator('[data-disc-face="rim"]').click()
    page.wait_for_function("() => document.getElementById('disc-faces-image').src.includes('view=rim')")
    _picture_loaded(page)
    page.locator("#disc-faces-close").click()
    page.locator("#disc-faces-picture").wait_for(state="hidden")

    # And back to the front.
    switch.locator('[data-disc-face="front"]').click()
    page.wait_for_function("front => AtlasContinentMaps.instance.current()?.region === front",
                           arg=front, timeout=120_000)
    _stage_ready(page)
    assert page.evaluate("() => AtlasContinentMaps.instance.disc()?.face") == "front"
