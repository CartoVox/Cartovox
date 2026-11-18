"""Why this one, the questions over the Advanced sheet and the genre chips:
the three Create pieces that load with the Create workspace."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")


def _run(script: str):
    done = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True,
                          text=True, check=True)
    return json.loads(done.stdout)


def test_why_ties_applied_words_to_the_cards_figures():
    out = _run("""
      const why = require('./web/candidate-why.js');
      const values = {a: {islands: 40, land: 22}, b: {islands: 10, land: 30},
                      c: {islands: 20, land: 25}};
      const rows = why.rows('a', {
        cues: [
          {field: 'topology.archetype', value: 'archipelago', agrees: true, evidence: 'archipelago'},
          {field: 'topology.land_fraction', value: 'low', agrees: true, evidence: 'endless sea'},
          {field: 'climate.temperature', value: 'warm', agrees: true, evidence: 'warm'},
          {field: 'geology.coasts', value: 'broken', agrees: false, evidence: 'ragged'},
          {field: 'must_have.continent_count', value: 1, agrees: true, evidence: 'one continent'},
        ],
        others: ['b', 'c'], figureValues: key => values[key],
        figureLabel: key => ({label: key}), formatFigure: (key, value) => String(value),
        t: (key, values = {}) => key.replace(/\\{(\\w+)\\}/g, (m, name) => values[name]),
        escapeHtml: value => String(value)});
      console.log(JSON.stringify(rows));
    """)
    assert out[0] == "<li><q>archipelago</q> islands: 40, more than 2 of the other 2</li>"
    assert out[1] == "<li><q>endless sea</q> land: 22, less than 2 of the other 2</li>"
    # A climate waits for the build; an unapplied word and a count say nothing here.
    assert len(out) == 3 and "“warm”" in out[2] and "ragged" not in out[2]
    assert "one continent" not in out[2]


def test_a_question_in_the_search_names_its_settings():
    out = _run("""
      const questions = require('./web/settings-questions.js');
      const state = {settingsHelpMeta: {questions: [
        {id: 'wet', question: 'How wet or dry is it?', fields: ['evaporation_rate']}]}};
      console.log(JSON.stringify([
        [...(questions.fields(state, ' how wet or dry is it? ') || [])],
        questions.fields(state, 'wet'),
      ]));
    """)
    assert out == [["evaporation_rate"], None]


def test_a_genre_replaces_only_text_the_app_wrote():
    out = _run("""
      globalThis.AtlasEditorBridge = {state: {
        briefStarters: [{example_thesis: 'An example.'}],
        briefGenres: [{id: 'frozen_north', name: 'Frozen north', thesis: 'A cold world.'}]}};
      const genres = require('./web/brief-genres.js');
      console.log(JSON.stringify([genres.writtenByApp('An example.'),
        genres.writtenByApp('A cold world.'), genres.writtenByApp('My own words.')]));
    """)
    assert out == [True, True, False]


def test_on_a_short_desk_the_questions_fold_behind_one_button():
    """At 1180 x 720 the question chips took ~160 px from the settings list:
    there they fold behind a Questions button (create-advanced.css), which
    opens them over the sheet and shows only when there are questions."""
    out = _run("""
      const questions = require('./web/settings-questions.js');
      const node = id => ({ id, hidden: false, innerHTML: '', value: '', dataset: {}, attrs: {},
        setAttribute(name, value) { this.attrs[name] = String(value); },
        getAttribute(name) { return this.attrs[name]; } });
      const nodes = { 'settings-questions': node('settings-questions'),
        'settings-search': node('settings-search'), 'btn-settings-questions': node('btn-settings-questions') };
      const doc = { getElementById: id => nodes[id] };
      questions.render({ settingsHelpMeta: { questions: [] } }, doc);
      const none = nodes['btn-settings-questions'].hidden;
      questions.render({ settingsHelpMeta: { questions: [{ id: 'wet', question: 'How wet?', fields: [] }] } }, doc);
      const some = nodes['btn-settings-questions'].hidden;
      questions.fold(true, doc);
      const opened = [nodes['btn-settings-questions'].attrs['aria-expanded'], nodes['settings-questions'].dataset.open];
      questions.fold(false, doc);
      process.stdout.write(JSON.stringify({ none, some, opened,
        closed: nodes['btn-settings-questions'].attrs['aria-expanded'] }));
    """)
    assert out == {"none": True, "some": False, "opened": ["true", "true"], "closed": "false"}
    css = (ROOT / "web" / "create-advanced.css").read_text(encoding="utf-8")
    short = css[css.index("@media (min-width: 900px) and (max-height: 860px)"):]
    assert '.settings-questions:not([data-open="true"])' in short
    assert ".advanced-sheet { grid-area: 3 / 1 / 4 / 3; }" in short
    index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-settings-questions"' in index and 'aria-controls="settings-questions"' in index
