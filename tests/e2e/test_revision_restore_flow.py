"""Restoring an earlier revision from the dashboard reads the revision store."""

from __future__ import annotations

import json
import os
import shutil
import shrunken_grid
from browser_helpers import wait_until

import pytest


pytestmark = pytest.mark.e2e


def test_an_earlier_revision_written_before_the_store_restores(recovery_page, monkeypatch):
    from world import manifest as mf

    page = recovery_page.page
    world = recovery_page.server.data_root / "worlds" / "world_recovery_fixture"
    # The baseline as a world saved before the store wrote it: the
    # revision folder holds its own copies and no storage marker.
    first = world / "revisions" / "r0001"
    sidecar = json.loads((first / "revision.json").read_text(encoding="utf-8"))
    for name, digest in sidecar["file_digests"].items():
        shutil.copyfile(mf.object_path(str(world), digest), first / name)
    sidecar.pop("storage")
    mf.atomic_write_json(str(first / "revision.json"), sidecar)
    shutil.rmtree(world / "revisions" / "objects")
    baseline = {name: (world / name).read_bytes() for name in sidecar["file_digests"]}
    absent = not (world / "overrides.json").exists()

    # A later sculpt; recording it moves the baseline into the store.
    mf.atomic_write_json(str(world / "overrides.json"), {"elevation_nudges": [{
        "id": "later", "mode": "delta", "lat": 10, "lon": 10,
        "radius_km": 200, "delta_m": 300}]})
    mf.record_revision(str(world), kind="sculpt", label="Later sculpt")
    assert os.listdir(first) == ["revision.json"]

    # The rebuild after a restore is the ordinary pipeline, not under test
    # here; the restored files are.
    shrunken_grid.install_no_rebuild(monkeypatch)
    recovery_page.reload()
    page.get_by_role("button", name="Open Recovery Test World", exact=True).click()
    page.locator("#world-dashboard .eyebrow[data-active-revision='r0002']").wait_for(state="attached")
    dashboard = recovery_page.open_world_panel()
    dashboard.locator("details.revision-picker summary").click()
    dashboard.locator('[data-ui-action="restore-revision"][data-revision-id="r0001"]').click()
    modal = page.locator("#text-input-modal")
    modal.wait_for(state="visible")
    modal.get_by_role("button", name="Restore revision", exact=True).click()

    def revision_kinds():
        return [row["kind"] for row in (mf.load_manifest(str(world)) or {})["revisions"]]

    wait_until(lambda: revision_kinds()[-1:] == ["restore"],
               lambda: f"The restore (revisions: {revision_kinds()})", timeout=60)
    # The build runs in a process of its own and ends after the restore is saved.
    page.wait_for_function("() => !state.isGenerating", timeout=60000)
    kinds = revision_kinds()
    assert kinds[-2] == "pre_restore"
    for name, data in baseline.items():
        assert (world / name).read_bytes() == data, name
    assert (world / "overrides.json").exists() is not absent
    assert os.listdir(world / "revisions" / "r0004") == ["revision.json"]
