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


def test_results_are_grouped_once_each_in_order_of_best_match(palette):
    palette.locator('.cmdk-input').fill('relief')
    groups = palette.locator('.cmdk-group').all_text_contents()
    assert groups[:2] == ['Open world', 'Map view']
    assert len(groups) == len(set(groups))
    rows = palette.locator('.cmdk-list').evaluate("el => {\n      let group; return [...el.querySelectorAll('.cmdk-group, .cmdk-row')].flatMap(node => {\n        if (node.classList.contains('cmdk-group')) {group=node.textContent;return [];}\n        return [[group,node.querySelector('.cmdk-label')?.textContent]];\n      });\n    }")
    assert [label for group, label in rows if group == 'Open world'] == ['Relief', 'Relief coast']
    assert [label for group, label in rows if group == 'Map view'] == ['Relief', 'Relief profiles']
    assert [group for group, _ in rows][:4] == ['Open world']*2 + ['Map view']*2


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
    for name in ('Atlas Dark', 'Atlas Day', 'Delta Dark', 'Delta Light',
                 'Abyssal Cartographer', 'Ember Forge',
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


def test_menus_and_studios_are_indexed_from_the_page(palette):
    """UI audit 4.3: a tool added to the World Tools menu, the Compendium's
    list or a workspace's btn-open- button is found by its own caption with
    no registration; Essentials-hidden, hidden and disabled ones are not."""
    palette.evaluate('''() => {
      document.body.insertAdjacentHTML('beforeend', `
        <div id="app"></div>
        <details id="map-tools-menu"><div role="group" aria-labelledby="g-art">
          <p id="g-art">Artwork</p>
          <button id="btn-new-lab" class="world-task-action" aria-label="Disaster lab">Disaster lab</button>
          <button id="btn-deep-lab" class="world-task-action" data-depth="advanced">Deep lab</button>
          <button id="btn-off-lab" class="world-task-action" disabled>Off lab</button>
          <button id="btn-gone-lab" class="world-task-action hidden">Gone lab</button>
        </div></details>
        <nav id="codex-category-list"><div class="codex-nav-group" aria-labelledby="g-ref">
          <span id="g-ref">World reference</span>
          <a href="#" class="codex-nav-link" data-view="gazetteer">Gazetteer</a>
          <button id="btn-open-magic" class="codex-authoring-link" data-lore-structured="magic_system">Magic system</button>
          <button id="btn-open-pantheon" class="codex-authoring-link" data-lore-structured="pantheon">Pantheon</button>
          <button id="btn-open-factions" class="codex-authoring-link" data-lore-structured="faction_chart">Faction org chart</button>
          <button id="btn-open-dynasty" class="codex-authoring-link">Dynasty &amp; succession</button>
        </div></nav>
        <section id="tab-chronicle" class="tab-view">
          <button id="btn-open-multitrack-timeline">Multi-track timeline</button>
          <button id="campaign-war-open" aria-controls="campaign-war"><span>War animator</span></button>
        </section>`);
    }''')
    rows = palette.evaluate('''AtlasCommand.instance.catalogue()
      .map(row => [row.id, row.group, row.label, row.hint || ''])''')
    found = {row[2]: row for row in rows}
    assert found['Disaster lab'][:2] == ['menu:btn-new-lab', 'Map tool']
    assert found['Disaster lab'][3].endswith('Artwork')
    assert found['Gazetteer'][1] == 'Compendium'
    assert found['Dynasty & succession'][0] == 'compendium:btn-open-dynasty'
    assert found['Multi-track timeline'][:2] == ['open:btn-open-multitrack-timeline', 'Studio']
    assert found['War animator'][0] == 'open:campaign-war-open'
    assert 'Deep lab' in found
    assert 'Off lab' not in found and 'Gone lab' not in found
    # Essentials hides a specialist tool from the palette too.
    palette.evaluate("document.getElementById('app').dataset.surface = 'essentials'")
    labels = palette.evaluate('AtlasCommand.instance.catalogue().map(row => row.label)')
    assert 'Deep lab' not in labels and 'Disaster lab' in labels
    # The planet's rings, its second star and the central meridian are named.
    assert {'Rings', 'Second star', 'Central meridian', 'Centre on ocean', 'Magic system',
            'Pantheon', 'Faction org chart'} <= set(labels)


def test_the_shortcut_sheet_is_a_closable_grouped_dialog(palette):
    palette.keyboard.press('Escape')
    palette.locator('#rail-search').focus()
    palette.keyboard.press('?')
    sheet = palette.locator('.cmdk-cheat')
    sheet.wait_for(state='visible')
    assert sheet.get_attribute('aria-modal') == 'true'
    assert palette.locator('.cmdk-cheat-group').all_text_contents() == [
        'Most used', 'Anywhere', 'On the map', 'While sculpting', 'In the Library', 'In App settings']
    # The ten keys worth knowing lead; every other key is folded by area.
    assert sheet.locator('h3.cmdk-cheat-group + .cmdk-cheat-grid dt').count() == 10
    assert sheet.locator('details.cmdk-cheat-fold').count() == 5
    assert sheet.locator('details.cmdk-cheat-fold[open]').count() == 0
    on_map = sheet.locator('details.cmdk-cheat-fold[data-group="On the map"]')
    assert not on_map.locator('[data-rebind-tool="btn-map-measure"]').count(), 'listed once'
    close = palette.locator('.cmdk-cheat [data-panel-close]')
    assert close.get_attribute('aria-label') == 'Close keyboard shortcuts'
    assert palette.evaluate('document.activeElement.classList.contains("cmdk-cheat-close")')
    on_map.locator('summary').click()
    assert on_map.evaluate('el => el.open')
    assert on_map.locator('[data-rebind-tool="btn-map-grid"]').is_visible()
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


def _late_world_answers(palette):
    """App settings can be searched, and the world's search answers only
    when the test releases it, as a real one does ~150 ms later."""
    palette.keyboard.press('Escape')
    palette.evaluate("""() => {
      const host = document.createElement('div');
      host.id = 'app-settings-host';
      host.settingsSurface = {open: () => Promise.resolve()};
      document.body.appendChild(host);
      let release;
      window.__answered = new Promise(resolve => { release = resolve; });
      window.__release = release;
      const rows = Array.from({length: 30}, (_, i) => ({id: 'p' + i, group: 'places',
        title: 'Matapara ' + i, kind_label: 'Town', open: {type: 'gazetteer', id: 'p' + i}}));
      window.fetch = url => String(url).includes('/omni-search')
        ? window.__answered.then(() => ({ok: true, json: () => Promise.resolve({results: rows})}))
        : Promise.resolve({ok: false, json: () => Promise.resolve({})});
    }""")
    palette.locator('#rail-search').click()
    palette.locator('.cmdk-input').fill('Matapara')
    palette.locator('[data-cmd-id="settings:find"]').wait_for()


def test_late_world_answers_put_the_cursor_on_the_first_row_not_the_settings_offer(palette):
    """The settings offer was the only row while the world was searched, so
    the late answers kept the cursor on it, scrolled to the list's end."""
    _late_world_answers(palette)
    palette.evaluate('window.__release()')
    palette.locator('[data-cmd-id="find:p0"]').wait_for()
    cursor = palette.locator('.cmdk-row.is-cursor')
    assert cursor.get_attribute('data-cmd-index') == '0'
    assert cursor.get_attribute('data-cmd-id').startswith('find:')
    assert palette.evaluate("document.querySelector('.cmdk-list').scrollTop") == 0


def test_return_before_the_world_answers_opens_the_place_not_app_settings(palette):
    """Typing a town's name and Return opened App settings, "No setting
    matches", while a large world was still being searched."""
    _late_world_answers(palette)
    status = palette.locator('.cmdk-foot [role=status], .cmdk-foot-status, .cmdk-foot')
    assert 'Searching this world…' in status.first.inner_text()
    palette.evaluate("""() => {
      window.__ran = [];
      document.getElementById('app-settings-host').settingsSurface.open = () => {
        window.__ran.push('settings'); return Promise.resolve(); };
      globalThis.appActions = {openGazetteerEntry: id => { window.__ran.push(id); }};
    }""")
    palette.keyboard.press('Enter')
    assert palette.evaluate('window.__ran') == []
    palette.evaluate('window.__release()')
    palette.wait_for_function("window.__ran.length === 1")
    assert palette.evaluate('window.__ran') == ['p0']


def test_a_place_found_is_shown_on_the_map_with_its_name(palette):
    """Choosing a town in the search closed the search and did nothing: the
    map was asked by a name that had not been there for many versions."""
    palette.evaluate("""() => {
      window.__shown = [];
      window.fetch = url => String(url).includes('/omni-search')
        ? Promise.resolve({ok: true, json: () => Promise.resolve({results: [{id: 'cities:t4', group: 'places',
            title: 'Vessel', subtitle: 'Town', kind_label: 'Settlement', lat: -36.4, lon: 13.9, quality: 100,
            open: {type: 'gazetteer', id: 'cities:t4'}}]})})
        : Promise.resolve({ok: true, json: () => Promise.resolve({places: []})});
      globalThis.appActions = {focusWorldMapCoordinate: (...args) => { window.__shown.push(args); }};
    }""")
    palette.fill('.cmdk-input', 'vess')
    palette.locator('[data-cmd-id="find:cities:t4"]').click()
    palette.wait_for_function("window.__shown.length === 1")
    lat, lon, _layer, _inspect, marker = palette.evaluate('window.__shown[0]')
    assert (lat, lon) == (-36.4, 13.9)
    assert marker['label'] == 'Vessel'


def test_late_world_answers_keep_a_cursor_the_reader_moved(palette):
    _late_world_answers(palette)
    palette.keyboard.press('ArrowUp')
    chosen = palette.locator('.cmdk-row.is-cursor').get_attribute('data-cmd-id')
    palette.evaluate('window.__release()')
    palette.locator('[data-cmd-id="find:p0"]').wait_for()
    assert palette.locator('.cmdk-row.is-cursor').get_attribute('data-cmd-id') == chosen


def _ask_page(browser, width=1440):
    """The palette over a section bar, a map catalogue and an export menu."""
    page = open_palette(browser, width=width)
    page.keyboard.press('Escape')
    page.evaluate("""() => {
      const row = document.createElement('div');
      row.className = 'context-nav-row';
      row.style.cssText = 'display:block;width:100vw';
      row.innerHTML = '<div class="context-nav-slot" style="display:flex;justify-content:flex-end;width:100%"></div>';
      document.body.prepend(row);
      const control = document.createElement('label');
      control.innerHTML = '<span>Rainfall</span><input id="brief-rainfall">';
      document.getElementById('tab-explorer').appendChild(control);
      const exports = document.createElement('div');
      exports.id = 'export-dropdown-menu';
      exports.innerHTML = `
        <a href="#" id="btn-dl-atlas-pdf" class="export-item"><span class="export-item-text">
          <span class="export-item-title">Bound atlas</span></span><span class="export-badge">PDF</span></a>
        <a href="#" id="btn-dl-map-pack" class="export-item"><span class="export-item-text">
          <span class="export-item-title">Map pack, everything at once</span></span><span class="export-badge">ZIP</span></a>
        <div class="export-item export-chooser"><span class="export-item-text">
          <span class="export-item-title">Terrain surface</span></span><span class="export-badge">3D</span>
          <span class="export-chips"><a href="#" id="btn-dl-stl" class="export-chip">STL</a></span></div>
        <div class="export-item export-chooser" data-command-fold="projection"><span class="export-item-text">
          <span class="export-item-title">Current map in a projection</span></span><span class="export-badge">PNG</span>
          <span class="export-chips"><a href="#" id="btn-dl-robinson" class="export-chip">Robinson</a>
            <a href="#" id="btn-dl-mollweide" class="export-chip">Mollweide</a></span></div>
        <a href="#" id="btn-dl-treasure-map" class="export-item"><span class="export-item-text">
          <span class="export-item-title">Treasure map handout</span></span></a>`;
      document.body.appendChild(exports);
      state.mapCatalogGroups = [{id: 'climate', title: 'Climate & seasons'}];
      state.mapCatalog = [
        {id: 'precipitation', title: 'Annual rainfall', group: 'climate', available: true,
         line: 'How much rain and snow falls in a year',
         url: '/api/worlds/world/file/06_precipitation.png?rev=abc123'},
        {id: 'seasonal_precipitation', title: 'Seasonal rainfall', group: 'climate', available: true,
         url: '/api/worlds/world/dynamic-map?view=seasonal_precipitation&rev=def456'}];
    }""")
    page.add_style_tag(content=(ROOT / 'web' / 'map-discovery.css').read_text())
    page.add_script_tag(content=(ROOT / 'web' / 'map-catalog.js').read_text())
    page.evaluate('AtlasCommand.instance.dispose(); AtlasCommand.instance.init()')
    return page


def test_the_ask_bar_is_always_on_screen_and_opens_the_palette_under_itself(playwright_browser):
    page = _ask_page(playwright_browser)
    try:
        bar = page.locator('#ask-bar')
        assert bar.is_visible()
        assert bar.inner_text().startswith('Ask or do anything')
        assert bar.get_attribute('aria-haspopup') == 'dialog'
        # A letter typed on the bar starts the search with it.
        bar.focus()
        page.keyboard.press('r')
        page.locator('.cmdk:not([hidden]) .cmdk-input').wait_for(state='visible')
        assert page.input_value('.cmdk-input') == 'r'
        assert page.locator('.cmdk').evaluate("el => el.classList.contains('is-anchored')")
        box = page.locator('.cmdk-box').bounding_box()
        anchor = bar.bounding_box()
        assert box['y'] <= anchor['y'] + 1
        assert box['x'] + box['width'] <= anchor['x'] + anchor['width'] + 2
        page.keyboard.press('Escape')
        assert page.evaluate('document.activeElement.id') == 'ask-bar'
    finally:
        page.close()


def test_a_noun_finds_the_map_first_with_its_picture(playwright_browser):
    """ "rain" put the brief's Rainfall control above the Annual rainfall map."""
    page = _ask_page(playwright_browser)
    try:
        found = page.evaluate("AtlasCommand.instance.find('rain')")
        assert found[0] == {'id': 'view:precipitation', 'label': 'Annual rainfall', 'group': 'Map view'}
        ids = [row['id'] for row in found]
        assert ids.index('view:seasonal_precipitation') < ids.index('ctl:brief-rainfall')
        page.locator('#ask-bar').click()
        page.locator('.cmdk-input').fill('rain')
        row = page.locator('.cmdk-row').first
        assert row.get_attribute('data-cmd-id') == 'view:precipitation'
        assert 'has-thumb' in row.get_attribute('class')
        assert row.locator('.cmdk-thumb img').get_attribute('src') == (
            '/api/worlds/world/map-thumbnail?file=06_precipitation.png&rev=abc123')
        assert row.locator('.cmdk-purpose').inner_text() == 'How much rain and snow falls in a year'
        assert row.locator('.cmdk-hint').inner_text() == 'World · Map · Climate & seasons'
        dynamic = page.locator('[data-cmd-id="view:seasonal_precipitation"] .cmdk-thumb img')
        assert dynamic.get_attribute('src') == (
            '/api/worlds/world/map-thumbnail?view=seasonal_precipitation&rev=def456')
    finally:
        page.close()


def test_a_verb_finds_the_deed_and_export_finds_every_format(playwright_browser):
    page = _ask_page(playwright_browser)
    try:
        found = page.evaluate("AtlasCommand.instance.find('export pdf')")
        assert found[0]['id'] == 'export:btn-dl-atlas-pdf'
        assert found[0]['group'] == 'Export'
        labels = [row['label'] for row in page.evaluate("AtlasCommand.instance.find('export')")]
        assert 'Terrain surface: STL' in labels
        # The treasure map is an action already, listed once.
        assert labels.count('Treasure map handout') <= 1
        # The nine projections are one result; each still answers its own name.
        assert labels.count('Current map in another projection…') == 1
        assert not [label for label in labels if label.startswith('Current map in a projection:')]
        robinson = page.evaluate("AtlasCommand.instance.find('robinson')")
        assert 'export:btn-dl-robinson' in [row['id'] for row in robinson]
        assert page.evaluate("AtlasCommandFeatures.intent('rename the realm')") == 'verb'
        assert page.evaluate("AtlasCommandFeatures.intent('rivers')") == 'noun'
    finally:
        page.close()


def test_an_empty_palette_offers_the_tools_not_yet_tried(playwright_browser):
    page = _ask_page(playwright_browser)
    try:
        page.evaluate("""() => {
          window.__went = [];
          globalThis.untriedToolsDomain = {
            remaining: () => [
              {id: 'decision_maps', label: 'Decision maps', summary: 'Where to settle and farm'},
              {id: 'explain_climate', label: 'Explain climate', summary: 'Why a place is warm'},
              {id: 'weather', label: 'Weather year', summary: 'A year of weather'},
              {id: 'sculpt', label: 'Sculpt', summary: 'Shape the ground'}],
            open: id => window.__went.push(id),
          };
        }""")
        page.locator('#ask-bar').click()
        groups = page.locator('.cmdk-group').all_text_contents()
        assert groups[0] == 'Not tried yet'
        assert page.locator('.cmdk-section[data-group="Not tried yet"] .cmdk-row').count() == 3
        page.keyboard.press('Enter')
        assert page.evaluate('window.__went') == ['decision_maps']
    finally:
        page.close()


def test_the_top_bar_shows_the_workspace_focus_and_changes_it_in_one_choice(playwright_browser):
    """Changing the focus took App settings › Workspace & layout (UI
    follow-up 4.1). The bar beside the world chip says the focus and is one
    choice to change it; a focus set elsewhere is shown at once."""
    page = playwright_browser.new_page(viewport={'width': 1280, 'height': 800})
    try:
        page.set_content('''<!doctype html><html><body><div id="app">
          <div class="context-nav-row"><div class="context-nav-slot"></div></div>
        </div></body></html>''')
        page.evaluate('''() => {
          const values = new Map();
          Object.defineProperty(window, 'localStorage', {value:{
            getItem:k=>values.get(k)||null, setItem:(k,v)=>values.set(k,v), removeItem:k=>values.delete(k)}});
          let saved = {workspace: {focus: 'everything'}};
          window.atlasAppSettings = {get: () => saved, set: patch => {
            saved = {...saved, workspace: {...saved.workspace, ...patch.workspace}};
            window.dispatchEvent(new CustomEvent('atlas:preferences-changed', {detail: {preferences: saved}}));
          }};
          window.state = {activeWorldId: null, savedWorlds: []};
        }''')
        for name in ('styles.css', 'survey-sheet.css', 'map-discovery.css'):
            page.add_style_tag(content=(ROOT / 'web' / name).read_text())
        for name in ('shared-helpers.js', 'app-settings.js', 'workspace-focus.js', 'manuscript-design.js',
                     'command-features.js', 'command-actions.js', 'atlas-command.js',
                     'focus-switch.js'):
            page.add_script_tag(content=(ROOT / 'web' / name).read_text())
        # The app mounts it in the idle moment after the Library paints.
        page.locator('.context-nav-slot > .world-chip').wait_for(state='attached')
        page.evaluate('AtlasFocusSwitch.mount()')
        switch = page.locator('.context-nav-slot > .focus-switch')
        switch.wait_for(state='visible')
        order = page.evaluate("[...document.querySelector('.context-nav-slot').children].map(n => n.classList[0])")
        assert order.index('ask-bar') < order.index('focus-switch') < order.index('world-chip')
        select = page.locator('#focus-switch')
        assert select.get_attribute('aria-label') == 'Workspace focus'
        assert [o.strip() for o in select.locator('option').all_inner_texts()] == [
            'Focus · All', 'Novelist', 'Game master', 'Cartographer', 'Worldbuilder',
            'Novelist + Game master', 'Novelist + Cartographer', 'Novelist + Worldbuilder',
            'Game master + Cartographer', 'Game master + Worldbuilder', 'Cartographer + Worldbuilder']
        assert select.input_value() == 'everything'
        # As wide as the name it shows, and the name is whole.
        page.wait_for_function("document.getElementById('focus-switch').style.width !== ''")
        assert page.evaluate("(s => s.scrollWidth <= s.clientWidth + 1)(document.getElementById('focus-switch'))")
        select.select_option('gm')
        assert page.evaluate('AtlasWorkspaceFocus.instance.current()') == 'gm'
        assert page.evaluate('atlasAppSettings.get().workspace.focus') == 'gm'
        assert page.locator('#app').get_attribute('data-focus') == 'gm'
        page.evaluate("atlasAppSettings.set({workspace: {focus: 'novelist'}})")
        page.wait_for_function("document.getElementById('focus-switch').value === 'novelist'")
        assert 'Novelist' in switch.get_attribute('data-tip-name')
        # A narrow window keeps the focus in App settings and the palette.
        page.set_viewport_size({'width': 1100, 'height': 800})
        assert not switch.is_visible()
    finally:
        page.close()


def test_words_authors_use_find_the_tools_that_own_them(palette):
    palette.evaluate('''() => {
      document.body.insertAdjacentHTML('beforeend', `
        <section id="editor-toolbar">
          <button class="editor-tool-btn" data-tool="built-island"><span>Built island</span></button>
          <button class="editor-tool-btn" data-tool="stamp"><span>Stamp</span></button>
          <button class="editor-tool-btn" data-tool="region"><span>Describe a region</span></button>
        </section>
        <div id="app-settings-host"></div>`);
      document.getElementById('app-settings-host').settingsSurface = {
        open: section => { window.openedSettings = section; },
      };
      window.AtlasInterfaceLanguage = {
        t: key => key === 'Straight edges' ? 'Bords droits' : key,
      };
    }''')
    expected = {
        'straight edges': 'sculpt:built-island',
        'bords droits': 'sculpt:built-island',
        'cenote': 'sculpt:stamp',
        'white sand': 'sculpt:region',
        'black volcanic sand': 'sculpt:region',
        'maps of moons and planets': 'tool:btn-day-night',
        'remove generated settlements': 'act:world-realms',
        'check for updates': 'set:updates',
    }
    for words, command in expected.items():
        best = palette.evaluate('async query => (await AtlasCommand.instance.find(query))[0]?.id', words)
        assert best == command, words

    palette.locator('.cmdk-input').fill('check for updates')
    palette.keyboard.press('Enter')
    assert palette.evaluate('window.openedSettings') == 'updates'


def test_map_commands_follow_the_same_buttons_even_from_old_menu_ids(palette):
    """Simulate a slow World activation, not a build or an editor action."""
    out = palette.evaluate("""async () => {
      const palette = AtlasCommand.instance;
      const series = AtlasCommand.MAP_TOOLS.map(([id]) => id);
      const results = [];
      window.switchTab = async tab => {
        if (tab !== 'studio') throw Error(tab);
        if (!results.length) await new Promise(resolve => setTimeout(resolve, 140));
        for (const id of series) {
          if (document.getElementById(id)) continue;
          const button = document.createElement('button');
          button.id = id;
          button.addEventListener('click', () => results.push(id));
          document.body.append(button);
        }
      };
      for (const id of series) {
        await palette.run('menu:' + id);
        await palette.run('tool:' + id);
      }
      const lab = document.getElementById('btn-climate-lab');
      lab.disabled = true;
      await palette.run('menu:btn-climate-lab');
      const names = series.flatMap(id => [id, id]);
      return {results, names};
    }""")
    assert len(out['names']) >= 100
    assert out['results'] == out['names']


def test_the_help_sheet_and_the_manual_name_no_old_release():
    # "Tasks in CartoVox 1.0.2" stood in 1.3's Help: a release typed into a
    # heading is out of date from the next one on.
    import re
    root = Path(__file__).resolve().parents[1]
    page = (root / "web/index.html").read_text(encoding="utf-8")
    sheet = page[page.index('id="manual-modal"'):]
    sheet = sheet[:sheet.index('role="dialog"', 200)]
    manual = (root / "docs/reference/manual.md").read_text(encoding="utf-8")
    headings = re.findall(r"<(?:summary|h[1-6])\b.*?</(?:summary|h[1-6])>", sheet, re.S)
    headings += re.findall(r"^#+ .*$", manual, re.M)
    assert len(headings) > 5
    assert not [text for text in headings if re.search(r"CartoVox \d+\.\d+", text)]


def test_a_map_view_opens_on_the_region_map_that_is_open(playwright_browser):
    """Köppen chosen with a region's map open changed the World map behind it:
    nothing the author could see happened."""
    page = _ask_page(playwright_browser)
    try:
        asked = page.evaluate("""async () => {
          const asked = [];
          window.selectMapView = id => asked.push(['world', id]);
          window.AtlasContinentMaps = {instance: {isOpen: () => true, close() {},
            showMapView: (id, title) => { asked.push(['near', id, title]); return id === 'precipitation'; }}};
          for (const id of ['view:precipitation', 'view:seasonal_precipitation']) {
            AtlasCommand.instance.run(id);
            await new Promise(done => setTimeout(done, 150));
          }
          return asked;
        }""")
        assert [row[:2] for row in asked] == [
            ['near', 'precipitation'], ['near', 'seasonal_precipitation'], ['world', 'seasonal_precipitation']]
    finally:
        page.close()
