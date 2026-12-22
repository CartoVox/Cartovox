"""The region versions of an imported map belong to the map they were read from."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "web" / "region-import.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

PAGE = """
const elements = {};
const element = id => elements[id] ??= {id, dataset: {}, hidden: true, value: '', innerHTML: '', textContent: '',
  style: {}, setAttribute() {}, removeAttribute() {}, querySelector: () => null, querySelectorAll: () => [],
  addEventListener() {}};
const calls = [];
const answers = {
  '/api/region-world/host': {world_id: 'host-1'},
  '/api/worlds/host-1/region-world/candidates': {label: '50 mi', drawing: 'abc', towns: 0, rivers: 0,
    not_carried: {roads: 3}, candidates: [{version: 1, lat: 1, lon: 2, variant: 0, character: 'yours',
      peak_m: 900, temperature_c: 10, precipitation_mm: 800}]},
  '/api/worlds/host-1/region-world': {status: 'ready'},
};
const win = {
  state: {terrainImportUpload: {name: 'm.png', upload_id: 'u1',
    interpretation: {confirmed: true, sea_level: 0.4, region_world: {width: 50, height: 50, unit: 'mi'}}}},
  fetch: async (url, options) => {
    if (url.startsWith('/api/generate/status')) return {ok: true, json: async () => ({status: 'completed'})};
    calls.push(url);
    return {ok: true, json: async () => answers[url] || {}};
  },
  setTimeout: done => { setImmediate(done); return 1; }, clearTimeout() {}, AtlasEditorBridge: {},
};
globalThis.AtlasUnits = {format: (_kind, value) => String(value)};
const page = require(MODULE).create({getElementById: element}, win);
element('tab-explorer').dataset.createView = 'choices';
"""


def run(script):
    source = PAGE.replace("MODULE", json.dumps(MODULE.as_posix())) + \
        "(async () => {" + script + "})().catch(error => { console.error(error); process.exit(1); });"
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_corrected_coastline_clears_the_versions_of_the_old_one():
    seen = run("""
      page.sync(); await page.find();
      const before = page.state().found.candidates.length;
      const note = element('import-region-note').textContent;
      page.sync(); const kept = Boolean(page.state().found);
      win.state.terrainImportUpload.interpretation.sea_level = 0.5;
      page.sync();
      console.log(JSON.stringify({before, note, kept, after: page.state().found, build: element('import-region-build').hidden}));
    """)
    assert seen["before"] == 1 and seen["kept"] is True
    assert "borders, roads and other names do not" in seen["note"]
    assert seen["after"] is None and seen["build"] is True


def test_build_never_uses_versions_of_another_map():
    calls = run("""
      page.sync(); await page.find(); page.choose(0);
      win.state.terrainImportUpload = {...win.state.terrainImportUpload, upload_id: 'u2'};
      calls.length = 0; await page.build();
      console.log(JSON.stringify(calls));
    """)
    assert calls == []
