"""A deferred World initializer can fail after the real editor mounts."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_partial_world_initialization_can_retry_without_losing_authored_data(atlas_page):
    page = atlas_page.page
    root = atlas_page.server.world_dir
    note = root / 'codex' / 'Author retry note.md'
    note.parent.mkdir(exist_ok=True)
    note.write_text('Keep the river treaty and this authored note.')
    from world.lore_override import save_lore_overrides
    save_lore_overrides(str(root), {'renames':{'world':'Authored retry world'}})
    protected = {name: (root/name).read_bytes() for name in (
        'world_data.npz', 'lore_overrides.json', 'codex/Author retry note.md')}
    # globe.js loads with the planet group, not the Library, since ac134932f.
    page.evaluate('''async () => {
      await workspaceAssets.ensure('planet');
      const Original = PlanetGlobe;
      window.retryProbe = {attempts:0};
      PlanetGlobe = class extends Original {
        constructor(...args) {
          if (++retryProbe.attempts === 1) {
            // The preceding initializer really created and mounted MapEditor.
            retryProbe.editor = window.mapEditor;
            throw new Error('Deliberate World initializer failure');
          }
          super(...args);
        }
      };
    }''')
    button = page.locator('#archive-grid .card-media-open').first
    button.click()
    notice = page.locator('.interaction-notice.is-failed')
    expect(notice).to_contain_text('Deliberate World initializer failure')
    assert page.evaluate('retryProbe.editor === window.mapEditor && !!mapEditor.workspace')
    expected = [value for value in atlas_page.failures.console_errors
                if 'Deliberate World initializer failure' in value]
    assert len(expected) == 1
    atlas_page.failures.console_errors.remove(expected[0])
    for name, data in protected.items():
        assert (root/name).read_bytes() == data, name
    dismiss = notice.get_by_role('button', name='Dismiss status message', exact=True)
    dismiss.hover()
    expect(page.locator('#ui-tip.is-visible')).to_have_text('Remove this message from the screen.')
    dismiss.press('Enter')
    expect(notice).to_have_count(0)
    # Retry through the same Library control, without replacing the page or
    # stubbing the editor's mount, listeners, or the saved-world response.
    button.click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    atlas_page.wait_for_map_ready()
    assert page.evaluate('retryProbe.attempts === 2 && retryProbe.editor === window.mapEditor')
    assert page.locator('#editor-toolbar [id]').evaluate_all(
        'nodes => nodes.every(n => document.querySelectorAll(`[id="${n.id}"]`).length === 1)')
    page.locator('#btn-open-sculptor').click()
    page.get_by_label('Sculpt tool', exact=True).select_option('raise')
    expect(page.get_by_label('Sculpt tool', exact=True)).to_have_value('raise')
    for name, data in protected.items():
        assert (root/name).read_bytes() == data, name
