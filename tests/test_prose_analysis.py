"""The prose engine's rules are pinned by fixtures, and every word counter agrees."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import count_words

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
FIXTURES = ROOT / "tests" / "fixtures" / "prose"
EXPECTED = FIXTURES / "expected.json"
NODE = shutil.which("node")

# The slice of a result that the golden file pins: enough to notice a rule
# drifting, small enough to review by eye when a change is deliberate.
DIGEST = """
  (result, summary) => ({
    words: result.words, sentences: result.sentences, paragraphs: result.paragraphs, headings: result.headings,
    tiers: result.tiers, dialogue: result.dialogue, tags: result.tags, tagAdverbs: result.tagAdverbs,
    beats: result.beats, candidates: result.candidates, taggedLines: result.taggedLines, names: result.names,
    properNouns: summary.properNouns.map(row => row.key + ':' + row.count),
    reused: summary.reused.slice(0, 8).map(row => row.label + ':' + row.count),
    filters: summary.filters, adverbs: summary.adverbs.count,
    openers: summary.openers.slice(0, 3).map(row => row.key + ':' + row.count),
    median: summary.overview.medianSentenceWords, avgSentence: summary.overview.avgSentenceWords,
    avgWord: summary.overview.avgWordChars, longest: result.longest.words,
    readability: [summary.readability.ease, summary.readability.grade, summary.readability.ari,
                  summary.readability.syllablesPerWord, summary.readability.longWordShare],
    passive: [result.passiveSentences, result.passiveHits, result.passiveAgents],
    passiveForms: summary.passive.rows.slice(0, 6).map(row => row.key + ':' + row.count),
  })
"""


def _run(script: str):
    source = (
        f"const P = require({json.dumps((WEB / 'prose-analysis.js').as_posix())});\n"
        f"const T = require({json.dumps((WEB / 'manuscript-text.js').as_posix())});\n"
        f"const digest = {DIGEST};\n{script}"
    )
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60, check=False)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def _fixtures() -> list[Path]:
    return sorted(FIXTURES.glob("*.md"))


def _digests() -> dict[str, dict]:
    rows = {}
    for path in _fixtures():
        style = "single" if "single" in path.name else "double"
        rows[path.name] = _run(f"""
            const md = require('fs').readFileSync({json.dumps(path.as_posix())}, 'utf8');
            const result = P.analyze(md, {{ names: ['Harrowgate', 'Mithiath'], dialogue: {json.dumps(style)} }});
            process.stdout.write(JSON.stringify(digest(result, P.summarize(result))));
        """)
    return rows


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_fixtures_match_the_recorded_rules():
    digests = _digests()
    if os.environ.get("ATLAS_UPDATE_PROSE_FIXTURES"):
        EXPECTED.write_text(json.dumps(digests, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert set(expected) == set(digests), "record new fixtures with ATLAS_UPDATE_PROSE_FIXTURES=1"
    for name, digest in digests.items():
        assert digest == expected[name], name


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_word_counter_agrees_on_every_fixture():
    for path in _fixtures():
        markdown = path.read_text(encoding="utf-8")
        counts = _run(f"""
            const md = require('fs').readFileSync({json.dumps(path.as_posix())}, 'utf8');
            process.stdout.write(JSON.stringify({{ engine: P.analyze(md).words, plain: P.wordCount(md), text: T.wordCount(md) }}));
        """)
        assert counts["engine"] == counts["plain"] == counts["text"] == count_words(markdown), path.name


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_rules_the_author_relies_on():
    rows = _run("""
        const one = t => P.sentenceSpans(t).map(s => t.slice(s.from, s.to));
        const tags = t => P.analyzeParagraph(t).tags.map(x => x.form + (x.adverb ? '+' + x.adverb : ''));
        process.stdout.write(JSON.stringify({
          quoteTag: one('"Fine!" Tom shouted angrily. She left.'),
          parenthetical: one('"It is." (He said so.) Yes.'),
          abbreviation: one('Mr. Vale met Dr. J. Harrow at 3 p.m. He left.'),
          inverted: tags('"Yes," said the guard. "No," the old man replied.'),
          before: tags('Tom said, "Go." She asked softly, "Why?"'),
          beat: tags('She turned. "Fine." He sat.'),
          between: tags('"Go now," Mara whispered, "before the tide turns."'),
          beats: tags('"Wait." He went to the door. "Now," she put the cup down. "So," spoke the Count.'),
          phrases: tags('"Come," he went on. "Why?" she put in quietly. "So," broke in the Count. Tom went on, "And then." "Wait," she cut in.'),
          clause: tags('"No," the old man replied. Tom said, "Go."'),
          stems: ['looked', 'looking', 'hoped', 'hoping', 'stopped', 'opened', 'visited', 'anything', 'men', 'did', 'cities', 'added', 'called', 'passed', 'nodded'].map(w => P.stem(w).lemma),
          merged: (() => { const a = P.analyze('One two three. Four five.'); const b = P.analyze('"Six," she said.'); const m = P.merge([a, b]); return [m.words, m.sentences, m.tiers, m.tags]; })(),
          british: (() => { const r = P.analyze("‘Come,’ he said. ‘It is late.’ She didn’t move. ‘Why not?’ she asked. ‘The road,’ he replied."); return [r.dialogueStyle, r.tags, r.dialogue.lines]; })(),
          american: (() => { const r = P.analyze('"Come," he said. She didn’t move. "Why not?" she asked.'); return [r.dialogueStyle, r.tags]; })(),
        }));
    """)
    assert rows["quoteTag"] == ['"Fine!" Tom shouted angrily.', 'She left.']
    assert rows["parenthetical"] == ['"It is."', '(He said so.)', 'Yes.']
    assert rows["abbreviation"] == ['Mr. Vale met Dr. J. Harrow at 3 p.m.', 'He left.']
    assert rows["inverted"] == ['said', 'replied']
    assert rows["before"] == ['said', 'asked+softly']
    assert rows["beat"] == []
    assert rows["between"] == ['whispered']
    assert rows["beats"] == ['spoke']  # irregular pasts of non-speech verbs (went, put) are beats
    assert rows["phrases"] == ['went on', 'put in+quietly', 'broke in', 'went on', 'cut in']
    assert rows["clause"] == ['replied', 'said']
    assert rows["stems"] == ['look', 'look', 'hope', 'hope', 'stop', 'open', 'visit', 'anything', 'man', 'do', 'city', 'add', 'call', 'pass', 'nod']
    assert rows["merged"] == [8, 3, [3, 0, 0, 0, 0, 0], {"said": 1}]
    assert rows["british"] == ["single", {"said": 1, "asked": 1, "replied": 1}, 4]
    assert rows["american"] == ["double", {"said": 1, "asked": 1}]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_dialogue_is_credited_to_the_character_a_tag_names():
    rows = _run("""
        const subjects = t => P.analyzeParagraph(t).tags.map(x => x.subject);
        const text = [
          '"We sail at dawn," said Mara Venn. "All of us."',
          '"Not I," Tobbe answered.',
          '"Then stay," Mara said.',
          '"Enough," replied the Captain.',
          '"Who?" she asked.',
          '"Nobody knows," said Venn.',
          'The ship creaked.',
        ].join('\\n\\n');
        const speakers = [['Mara Venn', 'the Captain'], ['Tobbe Hask'], ['Tobbe Lund']];
        const result = P.analyze(text, { speakers });
        const summary = P.summarize(result);
        const merged = P.summarize(P.merge([result, P.analyze('"Aye," said Mara.', { speakers })]));
        process.stdout.write(JSON.stringify({
          subjects: [subjects('"Go," said the old man.'), subjects('Tom said, "Go."'), subjects('"Go," she softly said.')],
          speakers: summary.speakers, attributed: summary.dialogue.attributedShare, total: summary.dialogue.words,
          merged: merged.speakers.map(row => [row.name, row.lines]),
          none: P.summarize(P.analyze(text)).speakers,
        }));
    """)
    assert rows["subjects"] == [["the old man"], ["Tom"], ["she"]]
    by_name = {row["name"]: row for row in rows["speakers"]}
    # "Mara Venn", "Mara" (an unshared first name) and "the Captain" (an alias)
    # are one speaker; "Tobbe" is two characters' first name, so nobody's;
    # "she" is never guessed; "Venn" is neither a name nor a first name.
    assert set(by_name) == {"Mara Venn"}
    assert by_name["Mara Venn"]["lines"] == 4
    assert by_name["Mara Venn"]["words"] == 4 + 3 + 2 + 1
    assert by_name["Mara Venn"]["share"] == pytest.approx(round(10 / rows["total"] * 100, 1))
    assert rows["attributed"] == by_name["Mara Venn"]["share"]
    assert rows["merged"] == [["Mara Venn", 5]]
    assert rows["none"] == []
