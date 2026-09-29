"""Remove the generated realms and draw your own (tester request, Delta V4).

"I was wanting to remove the pre-generated realms and make my own, and
[support] indicated you could, but I still can't find that option, or is
there a way to disable that layer on world generation."

This builds seed 991 at Sketch, and on the saved world: chooses "Only the
realms and places I make" under Realms & settlements in the Lore editor,
which rebuilds from the peoples onward; then traces a realm with the
Sculptor's Realm tool, names it and its capital, founds it, and reads the
realm back from the rebuilt world. The terrain is the same file member for
member throughout: neither rebuild ran tectonics.
"""
import dataclasses
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_realms_journey"
GROUND = ("elevation", "temp_annual", "precip_annual", "biome_id", "river_discharge_m3s")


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
                        name="Realms Journey", project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _ground(world_dir):
    with np.load(world_dir / "world_data.npz") as saved:
        return {name: hashlib.sha256(saved[name].tobytes()).hexdigest()
                for name in GROUND if name in saved.files}


def _peoples_rebuilds(world_dir):
    return sum(1 for path in (world_dir / "revisions").glob("*/revision.json")
               if json.loads(path.read_text()).get("kind") == "civilisation")


def _wait_for_rebuild(world_dir, count, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _peoples_rebuilds(world_dir) >= count:
            return
        time.sleep(0.5)
    raise AssertionError(f"the rebuild of the peoples did not finish in {timeout} s")


def _settle(page):
    """Let the job dock finish and open the rebuilt world."""
    page.wait_for_function(
        "() => typeof state !== 'undefined' && !state.isGenerating", timeout=300_000)
    view = page.locator("#btn-view-generated-world")
    if view.is_visible():
        view.click()


def test_generated_realms_are_cleared_and_a_drawn_realm_is_founded(atlas_page):
    if atlas_page.viewport["name"] != "desktop":
        pytest.skip("two real rebuilds are the point; the controls are covered elsewhere")
    page = atlas_page.page
    world_dir = _build_world()
    ground = _ground(world_dir)
    before = json.loads((world_dir / "world_summary.json").read_text())
    assert len(before["cradles"]) > 1
    atlas_page.reload()
    card = page.get_by_role("button", name="Open Realms Journey", exact=True)
    card.wait_for(state="visible")
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('Realms Journey')")

    # 1. Realms & settlements, beside the generated-lore switch.
    atlas_page.open_workspace("write", "dossier")
    editor = page.locator("#lore-editor")
    editor.wait_for(state="visible")
    if editor.get_attribute("open") is None:
        editor.locator(":scope > summary").click()
    page.locator("#le-peoples").wait_for(state="visible")
    page.locator("#le-peoples-cost").filter(has_text="Rebuilds from the peoples onward").wait_for()
    assert "Terrain, climate and rivers stay identical" in page.locator("#le-peoples-cost").inner_text()
    page.locator("#le-peoples-mode").select_option("authored")
    with page.expect_response("**/civilisation") as started:
        page.locator("#le-peoples-apply").click()
    assert started.value.ok
    _wait_for_rebuild(world_dir, 1)
    _settle(page)
    cleared = json.loads((world_dir / "world_summary.json").read_text())
    config = json.loads((world_dir / "world_config.json").read_text())
    assert config["civilisation"] == "authored"
    # Nothing was placed yet, so one founding hearth is kept to start from.
    assert len(cleared["cradles"]) == 1 and cleared["realm_reach"]["seats"] == 1
    assert _ground(world_dir) == ground

    # 2. The Sculptor's Realm tool: trace, name, place the capital, found.
    atlas_page.open_workspace("world", "studio")
    raise_sculptor(page)
    page.locator('[data-tool="realm"]').click()
    page.locator("#editor-realm-control").wait_for(state="visible")
    seat = before["cradles"][1]
    lat, lon = seat["lat"], seat["lon"]
    corners = [{"lat": lat + 8, "lon": lon - 10}, {"lat": lat + 8, "lon": lon + 10},
               {"lat": lat - 8, "lon": lon + 10}, {"lat": lat - 8, "lon": lon - 10}]
    # Not awaited: the prompt resolves only when its dialogs are answered.
    page.evaluate("points => { window.mapEditor.promptRealm(points); }", corners)
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible")
    assert page.locator("#text-input-title").inner_text() == "Name this realm"
    page.locator("#text-input-value").fill("Emberhold")
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "document.getElementById('text-input-title').textContent === 'Name its capital'")
    page.locator("#text-input-value").fill("Cinderfall")
    page.locator("#text-input-submit").click()
    page.locator("#text-input-modal").wait_for(state="hidden")
    # Enter lets CartoVox choose the best ground inside the border.
    page.locator("#editor-realm-hint").filter(has_text="Click inside Emberhold").wait_for()
    page.keyboard.press("Enter")
    page.locator("#editor-realm-list li").filter(has_text="Emberhold").wait_for()
    brief = json.loads((world_dir / "nation_brief.json").read_text())
    assert [realm["name"] for realm in brief["realms"]] == ["Emberhold"]
    assert len(brief["realms"][0]["border"]) == 4
    found = page.locator("#editor-realm-found")
    assert found.is_enabled()
    with page.expect_response("**/civilisation") as started:
        found.click()
    assert started.value.ok and started.value.json()["price"]["starts_at"] == "peoples"
    _wait_for_rebuild(world_dir, 2)

    after = json.loads((world_dir / "world_summary.json").read_text())
    report = json.loads((world_dir / "nation_brief_report.json").read_text())
    assert [row["realm"] for row in report["realms"]] == ["Emberhold"]
    assert not any(finding["request"] == "founded" for finding in report["realms"][0]["findings"])
    assert "Emberhold" in json.dumps(after["names"]["realms"])
    # Only the author's realm: its hearth replaced the one kept to start from.
    assert len(after["cradles"]) == 1 and after["realm_reach"]["seats"] == 1
    assert _ground(world_dir) == ground
