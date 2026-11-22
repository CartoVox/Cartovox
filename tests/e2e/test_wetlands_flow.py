"""Bogs, marshes and swamps on the map and in the inspector (tester request).

"other kinds of biomes you should implement if not done, Bogs marshes and
swamps". This builds seed 991 at Sketch, finds bog, marsh and swamp forest in
the Biomes legend, reads each in the cell inspector with the reason it is
there, then describes a region as "a boggy moor" through the Sculptor's own
dialogs, rebuilds, and reads the bog back where it was drawn.
"""
import dataclasses
from pathlib import Path

import pytest

from biome_places import heart_of
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_wetland_journey"
# Where each wetland lies is read from the built world (biome_places), not
# hard-coded: moving continents (A-29) shifted every patch of seed 991.


def _build_world():
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=991, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=991,
                        name="Wetland Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _biome_at(world_dir, where):
    import numpy as np
    from world.biomes import BIOMES
    with np.load(world_dir / "world_data.npz") as saved:
        biome = saved["biome_id"]
    height, width = biome.shape
    row = int((90 - where["lat"]) / 180 * height)
    col = int((where["lon"] + 180) / 360 * width)
    return BIOMES[int(biome[row, col])][0]


def _inspect(page, where):
    page.evaluate("([lat, lon]) => inspectMapCell(lat, lon)", [where["lat"], where["lon"]])
    page.locator("#cell-inspector").wait_for(state="visible")
    # The biome and why it is a wetland are read under Life.
    note = page.locator("#cell-section-life [data-cell-wetland]")
    note.wait_for()
    return page.locator("#cell-section-life").inner_text(), note.get_attribute("data-cell-wetland")


@pytest.mark.viewports('desktop', reason='one real rebuild is the point; the dialogs are covered elsewhere')
def test_bog_marsh_and_swamp_are_mapped_inspected_and_written(atlas_page):
    page = atlas_page.page
    world_dir = _build_world()
    BOG, MARSH, SWAMP = (heart_of(world_dir, key) for key in ("bog", "marsh", "swamp"))
    # Temperate forest with no bog anywhere near, for the brief to turn into one.
    MOOR = heart_of(world_dir, "temperate_forest", avoid="bog", avoid_reach=6)
    for where, key in ((BOG, "bog"), (MARSH, "marsh"), (SWAMP, "swamp")):
        assert _biome_at(world_dir, where) == key, (where, key)
    assert _biome_at(world_dir, MOOR) == "temperate_forest"

    atlas_page.reload()
    card = page.get_by_role("button", name="Open Wetland Journey", exact=True)
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Wetland Journey')")

    # The Biomes legend names each kind.
    page.wait_for_function("state.mapCatalog.some(view => view.id === 'biomes' && view.available)")
    page.evaluate("selectMapView('biomes')")
    page.wait_for_function("state.activeLayer === 'biomes'")
    atlas_page.wait_for_map_ready()
    legend = page.locator("#map-layer-legend")
    for label in ("Bog and fen", "Marsh", "Swamp forest", "Salt marsh"):
        legend.get_by_text(label, exact=True).first.wait_for(state="attached")

    # The inspector says which kind, and why.
    bog, kind = _inspect(page, BOG)
    assert kind == "bog" and "Bog and fen" in bog
    assert "times what warmth can evaporate" in bog and "built up peat" in bog
    marsh, kind = _inspect(page, MARSH)
    assert kind == "marsh" and "Marsh: reeds and sedge" in marsh
    swamp, kind = _inspect(page, SWAMP)
    assert kind == "swamp" and "Swamp forest: trees standing in water" in swamp

    # "A boggy moor", described through the Sculptor's region dialogs.
    raise_sculptor(page)
    page.evaluate("""where => { window.mapEditor.promptDescribedRegion(
        {shape: 'circle', lat: where.lat, lon: where.lon, radius_km: 400}); }""", MOOR)
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    page.locator("#text-input-textarea").fill("a boggy moor")
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "document.getElementById('text-input-title').textContent === 'Name this region'")
    reading = page.locator("#text-input-description").inner_text()
    assert "blanket bog" in reading and "Kept as written" not in reading
    page.locator("#text-input-submit").click()
    page.locator("#text-input-modal").wait_for(state="hidden")
    assert page.evaluate("window.mapEditor.pendingEdits.region_briefs.length") == 1

    plate_before = page.evaluate("document.getElementById('active-map-img').src")
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    with page.expect_response("**/resimulate") as started:
        page.locator("#text-input-submit").click()
    assert started.value.ok
    page.wait_for_function(
        "window.mapEditor.pendingEdits.region_briefs.length === 0", timeout=300_000)
    page.locator("#btn-view-generated-world").click()
    page.wait_for_function(
        "src => document.getElementById('active-map-img').src !== src", arg=plate_before)

    # Acted on: the ground under the moor is bog now, and it says whose.
    assert _biome_at(world_dir, MOOR) == "bog"
    moor, kind = _inspect(page, MOOR)
    assert kind == "bog" and "Bog and fen" in moor
    artifact = Path("out/test-artifacts/wetlands")
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / "moor-inspector.png"))
    page.locator("#map-container").screenshot(path=str(artifact / "wetlands-map.png"))
