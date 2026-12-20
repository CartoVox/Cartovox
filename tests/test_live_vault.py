"""A live vault: a folder kept in two-way sync with the world's Compendium (WM4)."""
import os

import pytest

from world import live_vault as lv

GENERATED_PAGE = b'---\ntype: "realm"\ncartovox-id: "R1"\n---\n# Aux\n\nRuled from [[Tarn]].\n'
AUTHOR_PAGE = (b"---\nkind: character\nmood: [grim]\nunknown-key: 7\n---\n# Mira\n\n"
               b"> [!note] A callout\n> kept as written\n\nSee [[Aux]] and ![[map.png]] #tag\n")


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(lv, "SETTLE_SECONDS", 0.0)
    lv._DIGESTS.clear()
    world_dir = tmp_path / "data" / "worlds" / "w1"
    codex = world_dir / "codex"
    (codex / "_generated" / "realms").mkdir(parents=True)
    (codex / "_generated" / "realms" / "Aux.md").write_bytes(GENERATED_PAGE)
    (codex / "People").mkdir()
    (codex / "People" / "Mira.md").write_bytes(AUTHOR_PAGE)
    (codex / "map.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (codex / ".cartovox").mkdir()
    (codex / ".cartovox" / "page-edits.json").write_text("{}")
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / ".obsidian").mkdir()
    (vault / ".obsidian" / "app.json").write_text("{}")
    return str(world_dir), vault


def read(path):
    return path.read_bytes()


def test_linking_writes_the_compendium_as_it_is(world):
    world_dir, vault = world
    result = lv.link(world_dir, str(vault))
    assert result["linked"] and result["done"]["to_vault"] == 3
    assert read(vault / "People" / "Mira.md") == AUTHOR_PAGE
    # CartoVox's pages go out byte for byte: an edit to one comes back as lore edits.
    assert read(vault / "_generated" / "realms" / "Aux.md") == GENERATED_PAGE
    assert read(vault / "map.png") == b"\x89PNG\r\n\x1a\nfake"
    # The world's sync state lives in the world folder, never in the vault,
    # and nothing of the world's own .cartovox folder goes out.
    assert os.path.isfile(os.path.join(world_dir, lv.STATE))
    assert not (vault / ".cartovox").exists() and not (vault / lv.STATE).exists()
    assert (vault / ".obsidian" / "app.json").read_text() == "{}"


def test_a_sync_with_nothing_changed_writes_nothing(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    stamps = {path: os.stat(path).st_mtime_ns for path in vault.rglob("*") if path.is_file()}
    world_stamps = {path: os.stat(path).st_mtime_ns
                    for path in (vault.parent / "data").rglob("*.md") if ".live-vault" not in path.parts}
    for _ in range(3):
        assert lv.pending(world_dir)["changes"] == 0
        result = lv.sync(world_dir)
        assert result["done"] == {"to_vault": 0, "moved_aside": 0, "brought_back": 0}
        assert not result["changed"]
    assert stamps == {path: os.stat(path).st_mtime_ns for path in vault.rglob("*") if path.is_file()}
    assert world_stamps == {path: os.stat(path).st_mtime_ns
                            for path in (vault.parent / "data").rglob("*.md")}


def test_an_edit_in_the_folder_reaches_the_compendium_byte_for_byte(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    edited = AUTHOR_PAGE.replace(b"kept as written", b"kept as written\r\n> and more\xe2\x80\x94")
    (vault / "People" / "Mira.md").write_bytes(edited)
    assert lv.pending(world_dir)["changes"] == 1
    result = lv.sync(world_dir)
    assert result["changed"]
    assert read(vault.parent / "data/worlds/w1/codex/People/Mira.md") == edited
    assert lv.pending(world_dir)["changes"] == 0


def test_an_edit_in_cartovox_reaches_the_folder(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    page = vault.parent / "data/worlds/w1/codex/_generated/realms/Aux.md"
    page.write_bytes(GENERATED_PAGE.replace(b"Tarn", b"Varn"))
    lv.sync(world_dir)
    assert b"[[Varn]]" in read(vault / "_generated" / "realms" / "Aux.md")


def test_a_new_page_in_the_folder_becomes_an_author_page(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    (vault / "Places").mkdir()
    (vault / "Places" / "Harbour.md").write_bytes(b"# Harbour\n\nfoggy ![[map.png]]\n")
    result = lv.sync(world_dir)
    assert result["changed"]
    assert read(vault.parent / "data/worlds/w1/codex/Places/Harbour.md") == b"# Harbour\n\nfoggy ![[map.png]]\n"


def test_a_page_deleted_in_the_folder_waits_for_a_confirmation(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    (vault / "People" / "Mira.md").unlink()
    result = lv.sync(world_dir)
    page = vault.parent / "data/worlds/w1/codex/People/Mira.md"
    assert page.exists() and [row["page"] for row in result["deletes"]] == ["People/Mira.md"]
    # Kept: the folder's copy comes back.
    lv.confirm_delete(world_dir, "People/Mira.md", False)
    assert read(vault / "People" / "Mira.md") == AUTHOR_PAGE
    # Confirmed: the page goes to the Compendium's trash, not away.
    (vault / "People" / "Mira.md").unlink()
    lv.sync(world_dir)
    lv.confirm_delete(world_dir, "People/Mira.md", True)
    assert not page.exists()
    trashed = list((vault.parent / "data/worlds/w1/codex/.cartovox/trash").rglob("Mira.md"))
    assert len(trashed) == 1 and trashed[0].read_bytes() == AUTHOR_PAGE
    assert lv.sync(world_dir)["deletes"] == []


def test_a_change_on_both_sides_keeps_both_until_the_author_chooses(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    page = vault.parent / "data/worlds/w1/codex/People/Mira.md"
    page.write_bytes(AUTHOR_PAGE + b"CartoVox side\n")
    (vault / "People" / "Mira.md").write_bytes(AUTHOR_PAGE + b"Vault side\n")
    result = lv.sync(world_dir)
    assert [row["page"] for row in result["conflicts"]] == ["People/Mira.md"]
    # Neither side was touched, and the next sync leaves them alone too.
    lv.sync(world_dir)
    assert read(page).endswith(b"CartoVox side\n")
    assert read(vault / "People" / "Mira.md").endswith(b"Vault side\n")
    shown = lv.compare(world_dir, "People/Mira.md")
    assert shown["versions"]["vault"]["modified"].endswith("Z")
    assert shown["versions"]["compendium"]["modified"].endswith("Z")
    assert shown["compendium"].endswith("CartoVox side\n") and shown["vault"].endswith("Vault side\n")
    lv.resolve(world_dir, "People/Mira.md", "both")
    assert read(page).endswith(b"CartoVox side\n")
    copy = vault.parent / "data/worlds/w1/codex/People/Mira (from vault).md"
    assert read(copy).endswith(b"Vault side\n")
    assert read(vault / "People" / "Mira.md").endswith(b"CartoVox side\n")
    assert read(vault / "People" / "Mira (from vault).md").endswith(b"Vault side\n")
    assert lv.sync(world_dir)["conflicts"] == []


def test_choosing_one_side_keeps_the_other_in_the_world(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    page = vault.parent / "data/worlds/w1/codex/People/Mira.md"
    page.write_bytes(b"CartoVox side\n")
    (vault / "People" / "Mira.md").write_bytes(b"Vault side\n")
    lv.sync(world_dir)
    lv.resolve(world_dir, "People/Mira.md", "vault")
    assert read(page) == b"Vault side\n"
    kept = list((vault.parent / "data/worlds/w1" / lv.KEPT).rglob("Mira.md"))
    assert [path.read_bytes() for path in kept] == [b"CartoVox side\n"]


def test_a_page_cartovox_took_away_is_moved_aside_in_the_folder(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    os.remove(vault.parent / "data/worlds/w1/codex/_generated/realms/Aux.md")
    lv.sync(world_dir)
    assert not (vault / "_generated" / "realms" / "Aux.md").exists()
    assert len(list((vault / ".cartovox" / "trash").rglob("Aux.md"))) == 1


def test_missing_generated_pages_are_not_a_delete(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    import shutil
    shutil.rmtree(vault.parent / "data/worlds/w1/codex/_generated")
    lv.sync(world_dir)
    assert (vault / "_generated" / "realms" / "Aux.md").exists()
    assert lv.pending(world_dir)["changes"] == 0


@pytest.mark.parametrize("relative", ["../out.md", "a/../../out.md", "/etc/passwd", "C:/x.md",
                                      "a\\b.md", "", "a//b.md", "a/./b.md"])
def test_a_path_that_climbs_out_is_refused(world, relative):
    world_dir, vault = world
    with pytest.raises(lv.Unsafe):
        lv.inside(str(vault), relative)


def test_symbolic_links_are_never_followed_or_written_through(world, tmp_path):
    world_dir, vault = world
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_bytes(b"secret\n")
    os.symlink(outside, vault / "Linked")
    os.symlink(outside / "secret.md", vault / "Alias.md")
    lv.link(world_dir, str(vault))
    codex = vault.parent / "data/worlds/w1/codex"
    assert not (codex / "Linked").exists() and not (codex / "Alias.md").exists()
    with pytest.raises(lv.Unsafe):
        lv.inside(str(vault), "Linked/new.md")
    # A page the world has under the linked folder's name is not written through it.
    (codex / "Linked").mkdir()
    (codex / "Linked" / "x.md").write_bytes(b"x\n")
    with pytest.raises(lv.Unsafe):
        lv.sync(world_dir)
    assert sorted(os.listdir(outside)) == ["secret.md"]


def test_a_folder_must_be_the_authors_own(world, tmp_path):
    world_dir, vault = world
    for bad in ("", "relative/path", str(tmp_path / "missing"), os.sep, os.path.expanduser("~"),
                world_dir, str(tmp_path / "data")):
        with pytest.raises(lv.Unsafe):
            lv.check_folder(world_dir, bad)
    os.symlink(vault, tmp_path / "vault-link")
    with pytest.raises(lv.Unsafe):
        lv.check_folder(world_dir, str(tmp_path / "vault-link"))


def test_unlink_keeps_the_files_and_a_copied_world_is_not_linked(world, tmp_path):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    import shutil
    copy = tmp_path / "data" / "worlds" / "w2"
    shutil.copytree(world_dir, copy)
    assert lv.status(str(copy)) == {"linked": False}
    assert lv.unlink(world_dir) == {"linked": False}
    assert read(vault / "People" / "Mira.md") == AUTHOR_PAGE


def test_linking_a_folder_with_a_different_page_is_a_conflict_not_an_overwrite(world):
    world_dir, vault = world
    (vault / "People").mkdir()
    (vault / "People" / "Mira.md").write_bytes(b"older\n")
    result = lv.link(world_dir, str(vault))
    assert [row["page"] for row in result["conflicts"]] == ["People/Mira.md"]
    assert read(vault / "People" / "Mira.md") == b"older\n"


def test_a_half_written_file_waits_for_the_next_poll(world, monkeypatch):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    monkeypatch.setattr(lv, "SETTLE_SECONDS", 3600.0)
    (vault / "People" / "Mira.md").write_bytes(b"half")
    lv.sync(world_dir)
    assert read(vault.parent / "data/worlds/w1/codex/People/Mira.md") == AUTHOR_PAGE


def test_the_vault_sync_route_runs_the_live_actions(world):
    from studio_routes.world_actions import post_vault_sync
    world_dir, vault = world
    linked = post_vault_sync("w1", world_dir, {"action": "live-link", "folder": str(vault)}, None)
    assert linked.status == 200 and linked.body["linked"]
    assert post_vault_sync("w1", world_dir, {"action": "live-pending"}, None).body["changes"] == 0
    climbing = post_vault_sync("w1", world_dir, {"action": "live-compare", "page": "../x.md"}, None)
    assert climbing.status == 400
    assert post_vault_sync("w1", world_dir, {"action": "live-nope"}, None).status == 400
    assert post_vault_sync("w1", world_dir, {"action": "live-unlink"}, None).body == {"linked": False}


def test_the_desktop_picker_hands_back_only_the_chosen_folder(tmp_path):
    from desktop.api import DesktopApi
    from tests.test_desktop_api import make_session
    chosen = tmp_path / "vault"
    assert DesktopApi(make_session(tmp_path / "a"), folder_picker=lambda: chosen).choose_live_vault() == \
        {"ok": True, "folder": str(chosen)}
    assert DesktopApi(make_session(tmp_path / "b"), folder_picker=lambda: None).choose_live_vault() == \
        {"ok": False, "cancelled": True}


# ---------------------------------------------------------------------------
# The folder brought back by the vault engine (world/vault_sync.py), on a
# built world: what a zip round trip does, a live vault does on every sync.
# ---------------------------------------------------------------------------

@pytest.fixture
def built(tmp_path, monkeypatch):
    from tests.test_vault_sync import _world
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "library"))
    monkeypatch.setattr(lv, "SETTLE_SECONDS", 0.0)
    lv._DIGESTS.clear()
    world = _world(tmp_path)
    vault = tmp_path / "vault"
    vault.mkdir()
    lv.link(str(world), str(vault))
    return world, vault


def _edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text, (old, text[:400])
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_an_edit_to_a_generated_page_becomes_lore_edits_and_kept_lines(built):
    from world.lore_override import get_lore_overrides
    world, vault = built
    page = vault / "_generated" / "realms" / "Westreach.md"
    _edit(page, "Controls the western harbor.", "Controls the western harbor and the salt road.")
    _edit(page, "## Foreign Relations & Diplomacy",
          "## Court Intrigue\n\nThe harbour council meets at night.\n\n## Foreign Relations & Diplomacy")
    town = vault / "_generated" / "cities" / "Westhaven.md"
    _edit(town, "> *Unwritten — this page is yours.*", "Founded by salt traders in the first age.")
    result = lv.sync(str(world))
    assert result["changed"] and result["conflicts"] == [] and result["unread"] == []
    overrides = get_lore_overrides(str(world))
    assert overrides["realms"]["realm_0"]["strategic_strength"] == \
        "Controls the western harbor and the salt road."
    drawn = (world / "codex" / "_generated" / "realms" / "Westreach.md").read_text()
    assert "## Court Intrigue\n\nThe harbour council meets at night." in drawn
    assert "## History\n\nFounded by salt traders" in (world / "codex/_generated/cities/Westhaven.md").read_text()
    # The redrawn page went back out, and the two sides agree.
    assert page.read_text() == drawn
    assert lv.pending(str(world))["changes"] == 0
    # The sync is one step of the Compendium's vault-sync undo.
    from world import vault_sync
    assert vault_sync.status(str(world))["last_sync"]["lore"]


def test_cartovox_redrawing_a_page_reaches_the_folder_and_both_changing_is_a_conflict(built):
    from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides
    world, vault = built
    overrides = get_lore_overrides(str(world))
    overrides.setdefault("realms", {})["realm_1"] = {"motto": "Hold the pass"}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    lv.sync(str(world))
    east = vault / "_generated" / "realms" / "Eastmark.md"
    assert "Hold the pass" in east.read_text()
    # Both sides now: an edit in the folder, a redraw in CartoVox.
    _edit(east, "Relies on western sea trade.", "Relies on the sea.")
    overrides["realms"]["realm_1"]["motto"] = "Hold the ford"
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    result = lv.sync(str(world))
    assert [row["page"] for row in result["conflicts"]] == ["_generated/realms/Eastmark.md"]
    assert "Relies on the sea." in east.read_text()
    shown = lv.compare(str(world), "_generated/realms/Eastmark.md")
    assert shown["choices"] == ["compendium", "vault", "both"]
    assert "Hold the ford" in shown["compendium"] and "Relies on the sea." in shown["vault"]
    # Use the folder's: laid on the redrawn page, the ford kept.
    lv.resolve(str(world), "_generated/realms/Eastmark.md", "vault")
    drawn = (world / "codex/_generated/realms/Eastmark.md").read_text()
    assert "Relies on the sea." in drawn and "Hold the ford" in drawn
    assert east.read_text() == drawn and lv.status(str(world))["conflicts"] == []


def test_chapters_and_imported_pages_are_saved_through_their_own_history(built):
    from world import lore_import
    from world.manuscript.books import create_book, create_chapter, read_chapter
    world, vault = built
    book = create_book(str(world), "Salt")["id"]
    chapter = create_chapter(str(world), book, "Arrival", markdown="They came by sea.")["chapters"][0]["file"]
    source = [{"name": "people.md", "data": __import__("base64").b64encode(b"# Ada\n\nA pilot.\n").decode()}]
    review = lore_import.prepare(str(world), source)[0]
    batch = lore_import.commit(str(world), source, review["token"], [page["id"] for page in review["pages"]])["id"]
    lv.sync(str(world))
    chapter_path = next((vault / "novels").rglob("Arrival*.md"))
    _edit(chapter_path, "They came by sea.", "They came by sea, at night.")
    imported = next((vault / "Imported lore" / batch).glob("*.md"))
    _edit(imported, "A pilot.", "A pilot and a smuggler.")
    assert lv.sync(str(world))["changed"]
    assert read_chapter(str(world), book, chapter)["markdown"] == "They came by sea, at night."
    read = lore_import.read(str(world), batch)
    assert read["edits"]["undo"] == 1 and "smuggler" in read["report"]["pages"][0]["markdown"]
    assert lv.pending(str(world))["changes"] == 0


def test_author_notes_and_a_moved_page_come_back_as_the_zip_review_brings_them(built):
    from world.lore_override import get_lore_overrides
    world, vault = built
    notes = vault / "_generated" / "Author_Notes.md"
    notes.write_text(notes.read_text().rstrip() + "\n\n## Harbour law\n\nNo ship leaves at night.\n")
    (vault / "People").mkdir()
    (vault / "Notes" / "Heroes.md").rename(vault / "People" / "Heroes.md")
    result = lv.sync(str(world))
    assert result["deletes"] == [] and result["conflicts"] == []
    assert get_lore_overrides(str(world))["notes"]["harbour-law"] == "# Harbour law\n\nNo ship leaves at night."
    codex = world / "codex"
    assert (codex / "People" / "Heroes.md").read_text() == "# Heroes\n\nAda holds the bridge.\n"
    assert not (codex / "Notes" / "Heroes.md").exists()
    assert lv.pending(str(world))["changes"] == 0


def test_a_generated_page_deleted_in_the_folder_is_left_out_only_when_confirmed(built):
    world, vault = built
    (vault / "_generated" / "realms" / "Eastmark.md").unlink()
    result = lv.sync(str(world))
    assert [row["page"] for row in result["deletes"]] == ["_generated/realms/Eastmark.md"]
    assert (world / "codex/_generated/realms/Eastmark.md").exists()
    lv.confirm_delete(str(world), "_generated/realms/Eastmark.md", True)
    from world import vault_sync
    assert [row["name"] for row in vault_sync.status(str(world))["hidden"]] == ["Eastmark"]
    assert not (vault / "_generated" / "realms" / "Eastmark.md").exists()
    assert lv.pending(str(world))["changes"] == 0


def test_a_file_the_engine_cannot_read_waits_and_can_be_put_back(built):
    world, vault = built
    images = sorted((vault / "_generated").rglob("*.png"))
    if not images:
        pytest.skip("this world draws no images")
    images[0].write_bytes(images[0].read_bytes() + b"x")
    relative = images[0].relative_to(vault).as_posix()
    result = lv.sync(str(world))
    assert [row["page"] for row in result["unread"]] == [relative]
    assert lv.pending(str(world))["changes"] == 0
    lv.restore_page(str(world), relative)
    assert images[0].read_bytes() == (world / "codex" / relative).read_bytes()


def test_undoing_a_live_sync_puts_the_folder_back_too(built):
    from world import vault_sync
    from world.lore_override import get_lore_overrides
    world, vault = built
    page = vault / "_generated" / "realms" / "Westreach.md"
    before = page.read_bytes()
    _edit(page, "Controls the western harbor.", "Controls the salt road.")
    lv.sync(str(world))
    assert "strategic_strength" in get_lore_overrides(str(world)).get("realms", {}).get("realm_0", {})
    vault_sync.undo(str(world))
    lv.sync(str(world))
    assert page.read_bytes() == before
    assert lv.pending(str(world))["changes"] == 0


def test_an_author_page_with_a_byte_order_mark_and_crlf_keeps_its_bytes(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    written = "﻿# Mira\r\n\r\nNow with a mark.\r\n".encode("utf-8")
    (vault / "People" / "Mira.md").write_bytes(written)
    lv.sync(world_dir)
    assert read(vault.parent / "data/worlds/w1/codex/People/Mira.md") == written
    assert read(vault / "People" / "Mira.md") == written
    assert lv.pending(world_dir)["changes"] == 0


# ---------------------------------------------------------------------------
# Your pages: the author's pages no other view shows
# ---------------------------------------------------------------------------

def test_your_pages_lists_only_what_no_other_view_shows(world):
    from world import your_pages
    world_dir, vault = world
    codex = vault.parent / "data/worlds/w1/codex"
    for relative in ("characters/Ada.md", "novels/salt/01.md", "Imported lore/lore-x/a.md",
                     "Notes inbox/Capture.md", "Continuity_Log.md", ".cartovox/trash/x.md"):
        (codex / relative).parent.mkdir(parents=True, exist_ok=True)
        (codex / relative).write_text("# x\n")
    listed = [row["path"] for row in your_pages.list_pages(world_dir)["pages"]]
    assert listed == ["Continuity_Log.md", "Notes inbox/Capture.md", "People/Mira.md"]
    page = your_pages.read_page(world_dir, "People/Mira.md")
    assert page["title"] == "Mira" and page["markdown"] == AUTHOR_PAGE.decode()
    for shown_elsewhere in ("_generated/realms/Aux.md", "characters/Ada.md", "../x.md"):
        with pytest.raises(ValueError):
            your_pages.read_page(world_dir, shown_elsewhere)


def test_the_route_reads_your_pages_and_says_whether_a_vault_is_linked(world):
    from studio_routes.world_actions import post_vault_sync
    world_dir, vault = world
    listed = post_vault_sync("w1", world_dir, {"action": "pages-list"}, None).body
    assert [row["path"] for row in listed["pages"]] == ["People/Mira.md"] and listed["live"] is False
    read_back = post_vault_sync("w1", world_dir, {"action": "pages-read", "page": "People/Mira.md"}, None)
    assert read_back.status == 200 and "[!note]" in read_back.body["markdown"]


def test_the_desktop_opens_a_page_only_from_the_linked_folder(world, tmp_path, monkeypatch):
    from desktop import api as desktop_api
    from desktop.api import DesktopApi
    from tests.test_desktop_api import make_session
    world_dir, vault = world
    monkeypatch.setattr(desktop_api, "worlds_root", lambda: tmp_path / "data" / "worlds")
    opened = []
    api = DesktopApi(make_session(tmp_path / "s"), path_opener=opened.append)
    assert api.open_vault_page("w1", "People/Mira.md")["ok"] is False  # not linked yet
    lv.link(world_dir, str(vault))
    assert api.open_vault_page("w1", "People/Mira.md") == {"ok": True}
    assert opened == [vault / "People" / "Mira.md"]
    assert api.open_vault_page("w1", "../escape.md")["ok"] is False
    assert api.open_vault_page("../w1", "People/Mira.md")["ok"] is False
