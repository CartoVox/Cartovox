"""The browser half of bringing a vault back: which files it sends, and which choices."""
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


def _run(script: str):
    source = textwrap.dedent(f"""
        const api = require({json.dumps(str(ROOT / 'web' / 'vault-sync.js'))});
        const out = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(out));
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def test_a_picked_folder_sends_its_pages_record_and_the_authors_images():
    kept = _run("""
      const files = [
        'codex/_generated/Overview.md', 'codex/.cartovox/vault-export.json', 'codex/.obsidian/app.json',
        'codex/.trash/Old.md', 'codex/_generated/assets/01_relief.png', 'codex/Notes/map.png',
        'codex/Imported lore/lore-0123/attachments/a.png', 'codex/Notes/Heroes.md', 'codex/Notes/scan.pdf',
      ].map(path => ({ webkitRelativePath: path, name: path.split('/').pop() }));
      return api.vaultFiles(files).map(file => file.webkitRelativePath);
    """)
    assert kept == ["codex/_generated/Overview.md", "codex/.cartovox/vault-export.json",
                    "codex/Notes/map.png", "codex/Notes/Heroes.md"]


def test_only_changed_choices_are_sent_and_counted():
    result = _run("""
      const review = { counts: { edited: 1, conflict: 1, new: 1, missing: 2 }, items: [
        { id: 'a', status: 'edited', options: ['apply', 'skip'], default: 'apply' },
        { id: 'b', status: 'conflict', options: ['keep', 'mine', 'copy'], default: 'keep' },
        { id: 'c', status: 'new', options: ['apply', 'skip'], default: 'apply' },
        { id: 'd', status: 'missing', options: ['keep'], default: 'keep' },
      ] };
      const chosen = { a: 'apply', b: 'copy', c: 'skip', d: 'mine', x: 'apply' };
      return { decisions: api.decisions(review, chosen), writes: api.writes(review, chosen),
               before: api.writes(review, {}), summary: api.summary(review),
               empty: api.summary({ counts: {} }) };
    """)
    assert result["decisions"] == {"b": "copy", "c": "skip"}
    assert result["writes"] == 2 and result["before"] == 2
    assert result["summary"] == "1 changed, 1 new, 1 changed on both sides. Nothing is written until you bring it back."
    assert result["empty"] == "Nothing in this vault differs from the world."


def _run_async(script: str):
    source = textwrap.dedent(f"""
        const VS = require({json.dumps(str(ROOT / 'web' / 'vault-sync.js'))});
        const els = {{}};
        const el = id => (els[id] ||= {{ id, textContent: '', innerHTML: '', disabled: false, open: false,
          classList: {{ toggle() {{}}, add() {{}}, remove() {{}} }},
          addEventListener(type, fn) {{ this['on' + type] = fn; }},
          showModal() {{ this.open = true; }}, close() {{ this.open = false; }} }});
        const doc = {{ getElementById: el }};
        const calls = [];
        const fetch = async (url, init) => {{
          calls.push([url, JSON.parse(init.body).action]);
          return {{ ok: true, json: async () => ({{ items: [{{ id: 'p1', status: 'edited',
            options: ['apply', 'skip'], default: 'apply', path: 'x.md', title: 'x' }}],
            counts: {{ edited: 1 }}, token: 't', applied: [] }}) }};
        }};
        (async () => {{ {script} }})().then(out => process.stdout.write(JSON.stringify(out)),
          error => {{ console.error(error.stack); process.exit(1); }});
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_vault_review_is_bound_to_the_world_it_was_made_for():
    """The world changing mid-read or before Apply never sends the review to
    the other world, and never leaves Apply silently doing nothing."""
    result = _run_async("""
      const state = { activeWorldId: 'A' };
      const vs = VS.create({ document: doc, state, escapeHtml: s => String(s), fetch, changed: async () => {} });
      vs.mount();
      // The world changes while the vault is being read.
      await vs.read(async () => { state.activeWorldId = 'B'; return { files: [], label: 'Vault of A' }; });
      const midRead = { sent: calls.map(call => call[0]), open: els['vault-sync-dialog'].open,
        status: els['vault-sync-status'].textContent };
      // A clean review for A, then B is opened before Apply.
      calls.length = 0;
      state.activeWorldId = 'A';
      await vs.read(async () => ({ files: [], label: 'Vault of A' }));
      const opened = els['vault-sync-dialog'].open;
      state.activeWorldId = 'B';
      await els['vault-sync-apply'].onclick();
      const refused = { requests: calls.length, open: els['vault-sync-dialog'].open,
        status: els['vault-sync-dialog-status'].textContent };
      // Back in A, Apply goes to A.
      state.activeWorldId = 'A';
      await els['vault-sync-apply'].onclick();
      return { midRead, opened, refused, applied: calls.slice(1) };
    """)
    assert result["midRead"]["sent"] == ["/api/worlds/A/codex/vault-sync"]
    assert result["midRead"]["open"] is False
    assert "Another world was opened" in result["midRead"]["status"]
    assert result["opened"] is True
    assert result["refused"]["requests"] == 1 and result["refused"]["open"] is True
    assert "made for another world" in result["refused"]["status"]
    assert result["applied"] == [["/api/worlds/A/codex/vault-sync", "apply"]]
