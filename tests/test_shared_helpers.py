"""One copy of the small helpers every browser module wants (web/shared-helpers.js).

The work tracker, the confirm-then-act wrapper, the app-state reader, the
blob download and a few pure functions used to be pasted into each module
that needed them, in several subtly different spellings. These tests hold
the single behaviour, and hold every page to loading it before its users.
"""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
PAGES = ("index.html", "scene-studio.html", "settlement-import.html")


def _run(script):
    source = textwrap.dedent(f"""
        const helpers = require({json.dumps((WEB / "shared-helpers.js").as_posix())});
        (async () => {{ {script} }})().then(
          value => process.stdout.write(JSON.stringify(value)),
          error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_track_work_runs_the_task_without_a_tracker_and_hands_to_one_when_present():
    result = _run("""
      const plain = await helpers.trackWork(() => 'ran', {control: 'x'});
      const promised = await helpers.trackWork(Promise.resolve('already under way'));
      const calls = [];
      globalThis.document = {name: 'page'};
      globalThis.window = {AtlasInteractionState: {track(doc, task, options) {
        calls.push([doc && doc.name, options && options.control]);
        return task();
      }}};
      const tracked = await helpers.trackWork(() => 'tracked', {control: 'a'});
      await helpers.trackWork(() => null, {control: 'b'}, {name: 'given'});
      await helpers.trackWork(() => null, {control: 'c'}, undefined);
      return {plain, promised, tracked, calls};
    """)
    assert result == {
        "plain": "ran",
        "promised": "already under way",
        "tracked": "tracked",
        # The page document unless a module passes its own -- and a passed
        # value is used as passed, even when it is undefined.
        "calls": [["page", "a"], ["given", "b"], [None, "c"]],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_confirm_then_acts_only_on_a_yes_and_falls_back_to_the_page_dialog():
    result = _run("""
      const acted = [];
      const settle = () => new Promise(resolve => setTimeout(resolve, 0));
      helpers.confirmThen(async () => true, {title: 'yes'}, () => acted.push('yes'));
      helpers.confirmThen(async () => false, {title: 'no'}, () => acted.push('no'));
      helpers.confirmThen(null, {title: 'unasked'}, () => acted.push('unasked'));
      globalThis.requestConfirmation = options => options.title === 'global';
      helpers.confirmThen(undefined, {title: 'global'}, () => acted.push('global'));
      helpers.confirmThen(undefined, {title: 'refused'}, () => acted.push('refused'));
      await settle();
      return acted;
    """)
    # With no dialog at all (a headless test) the action runs unasked, and at
    # once; an answered question acts only on a yes.
    assert result == ["unasked", "yes", "global"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_pure_helpers_and_the_blob_download():
    result = _run("""
      const events = [];
      const doc = {
        body: {append: node => events.push(['append', node.download])},
        createElement: tag => ({tag, click() { events.push(['click', this.href]); },
                                remove() { events.push(['remove']); }}),
      };
      const URL = {createObjectURL: () => 'blob:1',
                   revokeObjectURL: url => events.push(['revoke', url])};
      helpers.saveBlob('data', 'a.json', {document: doc, URL, revokeAfterMs: 0});
      helpers.saveBlob('data', 'b.json', {document: doc, URL, attach: false, revokeAfterMs: 0});
      await new Promise(resolve => setTimeout(resolve, 5));
      const source = {a: [1, {b: 2}]};
      const copy = helpers.cloneJson(source);
      return {
        events,
        clamp: [helpers.clamp(5, 0, 1), helpers.clamp(-5, 0, 1), helpers.clamp(0.5, 0, 1)],
        copy, separate: copy.a !== source.a,
        filename: helpers.safeFilename(' The: Known/Coast? '),
        state: helpers.appState(),
        frozen: Object.isFrozen(helpers),
      };
    """)
    assert result["events"] == [
        ["append", "a.json"], ["click", "blob:1"], ["remove"],
        ["click", "blob:1"],
        ["revoke", "blob:1"], ["revoke", "blob:1"],
    ]
    assert result["clamp"] == [1, 0, 0.5]
    assert result["copy"] == {"a": [1, {"b": 2}]} and result["separate"]
    assert result["filename"] == "The  Known Coast"
    assert result["state"] == {}
    assert result["frozen"]


def _scripts(page):
    return re.findall(r'<script[^>]*\bsrc="/?([^"]+\.js)"', (WEB / page).read_text(encoding="utf-8"))


def test_every_page_loads_the_helpers_before_any_module_that_uses_them():
    for page in PAGES:
        scripts = _scripts(page)
        assert "shared-helpers.js" in scripts, page
        first = scripts.index("shared-helpers.js")
        users = [name for name in scripts
                 if (WEB / name).exists() and name != "shared-helpers.js"
                 and "AtlasHelpers" in (WEB / name).read_text(encoding="utf-8")]
        assert users, page
        assert all(scripts.index(name) > first for name in users), page


def test_modules_do_not_grow_their_own_copies_again():
    # The six spellings of the tracker wrapper and the confirm-then-act body
    # that shared-helpers.js replaced. A module that needs one reaches for
    # AtlasHelpers instead.
    copies = []
    for path in sorted(WEB.glob("*.js")):
        if path.name == "shared-helpers.js":
            continue
        source = path.read_text(encoding="utf-8")
        if re.search(r"const trackWork\s*=\s*\(task,\s*options\)\s*=>\s*\(?\s*"
                     r"(?:typeof window !== 'undefined'\s*&&\s*)?"
                     r"window\.AtlasInteractionState\?\.track", source):
            copies.append((path.name, "trackWork"))
        if "Promise.resolve(ask(options)).then((ok) => { if (ok) action(); });" in source:
            copies.append((path.name, "confirmThen"))
    assert copies == []
