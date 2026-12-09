"""The shared gazetteer module: pure rendering and the Codex tab's view."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def _run(script):
    module = (WEB / "gazetteer.js").as_posix()
    source = textwrap.dedent(f"""
        const gazetteer = require({json.dumps(module)});
        const result = (async () => {{ {script} }})();
        Promise.resolve(result).then(value => process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


DOSSIER = """
    const dossier = {
      id: 'cities:C1', kind: 'cities', kind_label: 'Settlement', name: 'Zhargundbar',
      subtitle: 'Capital · Old Kingdom', pronunciation: { say: 'zhar-gund-BAR', gloss: 'home of the molten flow' },
      location: { lat: 20.1, lon: -77.6 },
      sections: [
        { id: 'place', title: 'The place', facts: [{ label: 'Where', value: '20.1°N', status: 'measured' }], paragraphs: [], items: [] },
        { id: 'story', title: 'Story material', facts: [], paragraphs: [], items: [{ kind: 'hook', title: 'The claim', text: 'Who?', status: 'suggestion' }] },
      ],
      seasons: [{ id: 'midwinter', label: 'Midwinter', local_label: 'high summer', temperature_c: 27, rain_mm: 196, daylight_hours: 15.4, wind_from: 'S', notes: ['dry'] }],
      senses: { sight: ['tall grass'] },
      neighbours: [{ id: 'cities:t1', name: 'Zharrond', tier: 'Town', distance_km: 212, bearing: 'SSW', route: null, travel: [{ mode: 'foot', label: 'on foot', days: 9.8 }] }],
      landmarks: [], related: [{ id: 'realms:C1', name: 'Old Kingdom', kind: 'realms', relation: 'held by' }],
      lexicon: [], figures: [{ path: 'city_plans/C1-z.png', label: 'Plan', kind: 'city plan' }, { path: '../evil.png', label: 'x', kind: 'x' }],
      pages: [{ title: 'Zhargundbar', path: 'codex/_generated/cities/Zhargundbar.md', label: 'City' }],
      caveats: ['One cell.'], statuses: { derived: 'Derived' }, brief_markdown: '## Zhargundbar',
    };
"""


def test_feature_queries_lead_incidental_names_but_keep_exact_names_and_filters():
    result = _run("""
      const entries = Array.from({length:20}, (_, i) => ({id:`cities:${i}`,
        name:`Fjord Town ${i}`, kind:'cities', group:'places', subtitle:'Town', search:'fjord town'}));
      entries.push(
        {id:'coasts:F1', name:'Aghlun Fjords', kind:'coasts', group:'waters',
          feature_kind:'fjord', subtitle:'Fjord · 2076 km', search:'aghlun fjords sea loch'},
        {id:'coasts:E1', name:'Quiet Firth', kind:'coasts', group:'waters', feature_kind:'estuary'},
        {id:'coasts:R1', name:'Blue Ring', kind:'coasts', group:'waters', feature_kind:'fringing_reef'},
        {id:'cities:C1', name:'Highport', kind:'cities', group:'places', subtitle:'Capital · West'},
        {id:'rivers:R1', name:'Silver Thread', kind:'rivers', group:'waters'});
      const index={entries}, find=(query,group='') => gazetteer.searchWorld(index,[],query,group).map(r=>r.title);
      const before=find(' FJORD ');
      entries.push({id:'cities:exact',name:'Fjord',kind:'cities',group:'places',search:'fjord'});
      return {before, exact:find('fjord'), plural:find('fjords'), synonym:find('sea loch'),
        estuary:find('estuaries'), reef:find('reef'), capital:find('capital'), river:find('rivers'),
        filtered:find('fjord','waters'), pages:gazetteer.searchWorld(index,[{title:'Fjord Notes',path:'notes.md'}],'fjord','pages'),
        partial:find('aghl'), none:find('<script>')};
    """)
    assert result['before'][0] == 'Aghlun Fjords' and len(result['before']) == 14
    assert result['exact'][:2] == ['Fjord', 'Aghlun Fjords']
    for key in ('plural', 'synonym', 'filtered', 'partial'):
        assert result[key] == ['Aghlun Fjords']
    assert result['estuary'] == ['Quiet Firth']
    assert result['reef'] == ['Blue Ring']
    assert result['capital'] == ['Highport'] and result['river'] == ['Silver Thread']
    assert [r['title'] for r in result['pages']] == ['Fjord Notes']
    assert result['none'] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_region_world_s_own_places_lead_its_host_planet_s():
    """[[Amroth in a region world's chapter offers the region's own town
    before the host planet's capital of a similar name."""
    result = _run("""
      const entries = [
        {id:'cities:C1', name:'Amrothevai', kind:'cities', group:'places', subtitle:'Capital'},
        {id:'divisions:D1', name:'Barony of Amrothen', kind:'divisions', group:'peoples'},
        {id:'regionplaces:rh9', name:'Amrothador', kind:'regionplaces', group:'places', rank:4},
        {id:'regionplaces:rt1', name:'Amrothoren', kind:'regionplaces', group:'places', rank:2},
      ];
      return gazetteer.searchWorld({entries}, [], 'amroth').map(r => r.title);
    """)
    assert result[:2] == ["Amrothoren", "Amrothador"]
    assert result.index("Amrothevai") == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_renderers_escape_everything_and_honour_their_options():
    result = _run(DOSSIER + """
        const esc = value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const closed = gazetteer.renderers({ escapeHtml: esc, figureSrc: path => gazetteer.figureUrl('w1', path) });
        const open = gazetteer.renderers({ escapeHtml: esc, figureSrc: () => null, canInsertFigure: true, openAll: true });
        dossier.name = 'Zhar <b>';
        dossier.sections[0].facts.push({label:'Potential goods',value:'Iron',status:'modelled'});
        const html = closed.dossierHtml(dossier);
        const all = open.dossierHtml(dossier);
        return {
          escaped: html.includes('Zhar &lt;b&gt;') === false && closed.headerHtml(dossier).includes('Zhar &lt;b&gt;'),
          modelled: html.includes('Modelled') && html.includes('Potential goods'),
          figure: html.includes('src="/api/worlds/w1/file/city_plans/C1-z.png"') && !html.includes('evil'),
          insertDisabled: html.includes('data-insert-figure="city_plans/C1-z.png" data-caption="Plan" disabled'),
          noFigureWhenUnmapped: !all.includes('<summary>Figures</summary>'),
          storyClosed: html.includes('<details class="ms-section" data-ms-section="story"><summary>Story material</summary>'),
          storyOpen: all.includes('<details class="ms-section" data-ms-section="story" open><summary>Story material</summary>'),
          local: html.includes('<small>high summer</small>'),
          chip: html.includes('data-gazetteer-id="realms:C1"'),
          results: closed.resultsHtml([{ title: 'A', label: 'City', gazetteerId: 'cities:C1', path: '' }], {}),
          empty: closed.resultsHtml([], { query: 'zz' }),
          groups: closed.groupsHtml('lands').includes('data-gazetteer-group="lands" class="active"'),
          url: gazetteer.figureUrl('w 1', '01_relief.png'),
          badUrl: gazetteer.figureUrl('w1', 'codex/x.md'),
        };
    """)
    assert result["escaped"] is True
    assert result["modelled"] is True
    assert result["figure"] is True and result["insertDisabled"] is True
    assert result["noFigureWhenUnmapped"] is True
    assert result["storyClosed"] is True and result["storyOpen"] is True
    assert result["local"] is True and result["chip"] is True
    assert 'data-gazetteer-id="cities:C1"' in result["results"]
    assert "Nothing in the world or the vault answers to “zz”." in result["empty"]
    assert result["groups"] is True
    assert result["url"] == "/api/worlds/w%201/file/01_relief.png" and result["badUrl"] is None


HARNESS = """
    const nodes = new Map();
    const listeners = [];
    function control(id) {
      if (!nodes.has(id)) {
        nodes.set(id, { id, innerHTML: '', textContent: '', value: '', dataset: {},
          addEventListener(type, handler) { listeners.push(['add', id, type]); this['on' + type] = handler; },
          removeEventListener(type) { listeners.push(['remove', id, type]); },
          contains() { return true; },
          querySelector() { return null; },
        });
      }
      return nodes.get(id);
    }
    const content = control('dossier-content');
    const doc = { getElementById: id => ([...nodes.values()].some(node => String(node.innerHTML).includes(`id="${id}"`)) ? control(id) : null) };
    const state = { activeWorldId: 'w1', activeCodexView: 'gazetteer', codexSearchQuery: '' };
    const calls = [];
    const switched = [];
    const focused = [];
    const copied = [];
    const handed = [];
    const announced = [];
    const rendered = [];
    const index = { world: 'Testland', entries: [
      { id: 'world:world', kind: 'world', group: 'world', name: 'Testland', subtitle: 'the planet', kind_label: 'World', page: null, search: 'testland', rank: 0 },
      { id: 'cities:C1', kind: 'cities', group: 'places', name: 'Zhargundbar', subtitle: 'Capital · Old Kingdom', kind_label: 'Settlement', page: 'codex/_generated/cities/Zhargundbar.md', search: 'zhargundbar capital', rank: 0 },
      { id: 'cities:t1', kind: 'cities', group: 'places', name: 'Zharrond', subtitle: 'Town', kind_label: 'Settlement', page: null, search: 'zharrond town', rank: 2 },
      { id: 'realms:C1', kind: 'realms', group: 'peoples', name: 'Old Kingdom', subtitle: 'Kingdom', kind_label: 'Realm', page: null, search: 'old kingdom', rank: 0 },
    ] };
    const fetch = async url => {
      calls.push(url);
      if (url.endsWith('/gazetteer')) return { ok: true, status: 200, json: async () => index };
      if (url.includes('/gazetteer/entry?id=cities%3AC1')) return { ok: true, status: 200, json: async () => dossier };
      if (url.includes('/gazetteer/entry')) return { ok: false, status: 404, json: async () => ({ error: 'No such thing' }) };
      if (url.includes('/file/')) return { ok: true, status: 200, text: async () => '# Zhargundbar' };
      return { ok: false, status: 500, json: async () => ({}) };
    };
    const controller = gazetteer.create({
      document: doc, state, elements: { dossierContent: content }, fetch,
      escapeHtml: value => String(value ?? '').replace(/</g, '&lt;'),
      selectView: view => switched.push(['view', view]),
      switchTab: tab => switched.push(['tab', tab]),
      focusMap: (lat, lon) => focused.push([lat, lon]),
      copyText: async text => { copied.push(text); },
      announce: (...args) => announced.push(args[1]),
      renderMarkdown: (target, markdown) => { rendered.push(markdown); target.textContent = 'rendered'; },
      openInManuscript: id => handed.push(id),
      writeLore: entry => handed.push(['lore', entry]),
    });
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_codex_view_searches_opens_navigates_and_hands_over_to_the_manuscript():
    result = _run(DOSSIER + HARNESS + """
        controller.init(); controller.init();
        controller.render();
        const beforeIndex = control('gazetteer-results').innerHTML.includes('Reading the world');
        await controller.loadIndex();
        controller.render();
        const start = content.innerHTML;
        // Typing into the view's own search box updates only the result list.
        control('gazetteer-search').value = 'zhar';
        content.oninput({ target: { id: 'gazetteer-search', value: 'zhar' } });
        const results = control('gazetteer-results').innerHTML;
        // Picking a result shows the dossier and its vault page, and hides the browse list.
        content.onclick({ target: { closest: selector => selector === '[data-gazetteer-id]' ? { dataset: { gazetteerId: 'cities:C1' } } : null } });
        await new Promise(resolve => setTimeout(resolve, 50));
        const article = content.innerHTML;
        const listWhileOpen = control('gazetteer-results').innerHTML;
        const pageBody = control('gazetteer-page-body').textContent;
        // Actions.
        content.onclick({ target: { closest: selector => selector === '[data-gazetteer-action]' ? { dataset: { gazetteerAction: 'map' } } : null } });
        content.onclick({ target: { closest: selector => selector === '[data-gazetteer-action]' ? { dataset: { gazetteerAction: 'manuscript' } } : null } });
        await controller.copyBrief();
        // A chip opens the next entry; an unknown one reports its error.
        content.onclick({ target: { closest: selector => selector === '[data-gazetteer-id]' ? { dataset: { gazetteerId: 'cities:t9' } } : null } });
        await new Promise(resolve => setTimeout(resolve, 50));
        const failed = content.innerHTML;
        // The Codex search box searches the gazetteer too.
        state.codexSearchQuery = 'old';
        controller.render();
        const sideRows = control('gazetteer-results').innerHTML;
        // show() switches to the Codex tab and view; resolveName reads the index.
        await controller.show('cities:C1');
        const resolved = [controller.resolveName('zhargundbar'), controller.resolveName('Nowhere')];
        // A different world empties the view.
        state.activeWorldId = 'w2';
        controller.render();
        controller.dispose();
        return { beforeIndex, start: { chips: (start.match(/data-gazetteer-id=/g) || []).length, lead: start.includes('Gazetteer · Testland') },
                 results, listWhileOpen, article: { name: article.includes('<h3>Zhargundbar</h3>'), kind: article.includes('>Settlement<'),
                   subtitle: article.includes('said zhar-gund-BAR, “home of the molten flow”'), sections: (article.match(/<details class="ms-section"[^>]* open>/g) || []).length,
                   write: article.includes('data-gazetteer-action="manuscript"'),
                   infobox: article.includes('<p class="gazetteer-infobox-heading">The place</p>') },
                 menu: (() => {
                   const at = article.indexOf('role="menu"');
                   const where = action => article.indexOf(`data-gazetteer-action="${action}"`);
                   return { button: article.includes('aria-haspopup="menu" aria-expanded="false" aria-controls="gazetteer-more-items"'),
                            primary: ['manuscript', 'map'].every(action => where(action) > 0 && where(action) < at),
                            folded: ['copy', 'print', 'back'].every(action => where(action) > at),
                            items: (article.match(/role="menuitem"/g) || []).length };
                 })(),
                 pageBody, rendered, focused, handed, copied, announced, failed: failed.includes('No such thing'),
                 sideRows, resolved, worldChanged: controller.view.worldId, listeners,
                 calls: calls.filter(url => url.includes('/gazetteer/entry') || url.includes('/file/')), switched };
    """)
    assert result["beforeIndex"] is True
    assert result["start"] == {"chips": 2, "lead": True}  # the world and its one capital
    assert 'data-gazetteer-id="cities:C1"' in result["results"] and 'cities:t1' in result["results"]
    assert "realms:C1" not in result["results"]
    assert result["listWhileOpen"] == ""
    # The first section, facts alone, stands in the infobox beside the text.
    assert result["article"] == {"name": True, "kind": True, "subtitle": True, "sections": 6, "write": True,
                                 "infobox": True}
    # Two actions stand as buttons; the rest fold into the More menu.
    # Pin this page too, the town's cuisine sheet as Markdown and PDF, and its ship or dungeon.
    assert result["menu"] == {"button": True, "primary": True, "folded": True, "items": 8}
    assert result["pageBody"] == "rendered" and result["rendered"] == ["# Zhargundbar", "# Zhargundbar"]  # open, then show
    assert result["focused"] == [[20.1, -77.6]] and result["handed"] == ["cities:C1"]
    assert result["copied"] == ["## Zhargundbar"] and "Brief copied" in result["announced"]
    assert result["failed"] is True
    assert 'data-gazetteer-id="realms:C1"' in result["sideRows"] and "cities:C1" not in result["sideRows"]
    assert result["resolved"] == ["cities:C1", None]
    assert result["switched"][-2:] == [["tab", "dossier"], ["view", "gazetteer"]]
    assert result["worldChanged"] == "w2"
    # Clicks and typing, then the hover cards' pointer, focus, scroll and Escape.
    kinds = ["click", "input", "mouseover", "mouseout", "focusin", "focusout", "scroll", "keydown"]
    assert result["listeners"] == ([["add", "dossier-content", kind] for kind in kinds]
                                   + [["remove", "dossier-content", kind] for kind in reversed(kinds)])
    assert result["calls"] == [
        "/api/worlds/w1/gazetteer/entry?id=cities%3AC1", "/api/worlds/w1/file/codex/_generated/cities/Zhargundbar.md",
        "/api/worlds/w1/gazetteer/entry?id=cities%3At9",
        "/api/worlds/w1/gazetteer/entry?id=cities%3AC1", "/api/worlds/w1/file/codex/_generated/cities/Zhargundbar.md",
    ]


def test_markup_loads_the_module_before_its_consumers_and_lists_the_view():
    assert ('<script src="gazetteer.js" defer type="application/x-cartovox-workspace" '
            'data-workspace-asset="world"></script>') in INDEX
    assert INDEX.index('src="gazetteer.js"') < INDEX.index('src="manuscript.js"')
    assert INDEX.index('src="gazetteer.js"') < INDEX.index('src="codex-browser.js"')
    assert 'class="codex-nav-link" data-view="gazetteer" data-i18n="Gazetteer">Gazetteer</a>' in INDEX


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_dossier_opened_out_of_sight_is_scrolled_to_and_one_in_sight_is_not():
    # Desktop report: clicking a name opened its dossier below a forty-row
    # result list, where the author could not see it.
    result = _run("""
        const at = targetTop => gazetteer.revealScrollTop({ scrollTop: 200, boxTop: 60, boxHeight: 900, targetTop });
        return {
          belowFold: at(1400), lowInView: at(700), upperThird: at(300), atTop: at(60),
          above: gazetteer.revealScrollTop({ scrollTop: 2000, boxTop: 60, boxHeight: 900, targetTop: -500 }),
          clamped: gazetteer.revealScrollTop({ scrollTop: 0, boxTop: 60, boxHeight: 900, targetTop: 40 }),
          noBox: gazetteer.scrollParent(null, null),
        };
    """)
    assert result["belowFold"] == 200 + 1400 - 60 - 12
    assert result["lowInView"] == 200 + 700 - 60 - 12
    assert result["upperThird"] is None and result["atTop"] is None
    assert result["above"] == 2000 - 500 - 60 - 12
    assert result["clamped"] == 0
    assert result["noBox"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_explicit_sticky_header_is_reserved_during_dossier_reveal():
    result = _run("""
        function reveal(explicit, reduced, focus) {
          const calls = [];
          const header = { style: {position: 'sticky'},
            getBoundingClientRect: () => ({top: 84, bottom: 130, height: 46}) };
          const box = { style: {overflowY: 'auto'}, scrollTop: 400, clientHeight: 270,
            scrollHeight: 1000, children: [header],
            getBoundingClientRect: () => ({top: 80}),
            scrollTo: options => calls.push(options) };
          const view = { getComputedStyle: element => element.style,
            matchMedia: () => ({matches: reduced}) };
          const target = {parentElement: box, ownerDocument: {defaultView: view},
            getBoundingClientRect: () => ({top: 240}),
            setAttribute: (name, value) => calls.push([name, value]),
            focus: options => calls.push(options)};
          gazetteer.revealNode(target, {focus, stickyHeader: explicit ? header : null});
          return calls;
        }
        return [reveal(false, false, true), reveal(true, false, true),
                reveal(true, true, false)];
    """)
    assert result == [
        [{"top": 548, "behavior": "smooth"}, ["tabindex", "-1"], {"preventScroll": True}],
        [{"top": 498, "behavior": "smooth"}, ["tabindex", "-1"], {"preventScroll": True}],
        [{"top": 498, "behavior": "auto"}],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_characters_other_name_resolves_after_every_real_name():
    result = _run("""
      const index = { entries: [
        { id: 'characters:ada', kind: 'characters', name: 'Ada Voss', aliases: ['The Pilot', 'Ada'] },
        { id: 'cities:C1', kind: 'cities', name: 'Ada' },
      ] };
      return ['the pilot', 'Ada', 'Nobody'].map(name => gazetteer.gazetteerIdFor(index, name));
    """)
    assert result == ["characters:ada", "cities:C1", None]


def test_a_long_dossier_lists_its_sections_and_a_short_one_does_not():
    result = _run(DOSSIER + """
        const draw = gazetteer.renderers({});
        const short = draw.dossierHtml(dossier);
        for (const id of ['climate', 'water', 'ground', 'market']) {
          dossier.sections.push({ id, title: `The ${id} & more`, facts: [{ label: 'x', value: 'y' }], paragraphs: [], items: [] });
        }
        const long = draw.dossierHtml(dossier);
        const ids = [...long.matchAll(/data-ms-jump="([^"]+)"/g)].map(m => m[1]);
        return { short: short.includes('ms-jump'), first: long.indexOf('ms-jump') < long.indexOf('ms-section'), ids,
                 escaped: long.includes('>The water &amp; more</button>') };
    """)
    assert result["short"] is False
    assert result["first"] is True
    assert result["ids"][:3] == ["place", "year", "senses"]
    assert "market" in result["ids"] and "roads" in result["ids"] and "connected" in result["ids"]
    assert result["escaped"] is True


def test_a_dossier_of_a_place_lore_can_apply_to_starts_a_page_about_it():
    result = _run(DOSSIER + HARNESS + """
        globalThis.AtlasLoreCatalog = { SCOPE_KINDS: new Set(['cities', 'realms']) };
        controller.init();
        await controller.loadIndex();
        await controller.show('cities:C1');
        const article = content.innerHTML;
        content.onclick({ target: { closest: selector => selector === '[data-gazetteer-action]' ? { dataset: { gazetteerAction: 'write-lore' } } : null } });
        globalThis.AtlasLoreCatalog = { SCOPE_KINDS: new Set(['realms']) };
        controller.render();
        return { offered: article.includes('data-gazetteer-action="write-lore"'), handed,
                 notForCities: !content.innerHTML.includes('data-gazetteer-action="write-lore"') };
    """)
    assert result["offered"] is True
    assert ["lore", {"id": "cities:C1", "name": "Zhargundbar"}] in result["handed"]
    assert result["notForCities"] is True


def test_a_realms_arms_stand_beside_its_name():
    result = _run(DOSSIER + """
        const draw = gazetteer.renderers({ figureSrc: path => gazetteer.figureUrl('w1', path) });
        const plain = draw.headerHtml(dossier);
        dossier.figures.push({ path: 'arms/realm_0.png', label: 'Arms of Old Kingdom', kind: 'arms' });
        const armed = draw.headerHtml(dossier);
        return { plain: plain.includes('ms-header-arms'), armed: armed.includes('<img class="ms-header-arms" src="/api/worlds/w1/file/arms/realm_0.png" alt="Arms of Old Kingdom">'),
                 named: armed.includes('<h3>Zhargundbar</h3>') };
    """)
    assert result == {"plain": False, "armed": True, "named": True}


@pytest.mark.parametrize("leave", ["search", "back", "group"])
def test_late_dossier_response_keeps_the_new_search_or_browse_page(leave):
    result = _run(DOSSIER + HARNESS + """
        controller.init();
        await controller.loadIndex();
        controller.render();
        // open() renders the loading state before awaiting even an already-resolved response.
        const opening = controller.open('cities:C1');
        const leave = """ + json.dumps(leave) + """;
        if (leave === 'search') {
          content.oninput({target: {id: 'gazetteer-search', value: 'kingdom'}});
        } else if (leave === 'group') {
          content.onclick({target: {closest: key => key === '[data-gazetteer-group]'
            ? {dataset: {gazetteerGroup: 'peoples'}} : null}});
        } else controller.back();
        await opening;
        return {entry: controller.view.entryId, loading: controller.view.loading,
                query: controller.view.query, group: controller.view.group,
                hasArticle: Boolean(controller.view.dossier), hasPage: Boolean(controller.view.page)};
    """)
    assert result == {"entry": None, "loading": False, "query": "kingdom" if leave == "search" else "",
                      "group": "peoples" if leave == "group" else "", "hasArticle": False, "hasPage": False}


def test_tongue_actions_explain_the_translation_and_character_page():
    html = _run("""
        return gazetteer.renderers({ canAddCharacter: true }).dossierHtml({
          kind: 'tongues', name: 'Vahlen', sections: [], person_names: [{ name: 'Lena' }],
          tongue_figures: [{ kind: 'script', tongue: 'vahlen' }]
        });
    """)
    assert 'data-tip="Show how this English line is said and written in this tongue."' in html
    assert 'data-tip="Create a character page for this name in the Compendium."' in html


def test_a_tongue_page_shows_its_script_and_tree_with_a_download():
    result = _run("""
        const draw = gazetteer.renderers({ tongueFigureSrc: (kind, tongue) => gazetteer.tongueFigureUrl('w 1', kind, tongue) });
        const html = draw.dossierHtml({ name: 'Vahlen', sections: [], tongue_figures: [
          { kind: 'script', tongue: 'tongue:low-varic', title: 'A script for Low Varic', note: 'Invented.', file: 'low-varic-script.svg' },
          { kind: 'tree', tongue: 'tongue:low-varic', title: 'The family of tongues', note: 'Kin.', file: 'family-of-tongues.svg' },
          { kind: 'map', tongue: 'tongue:low-varic', title: 'Not a figure' }] });
        const none = gazetteer.renderers({}).dossierHtml({ name: 'Vahlen', sections: [], tongue_figures: [{ kind: 'tree', tongue: 'x' }] });
        return { html, none };
    """)
    html = result["html"]
    assert '/api/worlds/w%201/tongues/figure?tongue=tongue%3Alow-varic&amp;kind=script&amp;lang=en' in html
    assert 'data-ms-section="tongue-script"><summary>A script for Low Varic' in html
    assert 'data-ms-section="tongue-tree" open>' in html and 'download="family-of-tongues.svg"' in html
    assert 'Not a figure' not in html and 'tongue-tree' not in result["none"]


INDEX_ROWS = """
    const index = { world: 'W', kinds: [
        { id: 'realms', label: 'Realm', group: 'peoples', group_label: 'Peoples', count: 4 },
        { id: 'world', label: 'World', group: 'world', group_label: 'World', count: 1 }],
      entries: [
        { id: 'realms:C3', kind: 'realms', name: 'The Ébon March' },
        { id: 'realms:C1', kind: 'realms', name: 'Askorik' },
        { id: 'realms:C2', kind: 'realms', name: 'Zharun' },
        { id: 'realms:C4', kind: 'realms', name: '9th Hold' },
        { id: 'world:world', kind: 'world', name: 'W' }] };
"""


def test_entries_sort_a_to_z_without_articles_or_accents():
    result = _run(INDEX_ROWS + """
        const letters = gazetteer.alphabetical(index.entries.filter(row => row.kind === 'realms'));
        return letters.map(([letter, rows]) => [letter, rows.map(row => row.name)]);
    """)
    assert result == [["#", ["9th Hold"]], ["A", ["Askorik"]], ["E", ["The Ébon March"]], ["Z", ["Zharun"]]]


def test_a_page_knows_its_neighbours_in_its_kind():
    result = _run(INDEX_ROWS + """
        const at = id => { const row = gazetteer.neighboursInKind(index, id);
          return row && [row.previous?.name || null, row.next?.name || null]; };
        return { first: at('realms:C4'), middle: at('realms:C3'), last: at('realms:C2'),
                 alone: at('world:world'), missing: at('realms:C9') };
    """)
    assert result == {"first": [None, "Askorik"], "middle": ["Askorik", "Zharun"],
                      "last": ["The Ébon March", None], "alone": None, "missing": None}


def test_the_infobox_carries_arms_locator_and_a_facts_only_first_section():
    result = _run(DOSSIER + """
        const draw = gazetteer.renderers({ figureSrc: path => gazetteer.figureUrl('w1', path) });
        dossier.figures = [{ path: 'arms/realm_0.svg', label: 'Arms of Old Kingdom', kind: 'arms' }];
        const html = draw.infoboxHtml(dossier, { mapSrc: gazetteer.worldMapUrl('w1') });
        const moved = gazetteer.infoboxSection(dossier)?.id;
        const prose = gazetteer.infoboxSection({ sections: [{ id: 'a', facts: [{}], paragraphs: ['Words.'] }] });
        return { html, moved, prose, point: gazetteer.locatorPoint(20.1, -77.6), wrapped: gazetteer.locatorPoint(-90, 180) };
    """)
    html = result["html"]
    assert 'class="gazetteer-infobox"' in html and 'arms/realm_0.svg' in html
    assert '01_relief.png?projection=equirectangular&amp;caption=0' in html
    assert '--x:28.44%;--y:38.83%' in html and '20.1°N 77.6°W' in html
    assert '<p class="gazetteer-infobox-heading">The place</p>' in html and '<dt>Where</dt>' in html
    assert result["moved"] == "place" and result["prose"] is None
    assert result["point"] == {"x": 28.44, "y": 38.83} and result["wrapped"] == {"x": 0, "y": 100}


def test_home_map_pins_and_realm_edges_share_the_projected_relief():
    result = _run("""
        return { point: gazetteer.homeMapPoint(180, 65),
                 ring: gazetteer.homeRingPath([[168, 25], [180, 25], [180, 65], [168, 65]]),
                 src: gazetteer.worldMapUrl('w1', 'equal-earth') };
    """)
    assert 75 < result["point"]["x"] < 100 and 0 < result["point"]["y"] < 25
    points = [tuple(map(float, pair.split(","))) for pair in result["ring"][1:-1].split("L")]
    assert len(points) > 10 and min(x for x, _ in points) > 50
    assert any(abs(x - result["point"]["x"]) < .001 and abs(y - result["point"]["y"]) < .001
               for x, y in points)
    assert "projection=equal-earth" in result["src"]


def test_crumbs_pager_kinds_and_a_to_z_render_their_links():
    result = _run(INDEX_ROWS + """
        const draw = gazetteer.renderers({});
        return {
          crumbs: draw.crumbsHtml({ name: 'Askorik' }, index.kinds[0]),
          pager: draw.pagerHtml(gazetteer.neighboursInKind(index, 'realms:C3'), 'Realm'),
          none: draw.pagerHtml(null),
          kinds: draw.kindsHtml(index.kinds),
          az: draw.alphabetHtml(index.kinds[0], index.entries.filter(row => row.kind === 'realms')),
          history: draw.historyHtml([{ id: 'realms:C1', name: 'Askorik', kind_label: 'Realm' }]),
        };
    """)
    assert 'data-gazetteer-group="peoples">Peoples' in result["crumbs"]
    assert 'data-gazetteer-kind="realms">Realm' in result["crumbs"]
    assert '<span class="gazetteer-crumb-here" aria-current="page">Askorik</span>' in result["crumbs"]
    assert 'data-gazetteer-open="realms:C1"' in result["pager"] and 'data-gazetteer-open="realms:C2"' in result["pager"]
    assert result["none"] == ""
    assert 'data-gazetteer-kind="realms">Realm<small>4</small>' in result["kinds"]
    assert 'data-gazetteer-kind="world"' not in result["kinds"]
    assert result["az"].count('data-gazetteer-letter=') == 4 and 'Realm, A to Z' in result["az"]
    assert 'data-gazetteer-az-filter' in result["az"]
    assert '<details class="gazetteer-az-letter"' in result["az"]
    assert 'data-gazetteer-id="realms:C1"' in result["history"]


def test_realm_flags_and_arms_are_the_only_decorations_a_page_may_load():
    result = _run("""
        return {
          flag: gazetteer.figureUrl('w1', 'flags/realm_0.svg'),
          arms: gazetteer.figureUrl('w1', 'arms/realm_0.svg'),
          elsewhere: gazetteer.figureUrl('w1', 'flags/../secret.svg'),
          import: gazetteer.figureUrl('w1', 'flags/imported/realm_0.svg'),
        };
    """)
    assert result["flag"] == "/api/worlds/w1/file/flags/realm_0.svg"
    assert result["arms"] == "/api/worlds/w1/file/arms/realm_0.svg"
    assert result["elsewhere"] is None and result["import"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_dossier_arms_fact_uses_the_readers_blazon():
    result = _run(DOSSIER + """
        require('./web/interface-language.js');
        globalThis.__atlasInterfaceLanguage = {language: () => 'pl', t: key => key};
        dossier.sections[0].facts.unshift({ label:'Arms', value:'Azure.', blazons:{pl:'W polu błękitnym.'} });
        return gazetteer.renderers({}).infoboxHtml(dossier);
    """)
    assert "W polu błękitnym." in result and "Azure." not in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cross_ring_token_door_uses_the_entrys_ring_and_local_key():
    result = _run(DOSSIER + HARNESS + """
        Object.assign(dossier, {id:'ring:outer:characters:writer-7', kind:'characters',
                                ring_id:'outer', name:'Twins', pages:[]});
        state.activeWorldData = {ring_system:{active_ring_id:'inner'}};
        const opened = [];
        let allowSwitch = false;
        global.AtlasFlatWorldMap = {instance: {switchRing: async id => {
          if (allowSwitch) state.activeWorldData.ring_system.active_ring_id = id;
          return allowSwitch;
        }}};
        global.AtlasTokenComposer = {open: ({subjectKey, subjectName}) =>
          opened.push([state.activeWorldData.ring_system.active_ring_id, subjectKey, subjectName])};
        controller.init();
        await controller.show('cities:C1');
        const available = content.innerHTML.includes('data-gazetteer-action="token-composer"');
        const action = {dataset:{gazetteerAction:'token-composer'}};
        function click() {
          content.onclick({target:{closest: sel => sel === '[data-gazetteer-action]' ? action : null}});
        }
        click(); await new Promise(r => setImmediate(r));
        const afterFailure = opened.length;
        allowSwitch = true;
        click(); await new Promise(r => setImmediate(r));
        return {available, afterFailure, opened};
    """)
    assert result == {"available": True, "afterFailure": 0, "opened": [["outer", "writer-7", "Twins"]]}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_body_dossier_reads_its_own_source_map_and_figures():
    result = _run(DOSSIER + HARNESS + """
        dossier.ring_id = 'planet';
        await controller.open('cities:C1');
        return {files:calls.filter(url => url.includes('/file/')), html:content.innerHTML};
    """)
    assert result["files"] == ["/api/worlds/w1/file/codex/_generated/cities/Zhargundbar.md?ring=planet"]
    assert "/file/city_plans/C1-z.png?ring=planet" in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_author_world_links_prefer_the_named_body_when_two_entries_match():
    result = _run("""
        const entries = ['planet','ring-1'].map(ring => ({
          id:'ring:'+ring+':cities:C1', ring_id:ring, name:'Westhaven', kind:'cities',
          page:'codex/_generated/cities/Westhaven.md'
        }));
        const index = {entries};
        return [gazetteer.gazetteerIdFor(index,'Westhaven','ring-1'),
                gazetteer.gazetteerIdFor(index,'Westhaven','planet'),
                gazetteer.gazetteerIdFor(index,'Westhaven')];
    """)
    assert result == ['ring:ring-1:cities:C1', 'ring:planet:cities:C1', 'ring:planet:cities:C1']
