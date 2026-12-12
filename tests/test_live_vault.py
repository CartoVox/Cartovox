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


def test_linking_writes_the_compendium_and_marks_cartovox_pages_read_only(world):
    world_dir, vault = world
    result = lv.link(world_dir, str(vault))
    assert result["linked"] and result["done"]["to_vault"] == 3
    assert read(vault / "People" / "Mira.md") == AUTHOR_PAGE
    generated = read(vault / "_generated" / "realms" / "Aux.md")
    assert generated.startswith(b'---\ncartovox-readonly: true\ntype: "realm"\n')
    assert generated.endswith(b"# Aux\n\nRuled from [[Tarn]].\n")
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
                    for path in (vault.parent / "data").rglob("*.md")}
    for _ in range(3):
        assert lv.pending(world_dir)["changes"] == 0
        result = lv.sync(world_dir)
        assert result["done"] == {"to_vault": 0, "to_compendium": 0, "new_pages": 0, "moved_aside": 0}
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
    assert result["changed"] and result["done"]["to_compendium"] == 1
    assert read(vault.parent / "data/worlds/w1/codex/People/Mira.md") == edited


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
    assert result["done"]["new_pages"] == 1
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


def test_an_edit_to_a_cartovox_page_is_refused_and_left_as_written(world):
    world_dir, vault = world
    lv.link(world_dir, str(vault))
    edited = read(vault / "_generated" / "realms" / "Aux.md") + b"My note\n"
    (vault / "_generated" / "realms" / "Aux.md").write_bytes(edited)
    result = lv.sync(world_dir)
    assert [row["page"] for row in result["refused"]] == ["_generated/realms/Aux.md"]
    assert read(vault.parent / "data/worlds/w1/codex/_generated/realms/Aux.md") == GENERATED_PAGE
    assert read(vault / "_generated" / "realms" / "Aux.md") == edited
    # A rebuild does not overwrite the refused copy either.
    (vault.parent / "data/worlds/w1/codex/_generated/realms/Aux.md").write_bytes(GENERATED_PAGE + b"x\n")
    lv.sync(world_dir)
    assert read(vault / "_generated" / "realms" / "Aux.md") == edited
    lv.restore_page(world_dir, "_generated/realms/Aux.md")
    assert read(vault / "_generated" / "realms" / "Aux.md").endswith(b"x\n")
    assert list((vault.parent / "data/worlds/w1" / lv.KEPT).rglob("Aux.md"))[0].read_bytes() == edited
    # A new page in CartoVox's folder is refused, never taken in.
    (vault / "_generated" / "Mine.md").write_bytes(b"# Mine\n")
    assert "_generated/Mine.md" in [row["page"] for row in lv.sync(world_dir)["refused"]]
    assert not (vault.parent / "data/worlds/w1/codex/_generated/Mine.md").exists()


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
