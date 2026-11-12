"""The Parts of speech lens: nouns, verbs, describing words and adverbs tinted."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

SENTENCES = [
    "She walked quietly past the lovely, silly dog and slowly sat.",
    "The old man said that the rain fell on the dark hills of Westmarch.",
    "He wanted to climb the tower before the storm broke.",
    "It was cold, and the wind howled through the broken shutters.",
    "A light burned in the window; she could see the happiness in his eyes.",
]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_parts_of_speech_tags_ordinary_prose_and_leaves_function_words_alone():
    script = f"""
        const Prose = require({json.dumps((ROOT / 'web' / 'prose-analysis.js').as_posix())});
        globalThis.AtlasProseAnalysis = Prose;
        const Insights = require({json.dumps((ROOT / 'web' / 'manuscript-insights.js').as_posix())});
        const rows = {json.dumps(SENTENCES)}.map(text => {{
          const para = Prose.analyzeParagraph(text, {{ carry: false }}, {{}});
          const tags = Prose.partsOfSpeech(para.words, text);
          return Object.fromEntries(para.words.map((word, index) => [word.text, tags[index]]));
        }});
        process.stdout.write(JSON.stringify([Insights.LENSES, rows]));
    """
    lenses, rows = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                             check=True).stdout)
    assert "speech" in lenses
    first, second, third, fourth, fifth = rows
    assert first["walked"] == "verb" and first["quietly"] == "adverb" and first["dog"] == "noun"
    assert first["lovely"] == "adjective" and first["silly"] == "adjective"
    # Articles, pronouns and prepositions are never tinted.
    assert first["She"] == "" and first["the"] == "" and first["past"] == ""
    assert second["old"] == "adjective" and second["man"] == "noun" and second["said"] == "verb"
    assert second["fell"] == "verb" and second["Westmarch"] == "noun"
    assert third["climb"] == "verb" and third["tower"] == "noun" and third["broke"] == "verb"
    assert fourth["cold"] == "adjective" and fourth["broken"] == "adjective" and fourth["shutters"] == "noun"
    assert fifth["light"] == "noun" and fifth["burned"] == "verb" and fifth["happiness"] == "noun"


def test_the_lens_has_a_menu_entry_and_four_theme_tints():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="manuscript-lens-speech" data-lens="speech"' in html
    css = (ROOT / "web" / "manuscript-insights.css").read_text(encoding="utf-8")
    for kind in ("noun", "verb", "adjective", "adverb"):
        assert f".ms-pos-{kind} {{" in css
    surface = (ROOT / "web" / "manuscript-surface.js").read_text(encoding="utf-8")
    assert "Prose.partsOfSpeech(para.words, paragraph)" in surface
