"""What the passive-voice rule actually gets right, measured and pinned.

Passive voice cannot be detected exactly without a part-of-speech tagger.
The rule here is "a form of `be` or `get`, then a past participle", which is
what every style checker uses, and its whole difficulty is that a participle
after `be` is often an adjective: "she was tired" is a state, "the rope was
frayed by the rock" is not.

So the rule is scored rather than trusted. The sentences below are labelled
by hand -- true passives, actives, and the traps that make a naive matcher
wrong -- and the thresholds are the promise the Insights panel is allowed to
make. If a change to the word lists pushes precision or recall down, this
fails and names the sentences it now gets wrong.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

#: (sentence, is it passive). One clause each, so a miss names one rule.
LABELLED: tuple[tuple[str, bool], ...] = (
    # --- plain passives, with an agent -------------------------------------
    ("The gate was opened by the guard.", True),
    ("The rope was frayed by the rock.", True),
    ("The letter had been written by her mother.", True),
    ("The city is ruled by three houses.", True),
    ("He was struck by a falling slate.", True),
    ("The treaty will be signed by both kings.", True),
    # --- agentless passives: the ones that hide who acted ------------------
    ("The bread was eaten.", True),
    ("The bridge was destroyed in the night.", True),
    ("Mistakes were made.", True),
    ("She had been told to wait.", True),
    ("The door was left open.", True),
    ("The order was given at dawn.", True),
    ("The ship is being repaired.", True),
    ("Three men were killed.", True),
    # --- adverbs and negation between the two parts ------------------------
    ("They had been quietly moved to the cellar.", True),
    # "was never finished" was labelled True here at first, which contradicted
    # "The work was finished." labelled False below -- one construction, two
    # answers. Signing is an act with no adjectival reading, so it tests the
    # adverb walk without smuggling in the state/action ambiguity.
    ("The treaty was never signed.", True),
    ("The window was carelessly broken.", True),
    # --- get-passives ------------------------------------------------------
    ("The window got broken during the storm.", True),
    ("He got caught in the rain.", True),
    # --- irregular participles, no -ed to spot -----------------------------
    ("The song was sung at every feast.", True),
    ("The blade was forged in the north.", True),
    ("The vault was shut for a hundred years.", True),
    ("Her name was known in every port.", False),  # adjectival: a state
    # --- actives that look passive to a naive matcher ----------------------
    ("She was tired.", False),
    ("He was interested in the map.", False),
    ("The hall was crowded.", False),
    ("They were married in spring.", False),
    ("The shutters were closed.", False),
    ("She was pleased with the result.", False),
    ("He was worried about the crossing.", False),
    ("The work was finished.", False),
    # --- ordinary actives --------------------------------------------------
    ("He walked home.", False),
    ("She opened the gate.", False),
    ("The guard watched the road.", False),
    ("They had walked for hours.", False),
    ("The river runs east.", False),
    ("She was walking to the harbour.", False),
    ("He is running late.", False),
    ("The fire burned all night.", False),
    ("She has written three letters.", False),
    ("They were talking quietly.", False),
    ("It was a cold morning.", False),
    ("He was the last to leave.", False),
    ("The answer was simple.", False),
    ("She was there before dawn.", False),
)


def _measure() -> list[dict]:
    source = (
        f"const P = require({json.dumps((WEB / 'prose-analysis.js').as_posix())});\n"
        f"const rows = {json.dumps([row[0] for row in LABELLED])};\n"
        "process.stdout.write(JSON.stringify(rows.map(text => {\n"
        "  const r = P.analyze(text);\n"
        "  return { text, flagged: r.passiveSentences > 0,\n"
        "           forms: Object.keys(r.passiveForms) };\n"
        "})));"
    )
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60, check=False)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_passive_rule_is_accurate_enough_to_show_an_author():
    """Precision matters more than recall here.

    A missed passive costs the author nothing; a sentence wrongly painted in
    the editor costs them trust in every other mark on the page. So the
    thresholds are not symmetric.
    """
    rows = _measure()
    expected = {row[0]: row[1] for row in LABELLED}
    true_pos = [r for r in rows if r["flagged"] and expected[r["text"]]]
    false_pos = [r for r in rows if r["flagged"] and not expected[r["text"]]]
    false_neg = [r for r in rows if not r["flagged"] and expected[r["text"]]]

    precision = len(true_pos) / max(len(true_pos) + len(false_pos), 1)
    recall = len(true_pos) / max(len(true_pos) + len(false_neg), 1)

    assert precision >= 0.90, (
        f"precision {precision:.0%} -- these are not passive but were "
        f"flagged: {[r['text'] for r in false_pos]}")
    assert recall >= 0.85, (
        f"recall {recall:.0%} -- these are passive and were missed: "
        f"{[r['text'] for r in false_neg]}")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_agent_phrase_overrules_the_adjective_list():
    """"Was tired" is a state; "was tired out by the climb" is not.

    The adjective list is what keeps ordinary description from being painted
    as passive, so it has to yield to the one piece of evidence that settles
    the question.
    """
    source = (
        f"const P = require({json.dumps((WEB / 'prose-analysis.js').as_posix())});\n"
        "const pair = ['She was tired.', 'She was tired by the climb.']\n"
        "  .map(text => P.analyze(text).passiveSentences);\n"
        "process.stdout.write(JSON.stringify(pair));"
    )
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
    plain, with_agent = json.loads(result.stdout)
    assert plain == 0, "a state is not the passive voice"
    assert with_agent == 1, "an agent phrase settles it"
