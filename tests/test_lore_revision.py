"""Lore saves name the revision they were made from.

The Lore editor, the catalogue, the market and nation editors and the describe
sheets each hold a copy of the one ``lore_overrides.json`` and save it whole.
Before the revision check a tab opened earlier saved its copy over newer edits
made elsewhere (a currency, a town's specialty, a government, a rename). Now a
save names the revision it read; a stale one is answered 409 with the current
document and nothing is written, and a save that names none is refused.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from studio_routes.world_actions import dispatch_world_action_route
from studio_routes.world_mutations import dispatch_world_mutation_route
from studio_routes.world_read import dispatch_world_read_route
from world.lore_override import lore_overrides_revision, save_lore_overrides
from world.nation_brief import roster_revision


WORLD_ID = "world_lore_revision"


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    return world


@contextmanager
def _quiet_reapply():
    # The save's later stages (reapply, revision, search) have their own
    # tests; these are about whether the document is written at all.
    with (
        patch("world.lore_override.reapply_to_world", return_value={}),
        patch("studio_routes.world_mutations.record_revision"),
        patch("world.manager.invalidate_search_index"),
    ):
        yield


def _read(root: Path):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/lore_overrides", query={}, worlds_root=str(root))


def _patch(root: Path, suffix: str, body):
    return dispatch_world_mutation_route(
        "PATCH", f"/api/worlds/{WORLD_ID}/{suffix}", body=body, worlds_root=str(root))


def test_a_save_from_the_revision_read_is_written_and_answers_the_next_revision(tmp_path):
    world = _world(tmp_path)
    save_lore_overrides(str(world), {"trade": {"currency_system": "salt"}})
    read = _read(tmp_path)
    assert read.status == 200
    assert read.body["revision"] == lore_overrides_revision(str(world))
    overrides = read.body["overrides"]
    overrides["renames"]["realms"] = {"realm_1": "The Amber March"}
    with _quiet_reapply():
        saved = _patch(tmp_path, "lore_overrides",
                       {"overrides": overrides, "revision": read.body["revision"]})
    assert saved.status == 200
    on_disk = json.loads((world / "lore_overrides.json").read_text())
    assert on_disk["renames"]["realms"] == {"realm_1": "The Amber March"}
    assert on_disk["trade"]["currency_system"] == "salt"
    # The answer is the document as saved, with the revision the next save
    # must name.
    assert saved.body["revision"] == lore_overrides_revision(str(world))
    assert saved.body["revision"] != read.body["revision"]
    assert saved.body["overrides"]["renames"]["realms"] == {"realm_1": "The Amber March"}


def test_a_stale_save_is_answered_409_with_the_current_lore_and_writes_nothing(tmp_path):
    world = _world(tmp_path)
    save_lore_overrides(str(world), {})
    stale = _read(tmp_path).body
    # Another editor keeps a currency and a town specialty meanwhile.
    save_lore_overrides(str(world), {"markets": {"edits": {}, "currency": {
        "name": "crown", "per_index": 2.0, "bases": {}}}})
    newer = (world / "lore_overrides.json").read_bytes()
    mine = stale["overrides"]
    mine["notes"] = {"plan": "The council meets at dusk."}
    with _quiet_reapply():
        refused = _patch(tmp_path, "lore_overrides",
                         {"overrides": mine, "revision": stale["revision"]})
    assert refused.status == 409
    assert (world / "lore_overrides.json").read_bytes() == newer
    conflict = refused.body["conflict"]
    assert conflict["revision"] == lore_overrides_revision(str(world))
    assert conflict["overrides"]["markets"]["currency"]["name"] == "crown"
    assert "changed in another window" in refused.body["error"]


def test_a_save_that_names_no_revision_is_refused_not_taken_as_fresh(tmp_path):
    world = _world(tmp_path)
    save_lore_overrides(str(world), {"notes": {"kept": "Earlier"}})
    before = (world / "lore_overrides.json").read_bytes()
    with _quiet_reapply():
        for body in ({"overrides": {"notes": {}}},
                     {"overrides": {"notes": {}}, "revision": ""},
                     {"overrides": {"notes": {}}, "revision": 7},
                     {"notes": {}, "revision": None}):
            refused = _patch(tmp_path, "lore_overrides", body)
            assert refused.status == 400, body
            assert "Reload the lore" in refused.body["error"]
        bare = _patch(tmp_path, "lore_overrides",
                      {"revision": lore_overrides_revision(str(world))})
    assert bare.status == 400
    assert (world / "lore_overrides.json").read_bytes() == before


def test_every_writer_moves_the_revision(tmp_path):
    """A hash of the saved bytes, so a write that never heard of revisions
    -- a rename, a rebuild carrying author data, a vault sync -- still makes
    an older copy stale."""
    world = _world(tmp_path)
    empty = lore_overrides_revision(str(world))
    assert empty == lore_overrides_revision(str(world))
    save_lore_overrides(str(world), {"renames": {"world": "Ys"}})
    first = lore_overrides_revision(str(world))
    assert first != empty
    (world / "lore_overrides.json").write_text(
        (world / "lore_overrides.json").read_text().replace("Ys", "Lyonesse"))
    assert lore_overrides_revision(str(world)) != first


def _nation_world(root: Path) -> Path:
    world = _world(root)
    (world / "world_summary.json").write_text(json.dumps({
        "names": {"realms": {"C1": "Westreach", "C2": "Emberhold"}}}))
    (world / "world_lore.json").write_text(json.dumps({"realms": [
        {"id": "realm_1", "name": "Westreach", "provenance": {"realm_owner_id": 0}},
        {"id": "realm_2", "name": "Emberhold", "provenance": {"realm_owner_id": 1}}]}))
    save_lore_overrides(str(world), {})
    return world


def test_a_nation_colour_names_the_lore_revision_it_read(tmp_path):
    world = _nation_world(tmp_path)
    read = lore_overrides_revision(str(world))
    missing = _patch(tmp_path, "nation-colour", {"value": 1, "colour": "#112233"})
    assert missing.status == 400
    saved = _patch(tmp_path, "nation-colour",
                   {"value": 1, "colour": "#112233", "revision": read})
    assert saved.status == 200 and saved.body["author_colour"] == "#112233"
    assert saved.body["revision"] == lore_overrides_revision(str(world))

    # A copy read before that colour: the answer says what the nation's colour
    # is now, so the panel can tell it from an edit elsewhere in the lore.
    before = (world / "lore_overrides.json").read_bytes()
    stale = _patch(tmp_path, "nation-colour",
                   {"value": 1, "colour": "#445566", "revision": read})
    assert stale.status == 409
    assert stale.body["conflict"]["author_colour"] == "#112233"
    assert stale.body["conflict"]["revision"] == saved.body["revision"]
    assert (world / "lore_overrides.json").read_bytes() == before

    # A note saved elsewhere: the other nation's colour is untouched by it.
    save_lore_overrides(str(world), {**json.loads(before), "notes": {"n": "x"}})
    elsewhere = _patch(tmp_path, "nation-colour",
                       {"value": 0, "colour": "#778899", "revision": saved.body["revision"]})
    assert elsewhere.status == 409
    assert elsewhere.body["conflict"]["author_colour"] is None


def test_the_realm_roster_names_its_revision_too(tmp_path):
    world = _world(tmp_path)
    (world / "nation_brief.json").write_text(json.dumps({"realms": [{"name": "Westreach"}]}))
    read = dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/nation-brief", query={}, worlds_root=str(tmp_path))
    assert read.body["revision"] == roster_revision(str(world))

    def post(body):
        return dispatch_world_action_route(
            f"/api/worlds/{WORLD_ID}/nation-brief", body=body, worlds_root=str(tmp_path))

    with patch("world.nation_brief.save_roster", return_value={"realms": []}) as save:
        assert post({"brief": {"realms": []}}).status == 400
        save.assert_not_called()
        stale = post({"brief": {"realms": []}, "revision": "0" * 16})
        assert stale.status == 409
        assert stale.body["conflict"]["revision"] == read.body["revision"]
        assert [row["name"] for row in stale.body["conflict"]["brief"]["realms"]] == ["Westreach"]
        save.assert_not_called()
        fresh = post({"brief": {"realms": []}, "revision": read.body["revision"]})
    assert fresh.status == 200 and fresh.body["saved"] is True
    save.assert_called_once()


def test_a_closing_page_merges_its_edits_into_the_newest_lore(tmp_path):
    """A page going away sends only what it held, with no revision: it is
    merged into what the project holds now, so nothing saved meanwhile in
    another window is lost and nothing it typed is either."""
    world = _world(tmp_path)
    save_lore_overrides(str(world), {
        "renames": {"world": "Kept", "religions": {"religion_2": "The Tide"}},
        "realms": {"realm_1": {"motto": "Salt", "ruler": {"name": "Ana", "title": "Queen"}}},
        "timeline": {"eras": {"The Long Peace": {"summary": "Quiet"}}},
    })
    patch_body = {"patch": {
        "renames": {"religions": {"religion_1": "The Ebb"}},
        "realms": {"realm_1": {"history": "Long.", "ruler": {"personality": "Patient."}}},
        "timeline": {"eras": {"The Long Peace": {"summary": "Not so quiet"}}},
        "trade": {"currency_system": "salt"},
    }}
    with _quiet_reapply():
        saved = _patch(tmp_path, "lore_overrides/merge", patch_body)
        refused = _patch(tmp_path, "lore_overrides/merge", {"patch": {"realms": "no"}})
    assert saved.status == 200 and saved.body["revision"] == lore_overrides_revision(str(world))
    on_disk = json.loads((world / "lore_overrides.json").read_text())
    assert on_disk["renames"]["world"] == "Kept"
    assert on_disk["renames"]["religions"] == {"religion_2": "The Tide", "religion_1": "The Ebb"}
    assert on_disk["realms"]["realm_1"] == {
        "motto": "Salt", "history": "Long.",
        "ruler": {"name": "Ana", "title": "Queen", "personality": "Patient."}}
    assert on_disk["timeline"]["eras"]["The Long Peace"]["summary"] == "Not so quiet"
    assert on_disk["trade"]["currency_system"] == "salt"
    assert refused.status == 400
