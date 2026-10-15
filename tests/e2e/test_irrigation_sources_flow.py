"""Irrigation in the inspector and the gazetteer: what waters a cell's fields
(a reliable river or lake, an oasis or spring, or a river's yearly flood) is
said where the water facts are, and a town's dossier says it too.

Builds seed 991 at Sketch and reads the classes the saved fields give
(decision_maps.irrigation_classes), so the journey checks the reader meets
the model rather than a fixture.
"""
import dataclasses
import json
from pathlib import Path

from compendium_helpers import open_compendium_section
import numpy as np
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_irrigation_journey"


def _build_world():
    from generate import build_world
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
                        name="Irrigation Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _centre(row, col, shape):
    return 90.0 - (row + 0.5) * 180.0 / shape[0], -180.0 + (col + 0.5) * 360.0 / shape[1]


def test_irrigation_is_named_in_the_inspector_and_the_town_dossier(atlas_page):
    if atlas_page.viewport["name"] != "desktop":
        pytest.skip("one real build is the point; the panels are covered elsewhere")
    from world.cell_inspector import inspect_world_cell
    from world.decision_maps import irrigation_classes
    page = atlas_page.page
    world_dir = _build_world()
    config = json.loads((world_dir / "world_config.json").read_text(encoding="utf-8"))
    with np.load(world_dir / "world_data.npz") as saved:
        fields = {name: saved[name] for name in saved.files}
    classes = irrigation_classes(fields, radius_km=float(config.get("radius_km", 6371.0)))
    shape = classes.shape
    # The least common class this world has: an oasis or a flood if it has one.
    present = [kind for kind in (2, 3, 1) if (classes == kind).any()]
    assert present, "seed 991 waters some fields"
    rows, cols = np.nonzero(classes == present[0])
    lat, lon = _centre(int(rows[0]), int(cols[0]), shape)
    reading = inspect_world_cell(str(world_dir), lat, lon)["hydrology"]["irrigation"]
    assert reading["kind"] == {1: "perennial", 2: "oasis", 3: "seasonal"}[present[0]]

    atlas_page.reload()
    card = page.get_by_role("button", name="Open Irrigation Journey", exact=True)
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Irrigation Journey')")

    page.evaluate("([lat, lon]) => inspectMapCell(lat, lon)", [lat, lon])
    page.locator("#cell-inspector").wait_for(state="visible")
    note = page.locator("#cell-section-water [data-cell-irrigation]")
    note.wait_for()
    assert note.inner_text() == reading["text"]
    assert note.get_attribute("data-cell-irrigation") == reading["kind"]

    # A town whose fields are watered says so in its dossier.
    summary = json.loads((world_dir / "world_summary.json").read_text(encoding="utf-8"))
    names = (summary.get("names") or {}).get("cities") or {}
    town = None
    for prefix, group in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
        for index, place in enumerate(summary.get(group) or [], 1):
            name = names.get(f"{prefix}{index}")
            if not name or place.get("too_cold_to_farm"):
                continue
            plat, plon = _centre(int(place["row"]), int(place["col"]), shape)
            text = (inspect_world_cell(str(world_dir), plat, plon)["hydrology"]
                    .get("irrigation") or {}).get("text")
            if text:
                town = (f"{prefix}{index}", name, text)
                break
        if town:
            break
    assert town, "some settlement of seed 991 has watered fields"
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill(town[1])
    page.locator(f"#gazetteer-results [data-gazetteer-id='cities:{town[0]}']").click()
    article = page.locator(".gazetteer-article")
    expect(article.locator("header h3")).to_have_text(town[1])
    expect(article).to_contain_text("Irrigation")
    expect(article).to_contain_text(town[2])
