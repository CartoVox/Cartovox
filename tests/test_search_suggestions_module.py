"""Search candidates always searches, with the description's words applied.

The words apply as they are typed (world-brief.js liveApply), so a search
no longer asks "Apply these suggestions first?". What is left is the gate
(web/search-suggestions.js): a search started inside the reading's short
delay waits for it, and Describe's "Search candidates" starts the search on
the step it opens -- it used to stop on an idle "Ready to search" grid that
needed a second press.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _run(script, waiting=False, scanning=False):
    module = (ROOT / "web" / "search-suggestions.js").as_posix()
    source = textwrap.dedent("""
        const api = require(%s);
        const log = [];
        const documentListeners = {};
        function element(id) {
          const listeners = {};
          return {
            id, disabled: false, attributes: {},
            getAttribute(name) { return this.attributes[name] ?? null; },
            addEventListener(type, handler) { (listeners[type] ||= []).push(handler); },
            removeEventListener() {},
            closest(selector) { return selector.includes('#' + id) ? this : null; },
            click() {
              const event = {target: this, stopped: false,
                preventDefault() {}, stopImmediatePropagation() { this.stopped = true; }};
              for (const handler of documentListeners.click || []) handler(event);
              if (event.stopped) { log.push('held ' + id); return; }
              for (const handler of listeners.click || []) handler(event);
              log.push('clicked ' + id);
            },
          };
        }
        const nodes = Object.fromEntries(['btn-create-to-candidates', 'btn-roll-batch']
          .map(id => [id, element(id)]));
        const document = {
          getElementById: id => nodes[id] || null,
          addEventListener(type, handler) { (documentListeners[type] ||= []).push(handler); },
          removeEventListener() {},
        };
        let waiting = %s;
        let scanning = %s;
        const brief = {
          readingPending: () => waiting,
          liveBusy: () => false,
          settled: async () => { log.push('settled'); waiting = false; return true; },
        };
        const controller = api.create({document, brief: () => brief,
          scanning: () => scanning}).init();
        const settle = () => new Promise(resolve => setTimeout(resolve, 0));
        (async () => {
          %s
        })().catch(error => { console.error(error); process.exit(1); });
    """) % (json.dumps(module), json.dumps(waiting), json.dumps(scanning), script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_search_candidates_on_describe_starts_the_search_in_one_press():
    log = _run("""
      nodes['btn-create-to-candidates'].click();
      await settle(); await settle();
      console.log(JSON.stringify(log));
    """)
    # The step opens as it always did, the reading settles, and the
    # Candidates step's own search runs: no idle "Ready to search" grid.
    assert log == ["clicked btn-create-to-candidates", "settled", "clicked btn-roll-batch"]


def test_a_search_started_inside_the_reading_delay_waits_for_it():
    log = _run("""
      nodes['btn-roll-batch'].click();
      await settle(); await settle();
      console.log(JSON.stringify(log));
    """, waiting=True)
    # The gate asks the reading to settle as it holds the click.
    assert log == ["settled", "held btn-roll-batch", "clicked btn-roll-batch"]


def test_nothing_is_held_when_the_reading_has_caught_up():
    log = _run("""
      nodes['btn-roll-batch'].click();
      await settle();
      console.log(JSON.stringify(log));
    """)
    assert log == ["clicked btn-roll-batch"]


def test_describe_does_not_start_a_second_search_while_one_runs():
    log = _run("""
      nodes['btn-create-to-candidates'].click();
      await settle(); await settle();
      console.log(JSON.stringify(log));
    """, scanning=True)
    assert log == ["clicked btn-create-to-candidates", "settled"]


def test_a_disabled_search_button_is_left_alone():
    log = _run("""
      nodes['btn-roll-batch'].disabled = true;
      nodes['btn-create-to-candidates'].click();
      await settle(); await settle();
      console.log(JSON.stringify(log));
    """)
    assert log == ["clicked btn-create-to-candidates", "settled"]
