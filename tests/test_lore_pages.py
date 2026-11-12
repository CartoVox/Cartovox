"""Tags, a page tree, kind fields, a page's web of relations, what a rebuild
changed and attachments on the author's lore pages (world/lore_scope.py).

World Anvil, Kanka, LegendKeeper and Obsidian all let a page carry tags, sit
under a parent page, hold an infobox of fields for its kind and attachments,
and show its neighbours; these check that pages written in CartoVox and
imported ones do too, with the author's words never lost.
"""
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from professionalization_world import build_professionalization_world
from world import lore_import as li, lore_scope as ls
from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides
from test_lore_import import source

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
GUILD = "---\ntitle: The Salt Guild\ntags: [trade, coast]\nfounded: 112\n---\n\n# The Salt Guild\n\nIt weighs carts.\n"


@pytest.fixture()
def world(tmp_path):
    return build_professionalization_world(tmp_path)


def imported(world, files, conversion):
    review, _ = li.prepare(world, files, conversion)
    return li.commit(world, files, review["token"],
                     [page["id"] for page in review["pages"] if not page["error"]], conversion)


def write_note(world, slug, text, meta=None):
    overrides = get_lore_overrides(str(world))
    overrides["notes"] = {**(overrides.get("notes") or {}), slug: text}
    if meta is not None:
        overrides["note_meta"] = {**(overrides.get("note_meta") or {}), slug: meta}
    save_lore_overrides(str(world), overrides)
    return reapply_to_world(str(world))


def by_title(world, title):
    return next(row for row in ls.catalog(str(world))["entries"] if row["title"] == title)


def node(script):
    source = textwrap.dedent(f"""
        const catalog = require({json.dumps((ROOT / 'web/lore-catalog.js').as_posix())});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


# ---------------------------------------------------------------------------
# Tags
# ---------------------------------------------------------------------------

def test_tags_are_cleaned_as_obsidian_reads_them():
    assert ls.clean_tags("#War, north coast; War  secret-society") == ["War", "north", "coast", "secret-society"]
    assert ls.clean_tags(["#north coast", "kingdoms/west"]) == ["north-coast", "kingdoms/west"]
    with pytest.raises(ValueError):
        ls.clean_tags(["1234"])
    with pytest.raises(ValueError):
        ls.clean_tags(["x" * 41])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_browser_cleans_tags_the_same_way_and_a_filing_keeps_them():
    result = node("""
      const held = { notes: { a: '# A' }, note_meta: { a: { tags: ['war'], parent: 'lore:note:b' } } };
      const filed = catalog.withNote(held, 'a', { category: 'faith', scope: null });
      const retagged = catalog.withNote(filed, 'a', { category: 'faith', scope: null, tags: [] });
      return { tags: catalog.cleanTags('#War, north coast; War  secret-society'),
               nested: catalog.cleanTags(['#north coast', 'kingdoms/west']),
               filed: filed.note_meta.a, retagged: retagged.note_meta.a };
    """)
    assert result["tags"] == ["War", "north", "coast", "secret-society"]
    assert result["nested"] == ["north-coast", "kingdoms/west"]
    # A save that names only the filing keeps the page's tags and parent.
    assert result["filed"] == {"tags": ["war"], "parent": "lore:note:b", "category": "faith"}
    assert result["retagged"] == {"parent": "lore:note:b", "category": "faith"}


def test_front_matter_tags_are_rewritten_and_every_other_line_kept():
    text = "---\ntitle: X\ntags:\n  - one\n  - two\nfounded: 112\n---\n\nBody.\n"
    assert ls.with_front_tags(text, ["three"]) == "---\ntitle: X\ntags: [three]\nfounded: 112\n---\n\nBody.\n"
    assert ls.with_front_tags(text, []) == "---\ntitle: X\nfounded: 112\n---\n\nBody.\n"
    assert ls.with_front_tags("Body.\n", ["a"]) == "---\ntags: [a]\n---\nBody.\n"
    assert ls.with_front_tags("---\ntags: [a]\n---\nBody.\n", []) == "Body.\n"
    assert ls.front_tags(text) == ["one", "two"]


def test_written_and_imported_pages_carry_tags_to_the_catalog_search_and_vault(world):
    saved = imported(world, [source("guild.md", GUILD)], {"1": {"type": "faction", "coordinates": False}})
    write_note(world, "blight", "# The Grey Blight\n\nA mould.\n", {"category": "phenomenon", "tags": ["coast", "#Plague"]})
    guild = by_title(world, "The Salt Guild")
    assert guild["tags"] == ["trade", "coast"]
    # The front matter's tags are tags, not a custom field.
    assert "tags" not in guild["fields"] and guild["fields"].get("founded") == "112"
    assert by_title(world, "The Grey Blight")["tags"] == ["coast", "Plague"]
    tags = ls.catalog(str(world))["tags"]
    assert tags == [{"tag": "coast", "count": 2}, {"tag": "Plague", "count": 1}, {"tag": "trade", "count": 1}]
    rows = {row["name"]: row for row in ls.gazetteer_rows(str(world))}
    assert rows["The Salt Guild"]["tags"] == ["trade", "coast"] and "#coast" in rows["The Salt Guild"]["search"]
    dossier = ls.dossier(str(world), guild["id"])
    facts = {str(fact["label"]): fact["value"] for section in dossier["sections"] for fact in section.get("facts") or []}
    assert facts["Tags"] == "#trade #coast"

    # Retagging an imported page writes its own front matter, on its revision.
    read = ls.set_page_tags(str(world), saved["report"]["id"], saved["revision"], "1", ["guilds", "coast"])
    page = (world / "codex/Imported lore" / saved["report"]["id"] / saved["report"]["pages"][0]["file"]).read_text()
    assert "tags: [guilds, coast]" in page and "founded: 112" in page and "It weighs carts." in page
    with pytest.raises(li.Conflict):
        ls.set_page_tags(str(world), saved["report"]["id"], saved["revision"], "1", ["late"])
    assert read["revision"] != saved["revision"]

    (world / "codex/_generated").mkdir(parents=True, exist_ok=True)
    ls.write_vault_index(str(world))
    index = (world / "codex/_generated/Your_Lore.md").read_text()
    head = index.split("\n---\n", 1)[0]
    assert head.startswith("---\ntags:") and '  - "cartovox/lore"' in head and '  - "Plague"' in head
    assert "## By tag" in index and "- #coast: " in index


# ---------------------------------------------------------------------------
# The page tree
# ---------------------------------------------------------------------------

def test_pages_nest_under_parents_with_breadcrumbs_and_children(world):
    from world import lore_records as lrec
    saved = imported(world, [source("guild.md", GUILD)], {"1": {"type": "faction", "coordinates": False}})
    guild = f"lore:{saved['report']['id']}:1"
    write_note(world, "kingdoms", "# The Kingdoms\n\nAll of them.\n")
    write_note(world, "salt", "# Salt Law\n\nWeights.\n", {"category": "magic", "parent": guild})
    # The imported guild sits under a written page; a stale revision is refused.
    read = lrec.edit_record(world, saved["report"]["id"], saved["revision"], page_id="1", parent="lore:note:kingdoms")
    with pytest.raises(li.Conflict):
        lrec.edit_record(world, saved["report"]["id"], saved["revision"], page_id="1", parent=None)
    with pytest.raises(ValueError):
        lrec.edit_record(world, saved["report"]["id"], read["revision"], page_id="1", parent=guild)
    salt = by_title(world, "Salt Law")
    assert salt["parent"] == guild
    assert [row["title"] for row in salt["ancestors"]] == ["The Kingdoms", "The Salt Guild"]
    assert by_title(world, "The Kingdoms")["children"][0]["title"] == "The Salt Guild"
    dossier = ls.dossier(str(world), salt["id"])
    assert [row["name"] for row in dossier["ancestors"]] == ["The Kingdoms", "The Salt Guild"]
    top = ls.dossier(str(world), "lore:note:kingdoms")
    assert [row["name"] for row in top["children"]] == ["The Salt Guild"]

    # A loop leaves its pages at the top, their saved choice kept.
    write_note(world, "kingdoms", "# The Kingdoms\n\nAll of them.\n", {"parent": "lore:note:salt"})
    assert by_title(world, "The Kingdoms")["parent"] is None
    assert by_title(world, "The Kingdoms")["saved_parent"] == "lore:note:salt"
    # Undo takes the guild back to the top.
    lrec.edit_record(world, saved["report"]["id"], read["revision"], operation="undo")
    assert by_title(world, "The Salt Guild")["saved_parent"] is None


# ---------------------------------------------------------------------------
# Kind fields and the infobox
# ---------------------------------------------------------------------------

def test_a_written_page_has_its_kinds_infobox_and_an_imported_one_keeps_its_fields(world):
    from world.lore_templates import kind_fields, library
    assert kind_fields("character")[:2] == ["Born", "Died"] and kind_fields("note") == []
    assert next(row for row in library(str(world))["templates"] if row["id"] == "builtin-faith")["fields"][0] == "Worshipped"
    write_note(world, "ada", "# Ada Brightwater\n\nA captain.\n",
               {"category": "character", "fields": {"Sword": "Gull", "Died": "", "Born": "Year 12"}})
    imported(world, [source("guild.md", GUILD)], {"1": {"type": "faction", "coordinates": False}})
    catalog = ls.catalog(str(world))
    assert catalog["kind_fields"]["faction"][0] == "Kind of faction" and "note" not in catalog["kind_fields"]
    ada = next(row for row in catalog["entries"] if row["title"] == "Ada Brightwater")
    # An empty field is no field.
    assert ada["fields"] == {"Sword": "Gull", "Born": "Year 12"}
    dossier = ls.dossier(str(world), ada["id"])
    infobox = dossier["sections"][0]
    assert infobox["id"] == "lore-infobox" and not infobox["paragraphs"]
    labels = [str(fact["label"]) for fact in infobox["facts"]]
    # The kind's own fields first, in its order, then the author's.
    assert labels.index("Born") < labels.index("Sword")
    assert dossier["sections"][1]["id"] == "lore-text" and dossier["sections"][1]["paragraphs"] == ["A captain."]
    guild = next(row for row in catalog["entries"] if row["title"] == "The Salt Guild")
    facts = {str(fact["label"]): fact["value"] for fact in ls.dossier(str(world), guild["id"])["sections"][0]["facts"]}
    assert facts["founded"] == "112"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saving_a_filing_keeps_the_infobox_and_empty_fields_go():
    result = node("""
      const held = { notes: { a: '# A' }, note_meta: { a: { category: 'character', fields: { Born: '12' } } } };
      const kept = catalog.withNote(held, 'a', { category: 'character', scope: null });
      const edited = catalog.withNote(held, 'a', { category: 'character', scope: null, fields: { Born: ' ', Died: '40 ' } });
      return { kept: kept.note_meta.a.fields, edited: edited.note_meta.a.fields };
    """)
    assert result["kept"] == {"Born": "12"} and result["edited"] == {"Died": "40"}


# ---------------------------------------------------------------------------
# A page's own web of relations
# ---------------------------------------------------------------------------

def test_a_page_shows_its_neighbours_in_the_web_with_the_authors_ties_first(world):
    from world.author_relations import update
    from world.gazetteer import build_gazetteer_entry
    from world.relations_graph import neighbourhood
    update(str(world), {"action": "add", "from": "realms:C2", "to": "realms:C1", "label": "sworn to", "revision": 0})
    realm = build_gazetteer_entry(str(world), "realms:C1")
    web = neighbourhood(str(world), "realms:C1", realm)
    assert web["centre"] == {"id": "realms:C1", "name": realm["name"]}
    assert web["edges"][0] == {"to": "realms:C2", "label": "sworn to", "kind": "drawn", "out": False}
    assert next(node for node in web["nodes"] if node["id"] == "realms:C2")["page"] == "realms:C2"

    # A page of the author's lore: its tree and what it applies to.
    write_note(world, "court", "# The Salt Court\n\nKings meet here.\n", {"scope": {"entries": ["realms:C1"]}})
    write_note(world, "law", "# Salt Law\n\nWeights.\n", {"parent": "lore:note:court"})
    court = ls.dossier(str(world), "lore:note:court")
    web = neighbourhood(str(world), "lore:note:court", court)
    kinds = {(edge["to"], edge["kind"]) for edge in web["edges"]}
    assert ("lore:note:law", "tree") in kinds and ("realms:C1", "scope") in kinds
    # An imported record is the web's own node, opened as its lore page.
    saved = imported(world, [source("guild.md", GUILD)], {"1": {"type": "faction", "coordinates": False}})
    page = f"lore:{saved['report']['id']}:1"
    update(str(world), {"action": "add", "from": f"imported:{saved['report']['id']}:1", "to": "realms:C1",
                        "label": "taxes", "revision": 1})
    web = neighbourhood(str(world), "realms:C1", build_gazetteer_entry(str(world), "realms:C1"))
    assert any(node["page"] == page for node in web["nodes"])
    assert neighbourhood(str(world), page, ls.dossier(str(world), page))["edges"][0]["label"] == "taxes"


def test_the_web_a_dossier_opens_with_is_read_again_only_when_its_inputs_change(world, monkeypatch):
    import os
    from world import relations_graph as rg
    from world.manuscript.characters import create_character
    built = []
    graph = rg.graph
    monkeypatch.setattr(rg, "graph", lambda world_dir: built.append(1) or graph(world_dir))
    create_character(str(world), "Ada", {"parents": "Bran"})
    first = rg.cached_graph(str(world))
    assert rg.cached_graph(str(world)) is first and len(built) == 1
    # A character page edited in place, as an editor open on the vault does.
    page = world / "codex" / "characters" / "Ada.md"
    folder_time = os.stat(page.parent).st_mtime_ns
    page.write_text(page.read_text().replace("parents: Bran", "parents: Bran, Cael"))
    os.utime(page.parent, ns=(folder_time, folder_time))
    again = rg.cached_graph(str(world))
    assert len(built) == 2 and any(node["name"] == "Cael" for node in again["nodes"])


# ---------------------------------------------------------------------------
# What changed since the rebuild
# ---------------------------------------------------------------------------

def test_a_rebuild_says_which_places_it_renamed_moved_regave_or_lost():
    from world.rebuild_follow import lore_changes
    before = {"cities": {"S1": {"name": "Saltmere", "lat": 10.0, "lon": 10.0, "owner": "Westreach"},
                         "S2": {"name": "Brine", "lat": 0.0, "lon": 0.0, "owner": "Westreach"},
                         "S3": {"name": "Gone", "lat": 5.0, "lon": 5.0}},
              "realms": {"C1": {"name": "Westreach", "lat": None, "lon": None}},
              "rivers": {"R1": {"name": "Unpaired", "lat": None, "lon": None}}}
    after = {"cities": {"S1": {"name": "Saltmere", "lat": 10.0, "lon": 10.0, "owner": "Eastmark"},
                        "S9": {"name": "Brinehold", "lat": 0.0, "lon": 6.0, "owner": "Westreach"}},
             "realms": {"C1": {"name": "Westreach", "lat": None, "lon": None}}}
    pairs = {"cities": {"S1": "S1", "S9": "S2"}, "realms": {"C1": "C1"}}
    rows = {row["was_id"]: row for row in lore_changes(before, after, pairs, radius_km=6371.0, cell_km=111.0)}
    assert rows["cities:S1"]["changes"] == ["owner"] and rows["cities:S1"]["owner_now"] == "Eastmark"
    assert rows["cities:S2"]["id"] == "cities:S9" and rows["cities:S2"]["changes"] == ["renamed", "moved"]
    assert rows["cities:S2"]["km"] > 600
    assert rows["cities:S3"] == {"id": None, "was_id": "cities:S3", "kind": "cities", "was_name": "Gone",
                                 "name": "", "changes": ["gone"]}
    # Unchanged places and kinds the rebuild does not pair say nothing.
    assert set(rows) == {"cities:S1", "cities:S2", "cities:S3"}

    # A culture is filed under its own id (culture_1), not the pairs' C1: an
    # unchanged one is not called gone, a renamed one is still said.
    before = {"cultures": {"culture_1": {"name": "The Kazemi"}, "culture_2": {"name": "The Gullish"}}}
    after = {"cultures": {"culture_1": {"name": "The Kazemi"}, "culture_2": {"name": "The Gulls"}}}
    rows = lore_changes(before, after, {"cultures": {"C1": "C1"}}, radius_km=6371.0, cell_km=111.0)
    assert [(row["was_id"], row["changes"]) for row in rows] == [("cultures:culture_2", ["renamed"])]


def test_the_watch_reads_a_built_worlds_places_and_owners(world):
    from world.rebuild_follow import has_lore_pages, lore_changes, lore_watch
    assert not has_lore_pages(str(world))
    write_note(world, "harbour", "# The Harbour Guild\n\nIt trades.\n")
    assert has_lore_pages(str(world))
    watch = lore_watch(str(world))
    assert watch["realms"] and any(place.get("owner") for place in watch["cities"].values())
    same = {bucket: {ident: ident for ident in watch.get(kind, {})}
            for kind, bucket in (("cities", "cities"), ("realms", "realms"))}
    assert lore_changes(watch, watch, same, radius_km=6371.0, cell_km=111.0) == []


def test_a_page_that_names_a_changed_place_says_what_changed(world):
    from world.rebuild_follow import LORE_CHANGES_FILE, write_lore_changes
    write_note(world, "harbour", "# The Harbour Guild\n\nIt trades at [[Brinehold]] and [[Saltmere|the old port]].\n")
    write_note(world, "law", "# Salt Law\n\nNothing.\n", {"scope": {"entries": ["realms:C1"]}})
    write_note(world, "quiet", "# Quiet\n\nNames [[Nowhere]].\n")
    write_lore_changes(str(world), [
        {"id": "cities:S9", "was_id": "cities:S2", "kind": "cities", "was_name": "Brine", "name": "Brinehold",
         "changes": ["renamed", "moved"], "km": 660},
        {"id": None, "was_id": "cities:S3", "kind": "cities", "was_name": "Saltmere", "name": "", "changes": ["gone"]},
        {"id": "realms:C1", "was_id": "realms:C1", "kind": "realms", "was_name": "Westreach", "name": "Westreach",
         "changes": ["owner"], "owner_was": "a", "owner_now": "b"}])
    harbour = by_title(world, "The Harbour Guild")
    assert [row["was_id"] for row in harbour["changed"]] == ["cities:S2", "cities:S3"]
    assert [row["was_id"] for row in by_title(world, "Salt Law")["changed"]] == ["realms:C1"]
    assert "changed" not in by_title(world, "Quiet")
    dossier = ls.dossier(str(world), harbour["id"])
    said = [(row["id"], str(row["text"])) for row in dossier["rebuild_changes"]]
    assert said == [("cities:S9", "Brine is now called Brinehold; Brinehold moved 660 km"),
                    (None, "Saltmere is not in the rebuilt world")]
    # Dismissed on one page, the note stays on the others until the next rebuild.
    from world.rebuild_follow import dismiss_lore_changes
    assert dismiss_lore_changes(str(world), harbour["id"]) == {"dismissed": harbour["id"]}
    assert "changed" not in by_title(world, "The Harbour Guild") and by_title(world, "Salt Law")["changed"]
    write_lore_changes(str(world), [
        {"id": "cities:S9", "was_id": "cities:S2", "kind": "cities", "was_name": "Brine", "name": "Brinehold",
         "changes": ["renamed"]}])
    assert by_title(world, "The Harbour Guild")["changed"]
    # The next rebuild with nothing to say clears it.
    write_lore_changes(str(world), [])
    assert not (world / LORE_CHANGES_FILE).exists() and "changed" not in by_title(world, "The Harbour Guild")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_browser_says_a_change_as_the_server_does():
    result = node("""
      return catalog.changeSentence({ was_name: 'Brine', name: 'Brinehold', changes: ['renamed', 'moved'], km: 660 });
    """)
    assert result == "Brine is now called Brinehold; Brinehold moved 660 km"


# ---------------------------------------------------------------------------
# Attachments on written pages
# ---------------------------------------------------------------------------

def test_a_written_page_keeps_attachments_that_make_its_gallery(world):
    import base64
    from world.gazetteer import build_gazetteer_entry
    from world.lore_attachments import change, listing
    from test_lore_import import _png_bytes
    write_note(world, "court", "# The Salt Court\n\nKings meet here.\n", {"scope": {"entries": ["realms:C1"]}})
    empty = listing(str(world), "court")
    assert empty["files"] == []
    png = base64.b64encode(_png_bytes()).decode()
    saved = change(str(world), "court", empty["revision"], name="hall.png", data=png)
    assert saved["attached"] == "hall.png"
    # A stale revision is refused; the same file again is the same file.
    with pytest.raises(li.Conflict):
        change(str(world), "court", empty["revision"], name="rules.pdf", data=base64.b64encode(b"%PDF-1.4 x").decode())
    again = change(str(world), "court", saved["revision"], name="hall.png", data=png)
    assert [row["name"] for row in again["files"]] == ["hall.png"]
    pdf = change(str(world), "court", again["revision"], name="rules.pdf", data=base64.b64encode(b"%PDF-1.4 x").decode())
    with pytest.raises(ValueError):
        change(str(world), "court", pdf["revision"], name="fake.png", data=base64.b64encode(b"not a png").decode())
    with pytest.raises(ValueError):
        change(str(world), "nobody", listing(str(world), "nobody")["revision"], name="a.png", data=png)

    row = by_title(world, "The Salt Court")
    path = "codex/Lore attachments/court/hall.png"
    assert row["pictures"] == [path] and row["files"][0]["name"] == "rules.pdf"
    dossier = ls.dossier(str(world), row["id"])
    assert dossier["figures"] == [{"kind": "picture", "path": path, "label": "The Salt Court"}]
    assert dossier["attachments"][0]["path"] == "codex/Lore attachments/court/rules.pdf"
    # The realm it is filed to shows the picture after its own figures.
    realm = build_gazetteer_entry(str(world), "realms:C1")
    assert [figure["path"] for figure in realm["figures"] if figure["kind"] == "picture"] == [path]
    assert (world / path).read_bytes() == _png_bytes()

    gone = change(str(world), "court", pdf["revision"], operation="detach", name="rules.pdf")
    assert [row["name"] for row in gone["files"]] == ["hall.png"]
    change(str(world), "court", gone["revision"], operation="detach", name="hall.png")
    assert not (world / "codex/Lore attachments/court").exists()
