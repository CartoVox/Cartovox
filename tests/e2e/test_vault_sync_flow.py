"""An Obsidian vault exported, edited, and brought back through the Codex's review."""
import io
import json
import shutil
import urllib.request
import zipfile

import pytest
from playwright.sync_api import expect

from conftest import _build_saved_fixture
from compendium_helpers import open_compendium_transfers

pytestmark = pytest.mark.e2e

WORLD_ID = "world_vault_sync_fixture"
NAME = "Vault Sync Test World"


@pytest.fixture(autouse=True)
def vault_world(atlas_server, isolated_library):
    """Set the saved world up before the browser and remove it after the browser closes."""
    from world.lore_override import reapply_to_world
    from world.manager import rebuild_index
    from world.manifest import update_manifest
    path = atlas_server.data_root / "worlds" / WORLD_ID

    def remove():
        # A refresh accepted before the browser closed can still publish a
        # file. Drain its handler before removing the fixture and its index.
        with atlas_server.request_lifecycle.quiesce():
            if path.exists():
                shutil.rmtree(path)
            rebuild_index()

    remove()
    try:
        _build_saved_fixture(WORLD_ID, NAME, "Vault sync fixture baseline")
        reapply_to_world(str(path))
        # A lore save names the world after its lore; this one keeps its own.
        update_manifest(str(path), {"name": NAME})
        rebuild_index()
        notes = path / "codex" / "Notes"
        notes.mkdir(parents=True)
        (notes / "Heroes.md").write_text("# Heroes\n\nAda holds the bridge.\n", encoding="utf-8")
        (notes / "Rivals.md").write_text("# Rivals\n\nThe Eastmark envoy.\n", encoding="utf-8")
        yield path
    finally:
        remove()


@pytest.fixture
def vault_page(vault_world, atlas_page):
    atlas_page.reload()
    return atlas_page, vault_world


def _open_codex(atlas_page):
    page = atlas_page.page
    page.get_by_role("button", name=f"Open {NAME}", exact=True).click()
    page.wait_for_function(f"""() => document.getElementById('active-world-title')?.textContent
      ?.includes('{NAME}')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    atlas_page.open_workspace("write", "dossier")
    open_compendium_transfers(page)
    return page


def _exported_vault(atlas_page, into):
    """The vault as the Codex's export button downloads it."""
    with urllib.request.urlopen(f"{atlas_page.server.url}/api/worlds/{WORLD_ID}/codex/zip") as response:
        data = response.read()
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert bundle.namelist()[-1] == "Compendium/.cartovox/vault-export.json"
        bundle.extractall(into)
    return into / "Compendium"


def _edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_an_edited_vault_is_reviewed_and_brought_back(vault_page, tmp_path):
    atlas_page, world = vault_page
    page = _open_codex(atlas_page)
    vault = _exported_vault(atlas_page, tmp_path / "vault")
    generated = vault / "_generated"
    _edit(vault / "Notes" / "Heroes.md", "Ada holds the bridge.", "Ada held the bridge until dawn.")
    _edit(generated / "realms" / "Westreach.md", "Controls the western harbor.",
          "Controls the western harbor and the salt road.")
    _edit(generated / "realms" / "Westreach.md", "## Foreign Relations & Diplomacy",
          "## Court Intrigue\n\nThe harbour council meets at night.\n\n## Foreign Relations & Diplomacy")
    (vault / "Notes" / "Villains.md").write_text("# Villains\n\nThe envoy from [[Eastmark]] and [[Nowhere]].\n",
                                                 encoding="utf-8")
    _edit(vault / "Notes" / "Rivals.md", "The Eastmark envoy.", "The Eastmark envoy, twice.")
    (world / "codex" / "Notes" / "Rivals.md").write_text("# Rivals\n\nChanged in CartoVox.\n", encoding="utf-8")
    archive = tmp_path / "My vault.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in sorted(vault.rglob("*")):
            if path.is_file():
                bundle.write(path, "My vault/" + path.relative_to(vault).as_posix())

    expect(page.locator("#vault-sync")).to_be_visible()
    page.locator("#vault-sync-zip").set_input_files(archive)
    expect(page.locator("#vault-sync-status")).to_have_text("Review the vault’s changes before anything is written.")
    dialog = page.locator("#vault-sync-dialog")
    expect(dialog).to_be_visible()
    expect(page.locator("#vault-sync-summary")).to_have_text(
        "2 changed, 1 new, 1 changed on both sides. Nothing is written until you bring it back.")
    items = dialog.locator(".vault-sync-item")
    expect(items).to_have_count(4)
    conflict = dialog.locator('.vault-sync-item[data-status="conflict"]')
    expect(conflict).to_contain_text("Rivals")
    expect(conflict.locator("select")).to_have_value("keep")
    realm = items.filter(has_text="Westreach")
    expect(realm).to_contain_text("Westreach: strategic strength")
    expect(realm).to_contain_text("Kept on the page")
    expect(items.filter(has_text="Villains").locator(".vault-sync-link.is-missing")).to_have_text("Nowhere")
    expect(page.locator("#vault-sync-apply")).to_have_text("Bring back 3 pages")
    conflict.locator("select").select_option("copy")
    expect(page.locator("#vault-sync-apply")).to_have_text("Bring back 4 pages")
    dialog.screenshot(path=str(tmp_path / "vault-sync-review.png"))
    page.locator("#vault-sync-apply").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#vault-sync-status")).to_have_text("Brought back 4 pages from My vault.zip.")

    codex = world / "codex"
    assert "until dawn" in (codex / "Notes" / "Heroes.md").read_text()
    assert (codex / "Notes" / "Rivals.md").read_text() == "# Rivals\n\nChanged in CartoVox.\n"
    assert "twice" in (codex / "Notes" / "Rivals (from vault).md").read_text()
    realm_page = (codex / "_generated" / "realms" / "Westreach.md").read_text()
    assert "salt road" in realm_page and "The harbour council meets at night." in realm_page
    overrides = json.loads((world / "lore_overrides.json").read_text())
    assert overrides["realms"]["realm_0"]["strategic_strength"] == "Controls the western harbor and the salt road."

    kept = page.locator("#vault-sync-kept")
    expect(kept).to_contain_text("realms/Westreach")
    expect(kept).to_contain_text("1 line change")
    kept.screenshot(path=str(tmp_path / "vault-sync-kept.png"))
    # The lore editor holds the author's words too.
    assert page.evaluate("() => window.state?.loreOverrides?.realms?.realm_0?.strategic_strength ?? null") in (
        None, "Controls the western harbor and the salt road.")

    # One sync can be undone.
    kept.get_by_role("button", name="Undo the last vault sync").click()
    expect(page.locator("#vault-sync-status")).to_have_text("The last vault sync was undone.")
    assert "Ada holds the bridge." in (codex / "Notes" / "Heroes.md").read_text()
    assert not (codex / "Notes" / "Villains.md").exists()
    assert "salt road" not in (codex / "_generated" / "realms" / "Westreach.md").read_text()
    expect(kept).to_be_hidden()


def test_a_vault_folder_can_be_picked(vault_page, tmp_path):
    atlas_page, world = vault_page
    page = _open_codex(atlas_page)
    vault = _exported_vault(atlas_page, tmp_path / "vault")
    _edit(vault / "_generated" / "cities" / "Westhaven.md", "> *Unwritten — this page is yours.*",
          "Founded by salt traders.")
    (vault / ".obsidian").mkdir()
    (vault / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
    page.locator("#vault-sync-folder").set_input_files(vault)
    dialog = page.locator("#vault-sync-dialog")
    expect(dialog).to_be_visible()
    item = dialog.locator(".vault-sync-item")
    expect(item).to_have_count(1)
    expect(item).to_contain_text("Westhaven: history — Founded by salt traders.")
    page.locator("#vault-sync-cancel").click()
    expect(page.locator("#vault-sync-status")).to_have_text("Nothing was written.")
    assert "Founded by salt traders." not in (world / "codex" / "_generated" / "cities" / "Westhaven.md").read_text()


def test_moved_deleted_and_author_notes_pages_are_offered_in_the_review(vault_page, tmp_path):
    atlas_page, world = vault_page
    page = _open_codex(atlas_page)
    vault = _exported_vault(atlas_page, tmp_path / "vault")
    (vault / "People").mkdir()
    (vault / "Notes" / "Heroes.md").rename(vault / "People" / "Heroes.md")
    (vault / "Notes" / "Rivals.md").unlink()
    (vault / "_generated" / "realms" / "Eastmark.md").unlink()
    notes = vault / "_generated" / "Author_Notes.md"
    notes.write_text(notes.read_text(encoding="utf-8").rstrip() + "\n\n## Harbour law\n\nNo ship leaves at night.\n",
                     encoding="utf-8")
    archive = tmp_path / "My vault.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for path in sorted(vault.rglob("*")):
            if path.is_file():
                bundle.write(path, "My vault/" + path.relative_to(vault).as_posix())

    page.locator("#vault-sync-zip").set_input_files(archive)
    dialog = page.locator("#vault-sync-dialog")
    expect(dialog).to_be_visible()
    expect(page.locator("#vault-sync-summary")).to_have_text(
        "1 changed, 1 moved, 2 deleted. Nothing is written until you bring it back.")
    moved = dialog.locator('.vault-sync-item[data-status="moved"]')
    expect(moved).to_contain_text("Moved in your vault to People/Heroes.md")
    expect(moved.locator("select")).to_have_value("move")
    rivals = dialog.locator('.vault-sync-item[data-status="missing"]', has_text="Rivals")
    eastmark = dialog.locator('.vault-sync-item[data-status="missing"]', has_text="Eastmark")
    expect(rivals.locator("select")).to_have_value("keep")
    expect(eastmark.locator("select")).to_have_value("keep")
    expect(dialog.locator(".vault-sync-item", has_text="Author_Notes")).to_contain_text(
        "New author's note: Harbour law")
    expect(page.locator("#vault-sync-apply")).to_have_text("Bring back 2 pages")
    rivals.locator("select").select_option("trash")
    eastmark.locator("select").select_option("hide")
    expect(page.locator("#vault-sync-apply")).to_have_text("Bring back 4 pages")
    dialog.screenshot(path=str(tmp_path / "vault-sync-deleted-moved.png"))
    page.locator("#vault-sync-apply").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#vault-sync-status")).to_have_text("Brought back 4 pages from My vault.zip.")

    codex = world / "codex"
    assert (codex / "People" / "Heroes.md").read_text() == "# Heroes\n\nAda holds the bridge.\n"
    assert not (codex / "Notes").exists()
    assert list((codex / ".cartovox" / "trash").rglob("Rivals.md"))
    assert not (codex / "_generated" / "realms" / "Eastmark.md").exists()
    overrides = json.loads((world / "lore_overrides.json").read_text())
    assert overrides["notes"]["harbour-law"] == "# Harbour law\n\nNo ship leaves at night."

    kept = page.locator("#vault-sync-kept")
    expect(kept).to_contain_text("Pages you deleted in your vault, left out of it:")
    kept.get_by_role("button", name="Show it again").click()
    expect(page.locator("#vault-sync-status")).to_have_text("That page is drawn into the vault again.")
    assert (codex / "_generated" / "realms" / "Eastmark.md").exists()
