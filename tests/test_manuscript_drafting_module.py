"""Draft mutations keep their captured pane and wait before navigation."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
MODULE = Path(__file__).resolve().parents[1] / "web/manuscript-drafting.js"
pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def run(script):
    source = f"const drafting = require({json.dumps(str(MODULE))});\n" + script
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


HARNESS = r"""
(async () => {
  const log = [], notices = [];
  const slot = {chapter: {chapter: 'One', history: []}, text: 'Before darling after.', savedText: 'Before darling after.', version: 'v1'};
  const main = {slot, text: slot.text, ids: {editor: 'main-editor'}, surface: {
    setReadOnly: flag => log.push(['readonly', flag]),
    setText: text => log.push(['surface', text]),
    prepareCut: () => ({before: slot.text, markdown: 'Before after.', excerpt: 'darling', apply: () => log.push(['apply'])}),
  }};
  const beside = {slot: {chapter: {chapter:'Two'}, text:'Beside untouched.'}, surface:{}, ids:{editor:'beside-editor'}};
  let active = main, answer, pending;
  const view = {worldId:'w', bookId:'Book', draftBusy:false};
  for (const key of ['chapter','text','conflict']) Object.defineProperty(view,key,{get:()=>active.slot[key]});
  const book = {id:'Book', chapters:[{file:'One',title:'One'},{file:'Two',title:'Two'}], darlings:[]};
  const hub = {
    currentBook: () => book, flush: async () => true,
    runCommand: body => { log.push(['command',body]); pending = new Promise(resolve => { answer = resolve; }); return pending; },
    writeDraft: s => log.push(['draft', s.text]), setStatus: () => {}, resetTracking: () => {}, render: () => {}, setSideTab: () => {},
  };
  const tools = drafting.create({ view, editor:{get surface(){return active.surface}}, ids:{}, hub,
    deps:{escapeHtml:s=>s, announceInteraction:(...args)=>notices.push(args)}, el:()=>null, listen:()=>{}, setHtml:()=>{},
    panes:{main,beside}, activePane:()=>active });
  const settle = async () => { await Promise.resolve(); await Promise.resolve(); };
  const saved = {saved:{markdown:'Before after.',version:'v2',history:[{stamp:'earlier'}]},darling:{id:'d1'}};
"""


def test_navigation_waits_for_disk_result_and_cut_applies_to_captured_pane():
    result = run(HARNESS + r"""
      const cutting = tools.keepPassage(); await settle();
      let navigationFinished = false;
      const navigation = hub.waitDraftWork().then(()=>{ navigationFinished = true; });
      await settle();
      const waited = !navigationFinished;
      active = beside;
      answer(saved);
      await cutting; await navigation;
      process.stdout.write(JSON.stringify({waited, main:slot.text, beside:beside.slot.text, version:slot.version, log, notices, busy:view.draftBusy}));
    })();""")
    assert result["waited"]
    assert result["main"] == "Before after."
    assert result["beside"] == "Beside untouched."
    assert result["version"] == "v2"
    assert ["apply"] in result["log"]
    assert [row for row in result["log"] if row[0] == "readonly"] == [["readonly", True], ["readonly", False]]
    assert result["log"][1][1]["base_version"] == "v1"
    assert not result["busy"]


def test_a_rejected_cut_leaves_prose_and_save_version_unchanged():
    result = run(HARNESS + r"""
      const cutting = tools.keepPassage(); await settle(); answer(null); await cutting;
      process.stdout.write(JSON.stringify({text:slot.text,version:slot.version,log,busy:view.draftBusy}));
    })();""")
    assert result["text"] == "Before darling after."
    assert result["version"] == "v1"
    assert ["apply"] not in result["log"]
    assert not result["busy"]


def test_edits_during_the_initial_flush_require_a_new_selection():
    result = run(HARNESS + r"""
      hub.flush = async () => { slot.text = 'New prose while saving.'; return true; };
      await tools.keepPassage();
      process.stdout.write(JSON.stringify({text:slot.text,log,notices}));
    })();""")
    assert result["text"] == "New prose while saving."
    assert not result["log"]
    assert result["notices"][0][1] == "Select the passage again"


def test_placeholder_scan_handles_rich_editor_escapes_and_ignores_examples():
    text = r"\[TODO: first name\]. [TODO: day]." + "\n`[TODO: code]`\n```md\n[TODO: example]\n```\n<!-- [TODO: private] -->"
    result = run(f"process.stdout.write(JSON.stringify(drafting.placeholders({json.dumps(text)})));")
    assert [row["text"] for row in result] == ["first name", "day"]


def test_marker_pattern_and_list_both_skip_empty_details():
    text = r'[TODO: ] \[TODO:   \] [TODO: first] [TODO: second]'
    result = run(f'''const text={json.dumps(text)};
      process.stdout.write(JSON.stringify({{
        rows:drafting.placeholders(text).map(row=>row.marker),
        matches:[...text.matchAll(drafting.placeholderPattern())].map(hit=>hit[0])}}));''')
    assert result['rows'] == result['matches'] == ['[TODO: first]', '[TODO: second]']
