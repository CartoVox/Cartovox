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
        'Anywhere', 'On the map', 'While sculpting', 'In the Library', 'In App settings']
    close = palette.locator('.cmdk-cheat [data-panel-close]')
    assert close.get_attribute('aria-label') == 'Close keyboard shortcuts'
    assert palette.evaluate('document.activeElement.classList.contains("cmdk-cheat-close")')
    keys = palette.locator('.cmdk-cheat kbd').all_text_contents()
    assert any(key.endswith(',') for key in keys), 'App settings has its key'
    palette.keyboard.press('Escape')
    sheet.wait_for(state='hidden')
    assert palette.evaluate('document.activeElement.id') == 'rail-search'


def test_a_map_key_is_rebound_in_the_shortcut_sheet_conflicts_refused_and_reset(palette):
    palette.keyboard.press('Escape')
    palette.locator('#rail-search').focus()
    palette.keyboard.press('?')
    sheet = palette.locator('.cmdk-cheat.is-keys')
    sheet.wait_for(state='visible')
    measure = sheet.locator('[data-rebind-tool="btn-map-measure"]')
    assert measure.inner_text() == 'M'
    measure.click()
    assert measure.get_attribute('aria-pressed') == 'true'
    status = sheet.locator('.cmdk-keys-status')
    # C is Explain climate here's: refused, and that tool is named.
    palette.keyboard.press('c')
    assert 'already opens Explain climate here' in status.inner_text()
    assert palette.evaluate("localStorage.getItem('cartovox.mapKeys.v1')") is None
    palette.keyboard.press('q')
    assert measure.inner_text() == 'Q'
    assert 'now opens with Q' in status.inner_text()
    assert palette.evaluate("JSON.parse(localStorage.getItem('cartovox.mapKeys.v1'))") == {
        'btn-map-measure': 'q'}
    hint = palette.evaluate(
        "AtlasCommand.instance.catalogue().find(row => row.id === 'tool:btn-map-measure').hint")
    assert hint.endswith('Key Q')
    # Escape while a key is awaited cancels the wait, not the sheet.
    measure.click()
    palette.keyboard.press('Escape')
    assert sheet.is_visible() and measure.inner_text() == 'Q'
    sheet.locator('[data-reset-map-keys]').click()
    assert measure.inner_text() == 'M'
    assert palette.evaluate("localStorage.getItem('cartovox.mapKeys.v1')") is None
    assert sheet.locator('[data-reset-map-keys]').is_disabled()


def test_messages_from_this_session_are_listed_newest_first(palette):
    palette.add_script_tag(content=(ROOT / 'web' / 'interaction-state.js').read_text())
    palette.keyboard.press('Escape')
    palette.evaluate('''() => {
      AtlasInteractionState.notify(document, {kind: 'completed', title: 'Saved first.png'});
      AtlasInteractionState.notify(document, {kind: 'failed', title: 'Could not export second.pdf',
                                              detail: 'Disk full'});
    }''')
    palette.evaluate('AtlasCommand.instance.showMessages(true)')
    sheet = palette.locator('.cmdk-cheat.is-messages')
    sheet.wait_for(state='visible')
    titles = sheet.locator('.cmdk-message strong').all_text_contents()
    assert titles == ['Could not export second.pdf', 'Saved first.png']
    assert sheet.locator('.cmdk-message.is-failed p').last.text_content() == 'Disk full'
    assert sheet.locator('[data-panel-close]').get_attribute('aria-label') == 'Close messages'
    palette.keyboard.press('Escape')
    sheet.wait_for(state='hidden')
    labels = palette.evaluate('AtlasCommand.instance.catalogue().map(row => row.label)')
    assert 'Messages from this session' in labels


def test_a_command_is_shown_and_found_in_the_readers_language(palette):
    palette.keyboard.press('Escape')
    palette.evaluate('''() => {
      const words = {'Planet globe': 'Planetenglobus', 'Write': 'Schreiben', 'Compendium': 'Kompendium',
                     'Relief': 'Relief-DE'};
      window.AtlasInterfaceLanguage = {t: key => words[key] ?? key};
    }''')
    found = palette.evaluate("AtlasCommand.instance.find('planetenglobus')")
    assert found[0]['id'] == 'tool:btn-toggle-planet'
    rows = {row['id']: row for row in palette.evaluate(
        'AtlasCommand.instance.catalogue().map(row => ({id: row.id, said: row.said || row.label}))')}
    assert rows['go:dossier']['said'] == 'Schreiben · Kompendium'
    # A world's name is the author's own, never translated.
    assert rows['world:two']['said'] == 'Relief'


def test_slash_goes_to_the_library_search(palette):
    palette.keyboard.press('Escape')
    palette.evaluate("""() => {
      const tab = document.createElement('section');
      tab.id = 'tab-archive'; tab.className = 'tab-view active';
      tab.innerHTML = '<input id="library-search" type="search" value="old words">';
      document.body.appendChild(tab);
      document.activeElement?.blur();
    }""")
    palette.keyboard.press('/')
    assert palette.evaluate('document.activeElement.id') == 'library-search'
    assert palette.input_value('#library-search') == 'old words'


def test_ctrl_and_a_digit_switch_workspace(palette):
    palette.keyboard.press('Escape')
    palette.evaluate("""() => {
      const nav = document.createElement('nav');
      nav.className = 'workspace-nav';
      nav.innerHTML = ['create', 'world', 'write', 'home', 'make'].map(id =>
        `<button class="workspace-btn" data-workspace="${id}" onclick="window.__went=this.dataset.workspace">${id}</button>`).join('');
      document.body.appendChild(nav);
    }""")
    palette.keyboard.press('Control+4')
    assert palette.evaluate('window.__went') == 'home'
    palette.keyboard.press('Control+2')
    assert palette.evaluate('window.__went') == 'world'


def test_a_manual_section_is_found_and_opened_at_its_heading(palette):
    palette.keyboard.press('Escape')
    palette.evaluate("""() => {
      const modal = document.createElement('div');
      modal.id = 'manual-modal';
      modal.innerHTML = '<section class="manual-section"><h3>Continent and region maps</h3>'
        + '<p>Finer maps of one continent, built inside the world.</p></section>'
        + '<section class="manual-limits"><h3>Support</h3><p>Discord.</p></section>';
      document.body.appendChild(modal);
      const open = document.createElement('button');
      open.setAttribute('data-open-manual', '');
      open.onclick = () => { window.__manual = true; };
      document.body.appendChild(open);
    }""")
    found = palette.evaluate("AtlasCommand.instance.find('finer maps')")
    assert found[0]['label'] == 'Continent and region maps'
    assert found[0]['group'] == 'Manual'
    palette.locator('#rail-search').click()
    palette.locator('.cmdk-input').fill('support')
    palette.keyboard.press('Enter')
    palette.wait_for_function('window.__manual === true')


def test_typed_words_can_be_looked_for_in_app_settings(palette):
    palette.keyboard.press('Escape')
    palette.evaluate("""() => {
      const host = document.createElement('div');
      host.id = 'app-settings-host';
      host.innerHTML = '<input id="app-settings-find">';
      host.settingsSurface = {open: () => { window.__opened = true; return Promise.resolve(); }};
      document.body.appendChild(host);
      document.getElementById('app-settings-find').addEventListener('input', event => {
        window.__found = event.target.value;
      });
    }""")
    found = palette.evaluate("AtlasCommand.instance.find('gpu acceleration')")
    assert found[-1] == {'id': 'settings:find', 'label': 'Find “gpu acceleration” in App settings',
                         'group': 'Settings'}
    palette.locator('#rail-search').click()
    palette.locator('.cmdk-input').fill('gpu acceleration')
    palette.locator('[data-cmd-id="settings:find"]').click()
    palette.wait_for_function("window.__found === 'gpu acceleration'")


def test_the_title_names_the_open_world_and_workspace(palette):
    palette.evaluate("""() => {
      document.body.dataset.activeWorkspace = 'write';
      window.__titles = [];
      window.pywebview = {api: {set_window_title: text => { window.__titles.push(text); return Promise.resolve(); }}};
      state.activeWorldId = 'two';
    }""")
    palette.wait_for_function("document.title === 'Relief · Write — CartoVox'", timeout=5000)
    assert palette.evaluate('window.__titles.at(-1)') == 'Relief · Write'


def test_a_running_build_leads_the_title(palette):
    palette.evaluate("""() => {
      document.body.dataset.activeWorkspace = 'world';
      state.activeWorldId = 'two';
      document.body.classList.add('has-generation-dock');
      document.body.insertAdjacentHTML('beforeend', '<div id="generation-dock"><span id="dock-spinner"></span>'
        + '<div aria-valuenow="62"><span id="dock-progress-bar"></span></div></div>');
    }""")
    palette.wait_for_function("document.title === '62% Relief · World — CartoVox'", timeout=5000)
    palette.evaluate("document.getElementById('generation-dock').classList.add('is-done')")
    palette.wait_for_function("document.title === '✓ Relief · World — CartoVox'", timeout=5000)
