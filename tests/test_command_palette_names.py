"""Every tool the app names is found first by that name (hands-on U01).

"tabletop" found unrelated map layers and "settlement maker" found layer
toggles: the palette searched captions, not the names of the tools. These
tests read the registries the palette is built from -- the section tabs, the
map tools, the Sculptor's buttons, the Make guides and the studio pages -- out
of the real web/index.html, so a tool added to any of them is held to the
same promise without this file changing.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'


@pytest.fixture(scope='module')
def app_page(playwright_browser):
    """The real page's markup, without its own scripts, and the palette."""
    markup = (WEB / 'index.html').read_text(encoding='utf-8')
    markup = re.sub(r'<script\b[^>]*>.*?</script>', '', markup, flags=re.S | re.I)
    page = playwright_browser.new_page(viewport={'width': 1280, 'height': 800})
    page.set_content(markup)
    page.evaluate('''() => {
      const values = new Map();
      Object.defineProperty(window, 'localStorage', {value: {
        getItem: key => values.get(key) || null, setItem: (key, value) => values.set(key, value)}});
      window.state = {activeWorldId: 'world', savedWorlds: [], mapCatalog: []};
    }''')
    for name in ('shared-helpers.js', 'manuscript-design.js', 'make-guides.js',
                 'command-features.js', 'command-actions.js', 'atlas-command.js'):
        page.add_script_tag(content=(WEB / name).read_text(encoding='utf-8'))
    try:
        yield page
    finally:
        page.close()


def _registry(page):
    """(command id, the name its own registry gives it) for every tool."""
    return page.evaluate('''() => {
      const rows = [];
      for (const button of document.querySelectorAll('.tab-btn[data-tab]')) {
        if (button.dataset.tab === 'archive') continue;
        // The Scene Studio tab is listed once, as the studio.
        const key = button.dataset.tab === 'scenes' ? 'page:scenes' : 'go:' + button.dataset.tab;
        rows.push([key, button.textContent.trim() || button.getAttribute('aria-label')]);
      }
      for (const [id, label] of AtlasCommand.MAP_TOOLS) rows.push(['tool:' + id, label]);
      for (const button of document.querySelectorAll('#editor-toolbar .editor-tool-btn[data-tool]')) {
        rows.push(['sculpt:' + button.dataset.tool, button.querySelector('span').textContent.trim()]);
      }
      for (const guide of AtlasMakeGuides.GUIDES) rows.push(['guide:' + guide.id, guide.title]);
      for (const page of AtlasCommandFeatures.PAGES) rows.push(['page:' + page.id, page.name]);
      return rows;
    }''')


def _first(page, query):
    return page.evaluate('query => AtlasCommand.instance.find(query).then(rows => rows[0] || null)', query)


def test_every_tool_is_found_first_by_its_own_name(app_page):
    registry = _registry(app_page)
    # The registries really were read: tabs, map tools, Sculptor, guides, studios.
    kinds = {key.split(':')[0] for key, _ in registry}
    assert kinds == {'go', 'tool', 'sculpt', 'guide', 'page'}
    assert len(registry) > 60
    names = {}
    for key, name in registry:
        names.setdefault(name.lower(), []).append(key)
    missed = []
    for key, name in registry:
        first = _first(app_page, name)
        # Two registries may give two tools one name; either is a right answer.
        if not first or first['id'] not in names[name.lower()]:
            missed.append(f'{name!r} -> {first and first["id"]} (wanted {key})')
    assert not missed, '\n'.join(missed)


@pytest.mark.parametrize('query, wanted', [
    ('tabletop', 'page:tabletop'),
    ('VTT', 'page:tabletop'),
    ('battle map', 'page:scenes'),
    ('settlement maker', 'page:settlement'),
    ('town generator', 'page:settlement'),
    ('maker settlement', 'page:settlement'),
    ('scene studio', 'page:scenes'),
    ('manuscript', 'go:manuscript'),
    ('campaign', 'go:campaign'),
    ('Coast Lab', 'tool:btn-coast-lab'),
    ('Cataclysm Lab', 'tool:btn-cataclysm-lab'),
    ('tsunami', 'tool:btn-cataclysm-lab'),
    ('Day & night', 'tool:btn-day-night'),
    ('day and night', 'tool:btn-day-night'),
    ('Built island', 'sculpt:built-island'),
    ('Wall', 'sculpt:wall'),
    ('find places', 'tool:btn-place-finder'),
    # The Sculptor's brush is Wear; Weather is the weather year alone.
    ('Wear', 'sculpt:weather'),
    ('weathering', 'sculpt:weather'),
    ('Weather', 'tool:btn-weather-year'),
    # Delta V16's tools inside a section are found by their own names.
    ('Treasure map handout', 'act:treasure-map'),
    ('Game engine pack', 'act:engine-pack'),
    ('unity', 'act:engine-pack'),
    ('Roll the road', 'go:travel'),
    ('Stops on the way', 'go:travel'),
    ('Lifelines', 'go:chronicle'),
    ('Threads', 'go:manuscript'),
    ('Research shelf', 'go:manuscript'),
    ('Start from a template', 'go:dossier'),
    ('Add several', 'go:dossier'),
    ('Decorate the seas', 'tool:btn-open-render'),
    ('Wrecks', 'tool:btn-lore-overlay'),
    ('Hoards', 'tool:btn-lore-overlay'),
    ('Room key', 'page:scenes'),
    ('Animated battle map', 'page:scenes'),
    ('Age my world', 'act:age-world'),
    ('Track a landmass', 'act:follow-continent'),
    ('Export playback', 'act:deep-time-video'),
    ('Story keywords', 'act:brief-vocabulary'),
    ('Usage reports', 'set:data'),
    ('Area preview', 'tool:btn-region-lens'),
    ('Zoom to a spot', 'tool:btn-region-lens'),
    ('Sea chart poster', 'export:btn-dl-sea-chart'),
    ('Hex size', 'view:hex-width'),
    ('Map names', 'view:map-name-style'),
    ('Add more moons', 'act:sky-moons'),
    ('Doughnut planet workshop', 'act:workshop-torus'),
    ('Ringworld workshop', 'act:workshop-ringworld'),
    ('Flat world workshop', 'act:workshop-flat'),
    ('A disc world', 'act:workshop-disc'),
    ('Sky setup moons', 'act:sky-moons'),
    ('playback export', 'act:deep-time-video'),
    ('doughnut workshop', 'act:workshop-torus'),
    ('map lettering', 'view:map-name-style'),
    # A newcomer says what they want to do, not what the tool is called.
    ('add a pin', 'sculpt:pin'),
    ('add a town', 'sculpt:settlement'),
    ('raise mountains', 'sculpt:mountains'),
    ('add a note', 'go:dossier'),
    ('write a chapter', 'go:manuscript'),
    ('start a new chapter', 'go:manuscript'),
    ('rename a kingdom', 'tool:btn-nations'),
    ('undo', 'act:undo-canon'),
    ('undo rename', 'act:undo-canon'),
])
def test_natural_names_lead_to_their_tool(app_page, query, wanted):
    assert _first(app_page, query)['id'] == wanted


def test_a_long_word_is_not_found_scattered_through_a_caption(app_page):
    # "tabletop" once matched "Harmonize editable vector artwork in every
    # comparison", letter by letter; a direct name now finds only real words.
    rows = app_page.evaluate("AtlasCommand.instance.find('tabletop')")
    assert not any('Harmonize' in row['label'] for row in rows)


def test_a_found_tool_says_where_it_opens_and_what_it_is_for(app_page):
    app_page.evaluate('AtlasCommand.instance.open()')
    app_page.locator('.cmdk-input').fill('settlement maker')
    row = app_page.locator('.cmdk-row').first
    assert row.locator('.cmdk-label').inner_text().startswith('City builder')
    assert 'on its own ground' in row.locator('.cmdk-purpose').inner_text()
    assert row.locator('.cmdk-hint').inner_text() == 'World · Scene Studio'
    app_page.keyboard.press('Escape')


def test_every_button_a_command_presses_is_somewhere_in_the_app():
    """'Open the setup guide' went on pressing a button Create had lost."""
    pages = ''.join(path.read_text(encoding='utf-8') for path in WEB.glob('*.html'))
    scripts = ''.join(path.read_text(encoding='utf-8') for path in WEB.glob('*.js'))
    pressed = set(re.findall(r"\bclick\('([\w-]+)'\)", (WEB / 'command-actions.js').read_text(encoding='utf-8')))
    assert len(pressed) > 5
    lost = [name for name in sorted(pressed) if f'id="{name}"' not in pages
            and not re.search(rf"""\bid\s*[=:]\s*\\?['"]{name}\b""", scripts)]
    assert lost == []
