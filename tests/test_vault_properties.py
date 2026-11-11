"""Generated vault pages carry Obsidian properties, and the author's own
properties come back through every rebuild."""
from __future__ import annotations

from tests.test_vault_sync import _edit, _unzip, _world, _zip
from world import vault_sync
from world.codex import (first_heading, pack_codex_vault, properties_end,
                         properties_lines, renamed_pages)
from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides


def test_properties_block_is_obsidian_yaml():
    lines = properties_lines({"type": "realm", "tags": ["cartovox/realm"],
                              "realm": None, "capital": '[[Ash "Old" Ford]]',
                              "aliases": [], "location": (12.34567, -45.5)})
    assert lines == ["---", 'type: "realm"', "tags:", '  - "cartovox/realm"',
                     'capital: "[[Ash \\"Old\\" Ford]]"', "location: [12.346, -45.5]", "---"]
    assert properties_lines({"aliases": [], "realm": ""}) == []
    assert properties_end(lines + ["# Name"]) == len(lines)
    # A block that never closes is the page's text, not properties.
    assert properties_end(["---", "type: x", "# Name"]) == 0
    assert first_heading("---\ntype: \"realm\"\n---\n# Westreach\n\nText") == "Westreach"
    assert first_heading("# Westreach\n") == "Westreach"
    assert first_heading("Intro\n# Westreach\n") == ""


def test_generated_pages_carry_type_tags_links_and_a_map_location(tmp_path):
    world = _world(tmp_path)
    generated = world / "codex" / "_generated"
    realm = (generated / "realms" / "Westreach.md").read_text(encoding="utf-8")
    lines = realm.split("\n")
    end = properties_end(lines)
    block = lines[:end]
    assert block[0] == "---" and 'type: "realm"' in block and '  - "cartovox/realm"' in block
    assert any(line.startswith('capital: "[[') for line in block)
    # The Leaflet plugin reads location: [lat, lng].
    assert any(line.startswith("location: [") for line in block)
    assert 'cartovox-id: "realm_0"' in block
    assert lines[end] == "# Westreach"
    for folder, kind in (("cities", "settlement"),):
        page = sorted((generated / folder).glob("*.md"))[0].read_text(encoding="utf-8")
        assert page.startswith(f'---\ntype: "{kind}"\n'), page[:120]
        assert first_heading(page)
    # A page read by its heading is still found under its properties.
    assert vault_sync._heading(lines) == (end, "Westreach")
    assert renamed_pages(str(generated)) == {}


def test_property_changes_are_kept_by_key_and_set_on_the_redrawn_page():
    base = ["---", 'type: "realm"', "tags:", '  - "cartovox/realm"', "location: [1.0, 2.0]", "---", "# A", ""]
    text = ["---", 'type: "realm"', "tags:", '  - "cartovox/realm"', '  - "war"', "location: [1.0, 2.0]",
            'status: "draft"', "---", "# A", ""]
    changes = vault_sync.property_changes(base, text)
    assert changes == [{"property": "tags", "lines": ["tags:", '  - "cartovox/realm"', '  - "war"']},
                       {"property": "status", "lines": ['status: "draft"']}]
    # Redrawn with its pin moved and a new property of CartoVox's own.
    redrawn = ["---", 'type: "realm"', "tags:", '  - "cartovox/realm"', "location: [5.0, 6.0]",
               'capital: "[[B]]"', "---", "# A", "", "Body"]
    lines, unplaced, placed = vault_sync.patch(redrawn, changes)
    assert (unplaced, placed) == ([], 2)
    assert lines == ["---", 'type: "realm"', "tags:", '  - "cartovox/realm"', '  - "war"',
                     "location: [5.0, 6.0]", 'capital: "[[B]]"', 'status: "draft"', "---",
                     "# A", "", "Body"]
    # Taken away in Obsidian, it stays away; on a page with no block, one is started.
    removed = vault_sync.property_changes(base, ["---", 'type: "realm"', "---", "# A", ""])
    assert {row["property"] for row in removed} == {"tags", "location"}
    assert vault_sync.patch(["# A"], [{"property": "status", "lines": ['status: "draft"']}])[0] == \
        ["---", 'status: "draft"', "---", "# A"]
    assert vault_sync.set_property(["---", "a: 1", "---", "# A"], "a", []) == ["# A"]


def test_an_authors_property_comes_back_through_every_rebuild(tmp_path):
    world = _world(tmp_path)
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    page = vault / "_generated" / "realms" / "Westreach.md"
    _edit(page, 'type: "realm"\n', 'type: "realm"\nstatus: "draft"\nsession: 4\n')
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    item = next(row for row in review["items"] if row["path"] == "_generated/realms/Westreach.md")
    # Only the properties changed: no rename, no lore edit, two kept changes.
    assert [change["kind"] for change in item["changes"]] == ["page"]
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    drawn = world / "codex" / "_generated" / "realms" / "Westreach.md"
    text = drawn.read_text(encoding="utf-8")
    end = properties_end(text.split("\n"))
    assert 'status: "draft"' in text.split("\n")[:end] and "session: 4" in text.split("\n")[:end]
    assert first_heading(text) == "Westreach"
    # Renamed in the lore editor: the properties follow the page.
    overrides = get_lore_overrides(str(world))
    overrides.setdefault("renames", {}).setdefault("realms", {})["realm_0"] = "Saltmarch"
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    moved = (world / "codex" / "_generated" / "realms" / "Saltmarch.md").read_text(encoding="utf-8")
    assert 'status: "draft"' in moved and first_heading(moved) == "Saltmarch"
    assert moved.count("\n---\n# Saltmarch") == 1
