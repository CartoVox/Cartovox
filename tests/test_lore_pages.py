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
