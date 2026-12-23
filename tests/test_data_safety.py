"""Nothing a tester saved may be destroyed by a failure, a stale client, or
a click that did not ask.

Each test here reproduces a way a world could be lost before the fix and
asserts the file, the seed or the atlas survives:

* the numerical archive was written in place, so a mid-write failure left
  a short archive that loaded happily with two members;
* a sculpt wiped the atlas folder before drawing, then swallowed the error
  and reported the world complete;
* re-simulation took the seed from the request, defaulting to a constant;
* an unreadable overrides file loaded as "no edits" and the next save made
  that true;
* re-simulation could not be cancelled at all, although the pipeline
  honoured cancellation at every phase boundary;
* three destructive buttons acted on a single unconfirmed click.
"""

from __future__ import annotations

from app_composition_probe import run_app_sections


import io
import json
import os
import zipfile
import re
import threading
from pathlib import Path

import numpy as np
import pytest

from studio_routes.world_mutations import dispatch_world_mutation_route
from studio_routes.world_read import dispatch_world_read_route
from world.jobs import (
    GenerationCancelled, JobLaunch, JobRegistry, MemoryGate,
)
from world.lore_override import get_lore_overrides, save_lore_overrides
from world.manifest import (
    UnreadableProjectFile, atomic_savez_compressed, ensure_manifest,
    preserve_unreadable_json,
)
from world.override import get_world_overrides, save_world_overrides
from world.plates import (
    commit_plate_dir, discard_plate_dir, relocate_plate_records,
    reset_plate_dir, staging_plate_dir,
)


ROOT = Path(__file__).resolve().parents[1]
WORLD_ID = "world_safety"


class _Explodes:
    """An array-like whose conversion fails part-way through an archive."""

    def __array__(self, dtype=None, copy=None):
        raise MemoryError("simulated allocation failure")


# --- 1. the archive is never truncated ------------------------------------

def test_a_failed_archive_write_leaves_the_previous_archive_intact(tmp_path):
    target = tmp_path / "world_data.npz"
    atomic_savez_compressed(str(target), a=np.arange(3), b=np.ones((2, 2)))
    with np.load(target) as first:
        assert sorted(first.files) == ["a", "b"]
    before = target.read_bytes()

    with pytest.raises(MemoryError):
        atomic_savez_compressed(str(target), a=np.arange(3), c=_Explodes())

    assert target.read_bytes() == before, "the live archive was touched"
    with np.load(target) as after:
        assert sorted(after.files) == ["a", "b"]
    leftovers = [name for name in os.listdir(tmp_path) if name != target.name]
    assert leftovers == [], f"temporary files left behind: {leftovers}"


def test_the_archive_is_byte_for_byte_what_numpy_writes(tmp_path):
    # Its members are compressed side by side; the file must not change.
    rng = np.random.default_rng(3)
    arrays = {"big": rng.normal(size=2_300_000),  # more than one 16 MiB chunk
              "levels": rng.integers(-40, 40, size=(360, 720)).astype(np.int16),
              "land": rng.random((360, 720)) > 0.6,
              "columns": np.asfortranarray(rng.random((50, 70))),
              "strided": rng.random((90, 90))[::2, ::3],
              "names": np.array(["Ulndum", "Ost", ""]),
              "empty": np.zeros((0, 4)), "scalar": np.float32(2.5)}
    arrays.update({f"field_{n}": rng.random((60, 120)) for n in range(14)})
    # As np.savez_compressed writes them, one by one, at the level a world is
    # saved at (it has no way to say one).
    expected = io.BytesIO()
    with zipfile.ZipFile(expected, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for name, value in arrays.items():
            with archive.open(f"{name}.npy", "w", force_zip64=True) as member:
                np.lib.format.write_array(member, np.asanyarray(value), allow_pickle=False)
    target = tmp_path / "world_data.npz"
    atomic_savez_compressed(str(target), **arrays)
    assert target.read_bytes() == expected.getvalue()
    # A Low memory build writes them one at a time: the same file.
    from world.generation_performance import worker_limit
    with worker_limit(1):
        atomic_savez_compressed(str(target), **arrays)
    assert target.read_bytes() == expected.getvalue()


def test_a_successful_archive_write_replaces_the_file_completely(tmp_path):
    target = tmp_path / "world_data.npz"
    atomic_savez_compressed(str(target), old=np.zeros(4))
    atomic_savez_compressed(str(target), new=np.ones(4))
    with np.load(target) as archive:
        assert archive.files == ["new"]
    assert [name for name in os.listdir(tmp_path)] == [target.name]


def test_rebuilding_the_browser_fixture_keeps_its_existing_archive_readable(tmp_path, monkeypatch):
    from tests.professionalization_world import build_professionalization_world
    from world import manifest

    target = build_professionalization_world(tmp_path) / "world_data.npz"
    before = target.read_bytes()
    write = manifest.savez_compressed
    observed = []

    def check_partial_write(handle, arrays):
        handle.write(b"unfinished archive")
        handle.flush()
        assert target.read_bytes() == before
        with np.load(target, allow_pickle=False) as live:
            observed.append(live["land"].shape)
        handle.seek(0)
        handle.truncate()
        write(handle, arrays)

    monkeypatch.setattr(manifest, "savez_compressed", check_partial_write)
    build_professionalization_world(tmp_path)
    assert observed == [(24, 48)]
    assert target.read_bytes() == before


def test_the_pipeline_writes_the_archive_through_the_atomic_helper():
    source = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    assert 'np.savez_compressed(\n            f"{o}/world_data.npz"' not in source
    assert 'atomic_savez_compressed(f"{o}/world_data.npz"' in source
    assert 'savez_compressed(f"{o}/world_data.npz"' not in source.replace(
        'atomic_savez_compressed(f"{o}/world_data.npz"', "")


# --- 2. the seed is the world's --------------------------------------------

def _world(root: Path, *, seed: int | None = 991) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    config = {"width": 720, "height": 360}
    if seed is not None:
        config["seed"] = seed
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    return world


def test_resimulation_refuses_a_world_whose_seed_is_unknown(tmp_path):
    from studio_routes.jobs import dispatch_job_route

    _world(tmp_path, seed=None)
    launches = []
    response = dispatch_job_route(
        f"/api/worlds/{WORLD_ID}/resimulate", body={"overrides": {}},
        worlds_root=str(tmp_path),
        context={"worlds_root": lambda: str(tmp_path),
                 "launch": lambda spec: launches.append(spec) or ({}, 200)})
    assert response.status == 409 and response.body["reason"] == "no_seed"
    assert launches == []

    erosion = dispatch_job_route(
        f"/api/worlds/{WORLD_ID}/erosion-lab/accept",
        body={"settings": {"strength": 1.0}}, worlds_root=str(tmp_path),
        context={"worlds_root": lambda: str(tmp_path),
                 "launch": lambda spec: launches.append(spec) or ({}, 200)})
    assert erosion.status == 409 and erosion.body["reason"] == "no_seed"
    assert launches == []

    climate = dispatch_job_route(
        f"/api/worlds/{WORLD_ID}/climate-apply",
        body={"changes": {"global_temperature_change_c": 5}}, worlds_root=str(tmp_path),
        context={"worlds_root": lambda: str(tmp_path),
                 "launch": lambda spec: launches.append(spec) or ({}, 200)})
    assert climate.status == 409 and climate.body["reason"] == "no_seed"
    assert launches == []


def test_rebuild_routes_no_longer_fall_back_to_a_default_seed():
    """A fresh generation may default its seed; a rebuild of a saved world may not."""
    source = (ROOT / "studio_routes" / "jobs.py").read_text(encoding="utf-8")
    assert 'int(body.get("seed", 60613))' not in source
    assert 'saved.get("seed", body.get("seed", 60613))' not in source
    resimulate = source[source.index("def post_resimulate("):]
    resimulate = resimulate[:resimulate.index("\ndef ")]
    assert "seed = saved_world_seed(world_dir)" in resimulate
    erosion = source[source.index("def post_erosion_accept("):]
    erosion = erosion[:erosion.index("\ndef ")]
    assert "seed = saved_world_seed(world_dir)" in erosion


# --- 3. the atlas survives a failed sculpt ---------------------------------

def _touch(path: Path, content: bytes = b"png") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_staged_plates_replace_the_live_ones_only_on_commit(tmp_path):
    final = tmp_path / "plates"
    _touch(final / "01_world.png", b"old world")
    _touch(final / "02_north.png", b"old north")
    staging = Path(staging_plate_dir(str(final)))
    assert staging == tmp_path / "plates.staging"
    reset_plate_dir(str(staging))
    _touch(staging / "01_world.png", b"new world")

    # Discarding the staging folder is what a failure does: nothing moves.
    discard_plate_dir(str(staging))
    assert not staging.exists()
    assert (final / "01_world.png").read_bytes() == b"old world"
    assert (final / "02_north.png").read_bytes() == b"old north"

    reset_plate_dir(str(staging))
    _touch(staging / "01_world.png", b"new world")
    commit_plate_dir(str(staging), str(final))
    assert not staging.exists() and not (tmp_path / "plates.old").exists()
    assert sorted(os.listdir(final)) == ["01_world.png"]
    assert (final / "01_world.png").read_bytes() == b"new world"


def test_commit_works_when_no_live_plate_folder_exists_yet(tmp_path):
    final = tmp_path / "plates"
    staging = Path(staging_plate_dir(str(final)))
    _touch(staging / "01_world.png")
    commit_plate_dir(str(staging), str(final))
    assert os.listdir(final) == ["01_world.png"]


def test_plate_records_are_relocated_from_staging_to_the_live_folder():
    records = [
        {"path": os.path.join("plates.staging", "01_world.png")},
        {"path": os.path.join("plates.staging", "01_world-unlabelled.png")},
        {"path": os.path.join("plates", "untouched.png")},
        {"path": "elsewhere.png"},
    ]
    relocate_plate_records(records, "/w/plates.staging", "/w/plates")
    assert [row["path"] for row in records] == [
        os.path.join("plates", "01_world.png"),
        os.path.join("plates", "01_world-unlabelled.png"),
        os.path.join("plates", "untouched.png"),
        "elsewhere.png",
    ]


def test_the_sculpt_pipeline_never_wipes_the_live_atlas_before_drawing():
    source = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    assert 'reset_plate_dir(os.path.join(o, "plates"))' not in source
    assert "reset_plate_dir(staging_plate_dir(final_pdir))" in source
    assert 'print(f"Warning: atlas plate rendering failed' not in source
    # Cancellation and memory exhaustion leave the plate loop; only a
    # single plate's own failure is deferred.
    assert "except GenerationCancelled:\n                raise" in source
    assert "except BaseException:\n" in source
    # The swap happens only once something was drawn.
    assert ("if plates_meta:\n        commit_plate_dir(pdir, final_pdir)"
            in source)


# --- 4. an unreadable overrides file is loud, and kept -----------------------

def test_missing_overrides_are_empty_but_unreadable_ones_raise(tmp_path):
    assert get_world_overrides(str(tmp_path))["elevation_nudges"] == []
    assert get_lore_overrides(str(tmp_path))["renames"] == {}

    (tmp_path / "overrides.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "lore_overrides.json").write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(UnreadableProjectFile) as terrain:
        get_world_overrides(str(tmp_path))
    assert "overrides.json" in str(terrain.value)
    assert "will not replace it with an empty file" in str(terrain.value)
    with pytest.raises(UnreadableProjectFile) as lore:
        get_lore_overrides(str(tmp_path))
    assert "not a JSON object" in str(lore.value)


def test_saving_over_an_unreadable_file_keeps_the_original_beside_it(tmp_path):
    path = tmp_path / "overrides.json"
    path.write_text("{corrupt", encoding="utf-8")
    save_world_overrides(str(tmp_path), {"elevation_nudges": [{"x": 1}]})
    kept = sorted(name for name in os.listdir(tmp_path)
                  if name.startswith("overrides.json.unreadable-"))
    assert len(kept) == 1
    assert (tmp_path / kept[0]).read_text(encoding="utf-8") == "{corrupt"
    written = json.loads(path.read_text(encoding="utf-8"))["elevation_nudges"]
    assert len(written) == 1 and written[0]["x"] == 1

    lore = tmp_path / "lore_overrides.json"
    lore.write_text("nope", encoding="utf-8")
    save_lore_overrides(str(tmp_path), {"renames": {"regions": {"r1": "Ys"}}})
    kept = [name for name in os.listdir(tmp_path)
            if name.startswith("lore_overrides.json.unreadable-")]
    assert len(kept) == 1 and (tmp_path / kept[0]).read_text() == "nope"

    # A readable file is left alone.
    assert preserve_unreadable_json(str(path)) is None
    assert path.is_file()


def test_the_routes_answer_409_for_an_unreadable_file_and_refuse_to_save(tmp_path):
    world = _world(tmp_path)
    ensure_manifest(str(world), world_id=WORLD_ID, seed=991,
                    project_status="completed")
    (world / "overrides.json").write_text("{corrupt", encoding="utf-8")
    (world / "lore_overrides.json").write_text("{corrupt", encoding="utf-8")

    edits = dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/edits", query={}, worlds_root=str(tmp_path))
    assert edits.status == 409
    assert edits.body["reason"] == "unreadable_file"
    assert edits.body["file"] == "overrides.json"

    lore = dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/lore_overrides", query={},
        worlds_root=str(tmp_path))
    assert lore.status == 409 and lore.body["file"] == "lore_overrides.json"

    refused = dispatch_world_mutation_route(
        "PATCH", f"/api/worlds/{WORLD_ID}/lore_overrides",
        body={"overrides": {"renames": {}}}, worlds_root=str(tmp_path))
    assert refused.status == 409 and refused.body["reason"] == "unreadable_file"
    assert (world / "lore_overrides.json").read_text(encoding="utf-8") == "{corrupt"


def test_the_lore_editor_reports_an_unreadable_file_instead_of_a_blank_form():
    source = (ROOT / "web" / "lore-editor.js").read_text(encoding="utf-8")
    assert "if (!res.ok) throw new Error(data.error || t('The canon edits could not be read'))" in source
    assert "status.dataset.unreadable = '1'" in source


# --- 5. re-simulation can be stopped while it is only computing --------------

def _registry() -> JobRegistry:
    return JobRegistry("test", gate=MemoryGate())


def _wait(predicate, timeout=5.0) -> bool:
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_a_protected_job_stops_offering_cancellation_and_finishes(tmp_path):
    registry = _registry()
    started = threading.Event()
    proceed = threading.Event()
    outcome: dict = {}

    def runner(handle):
        handle.progress(0.2, "computing")
        handle.protect("writing files now")
        started.set()
        proceed.wait(5)
        try:
            handle.cancel()
            handle.progress(0.9, "still writing")
            outcome["raised"] = False
        except GenerationCancelled:
            outcome["raised"] = True
        handle.complete("done")

    body, status = registry.launch(JobLaunch(
        world_id="w1", seed=1, preset="balanced", first_line="start",
        first_step="Starting", runner=runner, kind="resimulate",
        cancellable=True, world_dir=str(tmp_path)))
    assert status == 200
    assert started.wait(5)

    with registry.lock:
        job = registry.jobs["w1"]
        assert job["cancellable"] is False
        assert any("[commit] writing files now" in line for line in job["logs"])
    refused, code = registry.request_cancel("w1")
    assert code == 409 and "cannot be cancelled" in refused["error"]

    proceed.set()
    assert _wait(lambda: registry.jobs["w1"]["status"] == "completed")
    assert outcome == {"raised": False}


def test_an_unprotected_job_still_honours_cancellation(tmp_path):
    registry = _registry()
    started = threading.Event()
    proceed = threading.Event()
    outcome: dict = {}

    def runner(handle):
        started.set()
        proceed.wait(5)
        try:
            handle.cancel()
            outcome["raised"] = False
        except GenerationCancelled as exc:
            outcome["raised"] = True
            handle.cancelled(exc, "stopped", "[cancelled] stopped")

    registry.launch(JobLaunch(
        world_id="w2", seed=1, preset="balanced", first_line="start",
        first_step="Starting", runner=runner, kind="resimulate",
        cancellable=True, world_dir=str(tmp_path)))
    assert started.wait(5)
    _body, code = registry.request_cancel("w2")
    assert code == 200
    proceed.set()
    assert _wait(lambda: registry.jobs["w2"]["status"] == "cancelled")
    assert outcome == {"raised": True}


def test_the_sculpt_pipeline_withdraws_cancellation_before_its_first_render():
    source = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    boundary = source.index("if commit_callback is not None:\n        commit_callback()")
    assert source.index('phase="names"') < boundary < source.index('step("drawing city plans")')
    runner = (ROOT / "world" / "world_update_job_runners.py").read_text(encoding="utf-8")
    # The commit hook withdraws cancellation and records that the archive has
    # been replaced, so a later failure can be reported as incomplete rather
    # than as a world that was never touched.
    commit = runner.index("    def _commit() -> None:")
    assert "handle.protect(" in runner[commit:commit + 400]
    assert "commit_callback=_commit," in runner


# --- 6. destructive clicks ask first -----------------------------------------

def test_the_three_destructive_actions_ask_before_acting():
    weather = (ROOT / "web" / "weather-year.js").read_text(encoding="utf-8")
    assert "async function forgetSheet()" in weather
    # Translated since 8a358385d.
    assert "title: t('Forget the saved weather sheet?')" in weather
    assert "'click', () => { forgetSheet(); }" in weather
    assert "'click', () => saveSheet(true)" not in weather

    storage = (ROOT / "web" / "storage-manager.js").read_text(encoding="utf-8")
    assert "confirmLabel: 'Remove display cache'" in storage
    assert re.search(r"const confirmed = await requestConfirmation\(\{[^}]*Storage",
                     storage, re.S)

    tools = (ROOT / "web" / "manuscript-tools.js").read_text(encoding="utf-8")
    delete_note = tools[tools.index("async function deleteNote(id)"):]
    delete_note = delete_note[:delete_note.index("function renderNotes()")]
    assert "await requestConfirmation({" in delete_note
    assert "editor.surface?.removeNote?.(id)" in delete_note
    assert delete_note.index("requestConfirmation") < delete_note.index("removeNote")

    calls = run_app_sections({'library': 'library', 'labs': 'labs'}, """
      const configs=[],calls=[];actions.requestConfirmation=options=>{calls.push(options);return false;};
      for(const name of ['AtlasStorageManager','AtlasWeatherYear'])window[name]={create:options=>{configs.push(options);return {};}};
      library.composeStorageManagerDomain();labs.composeWeatherYearDomain();
      for(const config of configs)if(await config.requestConfirmation({title:'Confirm?'}))throw Error('Cancellation ignored');
      return calls;
    """)
    assert calls == [{'title': 'Confirm?'}, {'title': 'Confirm?'}]


def test_manuscript_shortcuts_leave_form_fields_alone():
    tools = (ROOT / "web" / "manuscript-tools.js").read_text(encoding="utf-8")
    assert "function typingInField(target)" in tools
    assert "target.matches('input, textarea, select')" in tools
    shortcut = tools[tools.index("function onShortcut(event)"):]
    assert "if (typingInField(event.target)) return;" in shortcut.split("\n", 4)[2]
