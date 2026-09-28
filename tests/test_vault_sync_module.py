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
