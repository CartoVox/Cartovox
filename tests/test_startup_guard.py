"""The boot guard tells an author when the app failed to start. It has to be
right about that in both directions.

It was not. "ResizeObserver loop completed with undelivered notifications" is
the browser saying an observer callback resized something and the loop ran
out of budget for that frame; the next frame delivers the rest and nothing is
lost. Browsers report it as a window `error` event, so the guard counted it
as a boot fault and put "CartoVox could not finish loading" over an app that
had loaded perfectly well -- a modal that swallows every click behind it.

It showed up as a browser test that failed about half the time on a busy
startup, which is exactly how an author would have met it.

These run the guard itself rather than grepping for it, because the bug was
in what the code did with an event, not in whether a word appeared in a file.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "web" / "index.html"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise the boot guard")


def _guard_source() -> str:
    """The inline boot guard, lifted out of the page it is inlined into."""
    blocks = re.findall(r"<script\b[^>]*>(.*?)</script>", INDEX.read_text(
        encoding="utf-8"), re.DOTALL)
    found = [block for block in blocks if "atlas-startup-reload" in block]
    assert len(found) == 1, (
        "expected exactly one inline boot guard; found "
        f"{len(found)}. If it moved, this test has to follow it.")
    return found[0]


# Enough of a browser for the guard to run in: event targets that dispatch,
# a dialog that records whether it was shown, and an ErrorEvent that is a
# distinct type, since the guard turns on `instanceof ErrorEvent`.
HARNESS = """
class Ev {
  constructor(type, props = {}) { this.type = type; Object.assign(this, props); }
}
class ErrorEvent extends Ev {}
class Target {
  constructor() { this.handlers = {}; }
  addEventListener(type, fn) { (this.handlers[type] ||= []).push(fn); }
  removeEventListener(type, fn) {
    this.handlers[type] = (this.handlers[type] || []).filter(h => h !== fn);
  }
  dispatchEvent(event) {
    for (const fn of [...(this.handlers[event.type] || [])]) fn(event);
  }
}
const dialog = new Target();
dialog.open = false;
dialog.showModal = () => { dialog.open = true; dialog.shown = (dialog.shown || 0) + 1; };
const reload = new Target();
reload.focus = () => {};
const nodes = {'atlas-startup-error': dialog, 'atlas-startup-reload': reload};
const window = new Target();
const document = new Target();
document.getElementById = id => nodes[id] || null;
document.documentElement = {
  attributes: {},
  setAttribute(name, value) { this.attributes[name] = value; },
  removeAttribute(name) { delete this.attributes[name]; },
};
globalThis.window = window;
globalThis.document = document;
globalThis.ErrorEvent = ErrorEvent;
"""


def _run(script: str):
    source = textwrap.dedent(f"""
        {HARNESS}
        {_guard_source()}
        document.dispatchEvent(new Ev('DOMContentLoaded'));
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_a_resize_observer_loop_notice_is_not_a_failure_to_start():
    """The bug, held directly. Both wordings browsers use for it, because the
    guard matches on the part they share."""
    for message in (
        "ResizeObserver loop completed with undelivered notifications.",
        "ResizeObserver loop limit exceeded",
    ):
        opened = _run(f"""
          window.dispatchEvent(new ErrorEvent('error', {{message: {json.dumps(message)}}}));
          return document.getElementById('atlas-startup-error').open;
        """)
        assert opened is False, f"{message!r} put a failure modal over a working app"


def test_a_real_boot_fault_still_says_so():
    """The other direction, which is the whole reason the guard exists: the
    fix must not have bought quiet by going silent."""
    result = _run("""
      const out = {};
      window.dispatchEvent(new ErrorEvent('error', {
        message: "Cannot read properties of undefined (reading 'create')"}));
      out.uncaught = document.getElementById('atlas-startup-error').open;
      return out;
    """)
    assert result["uncaught"] is True

    # A script that never arrived: the event has no message at all, so a
    # guard that only read messages would let a missing module through.
    assert _run("""
      window.dispatchEvent(new Ev('error', {target: {tagName: 'SCRIPT',
                                                     src: 'app.js'}}));
      return document.getElementById('atlas-startup-error').open;
    """) is True

    assert _run("""
      window.dispatchEvent(new Ev('unhandledrejection', {reason: new Error('nope')}));
      return document.getElementById('atlas-startup-error').open;
    """) is True

    assert _run("""
      window.dispatchEvent(new Ev('atlas:startup-failed', {}));
      return document.getElementById('atlas-startup-error').open;
    """) is True


def test_an_optional_image_was_never_a_boot_fault():
    """A decorative asset that 404s is not a reason to stop the app."""
    assert _run("""
      window.dispatchEvent(new Ev('error', {target: {tagName: 'IMG',
                                                     src: 'brand-logo.png'}}));
      return document.getElementById('atlas-startup-error').open;
    """) is False


def test_once_the_app_is_running_its_errors_belong_to_its_own_recovery():
    """After `atlas:ready` the guard stands down, so a failed save later on
    raises the dialog that knows what to say about saving."""
    assert _run("""
      window.dispatchEvent(new Ev('atlas:ready'));
      window.dispatchEvent(new ErrorEvent('error', {message: 'much later'}));
      window.dispatchEvent(new Ev('unhandledrejection', {reason: new Error('later')}));
      return document.getElementById('atlas-startup-error').open;
    """) is False
