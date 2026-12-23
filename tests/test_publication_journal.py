"""ES-1 part J: one publication of many files, recoverable at every boundary, with a joint undo.

docs/design/es1-publication-journal.md. The crash tests stop a real process
with ``os._exit`` at each named boundary (``publication_journal._FAULT``) and
then recover in this one, as the server does before it serves a read.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publication_journal_world as fixture  # noqa: E402

from world import publication, publication_journal as pj  # noqa: E402
from world.historical_maps import load_historical_map, undo_summary, update_historical_map  # noqa: E402
from world.manifest import load_manifest, record_revision  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    return fixture.build(tmp_path_factory.mktemp("pj") / "world")


@pytest.fixture
def world(base, tmp_path):
    target = tmp_path / "world"
    shutil.copytree(base, target, symlinks=True)
    return target


def _journal_left(world):
    root = world / pj.JOURNAL_DIR
    return sorted(name for name in os.listdir(root) if name != pj.IMAGES) if root.is_dir() else []


# ---------------------------------------------------------------------------
# Coverage
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path,category", [
    ("overrides.json", "author"), ("historical_map.json", "author"), ("historical_map.undo.json", "author"),
    ("history_pins.json", "author"), ("history_chronicle_ids.json", "author"),
    ("history_states/" + "a" * 64 + ".json", "author"), ("history/trade/run-1.json", "author"),
    ("world_data.npz", "output"), ("world_summary.json", "output"), ("03_political.png", "output"),
    ("city_plans/c1.json", "output"), ("publication_state.json", "seal"),
])
def test_covered_paths_are_an_explicit_list(path, category):
    assert pj.covered(path) == category


@pytest.mark.parametrize("path", [
    "world.json", "revisions/r0001/revision.json", "manuscripts/book.json", "codex/people/a.md",
    "../outside.json", "history_states/short.json", "history/trade/../x.json", "city_plans/.hidden/x",
    "campaigns.json", "", "/abs.json",
])
def test_everything_else_is_refused(world, path):
    assert pj.covered(path) is None or path == "world.json"
    if path and not path.startswith(("/", "..")) and ".." not in path:
        with pytest.raises(pj.PublicationRefused):
            pj.publish(world, {path: b"{}\n"}, {"run_id": "r1"}, label="x")
    assert not _journal_left(world)


# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------

def test_one_publication_commits_every_half_and_one_revision(world):
    before = load_manifest(str(world))
    done = fixture.publish(world, base_revision=before["active_revision"])
    assert fixture.published(world)
    after = load_manifest(str(world))
    assert len(after["revisions"]) == len(before["revisions"]) + 1
    assert after["active_revision"] == done["revision"]["id"]
    assert done["revision"]["metadata"]["publication"] == done["transaction"]
    assert sorted(done["changed"]) == sorted([
        "historical_map.json", "historical_map.undo.json", "history/trade/run-0001.json",
        "overrides.json", "publication_state.json", "world_summary.json"])
    # The outputs are sealed again, as one build: verify still holds.
    assert publication.verify(world)["verified"]
    assert undo_summary(str(world))["undo"] == "accepting the ferry run"
    assert not _journal_left(world)
    # The run record is the canonical JSON of what was accepted.
    assert json.loads((world / "history/trade/run-0001.json").read_text()) == fixture.RUN


def test_accepting_twice_returns_the_first_revision_and_a_changed_world_needs_a_new_preview(world):
    base = load_manifest(str(world))["active_revision"]
    first = fixture.publish(world)
    state = fixture.state(world)
    again = fixture.publish(world)
    assert again["already"] and again["revision"]["id"] == first["revision"]["id"]
    assert fixture.state(world) == state
    with pytest.raises(pj.PublicationConflict):
        pj.publish(world, {}, {**fixture.RUN, "span": 200}, label="x")
    with pytest.raises(pj.PublicationConflict):
        pj.publish(world, {}, {"run_id": "run-0002"}, label="x", base_revision=base)
    assert fixture.state(world) == state


def test_refused_validation_changes_nothing(world):
    state = fixture.state(world)

    def refuse(copy):
        assert json.loads((copy / "overrides.json").read_text()) == fixture.NEW_OVERRIDES
        raise pj.PublicationRefused("the ferry landing is under water")

    with pytest.raises(pj.PublicationRefused, match="under water"):
        fixture.publish(world, validate=refuse)
    with pytest.raises(pj.PublicationRefused, match="not valid JSON"):
        pj.publish(world, {"overrides.json": b"{"}, {"run_id": "r1"}, label="x")
    assert fixture.state(world) == state and not _journal_left(world)


def test_a_staging_step_cannot_write_the_live_world_in_place(world):
    import numpy as np
    state = fixture.state(world)
    np.savez_compressed(world / "world_data.npz", a=np.arange(3))
    state = fixture.state(world)

    def in_place(copy):
        # np.savez_compressed opens the path for writing: through the copy's
        # link that would be the live archive.
        np.savez_compressed(copy / "world_data.npz", a=np.arange(4))

    with pytest.raises(pj.PublicationRefused, match="in place"):
        pj.publish(world, in_place, {"run_id": "r1"}, label="x")
    assert fixture.state(world) == state

    def appended(copy):
        with open(copy / "overrides.json", "a", encoding="utf-8") as handle:
            handle.write(" ")

    with pytest.raises(pj.PublicationRefused, match="in place"):
        pj.publish(world, appended, {"run_id": "r1"}, label="x")
    assert fixture.state(world) == state and not _journal_left(world)


def test_outputs_are_never_sealed_over_a_world_that_does_not_verify(world):
    (world / "world_summary.json").write_text('{"tampered": true}\n')
    state = fixture.state(world)
    with pytest.raises(pj.PublicationRefused, match="do not verify"):
        fixture.publish(world)
    assert fixture.state(world) == state


def test_an_error_while_applying_puts_the_world_back_at_once(world, monkeypatch):
    state = fixture.state(world)

    def fail(point):
        if point == "after_revision":
            raise OSError("disk full")

    monkeypatch.setattr(pj, "_FAULT", fail)
    with pytest.raises(OSError, match="disk full"):
        fixture.publish(world)
    assert fixture.state(world) == state and not _journal_left(world)


def test_the_ordinary_chronicle_filing_runs_unchanged_on_the_private_copy(tmp_path, monkeypatch):
    """A verified run is filed by either caller to the same bytes (step 5)."""
    # The two filings are stamped with the second they were made in.
    clock = SimpleNamespace(time=lambda: 1_800_000_000.0)
    for module in ("world.historical_maps", "world.annotations"):
        monkeypatch.setattr(f"{module}.time", clock)
    import living_history_world as lh_fixture
    from world import living_history as lh
    from world.historical_state import verified_state
    built = lh_fixture.build(tmp_path / "base")
    lh.run_history(str(built), {"span": 120, "tempo": "turbulent"}, write_chronicle=False)
    ordinary, journal = tmp_path / "ordinary", tmp_path / "journal"
    shutil.copytree(built, ordinary, symlinks=True)
    shutil.copytree(built, journal, symlinks=True)
    lh.apply_to_chronicle(str(ordinary))
    run = json.loads((journal / "history_run.json").read_text())
    state = verified_state(str(journal))
    pj.publish(journal, {}, {"run_id": "lh-1"},
               lambda copy: lh.file_verified_run(str(copy), run, state), label="filing")
    for name in ("historical_map.json", "history_chronicle_ids.json", f"history_states/{state[0]}.json"):
        assert (journal / name).read_bytes() == (ordinary / name).read_bytes(), name
    assert (journal / "history_pins.json").exists() == (ordinary / "history_pins.json").exists()


# ---------------------------------------------------------------------------
# Joint undo and redo
# ---------------------------------------------------------------------------

def test_undo_takes_back_both_halves_and_redo_puts_them_again(world):
    before = fixture.state(world)
    fixture.publish(world)
    published = {name: digest for name, digest in fixture.state(world).items()}
    stepped = update_historical_map(str(world), {"action": "undo"})
    assert stepped["stepped"]["linked"] and stepped["stepped"]["action"] == "undo"
    now = fixture.state(world)
    # Everything the publication changed is as it was; only the undo stack
    # and the revision history moved on.
    moved = {name for name in set(before) | set(now) if before.get(name) != now.get(name)}
    assert moved <= {"historical_map.undo.json", "world.json"} | {
        name for name in now if name.startswith("revisions/")}
    assert publication.verify(world)["verified"]
    assert undo_summary(str(world)) == {"undo": None, "redo": "accepting the ferry run"}
    update_historical_map(str(world), {"action": "redo"})
    assert fixture.published(world)
    again = fixture.state(world)
    for name in ("overrides.json", "world_summary.json", "historical_map.json", "history/trade/run-0001.json"):
        assert again[name] == published[name]
    kinds = [row["kind"] for row in load_manifest(str(world))["revisions"]]
    assert kinds[-3:] == ["trade_accept", "publication_undo", "publication_redo"]
    # Only the images the stacks still name are kept.
    images = os.listdir(world / pj.JOURNAL_DIR / pj.IMAGES)
    assert images == [json.loads((world / "historical_map.undo.json").read_text())["undo"][-1]["linked"]["images"]]


def test_a_later_conflicting_edit_blocks_undo_with_its_reason(world):
    fixture.publish(world)
    (world / "overrides.json").write_text('{"version": 1, "operations": [{"op": "later"}]}\n')
    state = fixture.state(world)
    with pytest.raises(pj.UndoBlocked, match="overrides.json changed after accepting the ferry run"):
        update_historical_map(str(world), {"action": "undo"})
    # Never a stale folder over newer work: nothing moved, and the step stays offered.
    assert fixture.state(world) == state
    assert undo_summary(str(world))["undo"] == "accepting the ferry run"


def test_a_rebuild_after_the_publication_blocks_undo(world):
    fixture.publish(world)
    publication.begin(world)
    publication.writing(world)
    (world / "world_summary.json").write_text('{"settlements": []}\n')
    publication.finish(world, numerical=False, summary=True)
    with pytest.raises(pj.UndoBlocked, match="world_summary.json|publication_state.json"):
        pj.undo(world)


def test_ordinary_chronicle_edits_after_a_publication_undo_first(world):
    fixture.publish(world)
    data = load_historical_map(str(world))
    era = next(row for row in data["eras"] if row["id"] == "era_trade_1")
    update_historical_map(str(world), {"action": "update_era", "era_id": era["id"], "updates": {"title": "Renamed"}})
    first = update_historical_map(str(world), {"action": "undo"})
    assert not first["stepped"].get("linked")
    assert fixture.published(world)
    second = update_historical_map(str(world), {"action": "undo"})
    assert second["stepped"]["linked"]
    assert json.loads((world / "overrides.json").read_text()) == {"version": 1, "operations": []}


def test_a_new_revision_of_other_files_does_not_block_undo(world):
    fixture.publish(world)
    record_revision(str(world), kind="checkpoint", label="Named checkpoint")
    pj.undo(world)
    assert json.loads((world / "overrides.json").read_text()) == {"version": 1, "operations": []}


# ---------------------------------------------------------------------------
# Crashes at every boundary
# ---------------------------------------------------------------------------

BEFORE_MARKER = ("before_stage", "after_stage", "after_prepare", "mid_apply", "after_apply", "after_revision")
AFTER_MARKER = ("after_marker", "mid_finish")

CRASH = """
import os, sys
from pathlib import Path
sys.path[:0] = [{root!r}, {tests!r}]
import publication_journal_world as fixture
from world import publication_journal as pj
point, action = {point!r}, {action!r}
pj._FAULT = lambda at: os._exit(17) if at == point else None
world = Path({world!r})
if action == "publish":
    fixture.publish(world)
elif action == "recover":
    pj.recover(world)
else:
    pj.step(world, action)
os._exit(0)
"""


def _crash(world, point, action="publish"):
    code = CRASH.format(root=str(ROOT), tests=str(ROOT / "tests"), point=point, action=action, world=str(world))
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert result.returncode in (0, 17), result.stderr
    return result.returncode == 17


@pytest.mark.parametrize("point", BEFORE_MARKER)
def test_a_crash_before_the_marker_leaves_exactly_the_old_world(world, point):
    state = fixture.state(world)
    assert _crash(world, point)
    # The crash really came where it was named: from the journal on, a
    # publication is pending, and from mid_apply the first file (in path
    # order, historical_map.json) is already the new one on disk.
    assert pj.pending(world) == (point not in ("before_stage",))
    replaced = fixture.state(world)["historical_map.json"] != state["historical_map.json"]
    assert replaced == (point in ("mid_apply", "after_apply", "after_revision"))
    # The server recovers before it serves the next read of this world.
    pj.recover(world)
    assert fixture.state(world) == state
    assert not _journal_left(world) and not pj.pending(world)
    assert publication.verify(world)["verified"]
    # And the run can be accepted afterwards.
    fixture.publish(world)
    assert fixture.published(world)


@pytest.mark.parametrize("point", AFTER_MARKER)
def test_a_crash_after_the_marker_leaves_exactly_the_new_world(world, point):
    assert _crash(world, point)
    pj.recover(world)
    assert fixture.published(world)
    assert not _journal_left(world)
    pj.undo(world)
    assert json.loads((world / "overrides.json").read_text()) == {"version": 1, "operations": []}


@pytest.mark.parametrize("first", ("mid_apply", "after_revision", "after_marker"))
def test_a_crash_during_recovery_is_recovered_again(world, first):
    state = fixture.state(world)
    assert _crash(world, first)
    assert _crash(world, "during_recovery", "recover")
    pj.recover(world)
    if first == "after_marker":
        assert fixture.published(world)
    else:
        assert fixture.state(world) == state
    assert not _journal_left(world)


@pytest.mark.parametrize("point", BEFORE_MARKER + AFTER_MARKER)
@pytest.mark.parametrize("action", ("undo", "redo"))
def test_undo_and_redo_are_whole_at_every_boundary(world, point, action):
    fixture.publish(world)
    if action == "redo":
        pj.undo(world)
    before = fixture.state(world)
    assert _crash(world, point, action)
    pj.recover(world)
    assert not _journal_left(world)
    if point in BEFORE_MARKER:
        assert fixture.state(world) == before
    elif action == "undo":
        assert json.loads((world / "overrides.json").read_text()) == {"version": 1, "operations": []}
        assert not (world / "history/trade/run-0001.json").exists()
    else:
        assert fixture.published(world)
    assert publication.verify(world)["verified"]


def test_a_world_that_never_publishes_gets_no_journal(world):
    state = fixture.state(world)
    assert pj.recover(world) is None and not pj.pending(world)
    update_historical_map(str(world), {"action": "add_era", "era": {"title": "Another age"}})
    update_historical_map(str(world), {"action": "undo"})
    assert not (world / pj.JOURNAL_DIR).exists()
    assert fixture.state(world)["overrides.json"] == state["overrides.json"]


def test_the_server_recovers_a_cut_short_publication_before_it_serves_a_read(world):
    import studio
    state = fixture.state(world)
    assert _crash(world, "mid_apply")
    seen = {}

    class Request:
        path = "/api/worlds/w/cell"

        def _resolve_world_dir(self, _world_id, must_exist=False):
            return str(world)

    def read():
        seen["overrides"] = (world / "overrides.json").read_bytes()
        seen["pending"] = pj.pending(world)
        return "served"

    assert studio.StudioHandler._with_world_read(Request(), "w", read) == "served"
    assert not seen["pending"]
    assert fixture.state(world) == state


def test_every_sentence_the_journal_can_send_is_a_catalog_message():
    import ast
    import csv
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        catalog = {row[0] for row in csv.reader(source, delimiter="\t")}
    tree = ast.parse((ROOT / "world/publication_journal.py").read_text(encoding="utf-8"))
    keys = {node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Text"
            and node.args and isinstance(node.args[0], ast.Constant)}
    assert len(keys) >= 19 and sorted(keys - catalog) == []


def test_the_write_guard_is_per_thread_and_leaves_open_as_it_was(world, tmp_path):
    import builtins
    import threading
    original = (builtins.open, os.open)
    other = tmp_path / "other.txt"
    results = []

    def stage(copy):
        # Another thread writes a live file of this world meanwhile: not refused.
        thread = threading.Thread(target=lambda: results.append(
            (world / "notes.txt").write_text("from another request") and True))
        thread.start()
        thread.join()
        other.write_text("outside the world")
        (copy / "overrides.json").unlink()
        (copy / "overrides.json").write_text('{"version": 1, "operations": [{"op": "x"}]}\n')

    pj.publish(world, stage, {"run_id": "guard-1"}, label="guarded")
    assert results == [True] and other.read_text() == "outside the world"
    assert (builtins.open, os.open) == original
