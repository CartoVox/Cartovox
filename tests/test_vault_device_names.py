"""Vault pages named after a realm, town or person Windows keeps for a device.

A realm called Aux written as ``Aux.md`` writes to a device on Windows, not a
file. Its page is ``Aux (realm).md`` everywhere a vault is drawn, every link
points at that file and still shows the name, and an edit to it in Obsidian
comes back to the realm Aux.
"""
from __future__ import annotations

import base64
import re
from pathlib import Path

import pytest

from tests.professionalization_world import build_professionalization_world
from tests.test_vault_sync import _edit, _files, _unzip, _zip
from world import lore_import, vault_sync
from world.codex import first_heading, page_stem, pack_codex_vault, renamed_pages
from world.gazetteer import build_gazetteer_entry
from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides
from world.player_vault import _file_name
from world.windows_safe import windows_refuses_name, windows_safe_name


@pytest.mark.parametrize("name, safe", [
    ("Aux", "Aux_"), ("nul.md", "nul_.md"), ("Com1.notes.md", "Com1_.notes.md"), ("LPT9 .md", "LPT9_.md"),
    ("Con. ", "Con_"), ("Prn ", "Prn_"), ("Com¹", "Com¹_"), ("conin$", "conin$_"),
    ("Edge. .", "Edge"), ('Who: "Me"?', "Who- -Me--"), ("a<b>c|d*e", "a-b-c-d-e"),
    ("Westreach", "Westreach"), ("Consul", "Consul"), ("Auxford.md", "Auxford.md"), ("", ""),
])
def test_a_name_windows_cannot_hold_is_made_one_it_can(name, safe):
    assert windows_safe_name(name) == safe
    assert not safe or not windows_refuses_name(safe)
    assert windows_safe_name("Aux", " (realm)") == "Aux (realm)"


def _renamed(tmp_path, realms=None, cities=None):
    world = build_professionalization_world(tmp_path / "library", world_id="w1")
    overrides = get_lore_overrides(str(world))
    renames = overrides.setdefault("renames", {})
    renames.setdefault("realms", {}).update(realms or {})
    renames.setdefault("cities", {}).update(cities or {})
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    return world


def _all_links(folder: Path) -> list[str]:
    return [link for path in folder.rglob("*.md")
            for link in re.findall(r"\[\[([^\]]+)\]\]", path.read_text(encoding="utf-8"))]


def test_device_named_pages_are_filed_by_their_kind_and_linked_by_name(tmp_path):
    world = _renamed(tmp_path, realms={"realm_0": "Aux"}, cities={"C1": "Con"})
    generated = world / "codex" / "_generated"
    assert sorted(p.name for p in (generated / "realms").glob("*.md")) == ["Aux (realm).md", "Eastmark.md"]
    assert sorted(p.name for p in (generated / "cities").glob("*.md")) == ["Con (town).md", "Eastmere.md"]
    assert first_heading((generated / "realms" / "Aux (realm).md").read_text(encoding="utf-8")) == "Aux"
    # No file anywhere a vault or handbook carries is one Windows refuses.
    for top in ("codex", "handbooks"):
        for path in (world / top).rglob("*"):
            assert not windows_refuses_name(path.name), path
    assert (world / "handbooks" / "Aux (realm).md").is_file()
    # Every link reaches the file and shows the name; none is left bare.
    links = _all_links(generated) + _all_links(world / "handbooks")
    assert "Aux (realm)|Aux" in links and "Con (town)|Con" in links
    assert not {"Aux", "Con"} & {link.split("|")[0].split("#")[0] for link in links}
    assert renamed_pages(str(generated)) == {"Aux": "Aux (realm)", "Con": "Con (town)"}
    # The World panel opens the page and the handbook it has.
    pages = [row["path"] for row in build_gazetteer_entry(str(world), "realms:C1")["pages"]]
    assert pages == ["codex/_generated/realms/Aux (realm).md", "handbooks/Aux (realm).md"]


def test_an_edit_to_a_device_named_page_lands_on_its_entity(tmp_path):
    world = _renamed(tmp_path, realms={"realm_0": "Aux"})
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    page = vault / "_generated" / "realms" / "Aux (realm).md"
    _edit(page, "Controls the western harbor.", "Controls the western harbor and the salt road.")
    # A page of the author's, made on a Mac, called by a device name.
    (vault / "Notes").mkdir(exist_ok=True)
    (vault / "Notes" / "Nul.md").write_text("# Nul\n\nThe empty chair at [[Aux (realm)|Aux]]'s court.\n",
                                            encoding="utf-8")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    items = {item["path"]: item for item in review["items"] if item["status"] != "missing"}
    assert set(items) == {"_generated/realms/Aux (realm).md", "Notes/Nul.md"}
    edited = items["_generated/realms/Aux (realm).md"]
    assert edited["status"] == "edited"
    assert edited["changes"][0]["label"] == "Aux: strategic strength"
    assert items["Notes/Nul.md"]["destination"] == "Notes/Nul_.md"
    assert {row["target"]: row["status"] for row in items["Notes/Nul.md"]["links"]} == {"Aux (realm)": "found"}
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    realm = get_lore_overrides(str(world))["realms"]["realm_0"]
    assert realm["strategic_strength"] == "Controls the western harbor and the salt road."
    assert (world / "codex" / "Notes" / "Nul_.md").is_file()
    assert not (world / "codex" / "Notes" / "Nul.md").exists()
    assert "salt road" in (world / "codex" / "_generated" / "realms" / "Aux (realm).md").read_text(encoding="utf-8")


def test_a_device_named_page_renamed_in_obsidian_renames_by_its_name(tmp_path):
    world = _renamed(tmp_path, realms={"realm_0": "Westreach"})
    vault = _unzip(pack_codex_vault(str(world), str(tmp_path / "vault.zip")), tmp_path / "unzipped")
    realms = vault / "_generated" / "realms"
    # Renamed to a device name the way Windows lets it be: with its kind.
    (realms / "Westreach.md").rename(realms / "Com1 (realm).md")
    body = {"archive": _zip(vault)}
    review = vault_sync.prepare(str(world), body)
    changed = [item for item in review["items"] if item["status"] != "missing"]
    assert [change["label"] for change in changed[0]["changes"]] == ["Rename Westreach to Com1 everywhere"]
    vault_sync.apply(str(world), {**body, "token": review["token"]})
    assert get_lore_overrides(str(world))["renames"]["realms"]["realm_0"] == "Com1"
    assert (world / "codex" / "_generated" / "realms" / "Com1 (realm).md").is_file()


def test_names_that_differ_only_in_case_get_a_page_each(tmp_path):
    world = _renamed(tmp_path, cities={"C1": "Vel", "s1": "VEL"})
    cities = world / "codex" / "_generated" / "cities"
    assert sorted(p.name for p in cities.glob("*.md")) == ["VEL_2.md", "Vel.md"]
    assert renamed_pages(str(world / "codex" / "_generated")) == {"VEL": "VEL_2"}
    links = _all_links(world / "codex" / "_generated")
    assert "VEL" not in links and "VEL_2|VEL" in links


def test_ordinary_names_draw_the_vault_as_before(tmp_path):
    world = build_professionalization_world(tmp_path / "library", world_id="w1")
    reapply_to_world(str(world))
    generated = world / "codex" / "_generated"
    assert renamed_pages(str(generated)) == {}
    assert sorted(p.name for p in (generated / "realms").glob("*.md")) == ["Eastmark.md", "Westreach.md"]
    assert "[[Westreach]]" in (generated / "realms" / "Eastmark.md").read_text(encoding="utf-8")
    assert page_stem("Westreach", "realms") == "Westreach"
    before = _files(world / "codex") | _files(world / "handbooks")
    reapply_to_world(str(world))
    assert _files(world / "codex") | _files(world / "handbooks") == before


def test_imports_and_player_vaults_keep_windows_names_too(tmp_path):
    assert lore_import.page_filename("Com0", 1) == "Page Com0.md"
    assert lore_import.page_filename("Aux", 1) == "Page Aux.md"
    assert lore_import.page_filename("Ashford", 1) == "Ashford.md"
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 16).decode()
    with pytest.raises(ValueError, match="Windows cannot keep"):
        lore_import.decode_files([{"name": "con.png", "data": png}])
    assert lore_import._attachment_name_error("aux.pdf").endswith("choose it again")
    assert lore_import._attachment_name_error("map.png") == ""
    assert _file_name("Aux", "Realm") == "Aux (Realm)"
    assert _file_name("Edge .") == "Edge"
    assert _file_name("Westreach", "Realm") == "Westreach"


def test_page_collisions_follow_the_place_across_rank_changes():
    from world.codex import _culture_page_targets
    from world.division_pages import _page_names

    rows = [{"id": ident, "name": "West", "primary_hearth": "Bay"}
            for ident in ("b", "a")]
    before = _culture_page_targets(rows)
    after = _culture_page_targets(rows[::-1])
    assert before["by_id"] == after["by_id"]
    assert before["by_index"] == after["by_index"][::-1]
    assert _page_names(rows, set()) == _page_names(rows[::-1], set())


def test_a_renumbered_settlement_keeps_its_anchor_when_the_number_is_reused():
    from world.codex import keep_city_page_ids

    stats = {"names": {"cities": {"s1": "New", "s2": "Eastmere"}}}
    keep_city_page_ids(stats, {}, {"cities": {"s2": "s1"}})
    ids = stats["vault_city_ids"]
    assert ids["s2"] == "s1" and ids["s1"] != "s1"
    later = {"names": stats["names"]}
    keep_city_page_ids(later, stats, {"cities": {"s1": "s1", "s2": "s2"}})
    assert later["vault_city_ids"] == ids


def test_relinked_pages_keep_their_stamps_through_a_second_save(tmp_path):
    world = _renamed(tmp_path, realms={"realm_0": "Aux"}, cities={"C1": "Con"})
    generated = world / "codex" / "_generated"

    def stamps():
        return {p: (p.stat().st_ino, p.stat().st_mtime_ns) for p in generated.rglob("*.md")}

    before = stamps()
    reapply_to_world(str(world))
    assert stamps() == before
