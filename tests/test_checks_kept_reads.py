"""What a run of Checks keeps from one run to the next, and that each kept
reading answers as a fresh one: the dated states it only reads, the
input fingerprint's order, the name index and the compiled claims."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from test_continuity_golden import _golden_world
from world import historical_cache
from world.manuscript import check_coverage, prose_claims
from world.manuscript.canon import Canon
from world.manuscript.continuity_checks import (WorldNames, _deletion_index, lookalike_issues)


@pytest.fixture()
def world(tmp_path):
    historical_cache.STATES.clear()
    yield _golden_world(tmp_path)
    historical_cache.STATES.clear()


def _shape(state):
    return {key: value for key, value in state.__dict__.items() if key != "_kept"}


def test_a_shared_state_reads_as_a_copied_one_and_keeps_its_own_writes(world):
    first = historical_cache.state_at(world, 412)
    assert first.metadata["status"] != "unavailable" and len(historical_cache.STATES.entries) == 1
    copied = historical_cache.state_at(world, 412)
    shared = historical_cache.state_at(world, 412, shared=True)
    assert _shape(shared) == _shape(copied)
    # What the state's own readers write stays with that state.
    shared.realm_grid(4, 8)
    shared.metadata["note"] = "changed by one reader"
    shared.kept("towns", lambda: ["kept by one reader"])
    again = historical_cache.state_at(world, 412, shared=True)
    assert again._grids == {} and "_kept" not in again.__dict__
    assert again.metadata == copied.metadata and again.realm_names == copied.realm_names
    assert _shape(historical_cache.state_at(world, 412)) == _shape(copied)


def _reference_fingerprint_order(world_dir, book):
    """The record order input_fingerprint had while it sorted paths."""
    root = Path(os.path.realpath(world_dir))
    book_dir = Path(check_coverage._book_dir(world_dir, book))
    paths = {root / name for name in check_coverage.INPUT_FILES}
    paths.update((root / "history_states").glob("*.json"))
    paths.update({book_dir / "manuscript.json", book_dir / "continuity_accepted.json"})
    codex = root / "codex"
    for folder, dirs, files in os.walk(codex):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name != "_template")
        if Path(folder) == codex / "novels":
            dirs[:] = [name for name in dirs if name == book_dir.name]
        paths.update(Path(folder) / name for name in files if name.endswith(".md") and not name.startswith("."))
    return [path.relative_to(root).as_posix() for path in sorted(paths)]


def test_the_fingerprint_reads_its_files_in_the_order_paths_sorted_in(world, monkeypatch):
    codex = Path(world) / "codex"
    # Names that sort one way as text and another as paths.
    for relative in ("a b.md", "a/x.md", "a-b/y.md", "A.md", "a.md", "_generated/z z/q.md", "_generated/z/q.md"):
        page = codex / relative
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("# page\n", encoding="utf-8")
    seen = []
    original = check_coverage.source_record
    monkeypatch.setattr(check_coverage, "source_record",
                        lambda root, relative: seen.append(relative) or original(root, relative))
    check_coverage.input_fingerprint(world, "Book")
    assert seen == _reference_fingerprint_order(world, "Book")


def test_names_built_on_a_kept_index_find_the_same_slips():
    names = ["Stillmere", "Highport", "Eastwatch", "Vale's End"]
    vocabulary = {"the", "harbour"}
    kept = WorldNames(names, vocabulary)
    _deletion_index.cache_clear()
    fresh = WorldNames(names, vocabulary)
    for word in ("Stilmere", "Higport", "Eastwach", "Harbour", "Nowhere", "Stillmere"):
        assert kept.nearest(word) == fresh.nearest(word)
    assert fresh.nearest("Stilmere") == "Stillmere"
    assert WorldNames(names, vocabulary)._index is fresh._index


def test_a_look_alike_name_is_found_only_as_a_whole_word():
    segments = [{"id": "open", "text": "Arnor rode out."},
                {"id": "s1", "text": "Arnormere lay quiet. Then Arnar came."}]
    seen, said = {}, set()
    issues = lookalike_issues(segments, {}, "One", [("Arnor", "Arnar")], seen, said, kind="lookalike-place")
    assert [(issue["scene"], issue["quote"]) for issue in issues] == [("s1", "Arnar")]
    assert seen == {"Arnor": "One", "Arnar": "One"}


def test_canon_settles_by_whole_words_and_an_empty_canon_settles_nothing():
    finding = {"subjects": ["Highport"], "claims": ["village"]}
    assert Canon().settles(finding) is None
    canon = Canon([("log", "Highportside is a village."), ("log", "Highport stays a village, the hill folk say.")])
    assert canon.settles(finding) == {"by": "log", "line": "Highport stays a village, the hill folk say."}
    assert canon.settles({"subjects": ["Eastwatch"], "claims": []}) is None


def test_claim_patterns_are_compiled_once():
    pattern = r"(?<![\w'’])(?P<place>Highport|Eastwatch)(?!\w)"
    assert prose_claims._compile(pattern) is prose_claims._compile(pattern)
