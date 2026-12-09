"""Generated lore changed where it is read, and the author's lore filed by category and scope.

The browser half of the fix for a tester who could not find a way to change
the generated lore, and whose world-spanning lore could only be pinned to a
point: the Edit buttons and whose-words markers (web/codex-edit.js), the eras
and trade the describe sheet now reaches, and the Your lore page's pure
decisions (web/lore-catalog.js).
"""
from __future__ import annotations

from app_composition_probe import run_app_sections


import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

LORE = {
    "realms": [{
        "id": "realm_0", "name": "Westreach", "motto": None, "history": "Founded by exiles.",
        "government_desc": "A harbour council.", "strategic_strength": "The harbour.",
        "strategic_vulnerability": "The road.",
        "ruler": {"name": "Ada", "title": "Warden", "field_status": {"name": "generated"}},
        "field_status": {"history": "author", "government_desc": "generated_suggestion",
                         "strategic_strength": "generated_suggestion", "strategic_vulnerability": "author"},
    }, {
        "id": "realm_1", "name": "Eastmark", "government_desc": "An upland compact.",
        "field_status": {"government_desc": "generated_suggestion"},
    }],
    "timeline": [{"era": "I. Before the hearths", "summary": "The plates, the rain.",
                  "field_status": {"summary": "generated_suggestion"}}],
    "trade": {"currency_system": None, "field_status": {"currency_system": "unset"}},
}


def _run(script):
    source = textwrap.dedent(f"""
        const edit = require({json.dumps((WEB / 'codex-edit.js').as_posix())});
        const sheet = require({json.dumps((WEB / 'codex-bulk-describe.js').as_posix())});
        const catalog = require({json.dumps((WEB / 'lore-catalog.js').as_posix())});
        const lore = {json.dumps(LORE)};
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_each_section_says_whose_words_it_holds():
    result = _run("""
      const fields = sheet.FIELDS.realms;
      return {
        mixed: edit.provenance(lore.realms[0], fields),
        generated: edit.provenance(lore.realms[1], fields),
        author: edit.provenance({history: 'Mine.', field_status: {history: 'author'}}, fields),
        blank: edit.provenance({}, fields),
        labels: edit.PROVENANCE,
      };
    """)
    assert result["mixed"] == "mixed" and result["generated"] == "generated"
    assert result["author"] == "author" and result["blank"] == "blank"
    # Delta V5: the shared provenance words (shared-helpers.js PROVENANCE),
    # the ones the Gazetteer and the Manuscript's world reference print.
    # They were "Written by you" and "Generated" here, "canon" and
    # "suggested" there, for the same two things.
    assert result["labels"]["author"] == "Your canon"
    assert result["labels"]["generated"] == "Suggested"
    assert result["labels"]["mixed"] == "Suggested, partly your canon"


def test_a_codex_page_heads_the_entries_the_describe_sheet_can_open():
    result = _run("""
      const realms = edit.entriesFor('realms', lore, sheet.rowsFor);
      const eras = edit.entriesFor('timeline', lore, sheet.rowsFor);
      return {
        realms: [...realms.values()].map(row => [row.bucket, row.id, row.name]),
        eras: [...eras.values()].map(row => [row.bucket, row.id]),
        none: edit.entriesFor('trade', lore, sheet.rowsFor).size,
        actions: Object.keys(edit.PAGE_ACTIONS),
      };
    """)
    assert result["realms"] == [["realms", "realm_0", "Westreach"], ["realms", "realm_1", "Eastmark"]]
    assert result["eras"] == [["eras", "I. Before the hearths"]]
    assert result["none"] == 0
    # Every page built from generated lore has a way to change it.
    for view in ("overview", "notes", "realms", "cultures", "religions", "places_of_power",
                 "story_hooks", "trade"):
        assert view in result["actions"]
    assert "timeline" not in result["actions"]  # History uses the Chronicle editor commands.


def test_one_entry_and_the_eras_and_trade_are_offered_and_planned_as_the_engine_reads_them():
    from world.lore_override import apply_lore_overrides
    result = _run("""
      const one = sheet.entities(lore, {only: 'realm_1'});
      return {
        one: one.map(entry => entry.id),
        fields: one[0].fields.map(field => field.key),
        blanks: sheet.entities(lore, {blanksOnly: true}).flatMap(e => e.fields.map(f => `${e.bucket}.${f.key}`)),
        eras: sheet.entities(lore, {kind: 'eras'}).map(entry => entry.id),
        patch: sheet.plan(new Map([
          [sheet.fieldKey('realms', 'realm_1', 'history'), 'Settled by shepherds.'],
          [sheet.fieldKey('eras', 'I. Before the hearths', 'summary'), 'Before anyone kept count.'],
          [sheet.fieldKey('trade', 'trade', 'currency_system'), 'Salt bars.'],
        ])),
      };
    """)
    assert result["one"] == ["realm_1"]
    assert result["fields"][0] == "history"
    # History is the author's story, not a blank the world left open.
    assert "realms.history" not in result["blanks"] and "trade.currency_system" in result["blanks"]
    assert result["eras"] == ["I. Before the hearths"]
    patch = result["patch"]
    assert patch == {"realms": {"realm_1": {"history": "Settled by shepherds."}},
                     "timeline": {"eras": {"I. Before the hearths": {"summary": "Before anyone kept count."}}},
                     "trade": {"currency_system": "Salt bars."}}
    merged = _run(f"""
      return sheet.merge({{renames: {{realms: {{realm_0: 'Westmark'}}}},
                          timeline: {{append: [{{event: 'kept'}}], eras: {{}}}}, trade: {{}}}},
                         {json.dumps(patch)});
    """)
    assert merged["renames"] == {"realms": {"realm_0": "Westmark"}}
    assert merged["timeline"]["append"] == [{"event": "kept"}]
    applied = apply_lore_overrides(LORE, merged)
    assert applied["realms"][1]["history"] == "Settled by shepherds."
    assert applied["realms"][1]["field_status"]["history"] == "author"
    assert applied["timeline"][0]["summary"] == "Before anyone kept count."
    assert applied["trade"]["currency_system"] == "Salt bars."


def test_a_scope_is_chosen_found_and_saved_as_the_server_reads_it():
    from world.lore_scope import CATEGORY_LABELS, SCOPE_KINDS, clean_scope
    result = _run("""
      const targets = [
        {id: 'realms:C1', name: 'Westreach', kind: 'realms', kind_label: 'Realm'},
        {id: 'cities:C1', name: 'Westhaven', kind: 'cities', kind_label: 'Settlement'},
        {id: 'characters:ada', name: 'Wes', kind: 'characters', kind_label: 'Character'},
        {id: 'world:world', name: 'West World', kind: 'world', kind_label: 'World'},
      ];
      return {
        found: catalog.matchTargets(targets, 'wes').map(row => row.id),
        taken: catalog.matchTargets(targets, 'wes', [{id: 'realms:C1'}]).map(row => row.id),
        world: catalog.scopeValue('world', []),
        entries: catalog.scopeValue('entries', [{id: 'realms:C1', name: 'Westreach'}]),
        empty: catalog.scopeValue('entries', []),
        map: catalog.scopeValue('map', [{id: 'realms:C1'}]),
        modes: [catalog.scopeMode({world: true}), catalog.scopeMode({kind: 'world'}),
                catalog.scopeMode({entries: [{id: 'x:1'}]}), catalog.scopeMode(null)],
        labels: catalog.CATEGORY_LABELS,
        kinds: [...catalog.SCOPE_KINDS],
      };
    """)
    # People and the world itself are not places lore applies to.
    assert result["found"] == ["cities:C1", "realms:C1"]
    assert result["taken"] == ["cities:C1"]
    assert result["modes"] == ["world", "world", "entries", "map"]
    assert result["map"] is None and result["empty"] is None
    for value in (result["world"], result["entries"]):
        assert clean_scope(value) == value
    assert result["labels"] == CATEGORY_LABELS
    assert set(result["kinds"]) == set(SCOPE_KINDS)


def test_a_written_entry_is_filed_without_erasing_the_canon_beside_it():
    result = _run("""
      const held = {renames: {world: 'Dulbar'}, notes: {sky: '# The sky'}, note_meta: {sky: {category: 'era'}}};
      const slug = catalog.slugFor('The Sky!', held.notes);
      const added = catalog.withNote(held, slug, {text: '# The Sky!\\n\\nIt falls.', category: 'phenomenon',
                                                  scope: {world: true}});
      const plain = catalog.withNote(added, 'sky', {category: 'note', scope: null});
      return {slug, added, plain, fresh: catalog.slugFor('   ', {})};
    """)
    assert result["slug"] == "the-sky"
    assert result["added"]["renames"] == {"world": "Dulbar"}
    assert result["added"]["notes"]["the-sky"].startswith("# The Sky!")
    assert result["added"]["note_meta"]["the-sky"] == {"category": "phenomenon", "scope": {"world": True}}
    # Filed back as a plain note, its filing goes; the note stays.
    assert "sky" not in result["plain"]["note_meta"] and result["plain"]["notes"]["sky"] == "# The sky"
    assert result["fresh"] == "lore"


def test_the_pages_are_wired_where_the_codex_renders_them():
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'data-view="lore"' in markup and 'codex-edit.js' in markup
    assert markup.index('lore-catalog.js') < markup.index('lore-import.js') < markup.index('src="app.js"')
    result = run_app_sections({'editing': 'compendium-editing', 'content': 'compendium-content'}, """
      window.AtlasWorldCharts=webModule('world-charts.js');
      const calls=[];let edit,browser;const editor={open:false};
      global.CustomEvent=class { constructor(type) { this.type=type; } };
      const section={dispatchEvent:event=>calls.push(['section',event.type])};
      const field={closest:()=>section,
        scrollIntoView:options=>calls.push(['scroll',options]),focus:()=>calls.push(['focus'])};
      document.getElementById=id=>id==='lore-editor'?editor:id==='realm-name'?field:null;
      window.AtlasCodexEdit={create:options=>{edit=options;return {decorate:(host,view)=>calls.push(['decorate',host.id,view])};}};
      window.AtlasCodexBulkDescribe={};services.codexEditDomain=editing.composeCodexEditDomain();
      services.codexBulkDescribeDomain={init:()=>calls.push(['describe-init']),focus:target=>calls.push(['describe',target])};
      services.codexBrowserDomain={openView:view=>calls.push(['view',view])};
      services.loreCatalogDomain={init:()=>calls.push(['lore-init']),render:()=>calls.push(['lore-render']),show:options=>calls.push(['lore',options])};
      services.codexContentDomain={};window.AtlasCodexBrowser={create:options=>{browser=options;return {};}};
      content.composeCodexBrowserDomain();
      browser.decorateEdits({id:'dossier'},'realms');browser.renderLoreCatalog();
      edit.openDescribe({bucket:'realms',id:'r1'});edit.openLore({scope:'realm'});edit.openLoreEditor('realm-name');
      return {calls,editorOpen:editor.open,shared:edit.state===state};
    """)
    assert result == {'calls': [['decorate', 'dossier', 'realms'], ['lore-init'], ['lore-render'],
                              ['view', 'descriptions'], ['describe-init'],
                              ['describe', {'bucket': 'realms', 'id': 'r1', 'from': None}],
                              ['lore', {'scope': 'realm'}], ['section', 'atlas:lore-section-request'],
                              ['scroll', {'block': 'center'}], ['focus']],
                      'editorOpen': True, 'shared': True}


def test_compendium_uses_the_realm_editor_and_preserves_other_describe_targets():
    calls = run_app_sections({'editing': 'compendium-editing'}, """
      const calls = [], from = {view:'realms', label:'Realms'};
      services.gazetteerDomain = {editPage: async (id, section, origin) => {
        calls.push(['page', id, section, origin]); return id === 'realm_0';
      }};
      services.codexBrowserDomain = {openView: view => calls.push(['view', view])};
      services.codexBulkDescribeDomain = {init() {}, focus: target => calls.push(['sheet', target.bucket, target.id])};
      await editing.openDescribeSheet({bucket:'realms', id:'realm_0', from});
      await editing.openDescribeSheet({bucket:'realms', id:'unmapped', from});
      await editing.openDescribeSheet({bucket:'places_of_power', id:'poi_7'});
      await editing.openDescribeSheet({bucket:'trade', id:'trade'});
      await editing.openDescribeSheet({bucket:'realms', from});
      return calls;
    """)
    origin = {'view': 'realms', 'label': 'Realms'}
    assert calls == [
        ['page', 'realm_0', 'realm', origin], ['page', 'unmapped', 'realm', origin],
        ['view', 'descriptions'], ['sheet', 'realms', 'unmapped'],
        ['view', 'descriptions'], ['sheet', 'places_of_power', 'poi_7'],
        ['view', 'descriptions'], ['sheet', 'trade', 'trade'],
        ['view', 'descriptions'], ['sheet', 'realms', ''],
    ]


def test_the_realms_page_opens_the_nations_tool_to_add_or_remove_a_realm():
    """People looked for adding and removing realms on the Compendium's Realms
    page, which offered only descriptions; the page now leads to Nations."""
    result = _run("""
      function element(tag) {
        const node = {tagName: tag.toUpperCase(), attributes: {}, children: [], textContent: '',
          setAttribute(name, value) { this.attributes[name] = String(value); },
          getAttribute(name) { return this.attributes[name] ?? null; },
          append(...items) { this.children.push(...items); },
          closest(selector) {
            const name = selector.slice(1, -1);
            return name in this.attributes ? this : null;
          }};
        return node;
      }
      const title = element('h1');
      let bar = null;
      title.after = node => { bar = node; };
      const host = {querySelector: selector => selector === 'h1' ? title : null,
        querySelectorAll: () => [], addEventListener(type, handler) { this.handler = handler; }};
      const calls = [];
      const controller = edit.create({document: {createElement: element},
        state: {activeWorldId: 'w', activeCodexView: 'realms', activeWorldData: {lore}},
        describe: sheet, openNations: () => calls.push('nations')});
      controller.init(host);
      controller.decorate(host, 'realms');
      const nations = bar.children.find(node => node.getAttribute('data-codex-page-action') === 'open-nations');
      host.handler({target: nations, preventDefault() {}});
      return {labels: bar.children.map(node => node.textContent), tip: nations.getAttribute('data-tip'), calls};
    """)
    assert result["labels"] == ["Describe every realm", "Add or remove nations"]
    assert "apply the rebuild" in result["tip"]
    assert result["calls"] == ["nations"]
