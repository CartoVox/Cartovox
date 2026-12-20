"""The family rows and the Lexicon panel's pure parts, run in node.

The Allowed / Forbidden boxes were multiple-selects a tester could not make
work; web/family-rules.js replaces them with a row per family that says its
state, and keeps writing the brief's two fields. web/lexicon.js filters a
tongue's roots and says what the author did to each.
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


def _node(script: str):
    completed = subprocess.run(
        [NODE, "-e", textwrap.dedent(script)], cwd=str(ROOT),
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(completed.stdout)


FAMILIES = [{"id": key, "label": key.title()} for key in
            ("vahlen", "aeloria", "qadir", "shen", "motu", "khorash")] + [
    {"id": "tongue:valric", "label": "Valric", "custom": True}]


def test_each_family_says_its_state_and_the_sentence_says_what_the_world_does():
    out = _node(f"""
      const R = require('./web/family-rules.js');
      const families = {json.dumps(FAMILIES)};
      const html = R.markup(families, ['motu'], ['qadir']);
      console.log(JSON.stringify({{
        pressed: [...html.matchAll(/aria-label="([^"]+)"\\s*>/g)].length,
        motu: /data-family-rule="motu" data-rule="allowed"\\s+aria-pressed="true"/.test(html),
        qadir: /data-family-rule="qadir" data-rule="forbidden"\\s+aria-pressed="true"/.test(html),
        tongue: html.includes('your tongue'),
        any: R.summary(families, [], []).text,
        only: R.summary(families, ['motu', 'tongue:valric'], []).text,
        never: R.summary(families, [], ['qadir', 'shen']).text,
        none: R.summary(families, [], families.map(row => row.id)),
        set: R.setState(families, ['shen'], ['qadir'], 'qadir', 'allowed'),
        cleared: R.setState(families, ['shen'], [], 'shen', 'any'),
      }}));
    """)
    assert out["motu"] and out["qadir"] and out["tongue"]
    assert out["any"].startswith("Any family.")
    assert out["only"].startswith("Names only in Motu and Valric.")
    assert out["never"] == "Any family except Qadir and Shen."
    assert out["none"]["ok"] is False and out["none"]["pool"] == []
    # Catalogue order, and one family in one list only.
    assert out["set"] == {"allowed": ["qadir", "shen"], "forbidden": []}
    assert out["cleared"] == {"allowed": [], "forbidden": []}


def test_the_rows_read_and_write_the_briefs_two_select_fields():
    out = _node("""
      const R = require('./web/family-rules.js');
      function select(values) {
        const options = values.map(value => ({ value, selected: value === '', textContent: value || 'Any',
                                                dataset: value.startsWith('tongue:') ? { tongue: '1' } : {} }));
        return { options, get selectedOptions() { return options.filter(o => o.selected); },
                 events: 0, dispatchEvent() { this.events += 1; } };
      }
      const nodes = { a: select(['', 'motu', 'shen', 'tongue:valric']), f: select(['', 'motu', 'shen', 'tongue:valric']) };
      nodes.a.options[3].textContent = 'Valric (your tongue)';
      const doc = { getElementById: id => nodes[id], defaultView: { Event: function (type) { this.type = type; } } };
      const fields = R.selectFields(doc, 'a', 'f');
      const first = fields.read();
      fields.write({ allowed: ['tongue:valric'], forbidden: ['shen'] });
      const second = fields.read();
      fields.write({ allowed: [], forbidden: [] });
      console.log(JSON.stringify({ first, second, third: fields.read(),
        emptyChosen: nodes.a.options[0].selected, events: nodes.a.events + nodes.f.events }));
    """)
    assert out["first"]["allowed"] == [] and out["first"]["forbidden"] == []
    assert out["first"]["families"][2] == {"id": "tongue:valric", "label": "Valric", "custom": True}
    assert out["second"]["allowed"] == ["tongue:valric"] and out["second"]["forbidden"] == ["shen"]
    assert out["third"]["allowed"] == [] and out["emptyChosen"] is True
    # Each write tells World Brief, which saves on change.
    assert out["events"] == 4


def test_the_lexicon_filters_roots_and_says_what_was_changed():
    out = _node("""
      const L = require('./web/lexicon.js');
      const roots = [
        { key: 'manu', form: 'mana', meaning: 'bird', uses: [{ name: 'Manupara' }, { name: 'Matamanu' }],
          respelled: true, generated_form: 'manu', reglossed: false, locked: true, added: false },
        { key: 'para', form: 'para', meaning: 'dry flat', uses: [], added: false },
        { key: 'vara', form: 'vara', meaning: 'river crossing', uses: [], added: true },
      ];
      console.log(JSON.stringify({
        used: L.filterRoots(roots, { usedOnly: true }).map(r => r.key),
        byName: L.filterRoots(roots, { query: 'matamanu' }).map(r => r.key),
        byMeaning: L.filterRoots(roots, { query: 'DRY' }).map(r => r.key),
        flags: L.flags(roots[0]).map(f => f[1]),
        uses: L.usesLine(roots[0].uses, 1), none: L.usesLine([]),
        names: L.priceText({ starts_at: 'names', seconds: 9 }),
        whole: L.priceText({ starts_at: 'tectonics', reason: 'a setting changed' }),
      }));
    """)
    assert out["used"] == ["manu", "vara"]
    assert out["byName"] == ["manu"] and out["byMeaning"] == ["para"]
    assert out["flags"] == ["was manu", "locked"]
    assert out["uses"] == "2 names: Manupara and 1 more" and out["none"] == "not used yet"
    assert out["names"].startswith("The rebuild starts at the names") and "9 s" in out["names"]
    assert "a setting changed" in out["whole"]


def test_lexicon_rename_helpers_group_rows_with_statuses_and_counts():
    out = _node("""
      const L = require('./web/lexicon.js');
      const rows = [
        { id: 'cities:C1', kind: 'city', name: 'Steinhav', to: 'Vora', status: 'ok' },
        { id: 'cities:s1', kind: 'city', name: 'Varghav', to: null, status: 'skipped:author-chosen' },
        { id: 'rivers:R1', kind: 'river', name: 'Hav', to: 'Hav', status: 'unchanged' },
        { id: 'peaks:S1', kind: 'peak', name: 'Peak', to: null, status: 'collision' },
      ];
      const groups = L.renameGroups(rows);
      console.log(JSON.stringify({
        page: L.RENAME_PAGE,
        groups: groups.map(group => ({ kind: group.kind, rows: group.rows.length, counts: group.counts })),
        ok: L.renameStatusLabel('ok'),
        chosen: L.renameStatusLabel('skipped:author-chosen'),
        locked: L.renameStatusLabel('skipped:locked'),
        collision: L.renameStatusLabel('collision'),
        kind: L.renameKindLabel('city'),
        summary: L.renameSummary({ rows, counts: { ok: 1, unchanged: 1, 'skipped:author-chosen': 1,
          'skipped:locked': 0, collision: 1 } }),
      }));
    """)
    assert out["page"] == 500
    assert [group["kind"] for group in out["groups"]] == ["city", "river", "peak"]
    assert out["groups"][0]["rows"] == 2 and out["groups"][0]["counts"]["ok"] == 1
    assert out["ok"] == "will be renamed"
    assert out["chosen"] == "skipped because you chose the name"
    assert out["locked"] == "locked" and out["collision"] == "collision"
    assert out["kind"] == "City"
    assert "4 names" in out["summary"] and "1 to rename" in out["summary"]


def test_lexicon_renders_speaker_buttons_on_roots():
    out = _node("""
      globalThis.CartoVoxTongueVoice = require('./web/tongue-voice.js');
      const L = require('./web/lexicon.js');
      const host = { innerHTML: '', querySelector: () => null, addEventListener() {} };
      const ctrl = L.create({
        document: { getElementById: () => host },
        state: { activeWorldId: 'w1', activeWorldData: { id: 'w1' } },
        fetch: () => Promise.resolve({ ok: true, json: () => Promise.resolve({}) }),
      });
      ctrl.adopt({
        families: [{
          id: 'vahlen', label: 'Vahlen', blurb: 'Northern', counts: { names: 2, used: 1, changed: 0 },
          roots: [{ key: 'ost', form: 'ost', meaning: 'east', say: 'ohst', ipa: '/ost/',
                    part: 'noun', roles: ['prefix'], uses: [{ id: 'cities:C1', name: 'Ostara' }] }],
        }],
      }, 'w1');
      ctrl.select('ost');
      console.log(JSON.stringify({ html: host.innerHTML }));
    """)
    assert 'data-tongue-voice="ost"' in out["html"]
    assert 'data-tongue-voice-tongue="vahlen"' in out["html"]
    assert 'data-tongue-voice-ipa="/ost/"' in out["html"]
    assert out["html"].count('class="tongue-voice-btn"') == 2


def test_the_lexicon_table_says_how_each_root_is_said_and_its_part_of_speech():
    out = _node("""
      const L = require('./web/lexicon.js');
      const host = { innerHTML: '', querySelector: () => null };
      const state = { activeWorldId: 'w', activeWorldData: {}, activeCodexView: 'lexicon' };
      const lexicon = L.create({ host: () => host, state, fetch: async () => ({}) });
      lexicon.adopt({ families: [{ id: 'vahlen', label: 'Vahlen', blurb: '', counts: { used: 1, roots: 1, names: 1 },
        roots: [{ key: 'vara', form: 'vara', meaning: 'high', roles: ['prefix'], uses: [{ name: 'Varamir' }],
                  say: 'VAH-rah', ipa: '/ˈva.ra/', part: 'adjective' }] }] }, 'w');
      lexicon.render();
      console.log(JSON.stringify({ html: host.innerHTML }));
    """)
    html = out["html"]
    assert '<th data-i18n="Said">Said</th><th data-i18n="Part">Part</th>' in html
    assert 'title="/ˈva.ra/">VAH-rah</span>' in html
    assert '<span data-i18n="adjective">adjective</span>' in html


def test_the_lexicon_import_helpers_and_panel_render_preview_and_notes():
    out = _node("""
      const L = require('./web/lexicon.js');
      const addDetail = L.importRowDetail({ action: 'add', meaning: 'river crossing', part: 'verb', notes: 'coastal' });
      const updateDetail = L.importRowDetail({
        action: 'update',
        changes: {
          meaning: { from: 'sea', to: 'grey sea' },
          part: { from: 'noun', to: 'adjective' },
          notes: { from: '', to: 'poetic' },
        },
      });
      const skipDup = L.importRowDetail({ action: 'skip', reason: 'duplicate_in_file', duplicate_of: 2 });
      const skipLocked = L.importRowDetail({ action: 'skip', reason: 'locked' });
      const summary = L.importSummaryLine({ counts: { add: 2, update: 1, skip: 3 } });
      const byNote = L.filterRoots([
        { key: 'vara', form: 'vara', meaning: 'crossing', notes: 'ancient ford', uses: [] },
      ], { query: 'ancient' }).map(r => r.key);

      const host = { innerHTML: '', querySelector: () => null };
      const state = { activeWorldId: 'w', activeWorldData: {}, activeCodexView: 'lexicon' };
      const lexicon = L.create({ host: () => host, state, fetch: async () => ({}) });
      lexicon.adopt({ families: [{ id: 'vahlen', label: 'Vahlen', blurb: '', counts: { used: 1, roots: 1, names: 1 },
        roots: [{ key: 'vara', form: 'vara', meaning: 'crossing', notes: 'ancient ford', roles: ['stem'],
                  uses: [{ name: 'Varamir' }], say: 'VAH-rah', ipa: '/ˈva.ra/', part: 'verb' }] }] }, 'w');
      lexicon.select('vara');
      console.log(JSON.stringify({
        addDetail, updateDetail, skipDup, skipLocked, summary, byNote, html: host.innerHTML,
      }));
    """)
    assert out["addDetail"] == "river crossing · verb · coastal"
    assert "meaning: sea → grey sea" in out["updateDetail"]
    assert "part: noun → adjective" in out["updateDetail"]
    assert "notes: poetic" in out["updateDetail"]
    assert out["skipDup"] == "duplicate headword in this file (row 2)"
    assert out["skipLocked"] == "locked; unlock it first"
    assert out["summary"] == "2 to add · 1 to update · 3 skipped"
    assert out["byNote"] == ["vara"]
    assert 'data-lexicon-action="import-open"' in out["html"]
    assert 'data-lexicon-export="tsv"' in out["html"]
    assert 'data-lexicon-export="json"' in out["html"]
    assert "ancient ford" in out["html"]
    assert '<span data-i18n="verb">verb</span>' in out["html"]


def test_a_sound_change_side_is_said_piece_by_piece():
    out = _node("""
      const T = require('./web/tongues.js');
      globalThis.AtlasInterfaceLanguage = { t: (key, values = {}) =>
        ({ 'a vowel': 'einem Vokal', 'a consonant': 'einem Konsonanten' }[key]
         || key.replace(/\\{(\\w+)\\}/g, (m, name) => values[name] ?? m)) };
      console.log(JSON.stringify({ html: T.lineNotes({ changes: [{ text: '{from} becomes {to} before {before}.',
        values: { from: 'k', to: 'ch', before: 'a vowel + a consonant' },
        sides: { before: ['a vowel', 'a consonant'] } }] }) }));
    """)
    assert "k becomes ch before einem Vokal + einem Konsonanten." in out["html"]


def test_the_lexicon_is_a_compendium_view_with_its_modules_loaded():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'data-view="lexicon" data-i18n="Lexicon">Lexicon</a>' in index
    assert index.index('src="family-rules.js"') < index.index('src="tongues.js"')
    assert 'src="lexicon.js"' in index
    browser = (WEB / "codex-browser.js").read_text(encoding="utf-8")
    assert "view === 'lexicon'" in browser and "renderLexicon" in browser
    # The brief's two fields stay, hidden, filled by the rows.
    for field in ("brief-family-allowed", "brief-family-forbidden"):
        tag = index[index.index(f'id="{field}"') - 60:index.index(f'id="{field}"') + 200]
        assert " hidden" in tag and "size=" not in tag
    assert 'id="brief-family-rules"' in index
    lexicon = (WEB / "lexicon.js").read_text(encoding="utf-8")
    # New words for the author say Compendium, never Codex.
    import re
    assert not re.search(r"Codex[ .,<’']", lexicon.split("*/", 1)[1])
