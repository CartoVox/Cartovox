"""A built world's story pin becomes a place of magic from its own panel.

Since c21de08b a new story pin asks whether it is a landmark or a place of
magic, and every pin saved before it is a landmark. The selected pin's panel
now holds the same choice. Choosing is a change to the pin's applied edit:
listed, undoable, and made on the next rebuild, which starts at the names.

The browser fixture's world is drawn rather than simulated, so it cannot be
rebuilt; like the built-island journey this one builds a small Sketch world,
places the pin with one rebuild, and starts every viewport from a copy.
"""
import json
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_pin_nature_journey"
WORLD_NAME = "Pin Nature Journey"
PIN_ID = "edit_pinnature_journey"
PIN_NAME = "Lantern Observatory"
PROSE = "A stone observatory above the cloud forest."


def _fresh_world():
    """A Sketch world with the pin applied as a landmark, registered in the library."""
    import dataclasses
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.override import resimulate_with_overrides
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.world_collection import ensure

    base = Path(worlds_root()).parent / "pin-nature-journey-base"
    if not (base / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        build_world(dataclasses.replace(cfg, seed=11, out_dir=str(base)),
                    atlas_enabled=False, prepare_deferred_atlas=False)
        capital = json.loads((base / "world_summary.json").read_text())["cradles"][0]
        pin = {"id": PIN_ID, "name": PIN_NAME, "kind": "Observatory", "magical": False,
               "lat": capital["lat"], "lon": capital["lon"], "description": PROSE}
        resimulate_with_overrides("pin-nature-base", 11, "balanced", {"custom_pois": [pin]},
                                  output_dir=str(base), register=False, name_continuity=True)
    world_dir = Path(worlds_root()) / WORLD_ID
    if world_dir.exists():
        shutil.rmtree(world_dir)
    shutil.copytree(base, world_dir)
    config = read_json(str(world_dir / "world_config.json"), {})
    ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=int(config["seed"]),
                    name=WORLD_NAME, project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch", resolved_config=config)
    rebuild_index()
    ensure(str(world_dir))
    return world_dir


def _select_pin(page, pin):
    page.get_by_label("Sculpt tool", exact=True).select_option("select")
    page.evaluate("([lat, lon]) => window.mapEditor.selectFeatureAt(lat, lon)",
                  [pin["lat"], pin["lon"]])
    target = f"story:story_pin:{PIN_ID}"
    page.wait_for_function(f"""() => (window.mapEditor.featureCandidates || [])
        .some(feature => feature.id === '{target}')""")
    page.evaluate(f"() => window.mapEditor.chooseFeature('{target}')")


def _pending(page):
    return page.evaluate("() => window.mapEditor.appliedChangeCount()")


def test_a_story_pin_becomes_a_place_of_magic_from_its_panel(atlas_page):
    page = atlas_page.page
    world_dir = _fresh_world()
    pin = json.loads((world_dir / "overrides.json").read_text())["custom_pois"][0]
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes('{WORLD_NAME}')")
    atlas_page.wait_for_map_ready()

    raise_sculptor(page)
    page.wait_for_function(f"""() => (window.mapEditor.appliedEdits || [])
        .some(operation => operation.id === '{PIN_ID}')""")
    _select_pin(page, pin)
    group = page.locator("#feature-selection-nature-actions")
    expect(group).to_be_visible()
    expect(group).to_contain_text("Kind of place")
    landmark = page.get_by_label("Landmark", exact=True)
    magic = page.get_by_label("Place of magic", exact=True)
    expect(landmark).to_be_checked()
    expect(magic).not_to_be_checked()
    for label in group.locator("label").all():
        assert label.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), label.inner_text()

    # Choosing is a change to the pin's applied edit, waiting for Apply.
    magic.check()
    assert _pending(page) == 1
    expect(page.locator("#pending-edits-count")).to_have_text("1 Pending Change")
    expect(page.locator("#applied-edits-list")).to_contain_text(f"{PIN_NAME} · Place of magic")
    expect(page.locator("#feature-selection-next")).to_contain_text("This change is pending")

    # Undo puts the landmark back; redo makes it magic again.
    page.locator("#btn-undo-edit").click()
    expect(landmark).to_be_checked()
    assert _pending(page) == 0
    page.locator("#btn-redo-edit").click()
    expect(magic).to_be_checked()
    assert _pending(page) == 1
    # Choosing landmark again is back to the saved pin: nothing pending.
    landmark.check()
    assert _pending(page) == 0
    magic.check()
    assert _pending(page) == 1

    # Apply: reviewed as a story rebuild, then rebuilt.
    revision = page.evaluate("state.activeWorldData.active_revision")
    page.locator("#btn-apply-resimulate").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=180_000)
    page.wait_for_function("!document.getElementById('text-input-submit').disabled",
                           timeout=180_000)
    expect(page.locator("#text-input-modal")).to_contain_text("Starts at the names")
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    saved = json.loads((world_dir / "overrides.json").read_text())["custom_pois"]
    assert [row["magical"] for row in saved] == [True]
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=120_000)
    page.locator("#btn-view-generated-world").click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=120_000)
    page.wait_for_function("rev => state.activeWorldData?.active_revision !== rev",
                           arg=revision, timeout=120_000)
    atlas_page.wait_for_map_ready()

    # The dossier: a place of power in the author's words, its magic suggested.
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill(PIN_NAME)
    row = page.locator("#gazetteer-results [data-gazetteer-id]", has_text=PIN_NAME).first
    expect(row).to_contain_text("Place of power", timeout=60_000)
    row.click()
    dossier = page.locator(".gazetteer-article")
    expect(dossier.locator("header h3")).to_have_text(PIN_NAME)
    cost = dossier.locator(".ms-fact").filter(has=page.locator("dt", has_text="Cost"))
    expect(cost.locator(".ms-badge-suggestion")).to_have_text("Suggested")
    words = dossier.locator(".ms-fact").filter(has=page.locator("dt", has_text="In your words"))
    expect(words).to_contain_text(PROSE)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
