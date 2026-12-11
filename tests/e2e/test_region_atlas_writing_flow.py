"""A region world's atlas, gazetteer, writing and large map (docs/region-worlds.md, R5).

A 50 × 50 mile region world (a Sketch host planet, its region built at
Standard and settled) opens on its region. The Atlas leads with the
region's own plates: the whole region, each division and each town's
surroundings. The Compendium's gazetteer finds one of its villages with its
people, lord and story; a chapter's [[link]] to it opens that dossier in
the Manuscript's World panel. Export › Large map in the region viewer makes
a 4K PNG of the region with its own names. Everything made is deleted.
"""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from tests.e2e.map_shell import press, EXPORT

pytestmark = pytest.mark.e2e

WORLD_ID = "world_region_atlas_journey"
WORLD_NAME = "Fjord Region Journey"
BRIEF = "a cold coastal kingdom of fjords and pine forest"
BOOK = "Fjord tales"


def _build_region_world():
    """The host planet, its best 50-mile window built and settled, recorded
    as the world's home region, as Create's region path leaves it."""
    import dataclasses
    from e2e.prebuilt import build_world
    from world import region_peoples as rp
    from world import region_worlds as rw
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision, update_manifest
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.region_generation import generate
    from world.region_maps import create_region

    world_dir = Path(worlds_root()) / WORLD_ID
    size = rw.clean_size({"size": "50mi"})
    cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
    cfg = dataclasses.replace(cfg, seed=4242, out_dir=str(world_dir))
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=4242, name=WORLD_NAME,
                    project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch",
                    resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    update_manifest(str(world_dir), {rw.MANIFEST_KEY: rw.host_record(size, "standard", BRIEF, None)})
    best = rw.search(str(world_dir), size, BRIEF, count=6)["candidates"][0]
    made = create_region(str(world_dir), {"kind": "centre", "lat": best["lat"], "lon": best["lon"],
                                          "width": size["width"], "height": size["height"],
                                          "unit": size["unit"]}, WORLD_NAME)
    rw.record_choice(str(world_dir), made["id"], best["lat"], best["lon"], size, "standard")
    generate(str(world_dir), made["id"], "standard")
    record = rp.build(str(world_dir), made["id"], "standard")
    rebuild_index()
    return world_dir, record


@pytest.mark.viewports('desktop', reason='one real region world is the point; one viewport is enough')
@pytest.mark.merge_on_demand
def test_a_region_worlds_atlas_gazetteer_writing_and_large_map(atlas_page, tmp_path):
    page = atlas_page.page
    world_dir, record = _build_region_world()
    village = next(p for p in record["places"] if p["class"] == "village")
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.wait_for_function("() => window.AtlasContinentMaps?.instance.current()?.home === true",
                           timeout=240_000)

    # The Atlas leads with the region's plates, the whole region first.
    atlas_page.open_workspace("world", "atlas")
    region_tab = page.locator("#atlas-collection-region")
    expect(region_tab).to_have_attribute("aria-selected", "true", timeout=60_000)
    plates = page.locator("#atlas-region-plate-list [data-region-plate]")
    expect(plates.first).to_have_attribute("data-region-plate", "region")
    divisions = page.locator('#atlas-region-plate-list [data-region-plate^="division-"]')
    towns = page.locator('#atlas-region-plate-list [data-region-plate^="town-"]')
    assert divisions.count() == len(record["divisions"]) and towns.count() >= 1
    expect(page.locator("#atlas-plate-title")).to_have_text(WORLD_NAME)
    # A plate is framed on its subject (58e4faeba), so a tall division's
    # is portrait since its borders settle on the fine ground (57923a03a):
    # whole-size plates are read by their long side.
    page.wait_for_function("""() => {
      const image = document.getElementById('atlas-plate-img');
      return image?.complete && Math.max(image.naturalWidth, image.naturalHeight) >= 2000;
    }""", timeout=120_000)
    divisions.first.click()
    expect(page.locator("#atlas-plate-title")).to_have_text(record["divisions"][0]["name"])
    page.wait_for_function("""() => {
      const image = document.getElementById('atlas-plate-img');
      return image?.src.includes('id=division-') && image.complete && Math.max(image.naturalWidth, image.naturalHeight) >= 2000;
    }""", timeout=120_000)

    # In German the plates are lettered in German: the list is read again
    # and its pictures are German ones; the author's names stay as written.
    page.evaluate("code => { void window.__atlasInterfaceLanguage.set(code); }", "de")
    page.wait_for_function("""() => {
      const first = document.querySelector('#atlas-region-plate-list [data-region-plate="region"]');
      const said = first && (first.getAttribute('aria-description') || first.getAttribute('title') || '');
      return document.documentElement.lang === 'de' && first?.dataset.url.includes('lang=de')
        && said.includes('Die ganze Region');
    }""", timeout=60_000)
    page.locator('#atlas-region-plate-list [data-region-plate="region"]').click()
    expect(page.locator("#atlas-plate-title")).to_have_text(WORLD_NAME)
    # A cold locale also renders the plate thumbnails, so allow time for
    # the selected full-resolution plate on a parallel browser gate.
    page.wait_for_function("""() => {
      const image = document.getElementById('atlas-plate-img');
      return image?.src.includes('lang=de') && image.complete && Math.max(image.naturalWidth, image.naturalHeight) >= 2000;
    }""", timeout=240_000)
    page.evaluate("code => { void window.__atlasInterfaceLanguage.set(code); }", "en")
    page.wait_for_function("""() => document.documentElement.lang === 'en'
      && !document.querySelector('#atlas-region-plate-list [data-region-plate="region"]')?.dataset.url.includes('lang=')""",
                           timeout=60_000)

    # The Compendium finds the village, with its people and story.
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill(village["name"])
    hit = page.locator(f'#gazetteer-results [data-gazetteer-id="regionplaces:{village["id"]}"]')
    hit.click()
    article = page.locator(".gazetteer-article")
    expect(article.locator("header h3")).to_have_text(village["name"])
    expect(article).to_contain_text("Village")
    expect(article).to_contain_text("Its story")
    expect(article.locator('[data-place-action="write-scene"]')).to_have_count(1)

    # A chapter's [[link]] opens the village's dossier beside the prose.
    from world.manuscript import create_book, create_chapter
    create_book(str(world_dir), BOOK)
    create_chapter(str(world_dir), BOOK, "Arrival",
                   markdown=f"The road ran down to [[{village['name']}]] by the water.\n")
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(BOOK)
    page.locator("#manuscript-title").filter(has_text="Arrival").wait_for()
    editor = page.locator("#manuscript-editor-pane .manuscript-prose")
    editor.locator(".manuscript-wikilink").click()
    expect(page.locator("#manuscript-side-title")).to_have_text(village["name"])
    expect(page.locator("#manuscript-side-kind")).to_have_text("Village")

    # Export › Large map in the region viewer: a 4K PNG of the region.
    atlas_page.open_workspace("world", "studio")
    page.evaluate("""() => AtlasContinentMaps.instance.current()?.home
      || AtlasContinentMaps.instance.openHome(state.activeWorldData)""")
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)
    press(page, EXPORT)
    page.get_by_role("menuitem", name="Large map", exact=True).click()
    panel = page.locator("#continent-export")
    panel.wait_for(state="visible")
    page.wait_for_function(
        "() => document.getElementById('continent-export')?.dataset.plan === 'fits'",
        timeout=120_000)
    page.locator("#large-map-start").click()
    page.wait_for_function(
        "() => ['completed', 'failed', 'cancelled'].includes("
        "document.getElementById('continent-export')?.dataset.export)",
        timeout=600_000)
    assert panel.get_attribute("data-export") == "completed", page.locator(
        "#large-map-result").inner_text()
    with page.expect_download() as caught:
        page.locator("#large-map-download").click()
    download = caught.value
    assert download.suggested_filename.endswith(".png")
    saved = tmp_path / download.suggested_filename
    download.save_as(saved)
    from PIL import Image
    with Image.open(saved) as image:
        assert max(image.size) == 4096
    saved.unlink()


@pytest.mark.viewports('desktop', 'minimum', reason='the home page reflows beside its map at the minimum')
@pytest.mark.merge_on_demand
def test_a_region_worlds_compendium_home_reads_the_region_until_shown_the_planet(atlas_page, tmp_path):
    """A region world's Compendium home page drew the hidden planet's map
    and counted its 2,304 towns for a region of 60 (QA116S turn 5). It
    shows the region's map and counts; "Show the planet" turns it to the
    planet, whose pages open as before, and back."""
    page = atlas_page.page
    _build_region_world()
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.wait_for_function("() => window.AtlasContinentMaps?.instance.current()?.home === true",
                           timeout=240_000)
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "overview")
    home = page.locator(".compendium-home")
    expect(home).to_be_visible(timeout=60_000)
    expect(home.locator(".compendium-home-map img")).to_have_attribute("src", re.compile(r"region-world/picture"))
    expect(home.locator(".compendium-home-realms, .compendium-home-pin")).to_have_count(0)
    chips = home.locator("[data-compendium-kind]")

    def counts():
        return {chip.get_attribute("data-compendium-kind"): int(chip.locator("small").inner_text().replace(",", ""))
                for chip in chips.all()}

    region = counts()
    assert region and all(value > 0 for value in region.values())
    # A shelf lists what the region holds: as many rows as its count.
    kind = next(iter(region))
    chips.first.click()
    rows = page.locator(".gazetteer-az [data-gazetteer-id]")
    expect(rows).to_have_count(region[kind], timeout=30_000)

    open_compendium_section(page, "overview")
    toggle = page.locator('.compendium-home [data-compendium-action="planet"]')
    expect(toggle).to_have_text("Show the planet")
    toggle.click()
    expect(toggle).to_have_text("Back to the region")
    expect(home.locator(".compendium-home-map img")).not_to_have_attribute("src", re.compile(r"region-world/picture"))
    planet = counts()
    assert sum(planet.values()) > sum(region.values())
    toggle.click()
    expect(toggle).to_have_text("Show the planet")
    assert counts() == region
