"""Update to this version (tester request, Delta V6).

"Make an option to regenerate with the new version so I don't have to make
the map again every time."

This builds a small world at Sketch, names some of its towns and writes a
settlement's history, and stamps it as Delta V4's (an older generator). The
World overview offers **Update to this version**; the confirmation says how
long, what the generator changed and the name of the copy it keeps; the
update runs in the build window. Afterwards the world is this build's (the
offer and the generator notice are gone), its names and notes are where they
were, and the previous version is a separate Library world that says whose it
is. A second journey starts "Update all" in the Library and stops it: the
world is left as it was and no copy remains.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from browser_helpers import wait_until
from conftest import _remove_fixture_tree

pytestmark = pytest.mark.e2e

WORLD_ID = "world_version_update_journey"
OTHER_ID = "world_version_update_other"


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _build_world(world_id: str, name: str, seed: int) -> Path:
    from e2e.prebuilt import build_world
    from studio_routes.world_mutations import lock_names
    from world.build_stamp import GENERATOR_CHANGES, STAMP_FIELD
    from world.generation_quality import enforce_studio_quality
    from world.lore_override import get_lore_overrides, save_lore_overrides
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, record_revision, update_manifest
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / world_id
    pristine = Path(worlds_root()).parent / f"{world_id}.pristine"
    if not pristine.exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=seed, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=world_id, seed=seed,
                        project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=_read(world_dir / "world_config.json"))
        cities = _read(world_dir / "world_summary.json")["names"]["cities"]
        capitals = sorted(key for key in cities if key.startswith("C"))[:3]
        lock_names(str(world_dir), [{"entity_id": f"cities:{key}",
                                     "selected": f"Ashvale {key}"} for key in capitals])
        lore = get_lore_overrides(str(world_dir))
        lore.setdefault("settlements", {})[capitals[0]] = {
            "history": "The old seat, rebuilt after the flood."}
        save_lore_overrides(str(world_dir), lore)
        update_manifest(str(world_dir), {"name": name, "project_status": "completed"})
        config = _read(world_dir / "world_config.json")
        # The epoch Delta V4 really shipped: one before Delta V5's first
        # generator change. (GENERATOR_EPOCH - 1 stopped meaning "Delta V4"
        # once Delta V7 bumped the epoch several times.)
        delta_v4_epoch = next(since for since, release, _ in GENERATOR_CHANGES
                              if release == "Delta V5") - 1
        config[STAMP_FIELD] = {"app_version": "0.9.5", "release": "Delta V4",
                               "generator_epoch": delta_v4_epoch}
        (world_dir / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
        manifest = _read(world_dir / "world.json")
        manifest["created_with"] = config[STAMP_FIELD]
        (world_dir / "world.json").write_text(json.dumps(manifest), encoding="utf-8")
        shutil.copytree(world_dir, pristine)
    else:
        shutil.rmtree(world_dir, ignore_errors=True)
        shutil.copytree(pristine, world_dir)
    rebuild_index()
    return world_dir


def _kept_copies() -> list[Path]:
    from world.paths import worlds_root
    found = []
    for folder in Path(worlds_root()).iterdir():
        manifest = folder / "world.json"
        if manifest.is_file() and _read(manifest).get("kept_version"):
            found.append(folder)
    return found


def _leave(atlas_page) -> None:
    """Close the page before the worlds it shows are deleted.

    An open world, or the Library showing its cards, keeps reading lazily
    (places, regions, the lore map, card pictures); a read that lands after
    the folder is gone is a 404 in the console, which the strict collectors
    fail the journey on, and on a loaded machine one often landed. Going to
    another page only started new reads, so the page closes. Called at the
    end of a journey that passed; a failed one keeps its page for the
    screenshot and trace.
    """
    atlas_page.page.close()


def _clean() -> None:
    from world.manager import rebuild_index
    from world.paths import worlds_root
    # The server can still be landing a file in the previous version the
    # journey last opened (its page is closed, its requests are not), which
    # fails a bare rmtree with "Directory not empty"; the harness retries.
    for folder in _kept_copies():
        _remove_fixture_tree(folder)
    for world_id in (WORLD_ID, OTHER_ID):
        shutil.rmtree(Path(worlds_root()) / world_id, ignore_errors=True)
    rebuild_index()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _wait_for_world_open(page):
    # A title arrives before the catalogue and panels. The loading indicator
    # covers the final drawer reset as well, so inspect/open the drawer only
    # after that work finishes.
    page.wait_for_function("""() => {
        const dashboard = document.getElementById('world-dashboard');
        return dashboard && dashboard.getAttribute('aria-busy') !== 'true';
    }""")


def _open(atlas_page, name: str):
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {name}", exact=True).first.click()
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function(
        f"document.getElementById('active-world-title')?.textContent?.includes({json.dumps(name)})")
    _wait_for_world_open(page)
    return atlas_page.open_world_panel()


@pytest.mark.viewports('desktop', reason="one real rebuild is the point; the row's layout is covered by the module tests")
def test_a_world_an_older_build_made_is_updated_and_its_previous_version_kept(atlas_page):
    page = atlas_page.page
    _clean()
    try:
        world_dir = _build_world(WORLD_ID, "Ashvale Journey", 4242)
        old_npz = _sha(world_dir / "world_data.npz")
        dashboard = _open(atlas_page, "Ashvale Journey")

        row = dashboard.locator("#world-version-update")
        row.wait_for(state="visible")
        assert "Made with Delta V4" in row.inner_text()
        # The generator finding is not said twice.
        assert "Made with an earlier" not in dashboard.inner_text()
        row.get_by_role("button", name="Update to this version", exact=True).click()

        page.locator("#text-input-modal:not(.hidden)").wait_for()
        from desktop.version import RELEASE_NAME
        assert page.locator("#text-input-title").inner_text() == (
            f"Rebuild Ashvale Journey in {RELEASE_NAME}?")
        # The time it takes leads; the rest is a block the dialog also reads
        # out with its description.
        lead = page.locator("#text-input-description").inner_text()
        assert lead.endswith(".") and "\n" not in lead
        notes = page.locator("#version-update-notes")
        assert "version-update-notes" in page.locator("#text-input-modal").get_attribute(
            "aria-describedby")
        description = notes.inner_text()
        assert "Continents, coasts, rivers and lakes may move." in description
        # ...the newest eight changes as lists under their releases' names,
        # and the older rest counted, pointing at the release notes.
        # The plan excludes changes for other world kinds (425613c35).
        from world.build_stamp import changes_since
        lacking = changes_since(_read(world_dir / "world_config.json"))
        assert not notes.locator('details').evaluate('el => el.open')
        assert page.locator('#text-input-modal .modal-foot').get_by_role('button', name='Cancel').evaluate('el => el === document.activeElement')
        notes.locator('summary').click()
        headings = notes.locator("h3").all_inner_texts()
        assert headings[0] == lacking[-1]["release"]
        first = notes.locator("section").first.locator("li").first.inner_text()
        assert first == lacking[-1]["text"]
        assert notes.locator("li").count() == 8
        assert notes.locator(".version-update-more").inner_text() == (
            f"…and {len(lacking) - 8} more changes (see Settings › Release notes)")
        notes.locator('summary').click()
        # The collapsed dialog fits without a scrollbar.
        body = page.locator("#text-input-modal .modal-body")
        assert body.evaluate("node => node.scrollHeight <= node.clientHeight + 1")
        box = page.locator("#text-input-form").bounding_box()
        viewport = page.viewport_size
        if box and viewport:
            assert box["y"] >= 0 and box["y"] + box["height"] <= viewport["height"]
        assert "stays in your Library as “Ashvale Journey (Delta V4)”." in description
        page.locator("#text-input-modal .modal-foot").get_by_role(
            "button", name="Keep a copy and rebuild", exact=True).click()

        page.wait_for_function("() => typeof state !== 'undefined' && !state.isGenerating",
                               timeout=600_000)
        step = page.locator("#generation-step-text").inner_text()
        assert step.startswith("Updated to "), step
        assert "“Ashvale Journey (Delta V4)”" in step
        view = page.locator("#btn-view-generated-world")
        if view.is_visible():
            view.click()
        _wait_for_world_open(page)

        from world.publication_work import wait
        assert wait(world_dir)
        # The world is this build's now: same id and name, stamp current.
        from world.build_stamp import current_stamp, world_generator_notice
        config = _read(world_dir / "world_config.json")
        assert config["made_with"] == current_stamp()
        assert world_generator_notice(str(world_dir)) is None
        manifest = _read(world_dir / "world.json")
        assert manifest["name"] == "Ashvale Journey"
        assert manifest["revisions"][-1]["kind"] == "version_update"

        # Names and the written history are on their places or in review.
        cities = _read(world_dir / "world_summary.json")["names"]["cities"]
        record = _read(world_dir / "version_update.json")
        report = record["report"]
        assert report["names"]["yours"] == 3
        assert report["names"]["kept"] + report["names"]["waiting"] >= 3
        assert sum(1 for value in cities.values() if value.startswith("Ashvale C")) \
            == report["names"]["kept"]

        # The previous version is a separate world, the old one byte for byte.
        kept = _kept_copies()
        assert len(kept) == 1
        assert _sha(kept[0] / "world_data.npz") == old_npz
        assert _read(kept[0] / "world.json")["name"] == "Ashvale Journey (Delta V4)"

        # The overview says what happened and opens the previous version.
        # (The finished world is read again a moment after the job ends.)
        dashboard = atlas_page.open_world_panel()
        row = dashboard.locator("#world-version-update").filter(
            has_text="Updated from Delta V4 to ")
        row.wait_for(state="visible", timeout=60_000)
        row.get_by_role("button", name="Open previous version", exact=True).click()
        page.wait_for_function(
            "document.getElementById('active-world-title')?.textContent?.includes('(Delta V4)')")
        _wait_for_world_open(page)
        dashboard = atlas_page.open_world_panel()
        dashboard.locator("#world-version-update").filter(
            has_text="Previous version of Ashvale Journey").wait_for()
        assert dashboard.locator('[data-ui-action="update-world-version"]').count() == 0

        # The Library: the updated world offers nothing; its copy says what it is.
        page.locator('.workspace-btn[data-workspace="home"]').click()
        grid = page.locator("#archive-grid")
        updated_card = grid.locator("article.world-card").filter(
            has=page.locator(".card-title", has_text="Ashvale Journey")).filter(
            has_not_text="(Delta V4)")
        updated_card.wait_for()
        assert updated_card.locator('[data-ui-action="update-world-version"]').count() == 0
        kept_card = grid.locator("article.world-card").filter(has_text="Ashvale Journey (Delta V4)")
        updated_card.locator('[data-card-more]').click()
        updated_card.locator('.card-more-menu [data-world-details]').click()
        drawer = page.locator('#library-details')
        assert RELEASE_NAME in drawer.locator('dt:text-is("Last built with") + dd').inner_text()
        assert 'Delta V4' in drawer.locator('dt:text-is("Created with") + dd').inner_text()
        drawer.locator('[data-world-details]').click()
        assert 'Delta V4' in drawer.locator('dt:text-is("Last built with") + dd').inner_text()
        drawer.locator('[data-world-details]').click()
        assert drawer.locator('h2').inner_text() == 'Ashvale Journey'
        drawer.locator('[data-close-details]').click()
        assert kept_card.locator('[data-ui-action="update-world-version"]').count() == 0
        _leave(atlas_page)
    finally:
        _clean()


def test_a_failed_update_can_use_its_kept_previous_version(atlas_page):
    from world import version_update
    from world.manager import invalidate_search_index, rebuild_index
    from world.manifest import update_manifest

    page = atlas_page.page
    _clean()
    try:
        world_dir = _build_world(WORLD_ID, "Ashvale Recovery", 4242)
        # The module's shared pristine cache may have the earlier test's
        # Library name; this recovery case chooses its own name explicitly.
        update_manifest(str(world_dir), {"name": "Ashvale Recovery"})
        original = _sha(world_dir / "world_data.npz")
        kept_id = WORLD_ID + "_recovery_kept"
        kept_dir = world_dir.parent / kept_id
        version_update.keep_previous_version(
            str(world_dir), str(kept_dir), kept_id, "Ashvale Recovery (Delta V4)")
        update_manifest(str(world_dir), {"project_status": "incomplete"})
        (world_dir / "world_data.npz").write_bytes(b"failed updated archive")
        rebuild_index()
        invalidate_search_index()
        dashboard = _open(atlas_page, "Ashvale Recovery (Delta V4)")
        dashboard.get_by_role("button", name="Use this version", exact=True).click()
        dialog = page.locator("#text-input-modal:not(.hidden)")
        dialog.wait_for()
        with page.expect_response(lambda response:
                response.url.endswith(f"/api/worlds/{kept_id}/version-update")
                and response.request.method == "POST") as received:
            dialog.locator(".modal-foot").get_by_role(
                "button", name="Use this version", exact=True).click()
        assert received.value.status == 200
        page.wait_for_function("id => state.activeWorldId === id", arg=WORLD_ID)
        page.wait_for_function(
            "document.getElementById('active-world-title')?.textContent === 'Ashvale Recovery'")
        assert _sha(world_dir / "world_data.npz") == original
        assert _read(world_dir / "world.json")["project_status"] == "completed"
        assert not kept_dir.exists()
        assert page.locator("#active-world-title").inner_text() == "Ashvale Recovery"
        # Finish the newly opened preview before removing the fixture;
        # recovery itself is exercised while old-world reads may be running.
        page.wait_for_function("""() => {
            const image = document.getElementById('active-map-img');
            return image?.complete && image.naturalWidth > 0 && !state.mapDetailPending;
        }""", timeout=60_000)
        _leave(atlas_page)
    finally:
        _clean()


@pytest.mark.viewports('desktop', reason='a real rebuild is the point')
def test_update_all_runs_one_at_a_time_and_stopping_leaves_the_world_as_it_was(atlas_page):
    page = atlas_page.page
    _clean()
    try:
        worlds = [_build_world(WORLD_ID, "Ashvale Journey", 4242),
                  _build_world(OTHER_ID, "Harrow Journey", 5151),
                  atlas_page.server.world_dir]

        def files(folder):
            return {path.name: _sha(path) for path in folder.iterdir() if path.is_file()}

        before = [files(folder) for folder in worlds]
        atlas_page.reload()
        strip = page.locator("#library-version-updates")
        page.locator("#btn-update-all-worlds").wait_for()
        assert not strip.is_visible()
        page.locator("#btn-update-all-worlds").click()
        page.locator("#text-input-modal:not(.hidden)").wait_for()
        assert page.locator("#text-input-title").inner_text().startswith("Update ")
        description = page.locator("#text-input-description").inner_text()
        assert description.startswith("One at a time")
        notes = page.locator("#version-update-notes").inner_text()
        assert "Each world is first kept as it is now, as a copy in your Library." in notes
        page.locator("#text-input-modal .modal-foot .btn-primary").click()

        stop = strip.get_by_role("button", name="Stop", exact=True)
        stop.wait_for(timeout=30_000)
        assert "Updating 1 of" in strip.inner_text()
        stop.click()
        strip.filter(has_text="Stopped.").wait_for(timeout=600_000)
        assert "is unchanged" in strip.inner_text()

        # Whichever world was updating is as it was, the next never started,
        # and no copy is left. (The cancel lands before anything is written;
        # only the manifest's status went to "editing" and back.)
        wait_until(lambda: _kept_copies() == [], "Removing the kept copies", timeout=30)
        for folder, old in zip(worlds, before):
            new = files(folder)
            assert {name for name in old if old[name] != new.get(name)} <= {"world.json"}, folder
            assert _read(folder / "world.json")["project_status"] == "completed"
        _leave(atlas_page)
    finally:
        _clean()
