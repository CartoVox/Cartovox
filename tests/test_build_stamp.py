"""Worlds say which build made them, and a rebuild by another generator says so.

A tester's Delta V2 world, sculpted in Delta V3, lost about a quarter of its
land to the sea: every edit re-simulates the planet from its seed, and V3's
generator put the continents elsewhere. Nothing on screen said why. These
tests hold the stamp every new world and rebuild writes, keep it out of what
the stage checkpoints and the saved config answer for, and pin when the
notice appears: a missing stamp or another generator epoch, never the same.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from world import build_stamp
from world.build_stamp import (GENERATOR_EPOCH, STAMP_FIELD, current_stamp,
                               generator_notice)
from world.config import CONFIG, load_saved_config, write_world_config


def _stamped(epoch: int, release: str = "Delta V2", version: str = "0.9.3"):
    return {"seed": 7, STAMP_FIELD: {"app_version": version, "release": release,
                                     "generator_epoch": epoch}}


# ---------------------------------------------------------------------------
# When the notice appears
# ---------------------------------------------------------------------------

def test_the_same_generator_says_nothing():
    assert generator_notice({STAMP_FIELD: current_stamp()}) is None
    # Another release that kept the generator rebuilds the world alike.
    assert generator_notice(_stamped(GENERATOR_EPOCH, "Delta V9", "1.4.0")) is None


def test_a_world_saved_before_worlds_were_stamped_is_an_earlier_build():
    for saved in ({}, {"seed": 7}, None, {STAMP_FIELD: "Delta V2"},
                  {STAMP_FIELD: {"release": "Delta V2"}}):
        notice = generator_notice(saved)
        assert notice["status"] == "missing"
        assert notice["title"] == "Made with an earlier CartoVox build"
        assert notice["made_with"] is None


def test_an_older_generator_names_the_build_and_says_what_a_rebuild_does(monkeypatch):
    monkeypatch.setattr(build_stamp, "_identity", lambda: ("0.9.5", "Delta V4"))
    notice = generator_notice(_stamped(GENERATOR_EPOCH - 1))
    assert notice["status"] == "older"
    assert notice["title"] == "Made with Delta V2"
    detail = notice["detail"]
    assert detail.startswith("Rebuilding with Delta V4 re-simulates the planet "
                             "with the newer generator")
    for phrase in ("terrain, water or climate may change",
                   "your edits will be replayed onto the new ground",
                   "Preserve", "comparison draft"):
        assert phrase in detail
    assert notice["running"]["generator_epoch"] == GENERATOR_EPOCH


def test_an_earlier_build_of_the_same_release_is_not_named_as_itself(monkeypatch):
    monkeypatch.setattr(build_stamp, "_identity", lambda: ("0.9.5", "Delta V4"))
    older = generator_notice(_stamped(GENERATOR_EPOCH - 1, "Delta V4", "0.9.5"))
    assert older["title"] == "Made with an earlier Delta V4 build"
    newer = generator_notice(_stamped(GENERATOR_EPOCH + 1, "Delta V5", "0.9.6"))
    assert newer["status"] == "newer" and newer["title"] == "Made with Delta V5"
    assert "an older generator than the one that made it" in newer["detail"]


def test_a_notice_carries_its_title_and_detail_as_messages(monkeypatch):
    from world.ui_text import english
    monkeypatch.setattr(build_stamp, "_identity", lambda: ("0.9.5", "Delta V4"))
    for saved in ({}, _stamped(GENERATOR_EPOCH - 1), _stamped(GENERATOR_EPOCH + 1, "Delta V5", "0.9.6"),
                  _stamped(GENERATOR_EPOCH - 1, "Delta V4", "0.9.5")):
        notice = generator_notice(saved)
        for field in ("title", "detail"):
            assert english(notice["i18n"][field]) == notice[field]


def test_the_build_log_line_is_empty_without_a_notice():
    assert build_stamp.log_line(None) == ""
    line = build_stamp.log_line(generator_notice({}))
    assert line.startswith("Made with an earlier CartoVox build: ")
    assert "replayed onto the new ground" in line


# ---------------------------------------------------------------------------
# The stamp is provenance: written everywhere, answered for nowhere
# ---------------------------------------------------------------------------

def test_the_config_writer_stamps_and_the_reader_does_not_count_it(tmp_path):
    record = write_world_config(str(tmp_path), replace(CONFIG, seed=11))
    saved = json.loads((tmp_path / "world_config.json").read_text())
    assert saved[STAMP_FIELD] == record[STAMP_FIELD] == current_stamp()
    assert generator_notice(saved) is None
    cfg, report = load_saved_config(saved)
    assert report["is_current"], report
    assert STAMP_FIELD not in report["unknown_fields"]
    assert not hasattr(cfg, STAMP_FIELD)


def test_the_stamp_is_outside_the_checkpoint_key():
    from world import stage_checkpoint
    stamped = {"seed": 3, "width": 96, "height": 48, STAMP_FIELD: current_stamp()}
    bare = {key: value for key, value in stamped.items() if key != STAMP_FIELD}
    older = {**bare, STAMP_FIELD: {"app_version": "0.9.3", "release": "Delta V2",
                                   "generator_epoch": 0}}
    digests = {json.dumps(stage_checkpoint._simulated_config(
        load_saved_config(saved)[0]), sort_keys=True, default=str)
        for saved in (stamped, bare, older)}
    assert len(digests) == 1


# ---------------------------------------------------------------------------
# The Sculptor's review and edit plan put the notice first
# ---------------------------------------------------------------------------

NODE = shutil.which("node")
EDITOR = Path(__file__).resolve().parents[1] / "web" / "editor.js"


def _editor(script: str) -> dict:
    import subprocess
    import textwrap
    source = textwrap.dedent(f"""
        const vm = require('vm');
        const fs = require('fs');
        const context = vm.createContext({{
          window: {{}}, document: {{addEventListener() {{}}}}, console}});
        vm.runInContext(fs.readFileSync({json.dumps(str(EDITOR))}, 'utf8')
          + '\\nglobalThis.MapEditor = MapEditor;', context);
        const editor = context.MapEditor.prototype;
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True,
                            timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


REVIEW = {
    "changes": {"added": 1, "changed": 0, "removed": 0},
    "terrain": {"measured": False, "note": "Replayed from the generated base."},
    "preserved": {"cells": 0, "area_km2": 0}, "released": {"cells": 0, "area_km2": 0},
    "sculpt_only": {"cells": 0}, "scope": "Apply runs the full world rebuild.",
    "plan": {"estimate": {"text": "About a minute."}}, "recovery": "Recoverable.",
}
PLAN = {"cost": {"id": "full", "label": "the whole world"}, "edits": [],
        "needs": {"untouched": []}, "checkpoint": {"text": ""}, "browsing": ""}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_review_and_the_plan_lead_with_another_generator():
    notice = generator_notice({})
    result = _editor(f"""
      const review = {json.dumps(REVIEW)}, plan = {json.dumps(PLAN)};
      const notice = {json.dumps(notice)};
      process.stdout.write(JSON.stringify({{
        before: editor.rebuildReviewText.call(editor, {{...review, generator: notice}}),
        same: editor.rebuildReviewText.call(editor, {{...review, generator: null}}),
        planBefore: editor.renderEditPlan.call(editor, {{...plan, generator: notice}}),
        planSame: editor.renderEditPlan.call(editor, {{...plan, generator: null}}),
      }}));
    """)
    assert result["before"].startswith(
        f"{notice['title']}. Rebuilding with ")
    assert "terrain, water or climate may change" in result["before"]
    assert "Made with" not in result["same"]
    assert result["same"] == "Rebuilds the whole world from your edits."
    assert 'class="edit-plan-generator"' in result["planBefore"]
    assert notice["title"] in result["planBefore"]
    assert "edit-plan-generator" not in result["planSame"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_review_says_why_an_edit_rebuilds_the_whole_world():
    """An edit that cannot rebuild only its area says why: the first
    reason the analysis gives (world/edit_influence.py), after the lead."""
    blockers = [{"code": "coast", "reason": "the edit moves the coast"},
                {"code": "glacial_history", "reason": "the ice wore this ground"}]
    result = _editor(f"""
      const review = {json.dumps(REVIEW)};
      process.stdout.write(JSON.stringify(editor.rebuildReviewText.call(editor, {{
        ...review, local_rebuild: {{decision: 'full', blockers: {json.dumps(blockers)}}}}})));
    """)
    assert result == ("Rebuilds the whole world from your edits. Not only the area around it, "
                      "because the edit moves the coast.")


# ---------------------------------------------------------------------------
# A real world: generated, stripped back to a pre-stamp one, rebuilt
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A small generated world, and a way to put it back at its own path.

    Every rebuild runs where the world was built, as in a real library: the
    world's folder is part of what a stage checkpoint answers for.
    """
    root = tmp_path_factory.mktemp("build-stamp")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        live, pristine = root / "live", root / "pristine"
        build_world(replace(CONFIG, seed=7, width=96, height=48, out_dir=str(live),
                            moisture_iterations=20, current_iterations=40,
                            erosion_passes=1, n_cradles=4, n_secondary=6,
                            n_towns=40), atlas_enabled=False)
        shutil.copytree(live, pristine)

        def fresh() -> Path:
            shutil.rmtree(live, ignore_errors=True)
            shutil.copytree(pristine, live)
            return live

        yield fresh
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _config(world: Path) -> dict:
    return json.loads((world / "world_config.json").read_text(encoding="utf-8"))


def _strip_stamp(world: Path) -> None:
    config = _config(world)
    config.pop(STAMP_FIELD, None)
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")


def _rebuild(world: Path, edits, *, keep_checkpoint: bool) -> str:
    from world import stage_checkpoint
    from world.override import resimulate_with_overrides
    if not keep_checkpoint:
        shutil.rmtree(world / stage_checkpoint.CACHE_DIR, ignore_errors=True)
    log: list[str] = []
    resimulate_with_overrides("probe", int(_config(world)["seed"]), "balanced", edits,
                              output_dir=str(world), register=False,
                              name_continuity=True, log_callback=log.append)
    return "\n".join(log)


PIN = {"custom_pois": [{"id": "poi_stamp_bell", "name": "Bell of Tollmere",
                        "kind": "Mystic Landmark", "lat": 12.0, "lon": 30.0}]}
SECOND_PIN = {"custom_pois": [{"id": "poi_stamp_well", "name": "Well of Ashcombe",
                               "kind": "Mystic Landmark", "lat": -8.0, "lon": 60.0}]}


def test_a_new_world_and_its_rebuild_are_stamped(built):
    world = built()
    assert _config(world)[STAMP_FIELD] == current_stamp()

    # A world from before the stamp, rebuilt in full, is told it moves and
    # comes out stamped by this build.
    _strip_stamp(world)
    assert generator_notice(_config(world))["status"] == "missing"
    log = _rebuild(world, PIN, keep_checkpoint=False)
    assert "Made with an earlier CartoVox build: " in log
    assert _config(world)[STAMP_FIELD] == current_stamp()


def test_the_stamp_does_not_cost_a_rebuild_its_checkpoint(built):
    from world.override import _merge_overrides, get_world_overrides
    from world.stage_checkpoint import would_resume
    world = built()
    # The first rebuild keeps the simulated world for the next story edit.
    _rebuild(world, PIN, keep_checkpoint=True)
    _strip_stamp(world)
    merged = _merge_overrides(get_world_overrides(str(world)), SECOND_PIN)
    assert would_resume(str(world), merged) == (True, "")
    log = _rebuild(world, SECOND_PIN, keep_checkpoint=True)
    assert "starts at the names" in log
    # The simulation it resumed was this build's, so it says nothing of a
    # different generator, and the world is stamped as this build's.
    assert "Made with" not in log
    assert _config(world)[STAMP_FIELD] == current_stamp()
