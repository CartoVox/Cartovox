"""The author's lore filed by category and by what it applies to (world/lore_scope.py).

A tester imported lore "that covers nearly all land in the world" and could
only pin it somewhere; it appeared in no category and nowhere else in the
Codex. These check the storage (import review, record edits, notes written
in the Lore editor) and every reader the fix promised: the catalog, the
gazetteer's search and dossiers, the vault, and the player vault leaving it out.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
import zipfile

import pytest

from professionalization_world import build_professionalization_world
from world import lore_import as li, lore_records as lrec, lore_scope as ls
from world.lore_override import (apply_lore_overrides, get_lore_overrides,
                                 reapply_to_world, save_lore_overrides)
from test_lore_import import source

BLIGHT = "# The Grey Blight\n\nA mould that has crept over nearly every field in the world.\n\nIt spares salt marshes.\n"
CHURCH = "# The Lantern Church\n\nIts chapels stand in both kingdoms.\n"


@pytest.fixture()
def world(tmp_path):
    return build_professionalization_world(tmp_path)


def imported(world, files, conversion):
    review, _ = li.prepare(world, files, conversion)
    return li.commit(world, files, review["token"],
                     [page["id"] for page in review["pages"] if not page["error"]], conversion)


def by_title(catalog, title):
    return next(row for row in catalog["entries"] if row["title"] == title)


def test_a_page_imported_as_a_phenomenon_of_the_whole_world(world):
    saved = imported(world, [source("blight.md", BLIGHT)],
                     {"1": {"type": "phenomenon", "coordinates": False, "scope": {"world": True}}})
    page = saved["report"]["pages"][0]
    assert (page["entity_type"], page["scope"]) == ("phenomenon", {"world": True})
    assert saved["entities"][0]["scope"] == {"world": True}

    catalog = ls.catalog(str(world))
    row = by_title(catalog, "The Grey Blight")
    assert row["category"] == "phenomenon" and row["category_label"] == "Phenomenon"
    assert row["scope"] == {"kind": "world", "label": "The whole world", "entries": []}
    assert row["excerpt"].startswith("A mould that has crept")
    assert next(c for c in catalog["categories"] if c["id"] == "phenomenon")["count"] == 1
    assert [r["title"] for r in ls.applies_to(catalog["entries"], "world:world")] == ["The Grey Blight"]
    assert ls.applies_to(catalog["entries"], "realms:C1") == []


def test_a_plain_note_may_carry_a_scope_and_unknown_entries_are_refused(world):
    saved = imported(world, [source("church.md", CHURCH)],
                     {"1": {"type": "note", "coordinates": False,
                            "scope": {"entries": ["realms:C1", {"id": "realms:C2"}]}}})
    page = saved["report"]["pages"][0]
    # Named as the world names them when the review was made.
    assert page["scope"] == {"entries": [{"id": "realms:C1", "name": "Westreach"},
                                         {"id": "realms:C2", "name": "Eastmark"}]}
    with pytest.raises(ValueError, match="realms:C9"):
        li.prepare(world, [source("church.md", CHURCH)],
                   {"1": {"type": "faith", "coordinates": False, "scope": {"entries": ["realms:C9"]}}})
    with pytest.raises(ValueError, match="not a region, people or place"):
        ls.clean_scope({"entries": ["characters:ada"]})
    with pytest.raises(ValueError):
        ls.clean_scope({"world": True, "entries": ["realms:C1"]})
    assert ls.clean_scope("map") is None and ls.clean_scope({"entries": []}) is None


def test_a_record_is_moved_to_another_category_and_scope_with_undo(world):
    saved = imported(world, [source("church.md", CHURCH)], {"1": {"type": "note", "coordinates": False}})
    identifier = saved["report"]["id"]
    assert by_title(ls.catalog(str(world)), "The Lantern Church")["scope"]["kind"] == "none"
    read = lrec.edit_record(world, identifier, saved["revision"], page_id="1", entity_type="faith",
                            scope={"entries": ["realms:C1", "realms:C2"]})
    page = read["report"]["pages"][0]
    assert page["entity_type"] == "faith"
    assert [row["id"] for row in page["scope"]["entries"]] == ["realms:C1", "realms:C2"]
    assert page["imported_as"] == {"entity_type": "note", "aliases": [], "fields": {}, "scope": None}
    row = by_title(ls.catalog(str(world)), "The Lantern Church")
    assert (row["category"], row["scope"]["label"]) == ("faith", "Westreach, Eastmark")
    # The report is as the review wrote it; the choice sits beside it.
    assert "scope" not in li.report_at(li.batch_folder(world, identifier), records=False)["pages"][0]

    world_wide = lrec.edit_record(world, identifier, read["revision"], page_id="1", scope={"world": True})
    assert world_wide["report"]["pages"][0]["scope"] == {"world": True}
    undone = lrec.edit_record(world, identifier, world_wide["revision"], operation="undo")
    assert undone["report"]["pages"][0]["scope"]["entries"][0]["id"] == "realms:C1"
    # Back on the map: no scope at all, and the category untouched.
    mapped = lrec.edit_record(world, identifier, undone["revision"], page_id="1", scope=None)
    assert "scope" not in mapped["report"]["pages"][0]
    assert mapped["report"]["pages"][0]["entity_type"] == "faith"
    with pytest.raises(ValueError, match="not in this world"):
        lrec.edit_record(world, identifier, mapped["revision"], page_id="1", scope={"entries": ["cities:t99"]})


def test_a_written_note_is_filed_and_plain_notes_are_left_as_they_were(world):
    lore = json.loads((world / "world_lore.generated.json").read_text())
    plain = apply_lore_overrides(lore, {"notes": {"harbour": "# Harbour law\n\nNo ship leaves at night."}})
    assert "author_note_meta" not in plain
    overrides = get_lore_overrides(str(world))
    assert overrides["note_meta"] == {}
    overrides["notes"] = {"sky": "# The Long Night\n\nOnce a century the sun does not rise.",
                          "harbour": "# Harbour law\n\nNo ship leaves at night."}
    overrides["note_meta"] = {"sky": {"category": "era", "scope": {"world": True}},
                              "gone": {"category": "faith"}, "harbour": {"category": "bogus"}}
    save_lore_overrides(str(world), overrides)
    applied = reapply_to_world(str(world))
    # Only filed notes that exist.
    assert applied["author_note_meta"] == {"sky": {"category": "era", "scope": {"world": True}}}
    catalog = ls.catalog(str(world))
    sky = by_title(catalog, "The Long Night")
    assert (sky["source"], sky["category"], sky["scope"]["kind"]) == ("written", "era", "world")
    assert sky["excerpt"] == "Once a century the sun does not rise."
    assert by_title(catalog, "Harbour law")["category"] == "note"


def test_the_gazetteer_finds_lore_and_region_dossiers_carry_it(world):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
    imported(world, [source("church.md", CHURCH), source("blight.md", BLIGHT)],
             {"1": {"type": "faith", "coordinates": False, "scope": {"entries": ["realms:C1"]}},
              "2": {"type": "phenomenon", "coordinates": False, "scope": {"world": True}}})
    shared = build_gazetteer_index(str(world))
    assert not any(row["kind"] == "lore" for row in shared["entries"])
    index = ls.with_lore(shared, str(world))
    rows = [row for row in index["entries"] if row["kind"] == "lore"]
    assert {row["name"] for row in rows} == {"The Lantern Church", "The Grey Blight"}
    assert {"id": "lore", "label": "Your lore"} in index["groups"]

    realm = build_gazetteer_entry(str(world), "realms:C1")
    assert realm["edit"] == {"bucket": "realms", "id": "realm_0"}
    section = next(row for row in realm["sections"] if row["id"] == "lore")
    assert section["entries"][0]["name"] == "The Lantern Church"
    assert not any(row["id"] == "lore" for row in build_gazetteer_entry(str(world), "realms:C2")["sections"])
    planet = build_gazetteer_entry(str(world), "world:world")
    assert next(row for row in planet["sections"] if row["id"] == "lore")["title"] == "Lore of the whole world"

    lore_id = next(row["id"] for row in rows if row["name"] == "The Grey Blight")
    dossier = build_gazetteer_entry(str(world), lore_id)
    assert dossier["kind_label"] == "Phenomenon" and dossier["edit"] == {"lore": lore_id}
    assert dossier["related"][0]["id"] == "world:world"
    assert "It spares salt marshes." in dossier["sections"][1]["paragraphs"]


def test_the_vault_files_lore_by_category_and_the_overview_lists_the_world_wide(world):
    from world.codex import pack_codex_vault
    generated = world / "codex" / "_generated"
    before = (generated / "Overview.md").read_text()
    assert ls.write_vault_index(str(world)) is False
    assert (generated / "Overview.md").read_text() == before
    imported(world, [source("church.md", CHURCH), source("blight.md", BLIGHT)],
             {"1": {"type": "faith", "coordinates": False, "scope": {"entries": ["realms:C1"]}},
              "2": {"type": "phenomenon", "coordinates": False, "scope": {"world": True}}})
    target = pack_codex_vault(str(world), str(world / "vault.zip"))
    with zipfile.ZipFile(target) as archive:
        index = archive.read("Compendium/_generated/Your_Lore.md").decode()
        overview = archive.read("Compendium/_generated/Overview.md").decode()
    assert "## Phenomena" in index and "## Faiths" in index
    assert "applies to [[Westreach]]" in index and "applies to the whole world" in index
    assert overview.startswith(before)
    assert "### Across the whole world" in overview and "The Grey Blight" in overview
    # Packed again, the block is replaced rather than repeated.
    ls.write_vault_index(str(world))
    assert (generated / "Overview.md").read_text().count("Across the whole world") == 1


def test_the_player_vault_leaves_the_authors_lore_out(world):
    from world.gazetteer import build_gazetteer_entry
    from world.player_vault import page
    imported(world, [source("church.md", CHURCH)],
             {"1": {"type": "faith", "coordinates": False, "scope": {"entries": ["realms:C1"]}}})
    dossier = build_gazetteer_entry(str(world), "realms:C1")
    assert any(row["id"] == "lore" for row in dossier["sections"])
    assert "Lantern Church" not in page(dossier, {}, set())


def test_a_realms_history_survives_a_rebuild_and_reaches_every_page(world):
    from world.gazetteer import build_gazetteer_entry
    overrides = get_lore_overrides(str(world))
    overrides["realms"] = {"realm_0": {"history": "Founded by exiles from the drowned east."}}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    # A rebuild writes the generated lore afresh; the edit is laid over it again.
    generated = json.loads((world / "world_lore.generated.json").read_text())
    generated["realms"][0]["strategic_strength"] = "A new harbour, from the seed."
    (world / "world_lore.generated.json").write_text(json.dumps(generated))
    lore = reapply_to_world(str(world))
    realm = lore["realms"][0]
    assert realm["history"] == "Founded by exiles from the drowned east."
    assert realm["field_status"]["history"] == "author"
    assert realm["strategic_strength"] == "A new harbour, from the seed."
    page = (world / "codex" / "_generated" / "realms" / "Westreach.md").read_text()
    assert "## History\n\nFounded by exiles from the drowned east." in page
    facts = [fact for row in build_gazetteer_entry(str(world), "realms:C1")["sections"]
             if row["id"] == "realm" for fact in row["facts"]]
    history = next(fact for fact in facts if fact["label"] == "History")
    assert history["status"] == "authored"
    # A generated world without it is unchanged: no history key at all.
    assert "history" not in apply_lore_overrides(generated, {})["realms"][0]


def test_a_dossier_lists_the_authors_pages_that_mention_it(world):
    """Backlinks: a note that names a realm without being filed to it is
    listed on the realm's dossier, quoting the sentence that names it; a page
    filed to the realm stays under "Your lore that applies here" alone."""
    from world.gazetteer import build_gazetteer_entry
    first = build_gazetteer_entry(str(world), "realms:C1")["name"]
    second = build_gazetteer_entry(str(world), "realms:C2")["name"]
    church = f"# The Lantern Church\n\nIts chapels stand in {first}.\n"
    imported(world, [source("church.md", church)],
             {"1": {"type": "faith", "coordinates": False, "scope": {"entries": ["realms:C1"]}}})
    overrides = get_lore_overrides(str(world))
    overrides["notes"] = {"war": f"# The salt war\n\nNobody won. The fleets of [[{second}]] burned the "
                                 f"pans at dawn. Then came the rain.",
                          "dull": "# Weather\n\nIt rained."}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))

    realm = build_gazetteer_entry(str(world), "realms:C2")
    section = next(row for row in realm["sections"] if row["id"] == "mentioned")
    assert [item["title"] for item in section["items"]] == ["The salt war (note)"]
    assert section["items"][0]["text"] == f"The fleets of {second} burned the pans at dawn."
    assert any(row["relation"] == "mentions it" for row in realm["related"])
    own = build_gazetteer_entry(str(world), "realms:C1")
    assert not any(row["id"] == "mentioned" for row in own["sections"])
    assert next(row for row in own["sections"] if row["id"] == "lore")

    # The author's own pages have backlinks too: the church is named in a note.
    overrides = get_lore_overrides(str(world))
    overrides["notes"]["schism"] = "# The schism\n\nThe Lantern Church split over the price of oil."
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    church_id = next(row["id"] for row in ls.catalog(str(world))["entries"] if row["title"] == "The Lantern Church")
    page = build_gazetteer_entry(str(world), church_id)
    mentioned = next(row for row in page["sections"] if row["id"] == "mentioned")
    assert [item["title"] for item in mentioned["items"]] == ["The schism (note)"]
    assert [row["id"] for row in page["sections"][:2]] == ["lore-infobox", "lore-text"]


def test_an_unfiled_page_is_offered_the_places_it_names(world):
    """"Applies to nothing yet" with a text that names two realms: the
    catalog offers those two, longest name first, and nothing for a page
    already filed or one that names nowhere; the texts stay out of it."""
    from world.gazetteer import build_gazetteer_entry
    first = build_gazetteer_entry(str(world), "realms:C1")["name"]
    second = build_gazetteer_entry(str(world), "realms:C2")["name"]
    overrides = get_lore_overrides(str(world))
    overrides["notes"] = {"war": f"# The salt war\n\n[[{second}]] burned the pans; {first} paid. {second} again.",
                          "dull": "# Weather\n\nIt rained.",
                          "filed": f"# Filed\n\n{first} owns it."}
    overrides["note_meta"] = {"filed": {"scope": {"world": True}}}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    result = ls.with_suggested_scopes(str(world), ls.catalog(str(world), text=True))
    rows = {row["title"]: row for row in result["entries"]}
    assert [row["id"] for row in rows["The salt war"]["suggested_scope"]] == ["realms:C2", "realms:C1"]
    assert "suggested_scope" not in rows["Weather"] and "suggested_scope" not in rows["Filed"]
    assert not any("text" in row for row in result["entries"])


def test_a_dossier_carries_its_own_timeline_from_the_canon_chronicle(world):
    """Events the author wrote in the Chronicle that touch an entry -- as a
    participant, by renaming it, or by naming it -- are listed on its
    dossier in the order they happened; events taken over from the
    generated history stay in its story material alone."""
    from world.gazetteer import build_gazetteer_entry
    name = build_gazetteer_entry(str(world), "realms:C2")["name"]
    era = {"id": "era_a", "title": "The Salt Years", "order": 0, "events": [
        {"id": "e2", "title": "The pans burn", "year": 318, "description": f"[[{name}]] loses its salt."},
        {"id": "e1", "title": "A crown", "year": 312, "end_year": 315, "participants": [name]},
        {"id": "e3", "title": "Renamed", "renames": [{"from": "Old Saltmere", "to": name}]},
        {"id": "e4", "title": "Elsewhere", "year": 300, "description": "Nothing to do with it."},
        {"id": "e5", "title": "Generated", "year": 1, "participants": [name], "source_event_id": "x",
         "canon_status": "generated_suggestion"},
    ]}
    (world / "historical_map.json").write_text(json.dumps({"eras": [era]}))
    realm = build_gazetteer_entry(str(world), "realms:C2")
    section = next(row for row in realm["sections"] if row["id"] == "chronicle")
    assert [item["title"] for item in section["items"]] == [
        "Year 312–314: A crown", f"Year 318: The pans burn", "The Salt Years: Renamed"]
    assert section["items"][1]["text"] == f"{name} loses its salt."
    assert not any(row["id"] == "chronicle" for row in build_gazetteer_entry(str(world), "realms:C1")["sections"])



def test_catalogue_waits_for_a_project_save_then_reads_one_snapshot(world, monkeypatch):
    from studio_routes.world_actions import post_lore_import
    from world import document_lock

    lock = document_lock.document_lock
    waiting = Event()

    def observe_lock(directory, *, timeout=0, shared=False):
        # A nested short wait fails immediately if the catalogue forgot its
        # snapshot. The actual unbounded wait still runs in the lock itself.
        if timeout is None:
            waiting.set()
        return lock(directory, timeout=timeout, shared=shared)

    monkeypatch.setattr(document_lock, "document_lock", observe_lock)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with lock(world):
            read = pool.submit(post_lore_import, world.name, str(world), {"action": "catalog"}, {})
            assert waiting.wait(3)
            assert not read.done()
            overrides = get_lore_overrides(str(world))
            overrides["notes"]["lantern"] = "# The Lantern\n\nWestreach keeps the road."
            save_lore_overrides(str(world), overrides)
        response = read.result(timeout=5)
    assert response.status == 200
    row = by_title(response.body, "The Lantern")
    assert row["suggested_scope"][0]["name"] == "Westreach"
    assert "text" not in row
