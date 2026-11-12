"""The Adverbs lens: the -ly words Insights counts, marked where they stand."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_adverbs_lens_is_a_lens_and_marks_the_words_insights_counts():
    script = f"""
        const Prose = require({json.dumps((ROOT / 'web' / 'prose-analysis.js').as_posix())});
        globalThis.AtlasProseAnalysis = Prose;
        const Insights = require({json.dumps((ROOT / 'web' / 'manuscript-insights.js').as_posix())});
        const para = Prose.analyzeParagraph('She walked quietly past the lovely, silly dog and slowly sat.', {{ carry: false }}, {{}});
        process.stdout.write(JSON.stringify([
          Insights.LENSES,
          para.words.filter(word => Prose.isAdverb(word.text)).map(word => word.text),
        ]));
    """
    lenses, marked = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                               check=True).stdout)
    assert "adverbs" in lenses
    # Adjectives that end in -ly are left alone.
    assert marked == ["quietly", "slowly"]
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="manuscript-lens-adverbs" data-lens="adverbs"' in html
