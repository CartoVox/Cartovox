"""Recoverable and permanent deletion, confined to one disposable fixture."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


def _confirm(page, label: str) -> None:
    modal = page.locator("#text-input-modal")
    modal.wait_for(state="visible")
    submit = modal.get_by_role("button", name=label, exact=True)
    expect(modal.locator(".modal-foot [data-cancel-text-input]")).to_be_focused()
    submit.click()
    modal.wait_for(state="hidden")


def test_trash_restore_and_permanent_delete_are_honest(recovery_page):
    page = recovery_page.page
    recovery_card = page.locator("article.world-card").filter(
        has_text="Recovery Test World")
    recovery_card.wait_for(state="visible")

    recovery_card.locator('[data-card-more]').click()
    recovery_card.get_by_role("menuitem", name="Move to trash").click()
    assert page.locator("#text-input-title").inner_text() == (
        "Move Recovery Test World to the Trash?")
    assert page.locator("#text-input-description").inner_text() == (
        "You can restore it from the Trash for 30 days.")
    _confirm(page, "Move to trash")
    recovery_card.wait_for(state="detached")

    trash_row = page.locator("#trash-list .trash-row").filter(
        has_text="Recovery Test World")
    trash_row.wait_for(state="visible")
    assert "recoverable" in page.locator("#trash-status").inner_text()
    # Restoring moves a folder; while the server does that the button says
    # so instead of sitting there as if the click had missed.
    held = []
    page.route("**/api/trash/restore", lambda route: held.append(route))
    restore = trash_row.get_by_role("button", name="Restore", exact=True)
    restore.click()
    page.wait_for_function(
        "() => document.querySelector('[data-trash-restore][aria-busy=\"true\"]"
        " .busy-spinner') !== null")
    busy = page.locator("[data-trash-restore][aria-busy='true']")
    assert busy.is_disabled()
    assert "Restoring…" in busy.inner_text()
    assert held, "the restore request was not sent"
    held[0].continue_()
    page.unroute("**/api/trash/restore")
    recovery_card.wait_for(state="visible")
    page.locator("#trash-status").filter(
        has_text="Restored to the library.").wait_for(state="visible")

    recovery_card.locator('[data-card-more]').click()
    recovery_card.get_by_role("menuitem", name="Move to trash").click()
    _confirm(page, "Move to trash")
    trash_row.wait_for(state="visible")
    trash_row.get_by_role(
        "button", name="Delete permanently", exact=True).click()
    assert page.locator("#text-input-title").inner_text().startswith(
        "Permanently delete")
    # Enter on the initial selection must leave the recoverable copy intact.
    page.keyboard.press("Enter")
    expect(page.locator("#text-input-modal")).to_be_hidden()
    expect(trash_row).to_be_visible()
    trash_row.get_by_role("button", name="Delete permanently", exact=True).click()
    _confirm(page, "Delete permanently")
    trash_row.wait_for(state="detached")
    # Other journeys may have left their own disposable projects in Trash.
    # Empty Trash reflects the whole list, not just this fixture's removal.
    remaining = page.locator("#trash-list .trash-row").count()
    assert page.locator("#btn-trash-empty").is_disabled() == (remaining == 0)


def test_interrupted_world_rebuilds_from_library_with_writing_kept(atlas_page):
    """Real HTTP job, generator, publication gate and Library completion."""
    import json
    import shutil
    from dataclasses import replace
    from e2e.prebuilt import build_world
    from world.config import CONFIG
    from world.manifest import ensure_manifest, record_revision, update_manifest, load_manifest
    from world.publication import begin, writing, verify
    from world.jobs import REGISTRY

    world_id = "world_publication_recovery_journey"
    world = atlas_page.server.data_root / "worlds" / world_id
    try:
        cfg = replace(CONFIG, seed=24681357, width=180, height=90, out_dir=str(world),
                      moisture_iterations=20, current_iterations=40, erosion_passes=1,
                      n_cradles=4, n_secondary=6, n_towns=40, fantasy_enabled=False,
                      generate_city_maps=False)
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world), world_id=world_id, seed=cfg.seed,
                        name="Recovery Trial", project_status="completed")
        record_revision(str(world), kind="generate", label="Before interruption",
                        resolved_config=json.loads((world / "world_config.json").read_text()))
        from world.lore_override import get_lore_overrides, save_lore_overrides
        edits = get_lore_overrides(str(world))
        edits["renames"]["world"] = "Recovery Trial"
        save_lore_overrides(str(world), edits)
        note = world / "codex/Author_Notes.md"
        note.write_text("Keep the harbour's founding story exactly as I wrote it.")
        begin(world)
        # A kept copy of the finished world would put it back on the next
        # Library read (world/publication_rollback.py); without one, as when
        # the disk had no room for it, the author rebuilds from the Library.
        shutil.rmtree(world / ".publication-rollback")
        writing(world)
        (world / "WORLDBOOK.md").write_text("An interrupted output, not a complete world")
        assert not verify(world)["verified"]

        page = atlas_page.page
        atlas_page.reload()
        card = page.locator("article.world-card").filter(has_text="Recovery Trial")
        card.get_by_role("button", name="Rebuild saved world", exact=True).wait_for(state="visible")
        assert "could not be verified" in card.inner_text()
        assert not card.get_by_role("button", name="Open", exact=True).count()
        if atlas_page.viewport["name"] == "compact":
            atlas_page.set_theme("light")
        rebuild = card.get_by_role("button", name="Rebuild saved world", exact=True)
        rebuild.scroll_into_view_if_needed()
        bounds = rebuild.bounding_box()
        assert bounds and bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= atlas_page.viewport["width"]
        rebuild.click()
        assert "Your writing and notes are kept" in page.locator("#text-input-modal").inner_text()
        _confirm(page, "Rebuild")
        strip = page.locator("#library-version-updates")
        strip.filter(has_text="Rebuilding Recovery Trial").wait_for(state="visible")
        strip.filter(has_text="Rebuilt Recovery Trial").wait_for(state="visible", timeout=120_000)
        assert "previous version" not in strip.inner_text()
        card.locator(".card-media-open").wait_for(state="visible")
        # The map becomes usable before the remaining products are sealed.
        from world.publication_work import wait
        assert wait(world)
        assert verify(world)["verified"], verify(world)
        manifest = load_manifest(str(world))
        assert manifest["project_status"] == "completed"
        assert manifest["revisions"][-1]["kind"] == "rebuild_recovery"
        assert note.read_text() == "Keep the harbour's founding story exactly as I wrote it."
        assert "An interrupted output" not in (world / "WORLDBOOK.md").read_text()
    finally:
        # Do not delete a fixture while its worker still owns the folder.
        from browser_helpers import wait_until
        try:
            wait_until(lambda: REGISTRY.jobs.get(world_id, {}).get("status") not in {"running", "queued"},
                       "The worker's end", timeout=120)
        except AssertionError:
            pass  # a worker still running keeps its registry row, below
        if REGISTRY.jobs.get(world_id, {}).get("status") not in {"running", "queued"}:
            with REGISTRY.lock:
                REGISTRY.jobs.pop(world_id, None)
            shutil.rmtree(world, ignore_errors=True)
