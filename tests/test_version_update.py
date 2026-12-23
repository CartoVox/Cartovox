"""Update to this version (tester request, Delta V6).

"Make an option to regenerate with the new version so I don't have to make
the map again every time." A world made by an older generator is offered one
action that rebuilds it in place with this build -- same seed, settings and
saved edits, names and notes following their places -- after keeping the
world as it was as a separate Library world, because restoring a revision
re-simulates with the running generator and could never bring the old ground
back. These pin when it is offered, what it carries, that the copy is the
old world byte for byte, and that a cancel leaves everything as it was.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from world import build_stamp, version_update
from world.build_stamp import (GENERATOR_EPOCH, STAMP_FIELD, changes_since,
                               current_stamp, made_with_label, needs_update)
from world.config import CONFIG
from world.jobs import GenerationCancelled


def _stamped(epoch: int, release: str = "Delta V4", version: str = "0.9.5"):
    return {"seed": 7, STAMP_FIELD: {"app_version": version, "release": release,
                                     "generator_epoch": epoch}}


# ---------------------------------------------------------------------------
# The stamp comparison
# ---------------------------------------------------------------------------

def test_only_an_older_or_missing_stamp_needs_an_update():
    assert needs_update({}) and needs_update(None)
    assert needs_update(_stamped(GENERATOR_EPOCH - 1))
    assert not needs_update({STAMP_FIELD: current_stamp()})
    # Another release with this generator rebuilds alike; a later one would
    # go backwards.
    assert not needs_update(_stamped(GENERATOR_EPOCH, "Delta V9", "1.4.0"))
    assert not needs_update(_stamped(GENERATOR_EPOCH + 1, "Delta V9", "1.4.0"))


def test_the_changes_listed_are_the_ones_the_world_lacks():
    every = [row["release"] for row in changes_since({})]
    assert every == [release for _epoch, release, _text in build_stamp.GENERATOR_CHANGES
                     if _epoch <= GENERATOR_EPOCH and _epoch not in build_stamp.CHANGE_KINDS]
    older = changes_since(_stamped(GENERATOR_EPOCH - 1))
    assert [row["release"] for row in older] == [
        release for epoch, release, _text in build_stamp.GENERATOR_CHANGES
        if epoch == GENERATOR_EPOCH and epoch not in build_stamp.CHANGE_KINDS]
    assert changes_since({STAMP_FIELD: current_stamp()}) == []
    for row in changes_since({}):
        assert row["text"] and len(row["text"].split()) <= 20


def test_a_world_is_not_told_of_changes_to_another_kind_of_world():
    """An invented world's update plan listed "Real Earth's narrow straits
    stay open" (QA116S turn 2)."""
    def said(saved):
        return " ".join(row["text"] for row in changes_since({**_stamped(180), **saved}))
    invented = said({})
    assert "Real Earth" not in invented and "Flat worlds" not in invented
    assert "Doughnut" not in invented and "Rings get" not in invented
    assert "Real Earth's narrow straits" in said({"real_earth": "named"})
    # Real names for rivers (CZ6) reach only worlds that carry them.
    assert "big rivers carry their real names" in said({"real_earth": "named"})
    assert "big rivers carry their real names" not in invented
    assert "big rivers carry their real names" not in said({"real_earth": "observed"})
    flat = said({"world_shape": "flat"})
    assert "Flat worlds gain their peoples" in flat and "Doughnut" not in flat
    doughnut = said({"world_shape": "flat", "flat_edge": "torus"})
    assert "Doughnut planets' tubes" in doughnut and "Flat worlds" in doughnut
    assert "Rings get" in said({"world_shape": "flat", "flat_edge": "ring"})
    # Every tagged epoch is a real one, and changes nothing about the rest.
    epochs = {epoch for epoch, _release, _text in build_stamp.GENERATOR_CHANGES}
    assert set(build_stamp.CHANGE_KINDS) <= epochs
    # A note naming one kind of world beside every world's change tells the
    # others only theirs (QA116S turn 3: a 229 invented world was told about
    # Observed Earth's surveyed ice).
    def at_229(saved):
        return " ".join(row["text"] for row in changes_since({**_stamped(229), **saved}))
    assert "Observed Earth" not in at_229({})
    assert "Ice sheets rise smoothly" in at_229({})
    assert "Observed Earth's ice sheets" in at_229({"real_earth": "observed"})
    assert set(build_stamp.CHANGE_TEXT_ELSEWHERE) <= epochs


def test_every_epoch_says_what_it_changed():
    epochs = {epoch for epoch, _release, _text in build_stamp.GENERATOR_CHANGES}
    assert set(range(1, GENERATOR_EPOCH + 1)) <= epochs


def test_every_change_is_said_in_the_readers_language():
    """The Library says each change through the catalogue (t(row.text));
    one without a row is shown in English to every reader."""
    import csv
    source = Path(__file__).resolve().parents[1] / "tools/localisation/messages.tsv"
    with source.open(encoding="utf-8", newline="") as handle:
        rows = {row[0]: row for row in csv.reader(handle, delimiter="\t")}
    untranslated = [text for _epoch, _release, text in build_stamp.GENERATOR_CHANGES
                    if text not in rows]
    untranslated += [text for _test, text in build_stamp.CHANGE_TEXT_ELSEWHERE.values()
                     if text not in rows]
    assert untranslated == []
    for text in ("…and 1 more change (see Settings › Release notes)",
                 "…and {count} more changes (see Settings › Release notes)"):
        assert text in rows


def test_the_build_that_made_it_is_named():
    assert made_with_label({}) == "an earlier build"
    assert made_with_label(_stamped(1)) == "Delta V4"
    assert made_with_label(_stamped(1, release="")) == "0.9.5"


def _shell(root: Path, world_id: str, name: str, config: dict, **manifest) -> Path:
    folder = root / world_id
    folder.mkdir(parents=True)
    (folder / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    (folder / "world.json").write_text(json.dumps({
        "id": world_id, "name": name, "seed": 7, "project_status": "completed",
        "active_revision": "r0001", **manifest}), encoding="utf-8")
    return folder


def test_only_a_new_generation_records_the_creation_version(tmp_path, monkeypatch):
    from world import build_stamp
    from world.manifest import ensure_manifest, update_manifest

    folder = str(tmp_path / "new")
    original = current_stamp()
    first = ensure_manifest(folder, project_status="generating")
    assert first["created_with"] == original
    monkeypatch.setattr(build_stamp, "current_stamp", lambda: {"release": "Later"})
    update_manifest(folder, {"created_with": {}, "project_status": "completed"})
    again = ensure_manifest(folder, project_status="generating")
    assert again["created_with"] == original
    assert again["created_at"] == first["created_at"]

    legacy = str(tmp_path / "legacy")
    ensure_manifest(legacy, project_status="completed")
    assert "created_with" not in ensure_manifest(legacy, project_status="generating")


def test_what_is_offered_and_to_whom(tmp_path):
    old = _shell(tmp_path, "world_old", "Ulnrond", _stamped(1))
    offer = version_update.offer(str(old))
    assert offer["available"] and offer["status"] == "older"
    assert offer["made_with"] == "Delta V4"
    assert offer["changes"]
    missing = _shell(tmp_path, "world_missing", "Amamiya", {"seed": 7})
    assert version_update.offer(str(missing))["status"] == "missing"
    current = _shell(tmp_path, "world_now", "Hanahara",
                     {"seed": 7, STAMP_FIELD: current_stamp()})
    assert version_update.offer(str(current)) is None
    # A copy an update kept stays as it is.
    kept = _shell(tmp_path, "world_kept", "Ulnrond (Delta V4)", _stamped(1),
                  kept_version={"world_id": "world_old"})
    assert version_update.offer(str(kept)) is None
    # A world mid-rebuild needs finishing first.
    busy = _shell(tmp_path, "world_busy", "Busy", _stamped(1))
    manifest = json.loads((busy / "world.json").read_text())
    manifest["project_status"] = "editing"
    (busy / "world.json").write_text(json.dumps(manifest))
    assert version_update.offer(str(busy))["available"] is False


def test_the_kept_copy_is_named_for_its_build_and_never_twice(tmp_path):
    old = _shell(tmp_path, "world_old", "Ulnrond", _stamped(1))
    assert version_update.kept_name(str(old), str(tmp_path)) == "Ulnrond (Delta V4)"
    _shell(tmp_path, "world_kept", "Ulnrond (Delta V4)", _stamped(1))
    assert version_update.kept_name(str(old), str(tmp_path)) == "Ulnrond (Delta V4) 2"
    plain = _shell(tmp_path, "world_plain", "Amamiya", {"seed": 7})
    assert version_update.kept_name(str(plain), str(tmp_path)) == "Amamiya (earlier build)"


def test_the_plan_says_how_long_and_whether_there_is_room(tmp_path):
    old = _shell(tmp_path, "world_old", "Ulnrond", _stamped(1))
    (old / "world_summary.json").write_text(json.dumps(
        {"build_timings": {"total_seconds": 484.0}}))
    planned = version_update.plan(str(old), str(tmp_path))
    assert planned["keep"]["name"] == "Ulnrond (Delta V4)"
    assert planned["keep"]["room"] is True
    assert planned["estimate"]["seconds"] in (484, None) or planned["estimate"]["source"] == "builds"
    assert planned["estimate"]["text"]


# ---------------------------------------------------------------------------
# A real world, made "by Delta V4", updated
# ---------------------------------------------------------------------------

class _Handle:
    """Enough of world.jobs.JobHandle for a runner outside the registry."""

    def __init__(self, cancel_after_copy: bool = False) -> None:
        self.logs: list[str] = []
        self.result: tuple = ()
        self.cancel_after_copy = cancel_after_copy
        self.protected = False

    def log(self, line: str) -> None:
        self.logs.append(line)

    def progress(self, _fraction: float, _label: str) -> None:
        pass

    def cancel(self) -> None:
        if self.cancel_after_copy and any("kept safely" in line for line in self.logs):
            raise GenerationCancelled("Cancelled by the author")

    def protect(self, note: str) -> None:
        self.protected = True

    def append_logs(self, lines) -> None:
        self.logs.extend(lines)

    def complete(self, step, **kwargs) -> None:
        self.result = ("completed", step, kwargs.get("outputs"))

    def cancelled(self, error, step, line, **_kwargs) -> None:
        self.result = ("cancelled", step)

    def fail(self, error, step=None, **_kwargs) -> None:
        self.result = ("failed", str(error), step)


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


WORLD_ID = "world_version_update"
EDIT = {"elevation_nudges": [{
    "id": "edit_update_raise", "lat": 20.0, "lon": 40.0, "radius_km": 600,
    "delta_m": 900, "mode": "raise", "schema_version": 2, "enabled": True,
    "domain": "terrain", "action": "reshape",
    "geometry": {"type": "Point", "coordinates": [40.0, 20.0]}}],
    "custom_pois": [{"id": "poi_update_bell", "name": "Bell of Tollmere",
                     "kind": "Mystic Landmark", "lat": 12.0, "lon": 30.0}]}


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    """A small world built and edited like an author's, then stamped as
    Delta V4's, with a pristine copy to start each scenario from."""
    root = tmp_path_factory.mktemp("version-update")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from studio_routes.world_mutations import lock_names
        from world.lore_override import get_lore_overrides, save_lore_overrides
        from world.manifest import ensure_manifest, record_revision, update_manifest
        from world.override import resimulate_with_overrides
        from world.paths import worlds_root

        worlds = Path(worlds_root())
        live = worlds / WORLD_ID
        build_world(dataclasses.replace(
            CONFIG, seed=11, width=96, height=48, out_dir=str(live),
            moisture_iterations=20, current_iterations=40, erosion_passes=1,
            n_cradles=4, n_secondary=6, n_towns=40), atlas_enabled=False)
        ensure_manifest(str(live), world_id=WORLD_ID, seed=11, name="Tollmere",
                        project_status="completed")
        record_revision(str(live), kind="generate", label="Sketch",
                        resolved_config=_read(live / "world_config.json"))
        resimulate_with_overrides(WORLD_ID, 11, "balanced", EDIT,
                                  register=False, name_continuity=True)
        sites = _read(live / "name_sites.json")["sites"]["cities"]
        capitals = sorted(key for key in sites if key.startswith("C"))
        renamed = {key: f"Zzq {key}" for key in capitals[:3]}
        lock_names(str(live), [{"entity_id": f"cities:{key}", "selected": name}
                               for key, name in renamed.items()])
        overrides = get_lore_overrides(str(live))
        overrides.setdefault("settlements", {})[capitals[0]] = {
            "history": "Founded where the bell was cast."}
        save_lore_overrides(str(live), overrides)
        update_manifest(str(live), {"name": "Tollmere", "project_status": "completed"})
        config = _read(live / "world_config.json")
        config[STAMP_FIELD] = {"app_version": "0.9.5", "release": "Delta V4",
                               "generator_epoch": GENERATOR_EPOCH - 1}
        (live / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
        pristine = root / "pristine"
        shutil.copytree(live, pristine)

        def fresh() -> Path:
            for entry in list(worlds.iterdir()):
                if entry.is_dir():
                    shutil.rmtree(entry)
            shutil.copytree(pristine, live)
            return live

        yield {"fresh": fresh, "worlds": worlds, "renamed": renamed,
               "canon_place": capitals[0]}
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _spec(world: Path, worlds: Path):
    from world.world_update_job_runners import VersionUpdateSpec
    planned = version_update.plan(str(world), str(worlds))
    assert planned and planned["available"], planned
    keep_id = "world_kept_copy"
    return VersionUpdateSpec(WORLD_ID, str(world), 11, "balanced", keep_id,
                             str(worlds / keep_id), planned["keep"]["name"])


def test_an_update_keeps_the_old_world_and_carries_the_authors_work(library, monkeypatch):
    from world import manager, override
    from world.build_stamp import world_generator_notice
    from world.world_update_job_runners import run_version_update
    from world.manifest import load_manifest
    from world.name_reconciliation import released_entries, released_names

    world = library["fresh"]()
    worlds = library["worlds"]
    before = {name: _sha(world / name) for name in
              ("world_data.npz", "world_summary.json", "overrides.json",
               "lore_overrides.json", "name_choices.json", "01_relief.png")}
    spec = _spec(world, worlds)
    assert spec.keep_name == "Tollmere (Delta V4)"
    handle = _Handle()
    resimulate = override.resimulate_with_overrides
    publication = []

    def observed(*args, **kwargs):
        # A refresh during cancellable computation must not offer a copy
        # that Stop can still delete, including its thumbnail URLs.
        assert not Path(spec.keep_dir).exists()
        assert spec.keep_id not in {row["id"] for row in manager.list_worlds()}
        commit = kwargs["commit_callback"]

        def writing():
            commit()
            assert handle.protected
            assert spec.keep_id in {row["id"] for row in manager.list_worlds()}
            assert _sha(Path(spec.keep_dir) / "world_data.npz") == before["world_data.npz"]
            publication.append("write-boundary")

        kwargs["commit_callback"] = writing
        return resimulate(*args, **kwargs)

    monkeypatch.setattr(override, "resimulate_with_overrides", observed)
    run_version_update(handle, spec)
    assert handle.result[0] == "completed", handle.result
    assert publication == ["write-boundary"]

    # The previous version is a separate world, byte for byte the old one.
    kept = worlds / spec.keep_id
    for name, digest in before.items():
        assert _sha(kept / name) == digest, name
    kept_manifest = load_manifest(str(kept))
    assert kept_manifest["id"] == spec.keep_id
    assert kept_manifest["name"] == "Tollmere (Delta V4)"
    assert kept_manifest["kept_version"]["world_id"] == WORLD_ID
    assert kept_manifest["kept_version"]["made_with"] == "Delta V4"
    assert not (kept / ".stage-cache").exists()
    assert _read(kept / "world_config.json")[STAMP_FIELD]["release"] == "Delta V4"
    assert version_update.offer(str(kept)) is None

    # The world itself is this build's now, under its own id and name.
    config = _read(world / "world_config.json")
    assert config[STAMP_FIELD] == current_stamp()
    assert world_generator_notice(str(world)) is None
    assert version_update.offer(str(world)) is None
    manifest = load_manifest(str(world))
    assert manifest["id"] == WORLD_ID and manifest["name"] == "Tollmere"
    assert manifest["project_status"] == "completed"
    assert manifest["revisions"][-1]["kind"] == "version_update"
    # It re-simulated the planet: the saved simulation belonged to the old
    # build, and resuming from it would have kept the old ground. (The
    # ground itself is this test's own generator's, so it comes out alike.)
    log = "\n".join(handle.logs)
    assert "tectonics" in log and "starts at the names" not in log
    assert "starts at the peoples" not in log

    # Every edit is replayed; the pin stays.
    overrides = _read(world / "overrides.json")
    assert [op["id"] for op in overrides["elevation_nudges"]] == ["edit_update_raise"]
    assert [poi["name"] for poi in overrides["custom_pois"]] == ["Bell of Tollmere"]

    # Each name the author gave is on a place or waiting for review; the
    # written canon is on its place or waiting too.
    names = _read(world / "world_summary.json")["names"]["cities"]
    released = {row["name"] for row in released_names(str(world))}
    for name in library["renamed"].values():
        assert name in names.values() or name in released, name
    lore = _read(world / "lore_overrides.json")
    canon_kept = any(entry.get("history") == "Founded where the bell was cast."
                     for entry in (lore.get("settlements") or {}).values())
    assert canon_kept or released_entries(str(world))

    # The overview's record says what moved and where the old one is.
    record = version_update.last_update(str(world))
    assert record["from_label"] == "Delta V4"
    assert record["kept"] == {"world_id": spec.keep_id, "name": spec.keep_name}
    assert record["kept_present"] is True
    report = record["report"]
    assert report["edits"] == {"before": 2, "after": 2}
    assert report["names"]["yours"] >= 3
    before_share, after_share = report["land_share_pct"]
    assert 0.0 < before_share < 100.0 and 0.0 < after_share < 100.0
    assert 0.0 <= report["land_kept_pct"] <= 100.0
    assert record["summary"].startswith("Land ")

    # Putting the previous version back: the copy takes the world's id and
    # name, unchanged; the updated world goes to Trash.
    from world.trash import list_trash
    result = version_update.put_back(str(worlds), spec.keep_id)
    assert result["world_id"] == WORLD_ID
    assert not kept.exists()
    # A page still reading the copy by its kept id reaches the world.
    from world.world_move import resolve_alias
    assert resolve_alias(str(worlds), spec.keep_id) == WORLD_ID
    assert _sha(world / "world_data.npz") == before["world_data.npz"]
    restored = load_manifest(str(world))
    assert restored["id"] == WORLD_ID and restored["name"] == "Tollmere"
    assert "kept_version" not in restored
    assert _read(world / "world_config.json")[STAMP_FIELD]["release"] == "Delta V4"
    assert version_update.offer(str(world))["available"]
    trashed = [row for row in list_trash() if row.get("world_id") == WORLD_ID]
    assert trashed and trashed[0]["name"].startswith("Tollmere (")
    with pytest.raises(ValueError):
        version_update.put_back(str(worlds), WORLD_ID)
    assert any("updated from Delta V4" in line for line in handle.logs)


def test_an_update_says_how_much_memory_its_simulation_needs(library):
    """A tester's Delta V7 update log opened with "[memory] peak memory could
    not be estimated": only Low memory builds declared their peak."""
    from studio_routes.jobs import post_version_update
    from world.generation_preflight import saved_world_estimate_bytes
    from world.jobs import memory_budget

    world = library["fresh"]()
    launches = []

    def launch(spec):
        launches.append(spec)
        return {"status": "started", "world_id": spec.world_id}, 200

    response = post_version_update(
        WORLD_ID, str(world), {},
        {"worlds_root": lambda: str(library["worlds"]), "launch": launch})
    assert response.status == 200, response
    assert launches[0].kind == "version_update"
    declared = launches[0].memory_estimate_bytes
    assert declared == saved_world_estimate_bytes(world) > 0
    assert memory_budget(declared)["note"].startswith("needs about")


@pytest.mark.parametrize("failure_kind", ["disk", "geographic_validation"])
def test_failure_after_writing_keeps_the_published_previous_world(library, monkeypatch, failure_kind):
    from world import override
    from world.world_update_job_runners import run_version_update
    from world.manifest import load_manifest

    world = library["fresh"]()
    spec = _spec(world, library["worlds"])
    original = _sha(world / "world_data.npz")
    lore_before = (world / "world_lore.json").read_bytes()
    overrides_before = (world / "lore_overrides.json").read_bytes()

    def partial_write(*_args, commit_callback, **_kwargs):
        if failure_kind == "geographic_validation":
            from world import publication
            publication.begin(world)
            publication.writing(world)
        commit_callback()
        if failure_kind == "geographic_validation":
            lore = _read(world / "world_lore.json")
            assert lore["trade"]["routes"]
            lore["trade"]["routes"][0]["length_km"] = -1
            (world / "world_lore.json").write_text(json.dumps(lore))
            return publication.finish(world)
        (world / "world_data.npz").write_bytes(b"partial write")
        raise OSError("The disk stopped while saving")

    monkeypatch.setattr(override, "resimulate_with_overrides", partial_write)
    handle = _Handle()
    run_version_update(handle, spec)
    assert handle.result[0] == "failed" and handle.protected
    assert load_manifest(str(world))["project_status"] == "incomplete"
    kept = Path(spec.keep_dir)
    assert _sha(kept / "world_data.npz") == original
    assert load_manifest(str(kept))["project_status"] == "completed"
    assert "previous version is in the Library" in handle.result[2]
    assert (kept / "world_lore.json").read_bytes() == lore_before
    assert (kept / "lore_overrides.json").read_bytes() == overrides_before
    assert (world / "lore_overrides.json").read_bytes() == overrides_before
    if failure_kind == "geographic_validation":
        diagnostic = _read(world / "publication_state.json")
        assert diagnostic["phase"] == "writing"
        checks = diagnostic["validation_failure"]["failed_checks"]
        assert any(row["id"] == "lore.geographic_evidence" for row in checks)
        assert "length_km" in handle.result[1]
    # The recovery action must work after the failed worker has finished;
    # an incomplete original is the reason to use the kept version.
    from studio_routes.jobs import post_version_update
    response = post_version_update(
        spec.keep_id, str(kept), {"action": "put-back"},
        {"worlds_root": lambda: str(library["worlds"])})
    assert response.status == 200, response
    assert _sha(world / "world_data.npz") == original
    assert (world / "world_lore.json").read_bytes() == lore_before
    assert (world / "lore_overrides.json").read_bytes() == overrides_before
    assert load_manifest(str(world))["project_status"] == "completed"
    assert not kept.exists()


def test_a_publication_collision_leaves_the_world_and_existing_folder_alone(library, monkeypatch):
    from world import override
    from world.world_update_job_runners import run_version_update
    from world.manifest import load_manifest

    world = library["fresh"]()
    spec = _spec(world, library["worlds"])
    original = _sha(world / "world_data.npz")
    occupied = Path(spec.keep_dir)

    def attempt_save(*_args, commit_callback, **_kwargs):
        occupied.mkdir()
        (occupied / "sentinel.txt").write_text("another project owns this folder")
        commit_callback()
        pytest.fail("An occupied Library destination must stop publication")

    monkeypatch.setattr(override, "resimulate_with_overrides", attempt_save)
    handle = _Handle()
    run_version_update(handle, spec)
    assert handle.result[0] == "failed" and not handle.protected
    assert (occupied / "sentinel.txt").read_text() == "another project owns this folder"
    assert _sha(world / "world_data.npz") == original
    assert load_manifest(str(world))["project_status"] == "completed"
    assert not any((load_manifest(str(path)) or {}).get("kept_version")
                   for path in library["worlds"].iterdir() if path.is_dir())


def test_a_cancelled_update_leaves_the_world_and_no_copy(library):
    from world.world_update_job_runners import run_version_update
    from world.manifest import load_manifest
    from world.stage_checkpoint import would_resume

    world = library["fresh"]()
    worlds = library["worlds"]
    def checkpoint_files():
        cache = world / '.stage-cache'
        return {path.relative_to(cache).as_posix(): path.read_bytes()
                for path in cache.rglob('*') if path.is_file()}

    checkpoint_before = checkpoint_files()
    resumes_before = would_resume(str(world), EDIT)
    before = {path.name: _sha(path) for path in world.iterdir() if path.is_file()}
    spec = _spec(world, worlds)
    handle = _Handle(cancel_after_copy=True)
    run_version_update(handle, spec)
    assert handle.result[0] == "cancelled"
    assert not (worlds / spec.keep_id).exists()
    after = {path.name: _sha(path) for path in world.iterdir() if path.is_file()}
    changed = {name for name in before if before[name] != after.get(name)}
    # Only the manifest's status went to "editing" and back.
    assert changed <= {"world.json"}, changed
    assert load_manifest(str(world))["project_status"] == "completed"
    assert version_update.offer(str(world))["available"]
    assert checkpoint_files() == checkpoint_before
    assert resumes_before[0] and would_resume(str(world), EDIT) == resumes_before
    assert not any((load_manifest(str(path)) or {}).get("kept_version")
                   for path in worlds.iterdir() if path.is_dir())


def test_a_held_world_is_offered_the_update_and_simulates_its_features(library, monkeypatch):
    from world import override, world_reproduction
    from world.world_update_job_runners import run_version_update

    world = library["fresh"]()
    world_reproduction.enable(str(world))
    held = _read(world / world_reproduction.MARKER)
    # Holding redraws the saved simulation, so it stays an older build's.
    assert version_update.offer(str(world))["available"]
    seen = []

    def stop_before_writing(*_args, **_kwargs):
        seen.append(world_reproduction.enabled(str(world)))
        raise ValueError("Stopped before writing")

    monkeypatch.setattr(override, "resimulate_with_overrides", stop_before_writing)
    handle = _Handle()
    run_version_update(handle, _spec(world, library["worlds"]))
    assert handle.result[0] == "failed"
    # The update simulated rather than redrew; stopping put the hold back.
    assert seen == [False]
    assert _read(world / world_reproduction.MARKER) == held


@pytest.mark.parametrize("names, entries, said", [
    (0, 0, "Updated to CartoVox 9 in 12s"),
    (0, 1, "Updated to CartoVox 9 in 12s. One of your names or notes needs a new place: "
           "see Write, Naming studio."),
    (2, 1, "Updated to CartoVox 9 in 12s. 3 of your names and notes need a new place: "
           "see Write, Naming studio."),
])
def test_the_finish_says_which_of_the_authors_names_lost_their_place(names, entries, said):
    report = {"names": {"yours": 2, "kept": 0, "waiting": names}, "entries_waiting": entries}
    assert str(version_update.finish_text("CartoVox 9", 12.2, report)) == said


def test_the_finish_says_a_renamed_capital_waits_in_the_name_review():
    report = {"names": {"yours": 2, "kept": 1, "waiting": 1}, "entries_waiting": 0,
              "capitals_waiting": 1}
    said = str(version_update.finish_text("CartoVox 9", 12.2, report))
    assert "One of your names or notes needs a new place" in said
    assert "renamed capital waits in the name review" in said
