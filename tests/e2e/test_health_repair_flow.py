"""A health warning is shown where it is, and repaired from a preview.

Author-experience audit, 22 October 2026: warnings as a repair workflow. On
a Sketch world whose health report warns that a large inland sea is
unusually compact, the author shows the warning on the map (the basin framed
and outlined), previews its repair (a Roughen stroke along the shore, added
as a pending Sculpt edit and drawn on the live terrain), discards it,
previews it again and applies it. Nothing is written until Apply; the
rebuild then clears or eases the warning and the health panel says what came
of the repair. The setting repair (isolated biome cells) is previewed and
discarded the same way, from its card beside the finding.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import wait_for_saved

from tests.e2e.feature_baselines import compare_feature
from rebuild_tables import assert_whole_words

pytestmark = pytest.mark.e2e

MAP_DRAW_TIMEOUT = 120_000
WORLD_ID = "world_health_repair_journey"
NAME = "Health Repair Journey"
SAVED = ("world_data.npz", "world_config.json", "simulation_health.json",
         "overrides.json", "world_summary.json")


def _source(data_root: Path) -> Path:
    """The Sketch world, built once a session and copied for each journey,
    so every viewport starts from the warning rather than the repair.
    Seed 20: since the 1.3 generator changes seed 11 no longer leaves a
    compact inland sea (13, 17 and 20 do among seeds 1-25). Its shore is a
    2,400 m drop, so the prepared repair raises shallows, not roughness."""
    import dataclasses

    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.presets import get_preset_config

    source = data_root / "health-repair-source"
    if not (source / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=20, out_dir=str(source))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    return source


def _world(atlas_page) -> Path:
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    source = _source(atlas_page.server.data_root)
    world_dir = Path(worlds_root()) / WORLD_ID
    if world_dir.exists():
        shutil.rmtree(world_dir)
    shutil.copytree(source, world_dir)
    ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=20, name=NAME,
                    project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch",
                    resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    from world.world_collection import ensure
    ensure(world_dir)
    return world_dir


def _hashes(world_dir: Path) -> dict:
    return {name: hashlib.sha256((world_dir / name).read_bytes()).hexdigest()
            for name in SAVED if (world_dir / name).exists()}


def _open(atlas_page):
    page = atlas_page.page
    atlas_page.reload()
    card = page.locator(f'#archive-grid button.card-media-open[data-world-id="{WORLD_ID}"]')
    card.wait_for(state="visible", timeout=MAP_DRAW_TIMEOUT)
    card.click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=MAP_DRAW_TIMEOUT)
    page.wait_for_function("id => state.activeWorldId === id", arg=WORLD_ID)
    # Unlike the common atlas fixture, this generated Sketch starts with
    # cold relief tiles. Use the same budget as its saved-world opening.
    atlas_page.wait_for_map_ready(timeout=MAP_DRAW_TIMEOUT)
    return page


def _finding(atlas_page, words):
    page = atlas_page.page
    # A repair's preview opens the Sculptor over the World overview; the
    # World task brings the overview back, as an author would ask for it.
    if page.evaluate("window.AtlasWorldWorkspaceController?.activeTask?.() === 'tools'"):
        show_tasks(page)
        page.locator('.world-task-button[data-world-task="world"]').click()
    atlas_page.open_world_panel()
    finding = page.locator(".simulation-health .health-check").filter(has_text=words)
    # The overview can replace its findings as the world loads. Let the
    # subsequent click or screenshot resolve and scroll the current row.
    finding.wait_for(state="visible")
    return finding


def _assert_nothing_clipped(page, selector):
    clipped = page.evaluate("""selector => [...document.querySelectorAll(`${selector} button`)]
      .filter(button => button.offsetParent && (button.scrollWidth > button.clientWidth + 1
        || button.scrollHeight > button.clientHeight + 1))
      .map(button => button.textContent.trim())""", selector)
    assert not clipped, clipped


def test_a_warning_is_shown_on_the_map_and_its_repair_previewed_discarded_and_applied(
        atlas_page, tmp_path):
    world_dir = _world(atlas_page)
    health = json.loads((world_dir / "simulation_health.json").read_text())
    sea = next(check for check in health["checks"] if check["id"] == "terrain.compact_inland_seas")
    assert sea["status"] == "warning" and sea["repair"]["kind"] == "prepared_sculpt"
    before = _hashes(world_dir)
    page = _open(atlas_page)

    # Show on map frames the basin and outlines its cells.
    finding = _finding(atlas_page, "inland sea is oddly round and compact")
    finding.get_by_role("button", name="Show on map", exact=True).click()
    page.locator("#map-point-overlay .map-focus-area-edge").wait_for(state="attached")
    page.wait_for_function("state.mapZoom > 1.5")
    assert page.locator("#map-point-overlay .map-focus-area-fill").get_attribute("d").count("Z") \
        == len(sea["place"]["cells"])
    page.screenshot(path=str(tmp_path / "shown-on-map.png"))

    # Preview: the stroke is a pending edit on the live terrain, and nothing is written.
    finding = _finding(atlas_page, "inland sea is oddly round and compact")
    finding.get_by_role("button", name="Preview repair", exact=True).click()
    card = page.locator("#sculpt-health-repair")
    card.wait_for(state="visible")
    assert "nothing has been changed yet" in card.inner_text()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.elevation_nudges.length === 1
      && window.mapEditor.pendingEdits.elevation_nudges[0].guided_repair?.prepared
      && window.mapEditor.previewStatus === 'ready'""")
    assert page.evaluate("window.mapEditor.live.summary().affected_cells") > 0
    _assert_nothing_clipped(page, "#sculpt-health-repair")
    page.screenshot(path=str(tmp_path / "repair-preview.png"))
    compare_feature(atlas_page, "world-basin-repair", locator=card)
    assert _hashes(world_dir) == before

    # Discard takes the stroke away; Undo would bring it back.
    card.get_by_role("button", name="Discard", exact=True).click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 0")
    assert "Discarded. Nothing was changed" in card.inner_text()
    assert not page.locator("#btn-undo-edit").is_disabled()
    assert _hashes(world_dir) == before

    # Preview again, then apply through the Sculptor's own rebuild review.
    finding = _finding(atlas_page, "inland sea is oddly round and compact")
    finding.get_by_role("button", name="Preview repair", exact=True).click()
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    assert page.evaluate("window.mapEditor.pendingEdits.elevation_nudges.length") == 1
    page.locator("#sculpt-health-repair").get_by_role("button", name="Apply", exact=True).click()
    dialog = page.locator("#text-input-modal:not(.hidden)")
    dialog.wait_for(state="visible", timeout=180_000)
    assert page.locator("#text-input-eyebrow").inner_text() == "Rebuild review"
    assert _hashes(world_dir) == before
    page.locator("#text-input-submit").click()

    def rebuilt():
        report = json.loads((world_dir / "simulation_health.json").read_text())
        return report if report.get("comparison", {}).get("attempted_repairs") else None

    wait_for_saved(rebuilt, "the rebuilt health report", timeout=600)
    page.wait_for_function("() => !state.isGenerating", timeout=600_000)
    report = rebuilt()
    attempt = report["comparison"]["attempted_repairs"][0]
    assert attempt["check_id"] == "terrain.compact_inland_seas"
    assert attempt["outcome"] in {"resolved", "reduced"}, attempt
    after = next(check for check in report["checks"] if check["id"] == "terrain.compact_inland_seas")
    assert after["status"] == "pass" or (
        after["evidence"]["circularity"] < sea["evidence"]["circularity"])

    # The panel says what came of it.
    _open(atlas_page)
    atlas_page.open_world_panel()
    outcome = page.locator(".health-repair-outcomes")
    outcome.scroll_into_view_if_needed()
    assert "Break up the basin outline" in outcome.inner_text()
    assert any(word in outcome.inner_text() for word in ("cleared", "reduced"))
    page.screenshot(path=str(tmp_path / "repaired.png"))


def test_a_setting_repair_is_previewed_beside_its_finding_and_discarded_unwritten(
        atlas_page, viewport, tmp_path):
    world_dir = _world(atlas_page)
    before = _hashes(world_dir)
    page = _open(atlas_page)
    previews = []
    page.on("request", lambda request: previews.append(request.post_data_json)
            if request.url.endswith("/health-repair") else None)
    card = page.locator("[data-health-repair-card='ecology.biome_speckle']")

    def preview():
        finding = _finding(atlas_page, "scattered as single specks")
        with page.expect_response("**/health-repair") as pending:
            finding.get_by_role("button", name="Preview repair", exact=True).click()
        estimate = pending.value.json()["estimate"]
        assert 0 < estimate["range_seconds"][0] <= estimate["range_seconds"][1]
        apply = card.get_by_role("button", name=f"Apply and rebuild · about {estimate['range_text']}", exact=True)
        expect(apply).to_be_enabled()
        expect(card.get_by_text(
            "This setting applies across the whole world and requires a full rebuild.")).to_be_visible()
        if estimate["basis"] == "reference":
            expect(card.get_by_text("Time is estimated on a reference computer.")).to_be_visible()
        page.wait_for_function("""() => document.querySelector(
          "[data-health-repair-card='ecology.biome_speckle']")?.textContent.includes('one more pass reaches')""")

    preview()
    assert previews == [{"check_id": "ecology.biome_speckle", "preview": True}]
    _assert_nothing_clipped(page, "[data-health-repair-card]")
    page.screenshot(path=str(tmp_path / "setting-preview.png"))
    if viewport["name"] == "compact":
        # A narrow window keeps the card in view; its own Show on map frames the reach.
        assert page.locator("#map-point-overlay .map-focus-area").count() == 0
    else:
        page.locator("#map-point-overlay .map-focus-area-edge").wait_for(state="attached")
    card.get_by_role("button", name="Discard", exact=True).click()
    card.wait_for(state="detached")
    assert page.locator("#map-point-overlay .map-focus-area").count() == 0
    assert _hashes(world_dir) == before

    # Again, and this time look at what it reaches on the map.
    preview()
    card.get_by_role("button", name="Show on map", exact=True).click()
    page.locator("#map-point-overlay .map-focus-area-edge").wait_for(state="attached")
    page.screenshot(path=str(tmp_path / "setting-reach.png"))
    assert len(previews) == 2
    assert _hashes(world_dir) == before



@pytest.mark.viewports("desktop", reason="review the measured warning and restore it in one desktop journey")
def test_warning_comparisons_measure_the_rebuilt_copy_and_restore_the_world(atlas_page, tmp_path):
    import numpy as np
    from playwright.sync_api import expect

    world_dir = _world(atlas_page)
    before = _hashes(world_dir)
    with np.load(world_dir / "world_data.npz") as saved:
        heights = saved["elevation"].copy()
    page = _open(atlas_page)
    modal = page.locator("#text-input-modal")
    reports = []
    page.on("response", lambda response: reports.append(response)
            if response.url.endswith("/rebuild-drafts") and response.request.method == "GET" else None)

    def begin(words, check_id):
        warning = _finding(atlas_page, words)
        if check_id.startswith("terrain"):
            warning.screenshot(path=str(tmp_path / "warning.png"))
        warning.get_by_role("button", name="Build repair comparison", exact=True).click()
        with page.expect_response(lambda response: response.url.endswith("/rebuild-drafts")
                                  and response.request.method == "POST") as start:
            modal.get_by_role("button", name="Build repair comparison", exact=True).click()
        assert start.value.ok, start.value.text()
        identifier = start.value.json()["draft_id"]
        card = page.locator(f'.rebuild-draft-card[data-id="{identifier}"]')
        expect(card).to_contain_text("Exact footprint", timeout=120_000)
        assert _hashes(world_dir) == before
        measured = next(row["report"]["warning_repair"] for response in reversed(reports)
                        for row in response.json()["drafts"] if row["id"] == identifier
                        and (row.get("report") or {}).get("warning_repair"))
        assert measured["check"] == check_id and measured["safe_to_apply"], measured
        return card, measured

    shore, shore_report = begin("inland sea is oddly round and compact", "terrain.compact_inland_seas")
    assert shore_report["elevation_cells"] > 0
    shore.locator('p').filter(has_text="Exact footprint").first.screenshot(path=str(tmp_path / "shore-footprint.png"))
    biome, biome_report = begin("scattered as single specks", "ecology.biome_speckle")
    assert biome_report["elevation_cells"] == 0
    assert biome_report["biome_cells"] > 0
    expect(biome).to_contain_text("Isolated biome cells")
    table = biome.locator("table").first
    assert_whole_words(table)
    # The expanded card is taller than the dock. Photograph what the author
    # sees at the table, without the sticky footer or the map behind the pane.
    table.evaluate("el => el.scrollIntoView({block: 'start', behavior: 'instant'})")
    pane = page.locator("#editor-toolbar .sculpt-scroll-content").filter(has=page.locator(".rebuild-draft-card"))
    compare_feature(atlas_page, "world-warning-repair-comparison", locator=pane)
    with np.load(world_dir / "world_data.npz") as saved:
        np.testing.assert_array_equal(saved["elevation"], heights)
    biome.locator('p').filter(has_text="Exact footprint").first.screenshot(path=str(tmp_path / "biome-footprint.png"))
    shore.get_by_role("button", name="Replace this world", exact=True).click()
    modal.get_by_role("button", name="Replace this world", exact=True).click()
    undo = page.get_by_role("button", name="Put the original back", exact=True)
    undo.wait_for(timeout=120_000)
    assert _hashes(world_dir)["world_data.npz"] != before["world_data.npz"]
    undo.click()
    modal.get_by_role("button", name="Put the original back", exact=True).click()
    wait_for_saved(lambda: _hashes(world_dir) == before, "The exact original after undo")

    (tmp_path / "warning-repair-receipt.json").write_text(json.dumps(
        {"shore": shore_report, "biome": biome_report}, indent=2))
