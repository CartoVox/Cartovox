"""A built world's story pin turns into a place of magic, and back, by an ordinary edit.

c21de08b made a new story pin ask whether it is a landmark or a place of
magic, and made every pin saved before it a landmark. The only way to make
one of those magic again was to remove it and add it once more. The selected
pin's panel now offers the choice: it changes the pin's applied edit, which
the review counts as one changed edit and the rebuild applies from the names,
since the simulation never reads a story pin.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

PIN = {"id": "edit_pinnature01", "name": "Lantern Observatory", "kind": "Observatory",
       "lat": 12.5, "lon": 40.0, "magical": False,
       "description": "A stone observatory above the cloud forest."}


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    """A small world with the pin applied as a landmark, rebuilt at one path."""
    root = tmp_path_factory.mktemp("story-pin-nature")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.config import CONFIG
        live = root / "live"
        build_world(replace(CONFIG, seed=7, width=96, height=48, out_dir=str(live),
                            moisture_iterations=20, current_iterations=40, erosion_passes=1,
                            n_cradles=4, n_secondary=6, n_towns=40), atlas_enabled=False)
        library = SimpleNamespace(live=live)

        def rebuild(overrides, *, merge_existing):
            from world.override import resimulate_with_overrides
            seed = json.loads((live / "world_config.json").read_text())["seed"]
            log = []
            resimulate_with_overrides("probe", int(seed), "balanced", overrides,
                                      output_dir=str(live), register=False,
                                      merge_existing=merge_existing,
                                      name_continuity=True, log_callback=log.append)
            return "\n".join(log)

        library.rebuild = rebuild
        library.first_log = rebuild({"custom_pois": [dict(PIN)]}, merge_existing=True)
        yield library
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous
        shutil.rmtree(root, ignore_errors=True)


def _with_nature(world: Path, magical: bool):
    """What the editor's Apply sends after the choice: every applied edit,
    the pin's own record changed (web/sculpt-preview.js replacementOverrides)."""
    from world.override import get_world_overrides
    overrides = get_world_overrides(str(world))
    for pin in overrides["custom_pois"]:
        if pin["id"] == PIN["id"]:
            pin["magical"] = magical
    return overrides


def _review(world: Path, overrides):
    from world.manifest import load_manifest
    from world.sculpt_review import review_world
    revision = str((load_manifest(str(world)) or {}).get("active_revision") or "legacy")
    return review_world(str(world), "probe", overrides, "replace", revision)


def _pin_lore(world: Path):
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    return next(place for place in lore["places_of_power"] if place["name"] == PIN["name"])


def _dossier(world: Path):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
    entry = next(row for row in build_gazetteer_index(str(world))["entries"]
                 if row["name"] == PIN["name"])
    dossier = build_gazetteer_entry(str(world), entry["id"])
    section = next(row for row in dossier["sections"] if row["id"] == "power")
    return dossier, {row["label"]: row for row in section["facts"]}


def _changed_files(world: Path, before):
    return sorted(name for name, stamp in before.items()
                  if (world / name).stat().st_mtime_ns != stamp)


def test_a_pin_turns_magic_and_back_as_one_changed_edit_rebuilt_from_the_names(library):
    world = library.live
    assert "kept the simulated world" in library.first_log
    lore = _pin_lore(world)
    assert lore["magical"] is False and lore["system"]["source"] is None
    assert _dossier(world)[0]["kind_label"] == "Landmark"

    # Place of magic: one changed edit, priced and applied as a story rebuild.
    magic = _with_nature(world, True)
    review = _review(world, magic)
    assert review["changes"] == {"added": 0, "changed": 1, "removed": 0}
    assert review["plan"]["applied_via"] == "resume"
    simulated = {name: (world / name).stat().st_mtime_ns
                 for name in ("world_data.npz", "04_tectonics.png")}
    log = library.rebuild(magic, merge_existing=False)
    assert "starts at the names" in log and "simulating the whole world" not in log
    # The simulation's own files are not rewritten by a story rebuild.
    assert _changed_files(world, simulated) == []
    saved = json.loads((world / "overrides.json").read_text(encoding="utf-8"))
    assert [pin["magical"] for pin in saved["custom_pois"]] == [True]
    lore = _pin_lore(world)
    assert lore["magical"] is True and lore["origin_legend"] == PIN["description"]
    assert lore["system"]["field_status"]["source"] == "generated_suggestion"
    dossier, facts = _dossier(world)
    assert dossier["kind_label"] == "Place of power"
    assert facts["In your words"]["status"] == "authored"
    assert facts["Cost"]["status"] == "suggestion"

    # And back to a landmark, the same way.
    landmark = _with_nature(world, False)
    review = _review(world, landmark)
    assert review["changes"]["changed"] == 1 and review["plan"]["applied_via"] == "resume"
    log = library.rebuild(landmark, merge_existing=False)
    assert "starts at the names" in log
    lore = _pin_lore(world)
    assert lore["magical"] is False and lore["system"]["source"] is None
    dossier, facts = _dossier(world)
    assert dossier["kind_label"] == "Landmark"
    assert "Cost" not in facts and facts["In your words"]["status"] == "authored"


def test_the_inspector_names_a_magic_pin_as_one(library):
    from world.cell_inspector import inspect_world_cell
    world = library.live
    (world / "overrides.json").write_text(json.dumps(_with_nature(world, True)), encoding="utf-8")
    cell = inspect_world_cell(str(world), PIN["lat"], PIN["lon"], pick_km=200)
    pin = next(row for row in cell["editable_features"] if row["type"] == "story_pin")
    assert pin["detail"].startswith("Author place of magic · Observatory")
