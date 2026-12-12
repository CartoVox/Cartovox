"""Round trips through Markdown, including stale editors and Dynasty ownership."""
import json
from pathlib import Path

import pytest

from world import family, family_chart, family_edits
from world.manuscript.base import ManuscriptConflict
from world.manuscript.characters import create_character, list_characters


def change(root, first, second, kind="parent", operation="add", **values):
    revision = family_edits.revision(root, list_characters(root, snapshot=True))
    return family_edits.edit(root, {"revision": revision, "from": first, "to": second, "kind": kind,
                                    "operation": operation, **values})


def undo(root, result):
    family_edits.edit(root, {**result, "operation": "undo"})


def pages(root):
    return {p["id"]: p["fields"] for p in list_characters(root)}


def test_typed_parent_sets_sibling_and_secret(tmp_path):
    create_character(tmp_path, "Kit")
    change(tmp_path, None, "Kit", name="Fenn", status="fostered", secret=True)
    change(tmp_path, None, "Kit", name="Rue")
    change(tmp_path, None, "Kit", name="Tam")
    change(tmp_path, "Kit", None, "sibling", name="Bee")
    g = family.world_graph(tmp_path)
    assert g["parents"]["Kit"] == ["Rue", "Tam", "Fenn"]
    positions = {p["id"]: p["x"] for p in family_chart.read(tmp_path, "Kit")["nodes"]}
    assert positions["Rue"] < positions["Tam"] < positions["Fenn"]
    assert family.relatives(g, "Bee")["siblings"] == ["Kit"]
    assert set(pages(tmp_path)["Kit"]["parents"].split(", ")) == {"Fenn", "Rue", "Tam"}
    safe = family_chart.read(tmp_path, "Kit", player=True)
    assert "Fenn" not in json.dumps(safe)
    change(tmp_path, "Rue", "Bee")
    assert all(e["kind"] != "sibling" for e in family_chart.read(tmp_path, "Kit")["edges"])
    with pytest.raises(ValueError):
        change(tmp_path, "Kit", "Rue")


def test_partner_edits_and_undo_restore_both_pages_exactly(tmp_path):
    create_character(tmp_path, "Zed", {"spouses": "R, Other"}, summary="My own text")
    create_character(tmp_path, "Rue", {"aliases": "R"})
    folder = tmp_path / "codex" / "characters"
    before = {p: p.read_bytes() for p in folder.glob("*.md")}
    edit = change(tmp_path, "Zed", "Rue", "spouse", "change", status="consort")
    fields = pages(tmp_path)
    assert fields["Zed"]["spouses"] == "Other, Rue"
    assert fields["Rue"]["spouses"] == "Zed"
    assert json.loads(fields["Rue"]["family_links"])["links"][0]["id"] == "Zed"
    assert not json.loads(fields["Zed"]["family_links"]).get("links")
    removal = change(tmp_path, "Rue", "Zed", "spouse", "remove")
    assert pages(tmp_path)["Zed"]["spouses"] == "Other"
    undo(tmp_path, removal)
    assert pages(tmp_path) == fields
    undo(tmp_path, edit)
    assert {p: p.read_bytes() for p in folder.glob("*.md")} == before


def test_deleted_or_renamed_target_never_reappears_from_a_shadow(tmp_path):
    create_character(tmp_path, "Kit")
    change(tmp_path, None, "Kit", name="Zed")
    path = tmp_path / "codex" / "characters" / "Zed.md"
    path.write_text(path.read_text().replace("name: Zed", "name: Lin"))
    assert family_chart.read(tmp_path, "Kit")["nodes"][0]["name"] == "Lin"
    path.unlink()
    assert len(family_chart.read(tmp_path, "Kit")["nodes"]) == 1
    change(tmp_path, None, "Kit", name="Other")
    assert "Zed" not in json.dumps(pages(tmp_path)["Kit"])


def test_undo_creation_and_reject_stale_saves(tmp_path):
    from studio_routes.society import patch_family_chart
    create_character(tmp_path, "Kit")
    first = change(tmp_path, "Kit", None, name="Zed")
    undo(tmp_path, first)
    assert set(pages(tmp_path)) == {"Kit"}
    result = change(tmp_path, "Kit", None, name="Bee")
    path = tmp_path / "codex" / "characters" / "Bee.md"
    path.write_text(path.read_text() + "new notes")
    with pytest.raises(ManuscriptConflict):
        undo(tmp_path, result)
    assert patch_family_chart("w", str(tmp_path), {**result, "operation": "undo"}, {}).status == 409
    assert path.read_text().endswith("new notes")


def test_dynasty_removal_and_undo(tmp_path):
    create_character(tmp_path, "Kit")
    saved = tmp_path / "dynasties.json"
    saved.write_text(json.dumps({"members": {"Kit": {"parents": ["id-1"]}, "id-1": {"name": "Alda"}}}))
    raw = saved.read_bytes()
    adopted = change(tmp_path, "id-1", "Kit", operation="change", status="adopted")
    assert pages(tmp_path)["Kit"]["parents"] == "Alda"
    removal = change(tmp_path, "id-1", "Kit", operation="remove")
    assert not family.world_graph(tmp_path)["parents"].get("Kit")
    from world import dynasty
    assert not next(m for m in dynasty.read(tmp_path)["members"] if m["id"] == "Kit")["parents"]
    undo(tmp_path, removal)
    undo(tmp_path, adopted)
    assert set(pages(tmp_path)) == {"Kit"} and saved.read_bytes() == raw


def test_failed_second_write_rolls_back_first(tmp_path, monkeypatch):
    create_character(tmp_path, "Rue")
    write = family_edits._atomic_write_text

    def fail_second(path, text):
        if path.endswith("Kit.md"):
            raise OSError("disk full")
        write(path, text)

    monkeypatch.setattr(family_edits, "_atomic_write_text", fail_second)
    with pytest.raises(OSError):
        change(tmp_path, "Rue", None, "spouse", name="Kit")
    assert not pages(tmp_path)["Rue"]["spouses"]


@pytest.mark.parametrize("partner", ["married", "betrothed", "lover", "consort", "divorced", "widowed", "oath-bound"])
def test_gedcom_round_trip_different_parent_sets_and_siblings(tmp_path, partner):
    from world import gedcom
    create_character(tmp_path, "Kit")
    for title, status in (("Rue", "birth"), ("Tam", "birth"), ("Alda", "adopted"), ("Bee", "fostered"),
                          ("Gale", "illegitimate"), ("Nell", "mentor")):
        change(tmp_path, None, "Kit", name=title, status=status, secret=title == "Bee")
    change(tmp_path, "Tam", "Rue", "spouse", status=partner, secret=True)
    change(tmp_path, "Kit", None, "sibling", name="Lin")
    text = gedcom.export(tmp_path)
    assert "2 PEDI adopted" in text and "2 PEDI foster" in text and text.count("1 FAMC ") == 5
    target = tmp_path / "imported"
    gedcom.apply(target, text)
    g = family.world_graph(target)
    assert g["relations"] == family.world_graph(tmp_path)["relations"]
    assert not gedcom.plan(target, text)["update"]


def test_shared_readers_resolve_the_same_typed_links(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.manuscript.links import lifelines
    from world.relations_graph import graph
    world = str(build_professionalization_world(tmp_path))
    create_character(world, "Kit", {"born": "311"})
    change(world, None, "Kit", name="Alda", status="adopted")
    change(world, "Kit", None, "spouse", name="Zed", status="betrothed")
    change(world, "Kit", None, "sibling", name="Rue")
    dossier = build_gazetteer_entry(world, "characters:Kit")
    facts = {f["label"]: f["value"] for s in dossier["sections"] if s["id"] == "family" for f in s["facts"]}
    assert facts["Partners"] == "Zed · Betrothed" and facts["Parents"] == "Alda · Adopted"
    assert {e["label"] for e in graph(world)["edges"] if e["kind"] == "family"} == {"Adopted", "Betrothed", "Sibling"}
    kit = next(p for p in lifelines(world)["people"] if p["id"] == "Kit")
    assert {e["status"] for e in kit["family"]} == {"adopted", "betrothed", "sibling"}


@pytest.mark.parametrize("shape", ["globe", "region", "earth", "flat", "disc", "torus", "ring", "system"])
def test_chart_dispatch_reads_and_writes_the_requested_sheet(tmp_path, shape):
    from studio_routes.registry import dispatch_world_mutation_route, dispatch_world_read_route
    from world.ring_system import save_system, ring_dir
    root = tmp_path / "worlds"
    world = root / "test"
    world.mkdir(parents=True)
    (world / "world.json").write_text(json.dumps({"world_shape": shape}))
    if shape in {"flat", "disc", "torus", "ring", "system"}:
        (world / "flat_world.json").write_text(json.dumps({"world_shape": shape}))
    ring = ""
    sheet = world
    if shape == "system":
        save_system(str(world), {"active_ring_id": "ring-1", "rings": [{"id": "ring-1"}, {"id": "ring-2"}]})
        ring = "ring-2"
        sheet = Path(ring_dir(str(world), ring))
        create_character(ring_dir(str(world)), "Kit")
    create_character(sheet, "Kit")
    url = "/api/worlds/test/family-tree"
    read = dispatch_world_read_route(url, query={"person": ["Kit"], "ring": [ring]}, worlds_root=str(root))
    assert read.status == 200 and "revision" in read.body
    change = {"operation": "add", "from": "Kit", "name": "Lin", "kind": "spouse",
              "revision": read.body["revision"], "ring": ring}
    result = dispatch_world_mutation_route("PATCH", url, body=change, worlds_root=str(root))
    assert result.status == 200
    assert pages(sheet)["Kit"]["spouses"] == "Lin"
    if ring:
        assert not pages(ring_dir(str(world)))["Kit"]["spouses"]


def test_removing_unwritten_kin_does_not_materialise_a_page(tmp_path):
    create_character(tmp_path, "Kit", {"parents": "Alda"})
    result = change(tmp_path, "named:Alda", "Kit", operation="remove")
    assert list(pages(tmp_path)) == ["Kit"] and not pages(tmp_path)["Kit"]["parents"]
    undo(tmp_path, result)
    change(tmp_path, None, "Kit", name="Alda", status="adopted")
    assert family.world_graph(tmp_path)["parents"]["Kit"] == ["Alda"]
    assert set(pages(tmp_path)) == {"Kit", "Alda"}
