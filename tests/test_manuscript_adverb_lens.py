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


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_book_in_another_language_counts_that_languages_adverbs_or_none():
    script = f"""
        const Prose = require({json.dumps((ROOT / 'web' / 'prose-analysis.js').as_posix())});
        const lines = {{
          fr: 'Elle marchait rapidement, vraiment. Un moment, le gouvernement attendait évidemment.',
          es: 'Caminó rápidamente y la mente calló, finalmente.',
          pt: 'Andou lentamente e a semente caiu, felizmente.',
          de: 'Glücklicherweise ging sie rückwärts, einigermaßen ruhig.',
          pl: 'Szybko i cicho szła, spokojnie.',
          en: 'She walked quietly past the lovely dog.',
        }};
        const out = {{}};
        for (const [code, line] of Object.entries(lines)) {{
          const summary = Prose.summarize(Prose.analyze(line, {{ language: Prose.adverbLanguage(code) }}));
          out[code] = [Prose.adverbLanguage(code), summary.adverbs.rows.map(row => row.key).sort()];
        }}
        process.stdout.write(JSON.stringify(out));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["fr"] == ["fr", ["rapidement", "vraiment", "évidemment"]]
    assert out["es"] == ["es", ["finalmente", "rápidamente"]]
    assert out["pt"] == ["pt", ["felizmente", "lentamente"]]
    assert out["de"] == ["de", ["einigermaßen", "glücklicherweise", "rückwärts"]]
    # Polish has no pattern: the lens is not offered and nothing is counted.
    assert out["pl"] == ["", []]
    assert out["en"] == ["en", ["quietly"]]
