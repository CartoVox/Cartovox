"""The sculpt editor owns its mount and asynchronous work without losing drafts."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='node is required')


def test_editor_repeat_init_dispose_and_late_completions():
    script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const document = new EventTarget(), window = new EventTarget();
const image = new EventTarget();
document.getElementById = id => id === 'active-map-img' ? image : null;
document.querySelectorAll = () => [];
document.querySelector = () => null;
let mounts = 0, unmounts = 0, events = 0, callbacks = 0, undoCallback;
const timers = new Map(), frames = new Map(); let next = 0;
const fetches = [];
window.AtlasSculptWorkspace = {mount() { mounts++; return {dispose() { unmounts++; }}; }};
window.AtlasPersistentUndo = {store() { return {onCleared(callback) {
  undoCallback = callback; return () => { undoCallback = null; };
}}; }};
window.requestAnimationFrame = fn => { frames.set(++next, fn); return next; };
window.cancelAnimationFrame = id => frames.delete(id);
const sandbox = {window, document, console, AbortController, DOMException, structuredClone,
  setTimeout: fn => { timers.set(++next, fn); return next; },
  clearTimeout: id => timers.delete(id),
  fetch: (url, options) => new Promise(resolve => fetches.push({url, options, resolve})),
};
vm.createContext(sandbox);
const Editor = vm.runInContext(fs.readFileSync(EDITOR, 'utf8') + ';MapEditor', sandbox);
Editor.prototype.refreshUnitLabels = () => {};
Editor.prototype.updateToolControls = () => {};
Editor.prototype.handleMapPointerDown = () => events++;
const editor = new Editor();
editor.init(); editor.init();
image.dispatchEvent(new Event('pointerdown'));
assert.equal(events, 1); assert.equal(mounts, 1);
editor.pendingEdits.elevation_nudges.push({id: 'draft'});
editor.history.push({id: 'undo'}); editor.redoStack.push({id: 'redo'});
editor.appliedEdits = [{id: 'kept-applied'}]; editor.appliedBaseline = [{id: 'baseline'}];
const draft = JSON.stringify([editor.pendingEdits, editor.history, editor.redoStack,
  editor.appliedEdits, editor.appliedBaseline]);
editor.currentWorldId = 'world';
const loading = editor.loadAppliedEdits();
assert.equal(fetches.length, 1);
editor.later(() => callbacks++, 1); editor.nextFrame(() => callbacks++);
const lateTimers = [...timers.values()], lateFrames = [...frames.values()];
const staleUndo = undoCallback;
editor.dispose(); editor.dispose();
assert.equal(unmounts, 1); assert.equal(undoCallback, null);
assert.equal(timers.size, 0); assert.equal(frames.size, 0);
assert.equal(fetches[0].options.signal.aborted, true);
image.dispatchEvent(new Event('pointerdown')); assert.equal(events, 1);
editor.init(); editor.init();
image.dispatchEvent(new Event('pointerdown')); assert.equal(events, 2);
assert.equal(mounts, 2);
for (const callback of [...lateTimers, ...lateFrames]) callback();
staleUndo({world: 'world'});
assert.equal(callbacks, 0);
fetches[0].resolve({ok: true, json: async () => ({operations: [{id: 'late'}]})});
(async () => {
  await loading;
  assert.equal(JSON.stringify([editor.pendingEdits, editor.history, editor.redoStack,
    editor.appliedEdits, editor.appliedBaseline]), draft);
  // The response may have arrived while its body is still in flight.
  const bodyLoading = editor.loadAppliedEdits();
  let finishBody;
  fetches[1].resolve({ok: true, json: () => new Promise(resolve => {finishBody = resolve;})});
  for (let i = 0; i < 5; i++) await Promise.resolve();
  assert.equal(typeof finishBody, 'function');
  editor.dispose(); editor.init();
  assert.equal(fetches[1].options.signal.aborted, true);
  finishBody({operations: [{id: 'late-body'}]});
  await bodyLoading;
  assert.equal(JSON.stringify([editor.pendingEdits, editor.history, editor.redoStack,
    editor.appliedEdits, editor.appliedBaseline]), draft);
  // A dismissed/reopened editor must not continue a stale author dialog:
  // the story pin's one form, answered after the editor was remounted,
  // neither saves nor stages anything.
  let answer, prompts = 0;
  const formNode = () => ({append() {}, focus() {}, value: 'Old pin', checked: false});
  document.createElement = formNode;
  window.AtlasEditorBridge = {requestConfirmation() {
    prompts++; return new Promise(resolve => {answer = resolve;});
  }};
  const requests = fetches.length;
  const prompting = editor.promptStoryPin(1, 2);
  editor.dispose(); editor.init(); answer(true); await prompting;
  assert.equal(prompts, 1);
  assert.equal(editor.pendingEdits.custom_pois.length, 0);
  assert.equal(fetches.length, requests);
  let highlights = 0;
  editor.syncPreviewOverlay = () => {};
  editor.pickReachKm = () => 0;
  editor.renderFeatureSelection = () => highlights++;
  const selecting = editor.selectFeatureAt(1, 2);
  const selectionFetch = fetches.at(-1);
  editor.dispose(); editor.init();
  selectionFetch.resolve({ok: true, json: async () => ({
    editable_features: [{id: 'stale-region'}], coordinates: {},
  })});
  await selecting;
  assert.equal(editor.selectedFeature, null);
  assert.equal(highlights, 0);
  // Rebuilding an offer removes its old button listener immediately and
  // keeps a single transient owner, separate from the permanent listeners.
  const stableListeners = editor._listeners.length;
  let draftClicks = 0;
  const originalGet = document.getElementById;
  document.getElementById = id => id === 'btn-build-draft'
    ? {click() {draftClicks++;}} : originalGet(id);
  document.createElement = () => Object.assign(new EventTarget(), {
    children: [], appendChild(child) {this.children.push(child);},
  });
  const offers = [];
  for (let i = 0; i < 200; i++) offers.push(editor.renderComparisonDraftOffer());
  assert.equal(editor._listeners.length, stableListeners);
  assert.equal(editor._transientListeners.size, 1);
  for (const offer of offers.slice(0, -1)) offer.children[0].dispatchEvent(new Event('click'));
  assert.equal(draftClicks, 0);
  offers.at(-1).children[0].dispatchEvent(new Event('click'));
  assert.equal(draftClicks, 1);
  editor.dispose();
  offers.at(-1).children[0].dispatchEvent(new Event('click'));
  assert.equal(draftClicks, 1);
  assert.equal(editor._transientListeners.size, 0);
  document.getElementById = originalGet;
  editor.init();
  // Genuine errors retain their original identity on the active lifetime.
  const transport = sandbox.fetch;
  const transportError = new Error('transport failed');
  sandbox.fetch = async () => {throw transportError;};
  await assert.rejects(editor.request('/read'), error => error === transportError);
  const bodyError = new Error('body failed');
  sandbox.fetch = async () => ({json: async () => {throw bodyError;}});
  const damaged = await editor.request('/read');
  await assert.rejects(damaged.json(), error => error === bodyError);
  assert.equal(editor._requests.size, 0);
  // Browser cancellation cannot roll back a save already accepted upstream.
  let acceptedSaves = 0, finishSave;
  sandbox.fetch = () => {acceptedSaves++; return new Promise(resolve => {finishSave = resolve;});};
  const saving = editor.request('/save', {method: 'POST'});
  editor.dispose();
  finishSave({ok: true, json: async () => ({saved: true})});
  await assert.rejects(saving, error => error.name === 'AbortError');
  assert.equal(acceptedSaves, 1);
  sandbox.fetch = transport;
  editor.dispose();
  assert.equal(undoCallback, null);
  console.log('lifecycle checks passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
'''.replace('EDITOR', json.dumps(str(ROOT / 'web/editor.js')))
    result = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert 'lifecycle checks passed' in result.stdout
