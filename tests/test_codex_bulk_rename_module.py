"""Every name on one sheet, changed together.

An author wrote: "Is there an easier way to edit lore than going through
each pre-rendered entry in the codex and rename/redescribe? I love
everything about a map I created, but I want ... my names I already have
from my own codex."

The Naming studio answers a different question -- which of these names clash
with each other or with something famous -- and answers it forty at a time
through a modal each. These tests hold the other shape: the whole registry,
filtered, counted, and sent in calls the route will take.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")

RECORDS = [
    {"id": "continents:L1", "type": "continents", "feature_id": "L1",
     "canonical": "Aranavan", "gloss": "the king + a winding way"},
    {"id": "oceans:O1", "type": "oceans", "feature_id": "O1",
     "canonical": "The Black Water", "gloss": "drowned water"},
    {"id": "cities:C3", "type": "cities", "feature_id": "C3",
     "canonical": "Duinirhos", "gloss": "running water"},
    {"id": "cities:C4", "type": "cities", "feature_id": "C4",
     "canonical": "Rhosilyn", "gloss": "whispered spray"},
    # No canonical yet: the registry falls back to what was generated.
    {"id": "rivers:R1", "type": "rivers", "feature_id": "R1",
     "generated": "Nudlun", "gloss": "hollow"},
]


def _run(script):
    source = textwrap.dedent(f"""
        const sheet = require({json.dumps((WEB / 'codex-bulk-rename.js').as_posix())});
        const records = {json.dumps(RECORDS)};
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_the_sheet_offers_every_name_not_only_the_ones_that_clash():
    """The Naming studio's queue is the names with conflicts. This is all of
    them, which is what an author replacing a codex actually needs."""
    result = _run("""
      return { all: sheet.visible(records).length,
               tally: [...sheet.tally(records)] };
    """)
    assert result["all"] == len(RECORDS)
    # Counted by kind, biggest first, so the filter reads as a contents page.
    assert result["tally"][0] == ["cities", 2]
    assert dict(result["tally"])["continents"] == 1


def test_a_name_with_no_canonical_falls_back_to_what_was_generated():
    """A record the author has never touched still has to show a name."""
    assert _run("return sheet.nameOf(records[4]);") == "Nudlun"
    assert _run("return sheet.visible(records, {query: 'nudlun'}).length;") == 1


def test_the_filter_and_the_search_narrow_the_same_sheet():
    result = _run("""
      return {
        cities: sheet.visible(records, {type: 'cities'}).length,
        named: sheet.visible(records, {query: 'Rhosilyn'}).length,
        both: sheet.visible(records, {type: 'cities', query: 'duin'}).length,
        // The search reads the kind and the feature id too, so an author who
        // knows a city is C3 can reach it without its name.
        byId: sheet.visible(records, {query: 'C3'}).length,
        miss: sheet.visible(records, {query: 'nothing here'}).length,
      };
    """)
    assert result == {"cities": 2, "named": 1, "both": 1, "byId": 1, "miss": 0}


def test_only_a_real_change_counts_as_one():
    """Typing a name and typing it back is not an edit, and a blank box is
    not a rename -- the count must never overstate what is about to happen."""
    result = _run("""
      const record = records[2];   // Duinirhos
      return { same: sheet.isEdit(record, 'Duinirhos'),
               blank: sheet.isEdit(record, '   '),
               empty: sheet.isEdit(record, ''),
               changed: sheet.isEdit(record, 'Harrowgate'),
               // Whitespace either side is a change the author can see.
               padded: sheet.isEdit(record, 'Duinirhos ') };
    """)
    assert result["same"] is False
    assert result["blank"] is False and result["empty"] is False
    assert result["changed"] is True and result["padded"] is True


def test_a_world_larger_than_one_call_is_cut_into_several():
    """The route takes 120 selections at most, and a world of 663 names is a
    routine size -- five calls rather than one refusal."""
    result = _run("""
      const many = Array.from({length: 663}, (_, n) =>
        ({entity_id: `cities:C${n}`, selected: `Town ${n}`}));
      return { sizes: sheet.batches(many).map(batch => batch.length),
               limit: sheet.BATCH_LIMIT,
               total: sheet.batches(many).reduce((sum, b) => sum + b.length, 0) };
    """)
    assert result["limit"] == 120
    assert result["sizes"] == [120, 120, 120, 120, 120, 63]
    assert result["total"] == 663


def test_blank_selections_never_reach_the_route():
    """An empty box is an author clearing a field, not asking for a nameless
    continent, and the route would refuse it anyway."""
    result = _run("""
      return sheet.batches([
        {entity_id: 'a', selected: 'Ardenne'},
        {entity_id: 'b', selected: '   '},
        {entity_id: 'c', selected: ''},
        {entity_id: 'd', selected: 'Harrowgate'},
        null,
      ]).flat().map(row => row.entity_id);
    """)
    assert result == ["a", "d"]


def test_the_panel_is_wired_where_the_markdown_pipeline_cannot_reach():
    """The codex sanitises inputs and buttons out of rendered lore, which is
    right for untrusted text and fatal for a form. This view renders itself,
    like Lands and the Gazetteer already do."""
    browser = (WEB / "codex-browser.js").read_text(encoding="utf-8")
    assert "if (view === 'renames')" in browser
    assert "context.renderBulkRename?.()" in browser
    allowed = browser[browser.index("MARKDOWN_ALLOWED_TAGS"):]
    allowed = allowed[:allowed.index("]")]
    assert "'INPUT'" not in allowed and "'BUTTON'" not in allowed, (
        "if the sanitiser ever allows a form control, this view no longer "
        "needs its own renderer -- and untrusted lore has a new surface")
    markup = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'data-view="renames"' in markup
    assert "codex-bulk-rename.js" in markup


def test_a_meaning_is_read_from_the_registry():
    assert _run("return sheet.meaningOf(records[2]);") == "running water"
    assert _run("return sheet.meaningOf({});") == ""


def test_meaning_edits_are_sent_with_the_name_they_belong_to():
    """A meaning-only edit sends the current name back with it; a renamed
    row whose meaning was left alone sends no meaning, so a suggested name
    still brings its own."""
    source = textwrap.dedent(f"""
        const sheet = require({json.dumps((WEB / 'codex-bulk-rename.js').as_posix())});
        const records = {json.dumps(RECORDS)};
        const handlers = {{}};
        const rows = {{}};
        const rowFor = id => (rows[id] ||= {{
          classList: {{ toggle() {{}} }},
          was: {{ textContent: '' }},
          meaning: {{ value: records.find(r => r.id === id).gloss, placeholder: '' }},
          querySelector(selector) {{
            return selector === '.bulk-rename-was' ? this.was : this.meaning;
          }},
        }});
        const host = {{ innerHTML: '',
          querySelector: selector => {{
            const id = selector.match(/data-rename-row="(.*)"/)?.[1];
            return id ? rowFor(id) : null;
          }},
          addEventListener: (type, fn) => {{ handlers[type] = fn; }} }};
        const input = (attr, id, value) => ({{ value, dataset: {{ [attr]: id }},
          closest: selector => selector === `[data-${{attr === 'renameMeaning'
            ? 'rename-meaning' : 'rename-entity'}}]` ? input(attr, id, value) : null }});
        const sent = [];
        const controller = sheet.create({{
          host: () => host,
          state: {{ activeWorldId: 'w', activeWorldData: {{ name_registry: {{ records }} }} }},
          fetch: async (url, options) => {{
            sent.push(...JSON.parse(options.body).selections);
            return {{ ok: true, json: async () => ({{}}) }};
          }},
        }}).init();
        handlers.input({{ target: input('renameMeaning', 'cities:C3', ' a river ford ') }});
        handlers.input({{ target: input('renameEntity', 'cities:C4', 'Harrowgate') }});
        handlers.input({{ target: input('renameMeaning', 'oceans:O1', 'drowned water') }});
        // Renaming empties the meaning box: the old meaning is not carried.
        const renamedBox = {{ ...rowFor('cities:C4').meaning }};
        handlers.input({{ target: input('renameEntity', 'continents:L1', 'Arn') }});
        handlers.input({{ target: input('renameMeaning', 'continents:L1', '') }});
        const blankIsNoEdit = controller.pendingCount();
        handlers.input({{ target: input('renameMeaning', 'continents:L1', 'the eagle') }});
        const pending = controller.pendingCount();
        controller.apply().then(() => process.stdout.write(JSON.stringify({{
          pending, blankIsNoEdit, renamedBox, sent, after: controller.pendingCount() }})));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    # Typing a meaning back to what it was is not a change, and neither is
    # leaving a renamed row's emptied box empty.
    assert result["blankIsNoEdit"] == 3
    assert result["pending"] == 3
    assert result["renamedBox"] == {"value": "",
                                    "placeholder": "A new name — say what it means"}
    assert sorted(result["sent"], key=lambda row: row["entity_id"]) == [
        {"entity_id": "cities:C3", "selected": "Duinirhos", "meaning": "a river ford"},
        {"entity_id": "cities:C4", "selected": "Harrowgate"},
        {"entity_id": "continents:L1", "selected": "Arn", "meaning": "the eagle"},
    ]
    assert result["after"] == 0


def test_partial_batches_chain_revisions_keep_conflicted_rows_and_scope_drafts_to_worlds():
    source = textwrap.dedent(f"""
      const sheet=require({json.dumps((WEB / 'codex-bulk-rename.js').as_posix())});
      (async()=>{{
        const records=Array.from({{length:121}},(_,i)=>({{id:`cities:C${{i}}`,type:'cities',canonical:`Town ${{i}}`}}));
        const state={{activeWorldId:'a',activeWorldData:{{names_revision:'a1',name_registry:{{records}}}}}};
        const handlers={{}}, sent=[], refreshes=[];
        const host={{innerHTML:'',querySelector:()=>null,addEventListener:(type,fn)=>handlers[type]=fn}};
        let conflict=true;
        const controller=sheet.create({{host:()=>host,state,
          fetch:async(url,options)=>{{
            const body=JSON.parse(options.body);sent.push(body);
            if(sent.length===2 && conflict) return {{ok:false,status:409,json:async()=>({{error:'Names changed'}})}};
            return {{ok:true,json:async()=>({{revision:'a2',applied:body.selections}})}};
          }},
          refreshWorldData:async options=>{{refreshes.push(options ?? null);
            state.activeWorldData.names_revision='reviewed';}},
        }}).init();
        controller.render();
        function type(id,value){{
          const target={{value,dataset:{{renameEntity:id}},closest:selector=>selector==='[data-rename-entity]'?target:null}};
          handlers.input({{target}});
        }}
        records.forEach((r,i)=>type(r.id,`Draft ${{i}}`));
        await controller.apply();
        const pending=controller.pendingCount(), kept=host.innerHTML.includes('value="Draft 120"');
        state.activeWorldId='b';state.activeWorldData={{names_revision:'b1',name_registry:{{records}}}};
        controller.render();const other=controller.pendingCount();
        type('cities:C0','B draft');
        state.activeWorldId='a';state.activeWorldData={{names_revision:'reviewed',name_registry:{{records}}}};
        controller.render();conflict=false;await controller.apply();
        const after=controller.pendingCount();
        state.activeWorldId='b';state.activeWorldData={{names_revision:'b1',name_registry:{{records}}}};
        controller.render();
        process.stdout.write(JSON.stringify({{sent,pending,kept,other,after,refreshes,bPending:controller.pendingCount(),bKept:host.innerHTML.includes('value="B draft"')}}));
      }})();
    """)
    process = subprocess.run([NODE, '-e', source], capture_output=True, text=True, timeout=60)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    assert [row['revision'] for row in result['sent']] == ['a1','a2','reviewed']
    assert [len(row['selections']) for row in result['sent']] == [120,1,1]
    assert result['pending'] == 1 and result['kept']
    assert result['other'] == 0 and result['after'] == 0
    assert result['bPending'] == 1 and result['bKept']
    # The refused batch reads the newer names without redrawing them; the
    # saved retry is this window's own change and redraws.
    assert result['refreshes'] == [{'redrawLabels': False}, None]
