"""A region world backed up, brought back as a copy and updated (Delta V13).

A 50 x 50 mile Standard region world (a Sketch host planet and its region,
made as Create makes them, stamped as an older build's) is backed up. Its
backup carries the region's record, not its tiles, so the copy imported from
it opens by building its region again, and then opens on it. The copy is
updated to this version from the World overview: it is still a region world
afterwards, its region built on the updated world, and it opens on it, as
does the previous version the update kept.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

WORLD_ID = "world_region_lifecycle_journey"
NAME = "Fernhollow"
BRIEF = "a green county of farms and rivers"


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _region_world() -> Path:
    """The host planet at Sketch, stamped as Delta V12's, and its 50-mile
    region, built and settled."""
    from e2e.prebuilt import build_world
    from world import region_maps as rm
    from world import region_worlds as rw
    from world.build_stamp import GENERATOR_EPOCH, STAMP_FIELD
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, record_revision, update_manifest
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
    build_world(dataclasses.replace(cfg, seed=5150, out_dir=str(world_dir)),
                atlas_enabled=False, prepare_deferred_atlas=False)
    ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=5150, project_status="completed")
    record_revision(str(world_dir), kind="generate", label="Sketch",
                    resolved_config=_read(world_dir / "world_config.json"))
    # An older build's, so Update to this version is offered.
    config = _read(world_dir / "world_config.json")
    config[STAMP_FIELD] = {"app_version": "0.9.13", "release": "Delta V12",
                           "generator_epoch": GENERATOR_EPOCH - 1}
    (world_dir / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    size = rw.clean_size({"size": "50mi"})
    update_manifest(str(world_dir), {"name": NAME, "project_status": "completed",
                                     rw.MANIFEST_KEY: rw.host_record(size, "standard", BRIEF, "auto")})
    found = rw.search(str(world_dir), size, BRIEF, count=4)["candidates"]
    chosen = next(row for row in found if row["land_share"] > 0.3)
    made = rm.create_region(str(world_dir), {"kind": "centre", "lat": chosen["lat"],
                                             "lon": chosen["lon"], "width": size["width"],
                                             "height": size["height"], "unit": size["unit"]},
                            NAME)
    rw.record_choice(str(world_dir), made["id"], chosen["lat"], chosen["lon"], size, "standard")
    assert rw.rebuild_home(str(world_dir))["status"] == "generated"
    rebuild_index()
    return world_dir


def _wait_for_world_open(page):
    page.wait_for_function("""() => {
        const dashboard = document.getElementById('world-dashboard');
        return dashboard && dashboard.getAttribute('aria-busy') !== 'true';
    }""")


def _on_its_region(page, world_id: str, timeout: int = 60_000):
    page.wait_for_function(
        "id => state.activeWorldId === id && AtlasContinentMaps.instance.current()?.home === true",
        arg=world_id, timeout=timeout)


@pytest.fixture(autouse=True)
def region_lifecycle_worlds(atlas_server, isolated_library):
    """Let the browser capture failures and close before retiring its worlds."""
    from conftest import _stop_active_jobs
    from world.manager import rebuild_index

    worlds = atlas_server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    yield
    leaked = _stop_active_jobs()
    with atlas_server.request_lifecycle.quiesce():
        for path in worlds.iterdir():
            if path.is_dir() and (path.name not in before or path.name == WORLD_ID):
                shutil.rmtree(path)
        rebuild_index()
    if leaked:
        pytest.fail(f'This journey left active jobs (cancelled them): {leaked}', pytrace=False)


@pytest.mark.viewports('desktop', reason='real builds are the point; one viewport is enough')
@pytest.mark.merge_on_demand
def test_a_region_world_is_backed_up_imported_and_updated_as_a_region_world(atlas_page, tmp_path):
    _journey(atlas_page, tmp_path)


def _journey(atlas_page, tmp_path):
    from world import region_worlds as rw
    from world.manifest import load_manifest
    from world.paths import worlds_root
    from world.project_backup import export_project_backup
    page = atlas_page.page
    world_dir = _region_world()
    region = _read(world_dir / "world.json")[rw.MANIFEST_KEY]["region"]

    # The backup holds the region's record and its Library card, not its tiles.
    archive = export_project_backup(str(world_dir), output_path=str(tmp_path / "region.cartovox"))
    with zipfile.ZipFile(archive) as packed:
        assert sorted(name for name in packed.namelist() if name.startswith("project/regions/")) == [
            f"project/regions/{region}/{file}" for file in ("card.json", "card.png", "region.json")]
    card_picture = (world_dir / "regions" / region / "card.png").read_bytes()

    # Imported as a copy, it builds its region again and opens on it.
    atlas_page.reload()
    with page.expect_response(lambda response: response.request.method == "POST"
                              and response.url.endswith("/api/project-backup/import")) as response:
        page.locator("#project-backup-file").set_input_files(archive)
    assert response.value.status == 201
    page.locator("#tab-studio.active").wait_for()
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('(Imported)')")
    copy_id = page.evaluate("state.activeWorldId")
    assert copy_id != WORLD_ID
    copy_dir = Path(worlds_root()) / copy_id
    # The copy's card is its region's picture, not its planet's, from the
    # moment it arrives (the card travelled in the backup).
    shown = page.request.get(f"{atlas_page.server.url}/api/worlds/{copy_id}/region-world/picture")
    assert shown.ok and shown.body() == card_picture
    _on_its_region(page, copy_id, timeout=300_000)
    manifest = load_manifest(str(copy_dir))
    name = manifest["name"]
    assert manifest[rw.MANIFEST_KEY]["region"] == region
    assert rw.library_summary(copy_id, str(copy_dir), manifest)["status"] == "ready"
    _wait_for_world_open(page)

    # Update to this version, from the World overview.
    dashboard = atlas_page.open_world_panel()
    row = dashboard.locator("#world-version-update")
    row.wait_for(state="visible")
    row.get_by_role("button", name="Update to this version", exact=True).click()
    page.locator("#text-input-modal:not(.hidden)").wait_for()
    page.locator("#text-input-modal .modal-foot").get_by_role(
        "button", name="Keep a copy and rebuild", exact=True).click()
    page.wait_for_function("() => typeof state !== 'undefined' && !state.isGenerating",
                           timeout=600_000)
    step = page.locator("#generation-step-text").inner_text()
    assert step.startswith("Updated to "), step

    # Still a region world: its region rebuilt on the updated world.
    manifest = load_manifest(str(copy_dir))
    assert manifest[rw.MANIFEST_KEY]["region"] == region
    assert rw.library_summary(copy_id, str(copy_dir), manifest)["status"] == "ready"
    record = _read(copy_dir / "version_update.json")
    assert record["region"]["region"] == region and record["region"]["status"] == "generated"
    # It opens on its region from the Library...
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {name}", exact=True).first.click()
    _on_its_region(page, copy_id)
    _wait_for_world_open(page)
    # ...and so does the previous version the update kept.
    dashboard = atlas_page.open_world_panel()
    row = dashboard.locator("#world-version-update").filter(has_text="Updated from Delta V12 to ")
    row.wait_for(state="visible", timeout=60_000)
    row.get_by_role("button", name="Open previous version", exact=True).click()
    _on_its_region(page, record["kept"]["world_id"])
    _wait_for_world_open(page)
