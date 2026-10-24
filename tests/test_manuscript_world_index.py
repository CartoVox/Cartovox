"""The Manuscript's World panel searches the world as it is after a rebuild.

A hands-on report (24 October 2026): after a story pin named "Lantern
Observatory" was rebuilt into the world, Find places found it and the
panel's search answered "Nothing in the world or the vault answers to
'Lantern Observatory'". The panel kept the index it had read before the
rebuild for as long as the world stayed open.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _run(script):
    source = textwrap.dedent(f"""
        const Store = require({json.dumps((ROOT / 'web' / 'manuscript-store.js').as_posix())});
        (async () => {{ {script} }})().then(value => process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


HARNESS = """
    const state = { activeWorldId: 'w', activeWorldData: { active_revision: 'before' } };
    let entries = [{ id: 'cities:C1', name: 'Westhaven' }];
    let failing = false;
    const calls = [];
    const request = async url => {
      calls.push(url);
      if (failing) return { ok: false, status: 500, json: async () => ({ error: 'busy' }) };
      return { ok: true, status: 200, json: async () => ({ entries, targets: [] }) };
    };
    const view = { worldId: 'w', gazetteer: null, gazetteerWorld: null };
    const store = Store.create({ view, hub: {}, deps: { state, request, storage: null,
      announceInteraction() {}, schedule: setTimeout, cancel: clearTimeout, now: Date.now },
      activePane: () => ({ slot: {} }), otherPane: () => ({ slot: {} }) });
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_rebuild_makes_the_panel_read_the_world_names_again():
    result = _run(HARNESS + """
        await Promise.all([store.loadGazetteer(), store.loadLinkTargets()]);
        await store.loadGazetteer();
        const fresh = !store.worldIndexStale();
        const reads = calls.length;
        // The rebuild placed the pin; the world now has a new revision.
        entries = [...entries, { id: 'powers:P1', name: 'Lantern Observatory' }];
        state.activeWorldData.active_revision = 'after';
        const stale = store.worldIndexStale();
        const index = await store.loadGazetteer();
        return { fresh, reads, stale, names: index.entries.map(row => row.name) };
    """)
    assert result["fresh"] and result["reads"] == 2
    assert result["stale"]
    assert "Lantern Observatory" in result["names"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_failed_read_is_not_retried_on_every_keystroke_for_the_same_revision():
    result = _run(HARNESS + """
        await Promise.all([store.loadGazetteer(), store.loadLinkTargets()]);
        state.activeWorldData.active_revision = 'after';
        failing = true;
        await Promise.all([store.loadGazetteer(), store.loadLinkTargets()]);
        // The index from before stays searchable, and is not asked for again.
        return { stale: store.worldIndexStale(), names: view.gazetteer.entries.map(row => row.name) };
    """)
    assert not result["stale"] and result["names"] == ["Westhaven"]
