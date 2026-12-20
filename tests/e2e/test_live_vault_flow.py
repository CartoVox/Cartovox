"""A live vault: link a folder by its path, edit pages on disk, see them in the app (WM4)."""
import pytest
from playwright.sync_api import expect
import json

from compendium_helpers import open_compendium_section, open_compendium_transfers

pytestmark = pytest.mark.e2e


def test_an_edit_on_disk_reaches_the_open_compendium(atlas_page, tmp_path, monkeypatch):
    from world import live_vault
    monkeypatch.setattr(live_vault, "SETTLE_SECONDS", 0.0)
    page = atlas_page.page
    world = atlas_page.server.world_dir
    vault = tmp_path / "vault"
    vault.mkdir()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    open_compendium_transfers(page)
    page.locator('#live-vault-panel > summary').click()
    expect(page.locator('#live-vault-status')).to_contain_text('Link a folder')
    page.locator('#live-vault-path').fill(str(vault))
    page.get_by_role('button', name='Link folder', exact=True).click()
    expect(page.locator('#live-vault-folder')).to_have_text(str(vault.resolve()))
    expect(page.locator('#live-vault-status')).to_contain_text('In step')
    generated = sorted((vault / '_generated').rglob('*.md'))
    assert generated and generated[0].read_bytes() == (world / 'codex' / generated[0].relative_to(vault)).read_bytes()

    # A new page written on disk becomes an author page with no click in the app,
    # read in Your pages, its [[link]] opening the realm's dossier.
    realm = json.loads((world / 'world_lore.json').read_text())['realms'][0]['name']
    (vault / 'Harbour notes.md').write_text(f'# Harbour notes\n\nThe lighthouse keeper serves [[{realm}]].\n')
    page_file = world / 'codex' / 'Harbour notes.md'
    for _ in range(40):
        if page_file.exists():
            break
        page.wait_for_timeout(500)
    assert 'lighthouse keeper' in page_file.read_text()
    open_compendium_section(page, 'your_pages')
    content = page.locator('#dossier-content')
    content.get_by_role('button', name='Harbour notes', exact=True).click()
    expect(content.locator('h1')).to_have_text('Harbour notes')
    expect(content.locator('.your-page-body')).to_contain_text('The lighthouse keeper serves')
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    content.locator('.your-page-body [data-wikilink]').first.click()
    expect(content.locator('.your-page-body')).to_have_count(0)

    # An edit to a page CartoVox draws comes back through the vault engine:
    # a section added to Author_Notes.md is a note in Your canon.
    notes = vault / '_generated' / 'Author_Notes.md'
    notes.write_text(notes.read_text().rstrip() + '\n\n## Harbour law\n\nNo ship leaves at night.\n')
    open_compendium_section(page, 'notes')
    expect(content).to_contain_text('No ship leaves at night.', timeout=30000)
    expect(page.locator('#live-vault-issues li')).to_have_count(0)
    open_compendium_transfers(page)
    if page.locator('#live-vault-panel').get_attribute('open') is None:
        page.locator('#live-vault-panel > summary').click()

    # Edited on disk and in the world at once: the app shows both, side by side.
    page_file.write_text('# Harbour notes\n\nThe keeper is Ysolde of the Grey Isles.\n')
    (vault / 'Harbour notes.md').write_text('---\nauthor: Mira\n---\n# Harbour notes\n\nThe keeper is Ysolde, who never sleeps.\n')
    issues = page.locator('#live-vault-issues')
    expect(issues).to_contain_text('Harbour notes.md', timeout=20000)
    issues.get_by_role('button', name='Compare', exact=True).click()
    expect(page.locator('#live-vault-compare')).to_be_visible()
    expect(page.locator('#live-vault-vault-info')).to_contain_text('Mira · ')
    expect(page.locator('#live-vault-compendium-info')).to_contain_text('Author not recorded · ')
    expect(page.locator('#live-vault-vault')).to_contain_text('who never sleeps')
    expect(page.locator('#live-vault-compendium')).to_contain_text('of the Grey Isles')
    page.get_by_role('button', name='Keep both', exact=True).click()
    expect(page.locator('#live-vault-compare')).to_be_hidden()
    expect(issues).not_to_contain_text('Harbour notes.md')
    assert 'Grey Isles' in page_file.read_text()
    assert 'never sleeps' in (world / 'codex' / 'Harbour notes (from vault).md').read_text()
    assert 'Grey Isles' in (vault / 'Harbour notes.md').read_text()

    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.get_by_role('button', name='Unlink', exact=True).click()
    expect(page.locator('#live-vault-status')).to_contain_text('Link a folder')
    assert (vault / 'Harbour notes.md').exists()
