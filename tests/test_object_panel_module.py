"""The shared object panel's rules (web/object-panel.js), run under node.

The close's name, the action row's order and which Escape is the panel's.
The browser half is tests/e2e/test_object_panel_flow.py.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "web" / "object-panel.js").as_posix()
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def run(script):
    source = textwrap.dedent(f"""
        const api = require({json.dumps(MODULE)});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True,
                          text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr.strip() or "node failed")
    return json.loads(done.stdout)


def test_the_close_says_what_it_closes():
    assert run("""return [api.closeLabel('Selected feature'),
      api.closeLabel('Inspector'), api.closeLabel('  ')];""") == [
        "Close selected feature", "Close inspector", "Close panel"]


def test_duplicate_leads_and_delete_ends_the_row_whatever_the_markup_order():
    assert run("""return [
      api.actionOrder(['delete', '', 'duplicate', '']),
      api.actionOrder(['duplicate', '', '', 'delete']),
      api.actionOrder(['', 'delete'])];""") == [[2, 1, 3, 0], [0, 1, 2, 3], [0, 1]]


def test_escape_is_the_panels_unless_someone_else_took_it():
    assert run("""
      const key = (extra = {}) => Object.assign({key: 'Escape', target: {}}, extra);
      const search = value => ({matches: selector => selector === 'input[type="search"]', value});
      return [
        api.escapeIsOurs(key()),
        api.escapeIsOurs(key({defaultPrevented: true})),
        api.escapeIsOurs(key({metaKey: true})),
        api.escapeIsOurs(key({isComposing: true})),
        api.escapeIsOurs(key({target: search('town')})),
        api.escapeIsOurs(key({target: search('')})),
        api.escapeIsOurs({key: 'Enter', target: {}})];""") == [
        True, False, False, False, False, True, False]
