"""Undo histories kept between sessions: serialisation, the revision guard and the caps."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _run(body: str) -> dict:
    source = textwrap.dedent(f"""
      const undo = require({json.dumps((WEB / 'persistent-undo.js').as_posix())});
      (async () => {{
        {textwrap.dedent(body)}
      }})().then(value => process.stdout.write(JSON.stringify(value)),
                 error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_size_counts_a_shared_part_once_and_trim_drops_the_oldest_first():
    data = _run("""
      const art = {png: 'x'.repeat(10000)};
      const one = {art, n: 1}, two = {art, n: 2};
      const shared = undo.sizeOf([one, two]);
      const apart = undo.sizeOf([{art: {png: 'x'.repeat(10000)}, n: 1}, {art: {png: 'x'.repeat(10000)}, n: 2}]);
      const steps = Array.from({length: 10}, (_, i) => ({label: 'step ' + i, blob: 'y'.repeat(1000)}));
      const bySteps = undo.trim({undo: steps, redo: [{label: 'r'}]}, {steps: 4, bytes: 1e9});
      const byBytes = undo.trim({undo: steps, redo: []}, {steps: 100, bytes: 3500});
      // Parts shared along the stack are charged to the newest holder, so
      // dropping the oldest never pretends to free what the rest still hold.
      const heavy = {png: 'z'.repeat(50000)};
      const chain = [{doc: heavy, n: 0}, {doc: heavy, n: 1}, {doc: heavy, n: 2}];
      const kept = undo.trim({undo: chain, redo: []}, {steps: 100, bytes: 60000});
      return {shared, apart, bySteps: bySteps.undo.map(s => s.label), redo: bySteps.redo.length,
              droppedSteps: bySteps.dropped, byBytes: byBytes.undo.map(s => s.label),
              bytesUnder: byBytes.bytes <= 3500, keptChain: kept.undo.map(s => s.n)};
    """)
    assert data["shared"] < data["apart"] * 0.6
    assert data["bySteps"] == ["step 7", "step 8", "step 9"]
    assert data["redo"] == 1 and data["droppedSteps"] == 7
    assert data["byBytes"][-1] == "step 9" and data["bytesUnder"]
    assert len(data["byBytes"]) == 3
    assert data["keptChain"] == [0, 1, 2]


def test_typed_array_deltas_round_trip_along_a_chain():
    data = _run("""
      const tip = new Float32Array(100000).map((_, i) => Math.sin(i));
      const a = tip.slice(); for (let i = 500; i < 900; i++) a[i] += 0.25;
      const b = a.slice(); for (let i = 70000; i < 70010; i++) b[i] = -1;
      const c = new Float32Array(50);             // a resize keeps the step whole
      const chain = undo.encodeChain(tip, [c, b, a]);
      const back = undo.decodeChain(tip, chain);
      const same = (x, y) => x.length === y.length && x.every((v, i) => Object.is(v, y[i]));
      const everywhere = tip.map(v => v + 1);
      return {
        roundTrip: same(back[0], c) && same(back[1], b) && same(back[2], a),
        small: chain[2].values.length, whole: Boolean(chain[0].full),
        dense: Boolean(undo.arrayDelta(tip, everywhere).full),
        unchanged: undo.arrayDelta(tip, tip.slice()).values.length,
      };
    """)
    assert data["roundTrip"]
    assert data["small"] == 400
    assert data["whole"] and data["dense"]
    assert data["unchanged"] == 0


def test_a_history_is_handed_back_only_to_the_revision_it_leads_to():
    data = _run("""
      const store = undo.create({backend: undo.memoryBackend(), setTimeout: (fn) => { fn(); return 0; }, clearTimeout() {}});
      const steps = {undo: [{label: 'a'}, {label: 'b'}], redo: [{label: 'c'}]};
      await store.keep('render:w1:doc', {editor: 'render', scope: 'world', world: 'w1', base: '7'}, steps);
      const ok = await store.take('render:w1:doc', '7');
      const stale = await store.take('render:w1:doc', '8');
      const after = await store.take('render:w1:doc', '7');
      await store.keep('x', {base: '1'}, {undo: [], redo: []});
      const emptyRemoved = (await store.list()).length;
      return {ok: [ok.status, ok.undo.map(s => s.label), ok.redo.map(s => s.label)],
              stale: stale.status, after: after.status, emptyRemoved};
    """)
    assert data["ok"] == ["ok", ["a", "b"], ["c"]]
    assert data["stale"] == "stale"
    assert data["after"] == "none"  # a stale record is gone, not kept for later
    assert data["emptyRemoved"] == 0


def test_caps_eviction_scoping_clear_and_debounced_writes():
    data = _run("""
      let clock = 0;
      const timers = [];
      const store = undo.create({backend: undo.memoryBackend(), totalBytes: 250000, now: () => ++clock,
        setTimeout: fn => { timers.push(fn); return timers.length; }, clearTimeout: id => { timers[id - 1] = null; }});
      const big = n => ({undo: [{blob: String(n).repeat(100000)}], redo: []});
      await store.keep('a', {scope: 'world', world: 'w1', base: '1'}, big(1));
      await store.keep('b', {scope: 'world', world: 'w2', base: '1'}, big(2));
      await store.keep('c', {scope: 'app', base: '1'}, big(3));
      await new Promise(resolve => setTimeout(resolve, 10));
      const afterEvict = (await store.list()).map(r => r.key).sort();
      const heard = [];
      store.onCleared(detail => heard.push(detail.world));
      await store.keep('d', {scope: 'world', world: 'w9', base: '1'}, {undo: [1], redo: []});
      await store.keep('e', {scope: 'scene', world: 'w9', base: '1'}, {undo: [1], redo: []});
      const pruned = await store.keepWorlds(['w2']);
      const afterPrune = (await store.list()).map(r => r.key).sort();
      await store.forgetWorld('w2');
      const afterForget = (await store.list()).map(r => r.key).sort();
      // Three quick edits cost one write, with whatever the last one built.
      let builds = 0;
      for (const n of [1, 2, 3]) store.later('f', () => { builds += 1; return {description: {base: String(n)}, stacks: {undo: [n], redo: []}}; });
      timers.filter(Boolean).forEach(fn => fn());
      await new Promise(resolve => setTimeout(resolve, 10));
      const debounced = await store.take('f', '3');
      store.later('g', () => ({description: {base: '1'}, stacks: {undo: [1], redo: []}}));
      await store.flush();
      const flushed = (await store.take('g', '1')).status;
      const cleared = await store.clear();
      const usage = await store.usage();
      return {afterEvict, afterPrune, afterForget, pruned, builds, debounced: debounced.undo,
              flushed, cleared, usage, heard};
    """)
    # The least recently kept record goes when the total passes its cap.
    assert data["afterEvict"] == ["b", "c"]
    # Pruning touches only world histories; scenes and app drafts stay.
    assert data["pruned"] == 1 and data["afterPrune"] == ["b", "c", "e"]
    assert data["afterForget"] == ["c", "e"]
    assert data["builds"] == 1 and data["debounced"] == [3]
    assert data["flushed"] == "ok"
    assert data["cleared"] == 4 and data["usage"] == {"records": 0, "bytes": 0}
    assert data["heard"] == ["w2", None]


def test_coming_back_within_the_write_delay_reads_the_waiting_history():
    """Leaving a chapter and returning within the 600 ms debounce used to read
    the older record, call it stale and delete it."""
    data = _run("""
      const timers = [];
      const store = undo.create({backend: undo.memoryBackend(),
        setTimeout: (fn, ms) => { const t = {fn, ms}; timers.push(t); return t; },
        clearTimeout: t => { const i = timers.indexOf(t); if (i >= 0) timers.splice(i, 1); }});
      const key = 'manuscript:w1:b1:ch1.md';
      const plan = (text, steps) => () => ({description: {editor: 'manuscript', scope: 'world', world: 'w1',
        base: undo.hashText(text)}, stacks: {undo: steps, redo: []}});
      store.later(key, plan('a', [1]), 600);
      await store.flush();
      store.later(key, plan('ab', [1, 2]), 600);
      const back = await store.take(key, undo.hashText('ab'));
      const left = timers.length;
      const kept = (await store.list()).map(row => [row.key, row.undo]);
      return {status: back.status, undo: back.undo, left, kept};
    """)
    assert data["status"] == "ok" and data["undo"] == [1, 2]
    assert data["left"] == 0
    assert data["kept"] == [["manuscript:w1:b1:ch1.md", 2]]


def test_clearing_waits_for_writes_already_under_way():
    """A write queued before Clear must not land after it and bring the
    history back; nor may eviction remove a history being written now."""
    data = _run("""
      const inner = undo.memoryBackend();
      const gates = [];
      const backend = {...inner, put: (meta, rows) => new Promise(resolve => gates.push(() => resolve(inner.put(meta, rows))))};
      const store = undo.create({backend, setTimeout: fn => { fn(); return 0; }, clearTimeout() {}});
      const steps = {undo: [1], redo: []};
      const first = store.keep('k', {base: '1'}, steps);
      const second = store.keep('k', {base: '2'}, steps);
      const cleared = store.clear();
      await new Promise(resolve => setTimeout(resolve, 5));
      while (gates.length) { gates.shift()(); await new Promise(resolve => setTimeout(resolve, 5)); }
      await Promise.all([first, second, cleared]);
      const afterClear = (await store.list()).map(row => row.key);
      // forgetWorld the same way.
      const third = store.keep('w', {scope: 'world', world: 'w1', base: '1'}, steps);
      const forgot = store.forgetWorld('w1');
      await new Promise(resolve => setTimeout(resolve, 5));
      while (gates.length) { gates.shift()(); await new Promise(resolve => setTimeout(resolve, 5)); }
      await Promise.all([third, forgot]);
      const afterForget = (await store.list()).map(row => row.key);
      return {afterClear, afterForget, count: await cleared};
    """)
    assert data["afterClear"] == []
    assert data["afterForget"] == []
    assert data["count"] == 1


def test_eviction_spares_a_history_with_a_write_waiting():
    data = _run("""
      let clock = 0;
      const timers = [];
      const store = undo.create({backend: undo.memoryBackend(), totalBytes: 250000, now: () => ++clock,
        setTimeout: fn => { timers.push(fn); return timers.length; }, clearTimeout: id => { timers[id - 1] = null; }});
      const big = n => ({undo: [{blob: String(n).repeat(100000)}], redo: []});
      await store.keep('a', {base: '1'}, big(1));
      await store.keep('b', {base: '1'}, big(2));
      // 'a' is being edited again: its newer write waits for its moment.
      store.later('a', () => ({description: {base: '2'}, stacks: big(4)}));
      await store.keep('c', {base: '1'}, big(3));
      await new Promise(resolve => setTimeout(resolve, 10));
      const afterEvict = (await store.list()).map(r => r.key).sort();
      return {afterEvict};
    """)
    # The oldest record not in use goes; 'a' is older but is being written.
    assert data["afterEvict"] == ["a", "c"]


def test_render_history_round_trips_through_structured_clone_and_keeps_sharing():
    data = _run("""
      const v8 = require('v8');
      const tools = require('./web/render-command-history.js');
      let value = null;
      const history = tools.create({limit: 40, apply: next => { value = next; }});
      const objects = Array.from({length: 5000}, (_, i) => ({id: 'o' + i, kind: 'rectangle', x: i % 100, y: i / 100 | 0,
        width: 2, height: 1, rotation: 0, fill: '#aa8844', stroke: '#221100', label: 'Object ' + i,
        points: [[0, 0], [1, 0], [1, 1]], layer: 'base', opacity: 1}));
      let doc = {appearance: {objects, assets: [{name: 'art', png: 'p'.repeat(200000)}]}, base: 'full'};
      for (let step = 0; step < 40; step++) {
        const next = {...doc, appearance: {...doc.appearance, objects: doc.appearance.objects.map((o, i) => i === step ? {...o, x: o.x + 1} : o)}};
        history.record('move ' + step, doc, next);
        doc = next;
      }
      const t0 = performance.now();
      const kept = undo.trim(history.entries(), {steps: 40, bytes: 48 * 1024 * 1024});
      const measured = performance.now() - t0;
      const t1 = performance.now();
      const bytes = v8.serialize({undo: kept.undo, redo: kept.redo}).length;
      const written = performance.now() - t1;
      const t2 = performance.now();
      const back = v8.deserialize(v8.serialize({undo: kept.undo, redo: kept.redo}));
      const restored = tools.create({limit: 40, apply: next => { value = next; }});
      restored.load(back);
      restored.undo(); restored.undo(); restored.undo();
      const read = performance.now() - t2;
      const sharedAfterRead = back.undo[5].after.appearance.objects[4000] === back.undo[6].before.appearance.objects[4000];
      const whole = JSON.stringify(doc).length * 41;
      return {steps: restored.state().undoCount, estimate: kept.bytes, bytes, whole, x0: value.appearance.objects[37].x,
              sharedAfterRead, measured, written, read, label: restored.state().redoLabel};
    """)
    assert data["steps"] == 37 and data["label"] == "move 37"
    assert data["x0"] == 37 % 100  # the 38th move undone
    assert data["sharedAfterRead"]
    # Forty whole copies of the sheet would be ~41x one sheet; shared, the
    # history is little more than one sheet and forty changed objects.
    assert data["bytes"] < data["whole"] / 20
    assert data["estimate"] < data["whole"] / 10
    print("render history 5,000 objects:", data)


def _manuscript(body: str) -> dict:
    return _run(f"""
      const kit = require('./web/vendor/atlas-editor.min.js');
      const log = require('./web/manuscript-undo.js');
      const plugins = [kit.history()];
      let state = kit.EditorState.create({{doc: kit.parseMarkdown('Opening line.\\n'), plugins}});
      const tracker = log.createLog(kit);
      tracker.reset(state);
      let clock = 1000;
      const dispatch = tr => {{ const before = state; state = state.apply(tr); tracker.track(tr, before, state); }};
      const type = (text, gap = 1000) => {{
        clock += gap;
        const tr = state.tr.insertText(text, state.doc.content.size - 1);
        tr.setTime(clock);
        dispatch(tr);
      }};
      const md = s => kit.serializeMarkdown(s.doc).trim();
      {textwrap.dedent(body)}
    """)


def test_a_chapter_history_replays_to_the_same_undo_and_redo():
    data = _manuscript("""
      type(' one'); type(' two'); type('!', 100); type(' three');
      kit.undo(state, dispatch);
      const before = md(state), depth = [kit.undoDepth(state), kit.redoDepth(state)];
      const record = JSON.parse(JSON.stringify(tracker.snapshot()));
      const replayed = log.replay(kit, record, plugins, kit.schema);
      const trail = [md(replayed)];
      let other = replayed;
      const run = command => command(other, tr => { other = other.apply(tr); });
      run(kit.undo); trail.push(md(other));
      run(kit.undo); trail.push(md(other));
      run(kit.redo); run(kit.redo); run(kit.redo); trail.push(md(other));
      return {before, depth, replayedDepth: [kit.undoDepth(replayed), kit.redoDepth(replayed)], trail};
    """)
    assert data["before"] == "Opening line. one two!"
    assert data["depth"] == [2, 1]
    assert data["replayedDepth"] == [2, 1]
    # 'two!' was typed in one breath: one step, as it was before the reload.
    assert data["trail"] == ["Opening line. one two!", "Opening line. one",
                             "Opening line.", "Opening line. one two! three"]


def test_a_chapter_history_folds_its_oldest_steps_and_never_replays_onto_other_text():
    data = _manuscript("""
      const small = log.createLog(kit, {maxBytes: 400});
      small.reset(state);
      const track = (tr) => { const before = state; state = state.apply(tr); small.track(tr, before, state); };
      for (let i = 0; i < 12; i++) { clock += 1000; const tr = state.tr.insertText(' w' + i, state.doc.content.size - 1); tr.setTime(clock); track(tr); }
      const record = small.snapshot();
      const replayed = log.replay(kit, record, plugins, kit.schema);
      const folded = {groups: record.done.length, sameText: md(replayed) === md(state)};
      // Undo after a reload goes back as far as what was kept, no further.
      let other = replayed;
      while (kit.undo(other, tr => { other = other.apply(tr); })) {}
      folded.oldestKept = md(other);
      // Steps that no longer apply to their starting chapter are refused.
      const broken = {...record, base: kit.parseMarkdown('Different.\\n').toJSON()};
      const refused = log.replay(kit, broken, plugins, kit.schema);
      // A change outside the history starts the log again from there.
      tracker.reset(state);
      type(' kept');
      const outside = state.tr.insertText('!', 1).setMeta('addToHistory', false);
      dispatch(outside);
      return {folded, refusedText: refused ? md(refused) : null, afterOutside: tracker.depth()};
    """)
    assert data["folded"]["sameText"]
    assert 1 < data["folded"]["groups"] < 12
    assert data["folded"]["oldestKept"].startswith("Opening line. w0")
    assert data["folded"]["oldestKept"] != "Opening line."
    # Replayed onto a different chapter it yields that other text, which the
    # editor then refuses because it does not read as the chapter does now.
    assert data["refusedText"] != "Opening line." + "".join(f" w{i}" for i in range(12))
    assert data["afterOutside"] == 0


def test_measure_a_big_chapter_history():
    data = _manuscript("""
      const words = Array.from({length: 20000}, (_, i) => 'word' + i).join(' ');
      state = kit.EditorState.create({doc: kit.parseMarkdown(words + '\\n'), plugins});
      tracker.reset(state);
      for (let i = 0; i < 100; i++) type(' more' + i);
      const v8 = require('v8');
      const t0 = performance.now();
      const record = tracker.snapshot();
      const bytes = v8.serialize(record).length;
      const t1 = performance.now();
      const replayed = log.replay(kit, v8.deserialize(v8.serialize(record)), plugins, kit.schema);
      const t2 = performance.now();
      return {bytes, write: t1 - t0, restore: t2 - t1, same: md(replayed) === md(state),
              depth: kit.undoDepth(replayed), chars: md(state).length};
    """)
    assert data["same"] and data["depth"] == 100
    print("chapter of 20,000 words, 100 undo groups:", data)


@pytest.mark.parametrize('ready_state', ['loading', 'complete'])
def test_lazy_settings_mount_binds_once_and_replacement_releases_old_handlers(ready_state):
    data = _run("""
      const fs = require('fs'), vm = require('vm');
      const target = () => {
        const listeners = new Map();
        return {
          textContent: '', disabled: false,
          addEventListener(type, fn) { const rows = listeners.get(type) || []; rows.push(fn); listeners.set(type, rows); },
          removeEventListener(type, fn) { listeners.set(type, (listeners.get(type) || []).filter(row => row !== fn)); },
          async emit(type, event = {}) { await Promise.all((listeners.get(type) || []).map(fn => fn(event))); },
          count(type) { return (listeners.get(type) || []).length; },
        };
      };
      let nodes = {}, confirmations = 0;
      const doc = {...target(), readyState: READY_STATE, getElementById: id => nodes[id]};
      const win = {...target(), document: doc};
      const context = {document: doc, window: win, module: {exports: {}}, setTimeout, clearTimeout,
        requestConfirmation: async () => { confirmations++; return true; }};
      vm.runInNewContext(fs.readFileSync('./web/persistent-undo.js', 'utf8'), context);
      const api = context.module.exports, store = api.store();
      await store.keep('kept', {base: '1'}, {undo: [1], redo: []});
      await doc.emit('DOMContentLoaded');
      const before = doc.count('click');
      const usage = target(), button = target();
      nodes = {'undo-history-usage': usage, 'btn-clear-undo-history': button};
      await win.emit('atlas:settings-mounted');
      await store.usage();
      const initial = usage.textContent;
      await win.emit('atlas:settings-mounted');
      await win.emit('atlas:settings-mounted');
      const handlers = [button.count('click'), doc.count('click')];
      await button.emit('click');
      const cleared = usage.textContent;
      const replacement = target(), newUsage = target();
      nodes = {'undo-history-usage': newUsage, 'btn-clear-undo-history': replacement};
      await win.emit('atlas:settings-mounted');
      await store.usage();
      await store.keep('next', {base: '2'}, {undo: [2], redo: []});
      await doc.emit('click', {target: {closest: () => true}});
      await store.usage();
      await replacement.emit('click');
      return {before, initial, handlers, cleared, confirmations,
        replacementHandlers: [button.count('click'), replacement.count('click'), doc.count('click')],
        replacementCleared: newUsage.textContent, remaining: (await store.list()).length};
    """.replace('READY_STATE', json.dumps(ready_state)))
    assert data['before'] == 0
    assert data['initial'].startswith('1 undo history kept')
    assert data['handlers'] == [1, 1]
    assert data['cleared'].startswith('Cleared 1 undo history')
    assert data['confirmations'] == 2
    assert data['replacementHandlers'] == [0, 1, 1]
    assert data['replacementCleared'].startswith('Cleared 1 undo history')
    assert data['remaining'] == 0
