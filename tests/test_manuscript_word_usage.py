"""The full word list in Insights: every word with its uses, per chapter,
found, sorted, common words left out and exported as CSV, quick enough on
a 200,000-word book."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
INSIGHTS = (ROOT / "web" / "manuscript-insights.js").read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _node(script: str):
    return json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)


def test_every_word_is_counted_per_chapter_sorted_and_filtered():
    prose = json.dumps((ROOT / "web" / "prose-analysis.js").as_posix())
    rows = _node(f"""
        const Prose = require({prose});
        const chapters = [Prose.analyze('The heron waited while Ilse watched the heron and the reeds.'),
                          Prose.analyze('Reeds bent. Ilse slept, and the heron flew.')];
        const out = [
          Prose.wordUsage(chapters),
          Prose.wordUsage(chapters, {{ common: true }}).rows.find(row => row.word === 'the'),
          Prose.wordUsage(chapters, {{ sort: 'alpha' }}).rows.map(row => row.word),
          Prose.wordUsage(chapters, {{ query: 'ee' }}).rows.map(row => row.word),
          Prose.wordUsage(chapters, {{ chapter: 1 }}).rows.map(row => [row.word, row.total]),
          Prose.wordUsage(chapters, {{ sort: 'rare' }}).rows[0].total,
          Prose.csv(Prose.wordUsageRows(Prose.wordUsage(chapters, {{ sort: 'alpha' }}), ['One', 'Two'])).split('\\n').slice(0, 3),
        ];
        process.stdout.write(JSON.stringify(out));
    """)
    usage, the, alpha, found, second, rare, csv = rows
    heron = next(row for row in usage["rows"] if row["word"] == "heron")
    assert heron["total"] == 3 and heron["counts"] == [2, 1] and heron["chapters"] == 2
    # A name keeps its capital; common words stay out unless asked for.
    assert any(row["word"] == "Ilse" and row["name"] for row in usage["rows"])
    assert not any(row["word"] == "the" for row in usage["rows"])
    assert the["total"] == 4 and usage["distinct"] >= len(usage["rows"])
    assert alpha == sorted(alpha, key=str.casefold)
    assert found == ["reeds"]
    assert ("heron", 1) in [tuple(row) for row in second] and ("watched", 1) not in [tuple(row) for row in second]
    assert rare == 1
    assert csv[0] == 'Word,Uses,"Per 1,000 words",Chapters using it,One,Two'


def test_a_two_hundred_thousand_word_book_lists_quickly():
    prose = json.dumps((ROOT / "web" / "prose-analysis.js").as_posix())
    elapsed = _node(f"""
        const Prose = require({prose});
        // Forty chapters of 5,000 words over a 20,000-word vocabulary.
        const chapters = [];
        for (let c = 0; c < 40; c += 1) {{
          const vocab = {{}};
          for (let i = 0; i < 5000; i += 1) {{
            const word = 'w' + ((c * 7919 + i * 104729) % 20000).toString(36) + 'x';
            vocab[word] = (vocab[word] || 0) + 1;
          }}
          chapters.push({{ result: {{ words: 5000, vocab, caps: {{}}, lower: vocab }} }});
        }}
        const start = Date.now();
        const usage = Prose.wordUsage(chapters);
        Prose.wordUsage(chapters, {{ sort: 'alpha', query: 'a' }});
        process.stdout.write(JSON.stringify([Date.now() - start, usage.words, usage.rows.length]));
    """)
    ms, words, listed = elapsed
    assert words == 200_000 and listed > 10_000
    assert ms < 1500


def test_the_insights_view_offers_the_list_and_its_export():
    for needle in ("manuscript-words-find", "manuscript-words-sort", "manuscript-words-common",
                   "manuscript-words-chapter", "manuscript-words-csv", "data-words-more", "Prose.wordUsageRows"):
        assert needle in INSIGHTS
