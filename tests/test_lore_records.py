"""Imported records edited in the app, and two records for one thing merged into one."""
import json

import pytest

from world import lore_import as li, lore_records as lrec, lore_relationships as lr
from test_lore_import import source
from test_typed_lore_import import save, choice


def people(root, name="people.csv", rows="Ada,character,Pilot,Kid\nWatch,faction,,\nAda Voss,character,,\nBran,character,,\n"):
    kinds = [row.split(",")[1] for row in rows.strip().splitlines()]
    return save(root, [source(name, "title,kind,aliases,Rank\n" + rows)],
                {str(i): choice(kind) for i, kind in enumerate(kinds, 1)})


def link(root, saved, a, b, kind, target_batch=None):
    review = lr.preview(root, saved["report"]["id"], saved["revision"], a, b, kind, target_batch)
    return lr.change(root, saved["report"]["id"], saved["revision"], source=a, target=b, kind=kind,
                     token=review["token"], target_batch=target_batch or saved["report"]["id"],
                     target_revision=review.get("target_revision"))


def page(read, page_id):
    return next(row for row in read["report"]["pages"] if row["id"] == page_id)


def test_a_record_is_edited_over_its_report_with_undo(tmp_path):
    saved = people(tmp_path)
    identifier = saved["report"]["id"]
    folder = li.batch_folder(tmp_path, identifier)
    report_bytes = (folder / ".import" / "report.json").read_bytes()
    read = lrec.edit_record(tmp_path, identifier, saved["revision"], page_id="4", entity_type="creature",
                            aliases="the Old Bear; Bran", fields={"Rank": "Beast", "Lair": "The high wood"})
    bran = page(read, "4")
    assert (bran["entity_type"], bran["aliases"], bran["fields"]) == (
        "creature", ["the Old Bear", "Bran"], {"Rank": "Beast", "Lair": "The high wood"})
    assert bran["imported_as"]["entity_type"] == "character"
    assert next(row for row in read["entities"] if row["name"] == "Bran")["type"] == "creature"
    # The report is as the review wrote it; the edits sit beside it.
    assert (folder / ".import" / "report.json").read_bytes() == report_bytes
    assert ("the Old Bear", f"{li.ACTIVE}/{identifier}/{bran['file']}") in li.alias_registry(tmp_path)
    undone = lrec.edit_record(tmp_path, identifier, read["revision"], operation="undo")
    assert page(undone, "4")["entity_type"] == "character" and "imported_as" not in page(undone, "4")
    redone = lrec.edit_record(tmp_path, identifier, undone["revision"], operation="redo")
    assert page(redone, "4")["entity_type"] == "creature"
    # Set back to what the import wrote, the edit disappears.
    back = lrec.edit_record(tmp_path, identifier, redone["revision"], page_id="4", entity_type="character",
                            aliases=[], fields={})
    assert "imported_as" not in page(back, "4")
    with pytest.raises(li.Conflict):
        lrec.edit_record(tmp_path, identifier, saved["revision"], page_id="4", entity_type="event")


def test_an_infobox_edit_keeps_the_tags_field_your_lore_shows_as_tags(tmp_path):
    saved = people(tmp_path)
    identifier = saved["report"]["id"]
    read = lrec.edit_record(tmp_path, identifier, saved["revision"], page_id="1",
                            fields={"Rank": "Pilot", "tags": "crew pilots"})
    # Your lore's infobox never shows the tags field, so it never sends it.
    read = lrec.edit_record(tmp_path, identifier, read["revision"], page_id="1", fields={"Rank": "Captain"})
    assert page(read, "1")["fields"] == {"Rank": "Captain", "tags": "crew pilots"}
    # A save over a revision another window moved on is a Conflict (409).
    with pytest.raises(li.Conflict):
        lrec.edit_record(tmp_path, identifier, saved["revision"], page_id="1", fields={"Rank": "Admiral"})


def test_a_type_that_breaks_a_relationship_is_refused_by_name(tmp_path):
    saved = people(tmp_path)
    identifier = saved["report"]["id"]
    linked = link(tmp_path, saved, "1", "2", "member_of")
    with pytest.raises(ValueError, match="Ada member of Watch"):
        lrec.edit_record(tmp_path, identifier, linked["revision"], page_id="2", entity_type="place")
    # A type the link still fits is fine, and the batch still reads.
    read = lrec.edit_record(tmp_path, identifier, linked["revision"], page_id="1", aliases=["Captain"])
    assert read["relationships"]["links"][0]["source"] == "1"


def test_duplicates_merge_into_one_and_come_apart_again(tmp_path):
    saved = people(tmp_path)
    identifier = saved["report"]["id"]
    step = link(tmp_path, saved, "1", "2", "member_of")
    step = link(tmp_path, step, "4", "1", "kin_of")
    step = link(tmp_path, step, "3", "4", "rival_of")
    suggestions = lrec.duplicates(tmp_path, identifier, "1")
    assert suggestions[0]["title"] == "Ada Voss" and suggestions[0]["same_type"]
    before_links = step["relationships"]["links"]

    merged = lrec.merge_record(tmp_path, identifier, step["revision"], page_id="1", target_page="3")
    ada, voss = page(merged, "1"), page(merged, "3")
    assert ada["entity_type"] == "note" and ada["merged_into"]["title"] == "Ada Voss"
    assert voss["aliases"] == ["Ada", "Pilot"] and voss["fields"] == {"Rank": "Kid"}
    ends = {(row["source"], row["type"], row["target"]) for row in merged["relationships"]["links"]}
    assert ends == {("3", "member_of", "2"), ("4", "kin_of", "3"), ("3", "rival_of", "4")}
    assert [row["name"] for row in merged["entities"]] == ["Watch", "Ada Voss", "Bran"]
    # [[Ada]] now finds the record kept.
    assert ("Ada", f"{li.ACTIVE}/{identifier}/{voss['file']}") in li.alias_registry(tmp_path)
    with pytest.raises(ValueError, match="Unmerge"):
        lrec.edit_record(tmp_path, identifier, merged["revision"], page_id="1", aliases=["x"])

    apart = lrec.unmerge_record(tmp_path, identifier, merged["revision"], page_id="1")
    assert page(apart, "1")["entity_type"] == "character" and page(apart, "3")["aliases"] == []
    assert apart["relationships"]["links"] == before_links


def test_a_merge_across_imports_repoints_links_in_both(tmp_path):
    first = people(tmp_path)
    second = people(tmp_path, "later.csv", "Ada,character,,\nCove,place,,\n")
    step = link(tmp_path, first, "1", "2", "member_of")
    other = link(tmp_path, second, "1", "2", "founded")
    merged = lrec.merge_record(tmp_path, second["report"]["id"], other["revision"], page_id="1",
                               target_batch=first["report"]["id"], target_page="1")
    # The link Ada founded Cove belonged to the later import; it now starts
    # from the Ada kept, so the first import owns it.
    first_read = li.read(tmp_path, first["report"]["id"])
    links = {(row["source"], row["type"], row.get("target_batch"), row["target"])
             for row in first_read["relationships"]["links"]}
    assert links == {("1", "member_of", None, "2"), ("1", "founded", second["report"]["id"], "2")}
    assert merged["relationships"]["links"] == []
    lrec.unmerge_record(tmp_path, second["report"]["id"], merged["revision"], page_id="1")
    assert li.read(tmp_path, first["report"]["id"])["relationships"]["links"] == step["relationships"]["links"]
    assert li.read(tmp_path, second["report"]["id"])["relationships"]["links"] == other["relationships"]["links"]


def test_merges_need_two_typed_records_of_one_type(tmp_path):
    saved = people(tmp_path)
    identifier = saved["report"]["id"]
    with pytest.raises(ValueError, match="same type"):
        lrec.merge_record(tmp_path, identifier, saved["revision"], page_id="1", target_page="2")
    with pytest.raises(ValueError):
        lrec.merge_record(tmp_path, identifier, saved["revision"], page_id="1", target_page="1")
    merged = lrec.merge_record(tmp_path, identifier, saved["revision"], page_id="1", target_page="3")
    # A merged note cannot be merged again, and an unmerge after the kept record changed is refused.
    with pytest.raises(ValueError):
        lrec.merge_record(tmp_path, identifier, merged["revision"], page_id="1", target_page="4")
    changed = lrec.edit_record(tmp_path, identifier, merged["revision"], page_id="3", aliases=["Someone"])
    with pytest.raises(li.Conflict):
        lrec.unmerge_record(tmp_path, identifier, changed["revision"], page_id="1")


def test_the_route_edits_and_merges(tmp_path):
    from studio_routes.world_actions import post_lore_import
    saved = people(tmp_path)
    identifier = saved["report"]["id"]
    response = post_lore_import("w", str(tmp_path), {"action": "edit-record", "id": identifier,
                                                     "revision": saved["revision"], "page_id": "4",
                                                     "type": "creature"}, {})
    assert response.status == 200 and page(response.body, "4")["entity_type"] == "creature"
    response = post_lore_import("w", str(tmp_path), {"action": "duplicates", "id": identifier, "page_id": "1"}, {})
    assert response.body["records"][0]["title"] == "Ada Voss"
    response = post_lore_import("w", str(tmp_path), {"action": "merge-record", "id": identifier,
                                                     "revision": saved["revision"], "page_id": "1",
                                                     "target_page": "3"}, {})
    assert response.status == 409


def test_a_note_becomes_a_record_after_import(tmp_path):
    saved = save(tmp_path, [source("harbor.md", "# Harbor\n\nThe old quay.\n")], {})
    identifier = saved["report"]["id"]
    assert saved["entities"] == []
    read = lrec.edit_record(tmp_path, identifier, saved["revision"], page_id="1", entity_type="place",
                            aliases=["Old Quay"])
    assert [(row["name"], row["type"], row["aliases"]) for row in read["entities"]] == [
        ("Harbor", "place", ["Old Quay"])]
