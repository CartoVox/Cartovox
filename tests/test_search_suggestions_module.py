"""A search asks about the reading's suggestions that are not applied yet.

The tester typed "a large desert in the center of the continent", searched
straight away, and never saw a desert: the reading offered the placed
climate with an Apply, and nothing changes until the author presses it.
Search candidates now offers "Apply N suggestions and search" or "Search
without them", listing what they are (web/search-suggestions.js).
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

CUES = [
    {"field": "climate_zones.desert.centre", "value": {"climate": "desert"},
     "label": "a large desert across the centre of the largest continent",
     "evidence": "A large desert in the center of the continent", "agrees": False},
    {"field": "climate_zones.wet.south", "value": {"climate": "wet"},
     "label": "a wet, green country across the south of the largest continent",
     "evidence": "Prefer: jungle in the south", "source": "rules",
     "rules": ["Prefer: jungle in the south"], "agrees": False},
]


def _run(script, cues=CUES, waiting=False):
    module = (ROOT / "web" / "search-suggestions.js").as_posix()
    source = textwrap.dedent("""
        const api = require(%s);
        const log = [];
        function element(id, tag='button') {
          const listeners = {};
          const classes = new Set(id === 'search-suggestions-modal' ? ['hidden'] : []);
          return {
            id, tagName: tag.toUpperCase(), textContent: '', disabled: false, children: [],
            attributes: {},
            classList: {add: c => classes.add(c), remove: c => classes.delete(c),
                        contains: c => classes.has(c)},
            setAttribute(name, value) { this.attributes[name] = String(value); },
            getAttribute(name) { return this.attributes[name] ?? null; },
            appendChild(child) { this.children.push(child); },
            addEventListener(type, handler) { (listeners[type] ||= []).push(handler); },
            removeEventListener() {},
            focus() { log.push('focus ' + id); },
            closest(selector) { return selector.includes('#' + id) ? this : null; },
            click() {
              const event = {target: this, defaultPrevented: false, stopped: false,
                preventDefault() { this.defaultPrevented = true; },
                stopImmediatePropagation() { this.stopped = true; }};
              for (const handler of documentListeners.click || []) handler(event);
              if (event.stopped) { log.push('held ' + id); return; }
              for (const handler of listeners.click || []) handler(event);
              log.push('clicked ' + id);
            },
          };
        }
        const documentListeners = {};
        const ids = ['btn-create-to-candidates', 'btn-roll-batch', 'search-suggestions-modal',
          'search-suggestions-list', 'search-suggestions-title', 'btn-apply-suggestions-search',
          'btn-search-without-suggestions', 'btn-search-suggestions-close'];
        const nodes = Object.fromEntries(ids.map(id => [id, element(id)]));
        const document = {
          getElementById: id => nodes[id] || null,
          createElement: tag => ({tagName: tag, textContent: ''}),
          addEventListener(type, handler) { (documentListeners[type] ||= []).push(handler); },
          removeEventListener() {},
        };
        let cues = %s;
        let waiting = %s;
        const brief = {
          readingPending: () => waiting,
          unappliedCues: () => waiting ? [] : cues,
          pendingSuggestions: async () => { waiting = false; return cues; },
          applyAllCues: async () => { log.push('applied ' + cues.length); cues = []; return 2; },
        };
        const controller = api.create({document, brief: () => brief}).init();
        const settle = () => new Promise(resolve => setTimeout(resolve, 0));
        const listed = () => nodes['search-suggestions-list'].children.map(item => item.textContent);
        (async () => {
          %s
        })().catch(error => { console.error(error); process.exit(1); });
    """) % (json.dumps(module), json.dumps(cues), json.dumps(waiting), script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_the_list_names_what_was_written_and_what_it_would_set():
    from_text, from_rule = _run("""
      console.log(JSON.stringify(%s.map(api.describe)));
    """ % json.dumps(CUES))
    assert from_text == ("“A large desert in the center of the continent” → a large "
                         "desert across the centre of the largest continent")
    assert from_rule == ("a wet, green country across the south of the largest "
                         "continent (from “Prefer: jungle in the south”)")
    assert _run("console.log(JSON.stringify([api.applyLabel(1), api.applyLabel(2)]))") == [
        "Apply 1 suggestion and search", "Apply 2 suggestions and search"]


def test_search_candidates_asks_then_applies_and_searches():
    result = _run("""
      nodes['btn-create-to-candidates'].click();
      await settle();
      const asked = {open: controller.isOpen(), list: listed(),
        label: nodes['btn-apply-suggestions-search'].textContent, log: [...log]};
      nodes['btn-apply-suggestions-search'].click();
      await settle();
      console.log(JSON.stringify({asked, open: controller.isOpen(), log}));
    """)
    asked = result["asked"]
    assert asked["open"] is True and len(asked["list"]) == 2
    assert asked["label"] == "Apply 2 suggestions and search"
    # Search candidates opened the Candidates step as it always did, and
    # the search is what is asked about.
    assert asked["log"] == ["clicked btn-create-to-candidates",
                            "focus btn-apply-suggestions-search"]
    assert result["open"] is False
    # Applied first, then the search itself.
    tail = result["log"][result["log"].index("applied 2"):]
    assert tail == ["applied 2", "clicked btn-apply-suggestions-search",
                    "clicked btn-roll-batch"]


def test_the_search_button_waits_for_the_answer():
    result = _run("""
      nodes['btn-roll-batch'].click();
      await settle();
      const asked = [...log];
      nodes['btn-apply-suggestions-search'].click();
      await settle();
      console.log(JSON.stringify({asked, log}));
    """)
    assert result["asked"] == ["held btn-roll-batch", "focus btn-apply-suggestions-search"]
    assert result["log"][-2:] == ["clicked btn-apply-suggestions-search",
                                  "clicked btn-roll-batch"]


def test_searching_without_them_searches_and_does_not_ask_again_for_the_same_set():
    result = _run("""
      nodes['btn-roll-batch'].click();
      await settle();
      nodes['btn-search-without-suggestions'].click();
      await settle();
      const first = [...log];
      log.length = 0;
      nodes['btn-roll-batch'].click();
      await settle();
      console.log(JSON.stringify({first, again: log, open: controller.isOpen()}));
    """)
    assert "applied 2" not in result["first"]
    assert "clicked btn-roll-batch" in result["first"]
    assert result["again"] == ["clicked btn-roll-batch"]
    assert result["open"] is False


def test_closing_does_nothing_and_nothing_is_held_when_there_is_nothing_to_ask():
    closed = _run("""
      nodes['btn-create-to-candidates'].click();
      await settle();
      nodes['btn-search-suggestions-close'].click();
      await settle();
      console.log(JSON.stringify({open: controller.isOpen(), log}));
    """)
    assert closed["open"] is False
    # Closed: the step opened, and nothing was searched.
    assert "clicked btn-roll-batch" not in closed["log"]
    assert "clicked btn-create-to-candidates" in closed["log"]
    quiet = _run("""
      nodes['btn-create-to-candidates'].click();
      console.log(JSON.stringify(log));
    """, cues=[])
    # Synchronous: the step opens in the same click, as it always did.
    assert quiet == ["clicked btn-create-to-candidates"]


def test_a_reading_still_to_come_is_read_before_the_search_starts():
    result = _run("""
      nodes['btn-create-to-candidates'].click();
      await settle();
      console.log(JSON.stringify({open: controller.isOpen(), list: listed()}));
    """, waiting=True)
    assert result["open"] is True and len(result["list"]) == 2
