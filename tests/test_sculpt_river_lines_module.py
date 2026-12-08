"""The River line tool's words (web/sculpt-river-lines.js), run under node.

Which records are river lines, which valley keep goes with which line, and
what the tool says the last rebuild made of a line, from the build's own
hydrology report row (world/river_inclusion.report).
"""

from functools import partial
from node_helpers import run_commonjs
import json
import shutil
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "web" / "sculpt-river-lines.js").as_posix()
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


run = partial(run_commonjs, MODULE, binding='api')


def say(row):
    return run(f"return api.outcomeText({json.dumps(row)});")


def test_a_line_is_the_model_record_and_its_keep_is_found_by_line():
    assert run("""return [
      api.isLine({domain: 'hydrology', action: 'draw', feature_type: 'river'}),
      api.isLine({domain: 'hydrology', action: 'remove', feature_type: 'river'}),
      api.isLine({domain: 'settlement', action: 'draw', feature_type: 'road'}),
      api.keepOf([{id: 'k1', source_line_id: 'edit_a'}, {id: 'k2'}], 'edit_a').id,
      api.keepOf([{id: 'k2'}], 'edit_a'),
      api.label('', 3), api.label(' Sallow Brook ', 3), api.MAX_POINTS];""") == [
        True, False, False, "k1", None, "River line 3", "Sallow Brook", 500]


def test_the_offer_and_the_record_come_from_the_check():
    course = {"river": "Thalebrith Rill", "label": "the Thalebrith Rill", "ends": "rejoins",
              "leaves": {"lon": 117.5, "lat": -19.5}, "meets": {"lon": 116.5, "lat": -30.5},
              "points": [[116.5, -20.5], [116.5, -21.5]], "cells": 2, "discharge_m3s": 11638.2,
              "message": "This line leaves the Thalebrith Rill and rejoins it 2 cells further down."}
    assert run(f"""const check = {json.dumps({'course': course})};
      return [api.courseText(check), api.replacesOf(check), api.courseText({{}}),
              api.replacesOf(null)];""") == [
        course["message"],
        {key: course[key] for key in ("points", "ends", "river", "label", "leaves", "meets")},
        "", None]


def test_a_branch_removal_is_its_own_record_and_says_what_it_took():
    assert run("""return [
      api.isBranchRemoval({domain: 'hydrology', action: 'remove_branch', feature_type: 'river'}),
      api.isLine({domain: 'hydrology', action: 'remove_branch', feature_type: 'river'}),
      api.outcome({action: 'remove_branch', status: 'applied', affected_cells: 4}),
      api.outcome({action: 'remove_branch', status: 'unmatched'}),
      api.removalText({action: 'remove_branch', status: 'applied', affected_cells: 4}, 'the Ash'),
      api.MODES, api.modeText('line')];""") == [
        True, False, "removed", "unmatched",
        "Taken away: 4 cells of channel. Its water still runs into the Ash down the same valley.",
        ["line", "add-branch", "remove-branch", "suggest", "suggest-branch"], ""]




def test_accepting_a_suggestion_stages_the_drawn_record_with_its_valley_dimensions():
    editor = json.dumps(str(ROOT / "web" / "editor.js"))
    result = run("""
      const vm = require('vm'), fs = require('fs');
      const inputs = {
        'editor-river-line-name': {value: 'Alder'},
        'river-valley-width': {value: '85'}, 'river-cut-depth': {value: '30'}
      };
      const sandbox = {window: {}, document: {getElementById: id => inputs[id]}};
      const Editor = vm.runInNewContext(fs.readFileSync(EDITOR, 'utf8') + ';MapEditor', sandbox);
      const model = Object.create(Editor.prototype);
      model.riverLineApi = () => api;
      model.riverLines = () => [];
      model.riverLineReplacement = () => null;
      for (const name of ['renderRiverLineMode', 'renderRiverLineHint', 'flashFeedback',
        'updateCursor', 'updateEditsBadge', 'updateToolControls']) model[name] = () => {};
      let records = [];
      model.recordOperation = (bucket, operation) => {
        records.push({bucket, operation});
        return {id: 'edit_example'};
      };
      const points = [{lon: 4, lat: 3}, {lon: 5, lat: 2}, {lon: 5, lat: 1}];
      const routes = [{points: [[0,0],[1,1]]}, {points: points.map(p => [p.lon, p.lat])}];
      model.gesture = {source: points[0], routes};
      model.renderRiverChoices = model.refreshImmediatePreview = () => {};
      model.previewRiverRoute(1);
      model.saveRiverLine(model.gesture, {}, false);
      inputs['editor-river-line-name'].value = 'Alder';
      model.saveRiverLine({points}, {}, false);
      return records;
    """.replace("EDITOR", editor))
    clicked, drawn = result
    assert clicked["bucket"] == drawn["bucket"] == "feature_removals"
    assert clicked["operation"] == {**drawn["operation"], "valley_width_km": 85, "cut_depth_m": 30}
    assert clicked["operation"]["points"] == [[4, 3], [5, 2], [5, 1]]
