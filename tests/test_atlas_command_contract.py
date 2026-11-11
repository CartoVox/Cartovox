"""The real command palette: names, search ranking, grouping and wrapping."""
from pathlib import Path
import pytest
from command_palette_helpers import open_palette

ROOT = Path(__file__).resolve().parents[1]
PALETTE = (ROOT / 'web' / 'atlas-command.js').read_text()


@pytest.fixture
def palette(playwright_browser):
    page = open_palette(playwright_browser)
    try:
        yield page
    finally:
        page.close()


def test_a_controls_name_never_carries_the_hint_mark(palette):
    labels = palette.evaluate('AtlasCommand.instance.catalogue().map(row => row.label)')
    assert 'Annual cycle' in labels
    assert not any('Extra explanation' in label or 'Option text' in label for label in labels)


def test_results_are_grouped_once_each_in_order_of_best_match(palette):
    palette.locator('.cmdk-input').fill('relief')
    groups = palette.locator('.cmdk-group').all_text_contents()
    assert groups[:2] == ['Open world', 'Map view']
    assert len(groups) == len(set(groups))
    rows = palette.locator('.cmdk-list').evaluate("el => {\n      let group; return [...el.querySelectorAll('.cmdk-group, .cmdk-row')].flatMap(node => {\n        if (node.classList.contains('cmdk-group')) {group=node.textContent;return [];}\n        return [[group,node.querySelector('.cmdk-label')?.textContent]];\n      });\n    }")
    assert [label for group, label in rows if group == 'Open world'] == ['Relief', 'Relief coast']
    assert [label for group, label in rows if group == 'Map view'] == ['Relief', 'Relief profiles']
    assert [group for group, _ in rows][:4] == ['Open world']*2 + ['Map view']*2


def test_the_compendium_still_answers_to_its_old_name(palette):
    palette.locator('.cmdk-input').fill('codex')
    assert 'Write · Compendium' in palette.locator('.cmdk-label').all_text_contents()


@pytest.mark.parametrize('width', [390, 1280])
def test_the_name_keeps_its_share_of_the_row_and_neither_is_cut_off(playwright_browser, width):
    page = open_palette(playwright_browser, width=width)
    try:
        row = page.locator('.cmdk-row').first
        row.locator('.cmdk-label').evaluate("e => e.textContent = 'Verylongworldname'.repeat(8)")
        row.locator('.cmdk-hint').evaluate("e => e.textContent = 'A long explanation of this command '.repeat(4)")
        assert row.evaluate('el => [...el.children].every(child => {\n          const r=child.getBoundingClientRect(), box=el.getBoundingClientRect();\n          return child.scrollWidth<=child.clientWidth+1 && child.scrollHeight<=child.clientHeight+1\n            && r.left>=box.left && r.right<=box.right && r.bottom<=box.bottom;\n        })')
    finally:
        page.close()


def test_map_measurement_has_one_persistent_owner():
    """Resolution belongs to the map dock, including in fullscreen.

    The context row used to copy the same long sentence above the map, so the
    author saw an identical measurement at both the top and bottom edge.
    """
    body = PALETTE[PALETTE.index("function syncMeta()"):
                   PALETTE.index("function tick()")]
    assert "map-resolution-summary" not in body
    assert "tab-studio" not in body
    assert "tab-archive" in body


def test_world_chip_names_the_world_without_repeating_its_revision():
    body = PALETTE[PALETTE.index("function syncChip()"):
                   PALETTE.index("/* --- keys")]
    assert "active_revision" not in body
    assert "world-chip-rev" not in PALETTE


def test_a_preference_is_set_from_the_palette_without_the_dialog(palette):
    palette.evaluate('''() => {
      window.__prefs = {appearance: {theme: 'cartovox-dark', density: 'comfortable'}, workspace: {}};
      window.atlasAppSettings = {
        get: () => JSON.parse(JSON.stringify(window.__prefs)),
        set: changes => { Object.entries(changes).forEach(([section, values]) =>
          Object.assign(window.__prefs[section], values)); },
      };
    }''')
    found = palette.evaluate("AtlasCommand.instance.find('compact')")
    assert found[0]['label'] == 'Interface density: Compact'
    labels = [row['label'] for row in palette.evaluate("AtlasCommand.instance.find('theme')")]
    for name in ('CartoVox Dark', 'Parchment Light', 'Abyssal Cartographer', 'Ember Forge',
                 'Sage Observatory', 'Follow system'):
        assert f'Theme: {name}' in labels
    palette.keyboard.press('Escape')
    palette.locator('#rail-search').click()
    palette.locator('.cmdk-input').fill('interface density compact')
    palette.keyboard.press('Enter')
    assert palette.evaluate('window.__prefs.appearance.density') == 'compact'
    # The choice in force says so rather than offering itself again.
    catalogue = palette.evaluate("AtlasCommand.instance.catalogue().filter(row => row.id.startsWith('pref:'))"
                                 ".map(row => [row.id, row.hint])")
    assert dict(catalogue)['pref:appearance.density=compact'] == 'In use'


def test_a_make_section_names_its_workspace(palette):
    palette.evaluate('''() => {
      const button = document.createElement('button');
      button.className = 'tab-btn'; button.dataset.tab = 'make'; button.dataset.workspace = 'make';
      button.textContent = 'Guides';
      document.body.appendChild(button);
    }''')
    labels = palette.evaluate('AtlasCommand.instance.catalogue().map(row => row.label)')
    assert 'Make · Guides' in labels
    assert not any(label.startswith(' · ') for label in labels)


def test_the_shortcut_sheet_is_a_closable_grouped_dialog(palette):
    palette.keyboard.press('Escape')
    palette.locator('#rail-search').focus()
    palette.keyboard.press('?')
    sheet = palette.locator('.cmdk-cheat')
    sheet.wait_for(state='visible')
    assert sheet.get_attribute('aria-modal') == 'true'
    assert palette.locator('.cmdk-cheat-group').all_text_contents() == [
        'Anywhere', 'On the map', 'While sculpting', 'In App settings']
    close = palette.locator('.cmdk-cheat [data-panel-close]')
    assert close.get_attribute('aria-label') == 'Close keyboard shortcuts'
    assert palette.evaluate('document.activeElement.classList.contains("cmdk-cheat-close")')
    keys = palette.locator('.cmdk-cheat kbd').all_text_contents()
    assert any(key.endswith(',') for key in keys), 'App settings has its key'
    palette.keyboard.press('Escape')
    sheet.wait_for(state='hidden')
    assert palette.evaluate('document.activeElement.id') == 'rail-search'
