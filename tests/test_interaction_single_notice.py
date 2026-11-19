"""One held "still working" notice for one wait (board item 54, re-audit #10).

Opening the example ran the world's own open inside it, and each held its
own notice: "Still opening the example world" stacked over "Still opening
this world". A wait inside another is said by the outer one alone.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "interaction-state.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

SCRIPT = """
const states = require(%s);
const shown = [];
function makeNode() {
  const values = new Set();
  return {attrs: {}, children: [], style: {removeProperty() {}},
    classList: {add: v => values.add(v), remove: v => values.delete(v),
                toggle(v, f) { f ? values.add(v) : values.delete(v); }, contains: v => values.has(v)},
    setAttribute(name, value) { this.attrs[name] = value; },
    appendChild(child) { this.children.push(child); },
    querySelector() { return null; },
    remove() { shown.splice(shown.indexOf(this), 1); },
    set innerHTML(html) { this.html = html; shown.push(this); }};
}
const doc = {body: makeNode(), createElement: makeNode, getElementById: () => null,
             querySelectorAll: () => []};
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const titles = () => shown.map(row => (row.html.match(/<strong[^>]*>([^<]*)</) || [])[1]);
(async () => {
  let during = null;
  await states.track(doc, async () => {
    await states.track(doc, async () => {
      await wait(1300);
      during = titles();
    }, {notice: {title: 'Still opening this world', after: 0}});
  }, {notice: {title: 'Still opening the example world', after: 0}});
  // An unrelated wait after the first has ended holds its own notice.
  let later = null;
  await states.track(doc, async () => { await wait(1300); later = titles(); },
                     {notice: {title: 'Still saving', after: 0}});
  process.stdout.write(JSON.stringify({during, later, after: titles()}));
})().catch(error => { process.stderr.write(String(error.stack)); process.exit(1); });
"""


def test_a_wait_inside_another_holds_no_second_notice():
    result = subprocess.run([NODE, "-e", SCRIPT % json.dumps(str(MODULE))],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    found = json.loads(result.stdout)
    assert found == {"during": ["Still opening the example world"],
                     "later": ["Still saving"], "after": []}
