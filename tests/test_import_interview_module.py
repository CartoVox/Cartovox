"""Executable contracts for the import interview module and the reseed panel."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

INTERVIEW = {
    "schema_version": 1,
    "note": "Every answer is a setting.",
    "questions": [
        {"id": "relief_placement", "title": "Where should the mountains rise?",
         "why": "No heights.", "default": "keep", "options": [
             {"id": "keep", "label": "Leave it to CartoVox", "detail": "As is.", "settings": {}},
             {"id": "coastal", "label": "Along the coasts", "detail": "Andes.",
              "settings": {"terrain_relief_placement": "coastal"}}]},
        {"id": "peak_height", "title": "How high?", "why": "No scale.", "default": "keep",
         "options": [
             {"id": "keep", "label": "Leave it to CartoVox", "detail": "", "settings": {}},
             {"id": "towering", "label": "Towering", "detail": "10 km",
              "settings": {"terrain_land_max_m": 9500, "terrain_range_height_m": 3200}}]},
    ],
}


def _run(script):
    module = (WEB / "import-interview.js").as_posix()
    source = textwrap.dedent(f"""
      const api = require({json.dumps(module)});
      const interview = {json.dumps(INTERVIEW)};
      {script}
    """)
    result = subprocess.run([NODE, "-e", source], cwd=ROOT, capture_output=True,
                            text=True, check=True)
    return json.loads(result.stdout)


def test_render_presses_the_answer_in_force_and_counts_only_real_answers():
    out = _run("""
      const html = api.render(interview, {relief_placement: 'coastal'});
      console.log(JSON.stringify({
        html,
        summary: api.summary(interview, {relief_placement: 'coastal'}),
        untouched: api.summary(interview, {}),
        bogus: api.summary(interview, {peak_height: 'volcanic'}),
        empty: api.render({questions: []}, {}),
      }));
    """)
    assert 'data-import-answer="relief_placement" data-option="coastal"' in out["html"]
    assert 'data-option="coastal"\n                  aria-pressed="true"' in out["html"]
    assert out["html"].count('aria-pressed="true"') == 2   # coastal + the other keep
    assert "What your map doesn't say" in out["html"]
    assert out["summary"] == "1 of 2 answered · the rest left to CartoVox"
    assert out["untouched"] == "2 questions · all left to CartoVox"
    assert out["bogus"] == "2 questions · all left to CartoVox"
    assert out["empty"] == ""


def test_apply_writes_settings_and_the_default_restores_the_baseline():
    out = _run("""
      const values = {terrain_land_max_m: 6500, other: 1};
      const baseline = {terrain_land_max_m: 6500, terrain_range_height_m: 2000};
      const tables = {settingsValues: values, settingsBaseline: baseline};
      const first = api.apply(interview, 'peak_height', 'towering', tables);
      const after = {...values};
      const second = api.apply(interview, 'peak_height', 'keep', tables);
      const placed = api.apply(interview, 'relief_placement', 'coastal', tables);
      const unknown = api.apply(interview, 'relief_placement', 'sideways', tables);
      const restoredAll = api.applyAll(interview, {peak_height: 'towering', nope: 'x'},
        {settingsValues: {}, settingsBaseline: baseline});
      console.log(JSON.stringify({first, after, second, values, placed, unknown, restoredAll,
        fields: api.fieldsFor(api.question(interview, 'peak_height'))}));
    """)
    assert out["first"] == [["terrain_land_max_m", 9500], ["terrain_range_height_m", 3200]]
    assert out["after"]["terrain_land_max_m"] == 9500
    assert out["second"] == [["terrain_land_max_m", 6500], ["terrain_range_height_m", 2000]]
    assert out["values"]["terrain_land_max_m"] == 6500
    assert out["values"]["other"] == 1
    assert out["placed"] == [["terrain_relief_placement", "coastal"]]
    # Choosing the default for a field with no baseline writes nothing.
    assert out["unknown"] == []
    assert out["restoredAll"] == [["terrain_land_max_m", 9500], ["terrain_range_height_m", 3200]]
    assert out["fields"] == ["terrain_land_max_m", "terrain_range_height_m"]


def test_the_dashboard_reseed_panel_names_the_scopes_and_lineage():
    module = (WEB / "world-dashboard.js").as_posix()
    source = textwrap.dedent(f"""
      const dashboard = require({json.dumps(module)});
      const controller = dashboard.create({{
        document: {{addEventListener() {{}}, removeEventListener() {{}}, getElementById: () => null}},
        state: {{}}, elements: {{}}, fetch: () => Promise.reject(new Error('no')),
        escapeHtml: v => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;'),
        value: v => String(v), displayUnit: (u, v) => String(v),
      }});
      const imported = controller.renderReseedPanel({{seed: 4471, story_seed: -1,
        sources: {{terrain_import: true}}}});
      const generated = controller.renderReseedPanel({{seed: 12, story_seed: 99, sources: {{}}}});
      const lineage = controller.renderLineage({{kind: 'reseed', scope: 'story',
        source_world_name: 'Tapurangi', source_seed: 4471}});
      const interview = controller.renderInterviewRecord({{lines: ['Where? Along the coasts.']}});
      console.log(JSON.stringify({{imported, generated, lineage, interview,
        none: controller.renderLineage(null) + controller.renderInterviewRecord(null)}}));
    """)
    result = subprocess.run([NODE, "-e", source], cwd=ROOT, capture_output=True,
                            text=True, check=True)
    out = json.loads(result.stdout)
    assert 'data-ui-action="reseed-world"' in out["imported"]
    assert out["imported"].count('data-reseed-scope') == 3
    assert "Your coastline, painted cover and drawn features stay." in out["imported"]
    assert "with the foundation map exactly as you confirmed it" in out["imported"]
    assert "The current world seed is 4471." in out["imported"]
    assert "New continents, climate, rivers" in out["generated"]
    assert "its story seed 99" in out["generated"]
    assert "Reseeded from" in out["lineage"] and "Tapurangi" in out["lineage"]
    assert "a new story seed on the same land" in out["lineage"]
    assert "Along the coasts" in out["interview"]
    assert out["none"] == ""
