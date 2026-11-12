"""Finer detail on a continent, where the author looks (docs/continent-maps.md,
C8 and C10).

On a Sketch world's smallest continent: zoomed in, Finer detail here builds
the continent's Fine level under the view as a job; the map then reads it
(a deeper zoom, tiles asked for with its revision); the card shows what it
takes and its disk budget; Free finer detail removes it and the map is as
it was.
"""
import pytest

from tests.e2e.test_continent_map_flow import WORLD_ID, WORLD_NAME, _build_world, _nothing_clipped

pytestmark = pytest.mark.e2e


def _describe(page, number):
    return page.evaluate(
        "async ([id, n]) => (await (await fetch(`/api/worlds/${id}/continent-map?number=${n}`)).json())",
        [WORLD_ID, number])


def _settled(page):
    page.wait_for_function(
        """() => {
          const stage = document.getElementById('continent-stage');
          return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false';
        }""", timeout=120_000)


@pytest.mark.viewports('desktop', reason='a real finer build is the point; one viewport is enough')
def test_finer_detail_is_built_where_the_author_looks_and_freed(atlas_page):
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
    _settled(page)
    before = _describe(page, number)
    assert before["detail"]["status"] == "none"
    assert before["max_level"] == before["standard_max_level"]

    # The resolution line offers it, whole.
    finer = page.locator("#continent-finer")
    assert finer.is_visible()
    _nothing_clipped(page, "#continent-resolution")

    # Zoomed in on the middle of the continent, Finer detail here builds
    # Fine under the view as a job.
    page.evaluate("() => AtlasContinentMaps.instance.flyTo(0.5, 0.5, 6)")
    _settled(page)
    finer.click()
    page.wait_for_function(
        "() => document.getElementById('continent-stage').dataset.finer === 'building'",
        timeout=60_000)
    # The note saying so stands clear of the World dock at the map's foot.
    assert "coming" in page.locator("#continent-note").inner_text()
    covered = page.evaluate("""() => {
      const box = document.getElementById('continent-note').getBoundingClientRect();
      const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      return top?.closest('#continent-note') ? '' : `${top?.id}.${top?.className}`;
    }""")
    assert covered == ''
    page.wait_for_function(
        "() => document.getElementById('continent-stage').dataset.finer === 'idle'",
        timeout=900_000)
    assert "ready" in page.locator("#continent-note").inner_text()
    after = _describe(page, number)
    assert after["detail"]["status"] == "current"
    assert after["detail"]["coverage"]["fine"]
    assert after["max_level"] > after["standard_max_level"]
    assert (world_dir / "continents" / str(number) / "fine").is_dir()

    # The map reads it: its tiles are asked for with the finer revision.
    page.evaluate("() => AtlasContinentMaps.instance.zoomBy(2)")
    _settled(page)
    asked = page.evaluate("""revision => performance.getEntriesByType('resource')
      .some(entry => entry.name.includes('continent-tile') && entry.name.includes(`detail=${revision}`))""",
                          after["detail"]["revision"])
    assert asked

    # The card says what it takes and offers its budget and Free finer detail.
    page.keyboard.press("Escape")
    atlas_page.open_world_tool("#btn-continents")
    card = page.locator(f'#continents-panel .continent-card[data-continent="{number}"]')
    card.locator('[data-continent-action="free-detail"]').wait_for(state="visible", timeout=120_000)
    assert "Finer detail" in card.inner_text()
    assert card.locator("[data-continent-budget]").is_visible()
    _nothing_clipped(page, "#continents-panel")
    card.locator('[data-continent-action="free-detail"]').click()
    page.wait_for_function(
        "() => document.getElementById('continents-status').textContent.includes('freed')",
        timeout=60_000)
    freed = _describe(page, number)
    assert freed["detail"]["status"] == "none"
    assert freed["max_level"] == freed["standard_max_level"]
    assert not (world_dir / "continents" / str(number) / "fine").exists()
