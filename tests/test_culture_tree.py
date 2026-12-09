"""Author cultures and sub-languages sit beside the generated ones.

The overlay is written only when the author acts. Hiding a generated
culture leaves the lore bytes alone, and a rebuild rekeys the generated
ids the way name continuity rekeys their naming ids.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from world.culture_tree import (
    carry, change, language_binding, load, present_cultures, studio_languages, view,
)
from world.name_continuity import Fates


def _world(tmp_path: Path, cultures=None, tongues=None) -> str:
    cultures = cultures if cultures is not None else [
        {"id": "culture_1", "name": "Seed", "demonym": "Seeder", "archetype": "fishers",
         "philosophy": "The tide decides.", "environment": "coast", "primary_hearth": "Haven"},
        {"id": "culture_2", "name": "Inland", "demonym": "Inlander", "archetype": "farmers",
         "philosophy": "Hold the fields.", "environment": "plain", "primary_hearth": "Mill"},
    ]
    tongues = tongues if tongues is not None else {"khorash": {"label": "Khorash", "blurb": "Hard."}}
    lore = {"cultures": cultures}
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    (tmp_path / "world_lore.generated.json").write_text(json.dumps(lore))
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "names": {"tongues": tongues, "cultures": {"C1": "Seed", "C2": "Inland"}},
        "lore": lore,
    }))
    return str(tmp_path)


def _bytes(path: Path) -> bytes:
    return path.read_bytes()


def _node(shown, kind, name):
    return next(row for row in shown[kind]["nodes"] if row["name"] == name)


def _fates(pairs, cultures=("C1", "C2")):
    return Fates(pairs, {"sites": {"cities": list(cultures)},
                         "names": {"cultures": {ident: ident for ident in cultures}}})


def test_a_world_with_no_overlay_is_not_written(tmp_path: Path):
    world = _world(tmp_path)
    lore = _bytes(tmp_path / "world_lore.json")
    generated = _bytes(tmp_path / "world_lore.generated.json")
    summary = _bytes(tmp_path / "world_summary.json")
    rows = json.loads(lore)["cultures"]
    shown = view(world)
    presented = present_cultures(world, rows)
    assert [row["name"] for row in shown["cultures"]["nodes"]] == ["Seed", "Inland"]
    assert [row["name"] for row in presented] == ["Seed", "Inland"]
    assert shown["languages"]["nodes"][0]["id"] == "khorash"
    assert rows[0]["name"] == "Seed" and presented[0] is not rows[0]
    assert not (tmp_path / "codex" / "culture_tree.json").exists()
    assert _bytes(tmp_path / "world_lore.json") == lore
    assert _bytes(tmp_path / "world_lore.generated.json") == generated
    assert _bytes(tmp_path / "world_summary.json") == summary


def test_an_added_culture_nests_and_survives_as_author_data(tmp_path: Path):
    world = _world(tmp_path)
    change(world, {"action": "add-culture", "name": "Harbour Kin", "demonym": "Kin"})
    parent = _node(view(world), "cultures", "Harbour Kin")
    assert parent["authored"] is True and parent["parent"] == "" and parent["depth"] == 0
    change(world, {"action": "add-culture", "name": "Net Menders", "parent": parent["id"], "note": "They mend."})
    shown = view(world)
    child = _node(shown, "cultures", "Net Menders")
    assert child["parent"] == parent["id"] and child["depth"] == 1 and child["note"] == "They mend."
    presented = present_cultures(world, json.loads((tmp_path / "world_lore.json").read_text())["cultures"])
    authored = next(row for row in presented if row["name"] == "Net Menders")
    assert authored["source"] == "author" and authored["field_status"]["philosophy"] == "author"
    assert authored["philosophy"] == "They mend."


def test_hiding_a_generated_culture_leaves_the_lore_bytes_and_can_be_undone(tmp_path: Path):
    world = _world(tmp_path)
    generated = _bytes(tmp_path / "world_lore.generated.json")
    lore = _bytes(tmp_path / "world_lore.json")
    rows = json.loads(lore)["cultures"]
    hidden = change(world, {"action": "hide-culture", "id": "culture_1"})
    assert "Seed" in str(hidden["status"])
    assert [row["name"] for row in present_cultures(world, rows)] == ["Inland"]
    assert hidden["cultures"]["hidden"] == [{"id": "culture_1", "name": "Seed"}]
    assert _bytes(tmp_path / "world_lore.generated.json") == generated
    assert _bytes(tmp_path / "world_lore.json") == lore
    restored = change(world, {"action": "restore-culture", "id": "culture_1"})
    assert "Seed" in str(restored["status"])
    assert [row["name"] for row in present_cultures(world, rows)] == ["Seed", "Inland"]
    assert not (tmp_path / "codex" / "culture_tree.json").exists()
    assert _bytes(tmp_path / "world_lore.generated.json") == generated


def test_removing_an_author_culture_reparents_its_children(tmp_path: Path):
    world = _world(tmp_path)
    root = change(world, {"action": "add-culture", "name": "Harbour Kin"})
    root_id = _node(root, "cultures", "Harbour Kin")["id"]
    change(world, {"action": "add-culture", "name": "Net Menders", "parent": root_id})
    change(world, {"action": "add-culture", "name": "Sailors", "parent": _node(view(world), "cultures", "Net Menders")["id"]})
    change(world, {"action": "remove-culture", "id": _node(view(world), "cultures", "Net Menders")["id"]})
    shown = view(world)
    assert [row["name"] for row in shown["cultures"]["nodes"] if row["authored"]] == ["Harbour Kin", "Sailors"]
    assert _node(shown, "cultures", "Sailors")["parent"] == root_id
    with pytest.raises(ValueError, match="hidden, not deleted"):
        change(world, {"action": "remove-culture", "id": "culture_1"})
    with pytest.raises(ValueError, match="Only a culture you added"):
        change(world, {"action": "hide-culture", "id": root_id})


def test_a_culture_cannot_sit_under_itself_or_past_eight_deep(tmp_path: Path):
    world = _world(tmp_path)
    parent = ""
    for index in range(8):
        shown = change(world, {"action": "add-culture", "name": f"Layer {index}", "parent": parent})
        parent = _node(shown, "cultures", f"Layer {index}")["id"]
    with pytest.raises(ValueError, match="eight deep"):
        change(world, {"action": "add-culture", "name": "Too deep", "parent": parent})
    data = load(world)
    first, second = data["cultures"]["added"][0], data["cultures"]["added"][1]
    first["parent"], second["parent"] = second["id"], first["id"]
    (tmp_path / "codex" / "culture_tree.json").write_text(json.dumps({
        "schema_version": 1, "cultures": data["cultures"], "languages": data["languages"]}))
    with pytest.raises(ValueError, match="cannot sit under itself"):
        change(world, {"action": "add-culture", "name": "Loop", "parent": first["id"]})


def test_a_sub_language_belongs_to_a_tongue(tmp_path: Path):
    world = _world(tmp_path)
    with pytest.raises(ValueError, match="Choose a tongue"):
        change(world, {"action": "add-language", "name": "High Khorash"})
    shown = change(world, {"action": "add-language", "name": "High Khorash", "parent": "khorash",
                           "note": "The court."})
    row = _node(shown, "languages", "High Khorash")
    assert row["parent"] == "khorash" and row["tongue"] == "khorash" and row["authored"] is True
    binding = language_binding(world, row["id"])
    assert binding == {"id": row["id"], "tongue": "khorash", "label": "High Khorash", "authored": True}
    assert language_binding(world, "khorash")["authored"] is False
    choices = studio_languages(world, row["id"])
    assert [item["id"] for item in choices] == ["khorash", row["id"]]
    hidden = change(world, {"action": "hide-language", "id": "khorash"})
    assert hidden["languages"]["nodes"] == []
    assert hidden["languages"]["hidden"] == [{"id": "khorash", "name": "Khorash"}]
    assert [item["id"] for item in studio_languages(world, row["id"])] == [row["id"]]
    with pytest.raises(ValueError, match="hidden, not deleted"):
        change(world, {"action": "remove-language", "id": "khorash"})
    change(world, {"action": "restore-language", "id": "khorash"})
    change(world, {"action": "remove-language", "id": row["id"]})
    assert not (tmp_path / "codex" / "culture_tree.json").exists()


def test_a_sub_language_keeps_its_grammar_apart_from_its_tongue(tmp_path: Path):
    from world import tongue_studio as studio

    world = _world(tmp_path)
    shown = change(world, {"action": "add-language", "name": "High Khorash", "parent": "khorash"})
    ident = _node(shown, "languages", "High Khorash")["id"]
    opened = studio.studio(world, ident)
    assert opened["tongue"] == "khorash" and opened["language"] == ident
    assert opened["authored"] is True and opened["label"] == "High Khorash"
    assert opened["script_label"] == "Khorash"
    assert [row["id"] for row in opened["languages"]] == ["khorash", ident]
    saved = studio.change(world, ident, {"action": "grammar", "grammar": opened["grammar"]})
    assert saved["grammar_saved"] is True and saved["language"] == ident
    stored = json.loads((tmp_path / "codex" / "tongue_studio.json").read_text())
    assert ident in stored["tongues"] and "khorash" not in stored["tongues"]
    # The tongue itself is unchanged: its studio still has no saved grammar.
    assert studio.studio(world, "khorash")["grammar_saved"] is False


def test_carry_rekeys_generated_culture_ids_and_skips_an_untouched_file(tmp_path: Path):
    world = _world(tmp_path)
    assert carry(world, _fates({"cultures": {"C4": "C2", "C1": "C1"}})) == []
    assert not (tmp_path / "codex" / "culture_tree.json").exists()
    added = change(world, {"action": "add-culture", "name": "Harbour Kin", "parent": "culture_2"})
    change(world, {"action": "hide-culture", "id": "culture_2"})
    author_id = _node(added, "cultures", "Harbour Kin")["id"]
    raw = _bytes(tmp_path / "codex" / "culture_tree.json")
    assert carry(world, _fates({"cultures": {"C1": "C1", "C2": "C2"}})) == []
    assert _bytes(tmp_path / "codex" / "culture_tree.json") == raw
    moves = carry(world, _fates({"cultures": {"C1": "C1", "C4": "C2"}}))
    assert {"was": "culture_2", "now": "culture_4"} in moves
    kept = load(world)
    assert kept["cultures"]["hidden"] == ["culture_4"]
    assert kept["cultures"]["added"][0]["id"] == author_id
    assert kept["cultures"]["added"][0]["parent"] == "culture_4"
    # C4 was the culture and the rebuild no longer has it: the hide is
    # dropped and the author culture, whose parent left, becomes a root.
    released = carry(world, _fates({"cultures": {"C1": "C1"}}, cultures=("C1", "C4")))
    assert load(world)["cultures"]["hidden"] == []
    assert load(world)["cultures"]["added"][0]["parent"] == ""
    assert load(world)["cultures"]["added"][0]["id"] == author_id
