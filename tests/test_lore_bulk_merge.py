"""F-5h: a merged record's fields in the world's own dossier, and every exact
match merged at once after a review."""
import base64

import pytest

from tests.professionalization_world import build_professionalization_world
from world import lore_import as li
from world import lore_merges
from world.gazetteer import build_gazetteer_entry
from world.lore_override import reapply_to_world


def source(name, data):
    return dict(name=name, data=base64.b64encode(data.encode()).decode())


@pytest.fixture
def world(tmp_path):
    path = build_professionalization_world(tmp_path / "library", world_id="w1")
    reapply_to_world(str(path))
    return path


def _import(world, csv):
    files = [source("lore.csv", csv)]
    report, _ = li.prepare(world, files)
    conversion = {page["id"]: {"type": page["kind"], "coordinates": False} for page in report["pages"]
                  if page["kind"] in li.ENTITY_TYPES and page["kind"] != "note"}
    report, _ = li.prepare(world, files, conversion)
    return li.commit(world, files, report["token"], [page["id"] for page in report["pages"]], conversion)


def test_a_merged_records_fields_are_the_entrys_facts(world):
    batch = _import(world, "title,kind,body,aliases,Motto,Founded\n"
                           "Westreach,faction,The western realm.,The Reach; West,Salt and iron,Year 12\n")["id"]
    lore_merges.merge(str(world), batch, "1", "realms:C1")
    section = build_gazetteer_entry(str(world), "realms:C1")["sections"][0]
    assert section["id"] == "imported"
    assert [(row["label"], row["value"], row["status"]) for row in section["facts"]] == [
        ("Also called", "The Reach, West", "authored"),
        ("Founded", "Year 12", "authored"), ("Motto", "Salt and iron", "authored")]
    assert section["facts"][1]["note"] == "From Westreach, imported"


def test_every_exact_match_is_reviewed_then_merged_and_taken_back_as_one(world):
    batch = _import(world, "title,kind,body,aliases\n"
                           "Westreach,faction,West.,\n"
                           "Harbor folk,faction,Sailors.,The Eastmark\n"
                           "Nobody,character,No one.,\n"
                           "Westhaven,note,A town.,\n")["id"]
    preview = lore_merges.bulk_preview(str(world), batch)
    assert [(row["title"], row["entity"]["id"]) for row in preview["rows"]] == [
        ("Westreach", "realms:C1"), ("Harbor folk", "realms:C2"), ("Westhaven", "cities:C1")]
    assert preview["skipped"] == []
    # A stale review is refused, and only offered pages can be chosen.
    with pytest.raises(li.Conflict):
        lore_merges.bulk_merge(str(world), batch, "0" * 32, ["1"])
    with pytest.raises(ValueError):
        lore_merges.bulk_merge(str(world), batch, preview["token"], ["3"])
    group = lore_merges.bulk_merge(str(world), batch, preview["token"], ["1", "4"])
    merges = lore_merges.for_batch(str(world), batch)
    assert {page: row["entity"] for page, row in merges.items()} == {"1": "realms:C1", "4": "cities:C1"}
    # Merged pages are left alone the next time.
    again = lore_merges.bulk_preview(str(world), batch)
    assert [row["title"] for row in again["rows"]] == ["Harbor folk"]
    assert [row["reason"] for row in again["skipped"]] == ["Already merged with Westreach",
                                                          "Already merged with Westhaven"]
    lore_merges.merge(str(world), batch, "2", "realms:C2")
    assert lore_merges.unmerge_bulk(str(world), batch, group) == 2
    assert list(lore_merges.for_batch(str(world), batch)) == ["2"]
    with pytest.raises(ValueError):
        lore_merges.unmerge_bulk(str(world), batch, group)
