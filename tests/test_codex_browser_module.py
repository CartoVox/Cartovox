"""Behavior and security contracts for the extracted Codex browser."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "codex-browser.js").as_posix()
    source = textwrap.dedent(f"""
        const codex = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_codex_lifecycle_owns_each_navigation_and_surface_listener_once():
    result = _run("""
      const changes = [];
      const control = id => ({
        id, dataset:{view:id}, classList:{toggle(){}},
        addEventListener(type, handler) {
          changes.push(['add', id, type]); this.handler = handler;
        },
        removeEventListener(type, handler) {
          changes.push(['remove', id, type, handler === this.handler]);
        },
      });
      const nav = [control('overview'), control('lands')];
      const search = control('search'), content = control('content');
      const exportButton = control('export');
      const controller = codex.create({
        document:{querySelectorAll(){return nav;}}, state:{},
        elements:{codexSearchInput:search, dossierContent:content,
          btnExportObsidianZip:exportButton},
      });
      const first = controller.init(), second = controller.init();
      const added = changes.slice();
      controller.dispose(); controller.dispose();
      return {same:first === controller && second === controller,
        lifecycle:['init','render','dispose'].every(
          name => typeof controller[name] === 'function'),
        added, removed:changes.slice(added.length)};
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    assert result["added"] == [
        ["add", "overview", "click"],
        ["add", "lands", "click"],
        ["add", "search", "input"],
        ["add", "content", "click"],
        ["add", "export", "click"],
    ]
    assert result["removed"] == [
        ["remove", row[1], row[2], True]
        for row in reversed(result["added"])
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lands_render_precedes_lore_availability_and_pages_are_injected():
    result = _run("""
      const calls = [], target = {
        replaceChildren(){calls.push('clear');},
        set textContent(value){calls.push(['text', value]);},
      };
      const state = {activeCodexView:'lands', activeWorldData:null,
        codexSearchQuery:''};
      const controller = codex.create({document:{}, state,
        elements:{dossierContent:target}, renderLands(){calls.push('lands');},
        renderers:{overview(){calls.push('overview'); return '# Overview';}}});
      controller.render();
      state.activeCodexView = 'overview';
      state.activeWorldData = {lore:{world_name:'Test'}};
      controller.render();
      return calls;
    """)
    assert result == [
        "lands", "overview", "clear", ["text", "# Overview"],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_wiki_targets_are_escaped_out_of_band_and_search_keeps_context():
    result = _run("""
      const controller = codex.create({document:{},
        escapeHtml:value => String(value).replaceAll('<', '&lt;')});
      const targets = [];
      return {
        markdown:controller.parseWikiLinks('See [[<Realm>]]', targets),
        targets,
        snippets:controller.searchSnippets(
          '# North\\nquiet\\nneedle here\\nafter\\n# South\\nother', 'needle'),
      };
    """)
    assert result == {
        "markdown": 'See <a href="#atlas-wikilink-0">&lt;Realm></a>',
        "targets": ["<Realm>"],
        "snippets": "# North\nquiet\nneedle here\nafter\n# South",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_only_out_of_band_codex_actions_become_live_buttons():
    result = _run("""
      const makeLink = (href, className = '') => {
        const attrs = {href, class:className};
        return {
          attrs, childNodes:[{text:'Choose'}], replacement:null,
          getAttribute(name){return this.attrs[name] || '';},
          removeAttribute(name){delete this.attrs[name];},
          replaceWith(node){this.replacement = node;},
        };
      };
      const makeFragment = links => ({querySelectorAll(){return links;}});
      const document = {createElement(tag) {
        return {tag, attrs:{}, children:[], type:'', className:'',
          setAttribute(name, value){this.attrs[name] = value;},
          append(...children){this.children.push(...children);}};
      }};
      const controller = codex.create({document});
      const trusted = makeLink('#atlas-action-0', 'btn btn-sm');
      const imported = makeLink('#atlas-action-0');
      controller.restoreActions(makeFragment([trusted]), [{
        uiAction:'lock-name', entityId:'realm "7',
        nameSuggestion:'<Copper Crown>',
      }]);
      controller.restoreActions(makeFragment([imported]), []);
      return {
        trusted:{tag:trusted.replacement.tag, type:trusted.replacement.type,
          className:trusted.replacement.className,
          attrs:trusted.replacement.attrs,
          children:trusted.replacement.children},
        imported:{attrs:imported.attrs, replaced:Boolean(imported.replacement)},
      };
    """)
    assert result == {
        "trusted": {
            "tag": "button", "type": "button", "className": "btn btn-sm",
            "attrs": {
                "data-ui-action": "lock-name",
                "data-tip": "Keep this name for the feature and protect it from automatic changes.",
                "data-entity-id": 'realm "7',
                "data-name-suggestion": "<Copper Crown>",
            },
            "children": [{"text": "Choose"}],
        },
        "imported": {"attrs": {"class": ""}, "replaced": False},
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_markdown_link_allowlist_rejects_active_and_control_obfuscated_urls():
    result = _run("""
      return {
        https:codex.isSafeMarkdownHref('https://example.test'),
        anchor:codex.isSafeMarkdownHref('#atlas-view-realms'),
        javascript:codex.isSafeMarkdownHref('javascript:alert(1)'),
        data:codex.isSafeMarkdownHref('data:text/html,unsafe'),
        control:codex.isSafeMarkdownHref('java\\tscript:alert(1)'),
      };
    """)
    assert result == {
        "https": True, "anchor": True, "javascript": False,
        "data": False, "control": False,
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('compendium-content', 'codexBrowserDomain', [
        ('setupCodexBrowser', 'init', []),
        ('renderActiveCodexView', 'render', []),
        ('openCodexArticle', 'openArticle', ['sample-title']),
        ('openCodexView', 'openView', ['sample-view']),
    ])


def test_codex_module_owns_the_inert_sanitizer_export_and_view_routing():
    source = (WEB / "codex-browser.js").read_text(encoding="utf-8")
    assert "new DOMParserClass().parseFromString" in source
    assert "node.namespaceURI" in source
    assert "MARKDOWN_DROP_CONTENT_TAGS" in source
    assert "markdownParser.parse" in source
    assert "/codex/zip" in source
    assert "/export/${target.toLowerCase()}" in source
    assert "/writing/import" in source
    assert "switchTab('dossier')" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_writing_transfers_export_and_import_through_owned_controls():
    result = _run("""
      const control = value => ({value, handlers:{}, disabled:false,
        classList:{toggle(){}}, addEventListener(type, handler){this.handlers[type]=handler;},
        removeEventListener(){}, click(){this.clicked=true;}});
      const scrivener = control(), ellipsus = control(), choose = control();
      const source = control('ellipsus'), fileInput = control();
      const status = control(); status.textContent = '';
      class Reader { readAsDataURL(){this.result='data:text/plain;base64,IyBEcmFmdA=='; this.onload();} }
      const opened = [], requests = [], announcements = [];
      const controller = codex.create({document:{querySelectorAll(){return[];}},
        state:{activeWorldId:'world_1'}, FileReader:Reader,
        elements:{btnExportScrivener:scrivener, btnExportEllipsus:ellipsus,
          btnImportWriting:choose, writingImportSource:source,
          writingImportFile:fileInput, writingImportStatus:status},
        openExternal:url => opened.push(url),
        announce:(...args) => announcements.push(args),
        fetch:async (url, options) => {requests.push([url, JSON.parse(options.body)]);
          return {ok:true, json:async()=>({imported:{codex_page:'codex/Author imports/Draft.md'}})};}});
      controller.init();
      scrivener.handlers.click(); ellipsus.handlers.click(); choose.handlers.click();
      return fileInput.handlers.change({target:{files:[{name:'Draft.md'}]}}).then(() => ({
        opened, chose:fileInput.clicked, requests, status:status.textContent,
        announced:announcements.at(-1)?.[1],
      }));
    """)
    assert result["opened"] == [
        "/api/worlds/world_1/export/scrivener",
        "/api/worlds/world_1/export/ellipsus",
    ]
    assert result["chose"] is True
    assert result["requests"][0][0] == "/api/worlds/world_1/writing/import"
    assert result["requests"][0][1]["source"] == "ellipsus"
    assert result["status"].startswith("Imported as codex/Author imports/")
    assert result["announced"] == "Writing imported"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_gazetteer_view_and_names_without_a_lore_page_route_to_the_gazetteer():
    result = _run("""
      const events = [];
      const content = { innerHTML: '', textContent: '', replaceChildren() {}, addEventListener() {}, contains() { return true; } };
      const search = { value: '', addEventListener() {} };
      const state = { activeCodexView: 'overview', activeWorldData: { lore: {
        realms: [{ name: 'Old Kingdom', capital: 'Zhargundbar' }],
        cultures: [{ name: 'The Zhari', primary_hearth: 'Zhargundbar' }],
        places_of_power: [{ name: 'Phlagulhu' }],
      } } };
      const known = { zhargundbar: 'cities:C1', 'the long water': 'rivers:R1' };
      const controller = codex.create({
        document: { querySelectorAll() { return []; } }, state,
        elements: { dossierContent: content, codexSearchInput: search },
        renderers: { overview: () => '# Overview' },
        renderGazetteer: () => events.push(['render-gazetteer']),
        primeGazetteer: () => events.push(['prime']),
        resolveGazetteer: title => known[String(title).toLowerCase()] || null,
        openGazetteer: id => events.push(['open', id]),
        openGazetteerName: title => events.push(['open-name', title]),
      });
      controller.openArticle('Old Kingdom');
      const realmView = state.activeCodexView;
      controller.openArticle('Zhargundbar');
      controller.openArticle('The Long Water');
      controller.openArticle('Phlagulhu');
      const powerView = state.activeCodexView;
      controller.openArticle('Nowhere Named');
      state.activeCodexView = 'gazetteer';
      controller.render();
      return { realmView, powerView, events, searched: state.codexSearchQuery, content: content.innerHTML };
    """)
    assert result["realmView"] == "overview" and result["powerView"] == "places_of_power"
    assert result["events"] == [
        ["open-name", "Old Kingdom"], ["open", "cities:C1"], ["open", "rivers:R1"],
        ["prime"], ["prime"], ["prime"], ["render-gazetteer"],
    ]
    assert result["searched"] == "nowhere named"
    assert result["content"] == ""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_retired_realms_view_opens_the_gazetteers_realm_shelf():
    result = _run("""
      const events = [];
      const state = { activeCodexView: 'overview', activeWorldData: { lore: { realms: [] } } };
      const controller = codex.create({
        document: { querySelectorAll() { return []; } }, state,
        elements: { dossierContent: { replaceChildren() {}, addEventListener() {}, contains() { return true; } } },
        switchTab: tab => events.push(['tab', tab]),
        browseGazetteerKind: kind => events.push(['browse', kind]),
      });
      controller.openView('realms');
      return { view: state.activeCodexView, events };
    """)
    assert result == {"view": "gazetteer", "events": [["tab", "dossier"], ["browse", "realms"]]}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_link_to_an_imported_pages_other_name_opens_that_page():
    result = _run("""
      const events = [], requests = [];
      const content = { innerHTML: '', replaceChildren() {}, addEventListener() {}, contains() { return true; } };
      const state = { activeWorldId: 'w1', activeCodexView: 'overview', activeWorldData: { lore: { realms: [] } } };
      const aliases = {
        'the ford': { name: 'the Ford', title: 'Ashford', batch: 'lore-a', page: '1', entity: null },
        'ashford': { name: 'Ashford', title: 'Ashford', batch: 'lore-a', page: '1', entity: null },
        'the reach': { name: 'The Reach', title: 'Westreach', batch: 'lore-b', page: '2', entity: 'realms:C1' },
        'twin': { name: 'Twin', title: 'One', batch: 'lore-a', page: '3', entity: null, ambiguous: true },
      };
      const controller = codex.create({
        document: { querySelectorAll() { return []; } }, state,
        elements: { dossierContent: content, codexSearchInput: { value: '', addEventListener() {} } },
        renderers: { overview: () => '# Overview' },
        fetch: (url, options) => { requests.push([url, JSON.parse(options.body).action]);
          return Promise.resolve({ ok: true, json: () => Promise.resolve({ aliases }) }); },
        resolveGazetteer: () => null,
        openGazetteer: id => events.push(['gazetteer', id]),
        openImportedPage: (batch, page) => events.push(['page', batch, page]),
      });
      controller.openArticle('the Ford');
      return new Promise(resolve => setTimeout(() => {
        controller.openArticle('The  Reach');
        controller.openArticle('Twin');
        controller.aliasesChanged();
        controller.openArticle('ashford');
        setTimeout(() => resolve({ events, requests, searched: state.codexSearchQuery }), 20);
      }, 20));
    """)
    # Read once a world, and again after the imported lore changed.
    assert result["requests"] == [["/api/worlds/w1/lore-import", "aliases"]] * 2
    assert result["events"] == [["page", "lore-a", "1"], ["gazetteer", "realms:C1"], ["page", "lore-a", "1"]]
    # A name two pages share is searched for, not guessed.
    assert result["searched"] == "twin"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_blank_wiki_targets_have_a_missing_value_instead_of_empty_links():
    result = _run("""
      const controller = codex.create({document:{}, escapeHtml:value=>String(value)});
      const targets=[];
      return {markdown:controller.parseWikiLinks('[[]] / [[   ]] / [[North]]',targets), targets};
    """)
    assert result == {"markdown": '— / — / <a href="#atlas-wikilink-0">North</a>',
                      "targets": ["North"]}
