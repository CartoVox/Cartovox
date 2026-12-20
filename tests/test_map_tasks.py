"""The map library's question shortlist ("Maps by question").

The library holds about a hundred views; the shortlist answers a handful of
author questions with four to eight views each. Membership lives on each
view's own catalogue definition (``"tasks": {task_id: line}``), so these tests
are what keep it honest: every question has four to eight views, every tag
names a real question, every shortlisted view is a view the full list also
holds, nothing is dropped between the definitions and the built catalogue,
and every word the shortlist shows is translated.
"""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world.map_catalog import (MAP_GROUPS, MAP_TASKS, SHEET_VIEW_TASKS,
                               STATIC_MAP_VIEWS, build_map_catalog, map_tasks)


ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
TASK_IDS = [task["id"] for task in MAP_TASKS]


#: Every view's shortlist lines: the static views carry their own, the drawn
#: sheets theirs in SHEET_VIEW_TASKS. The shortlist keeps this order.
TASK_LINES = {**{view["id"]: view.get("tasks") or {} for view in STATIC_MAP_VIEWS},
              **SHEET_VIEW_TASKS}


def _tagged(task_id: str) -> list[str]:
    return [view_id for view_id, lines in TASK_LINES.items() if task_id in lines]


def _catalog(tmp_path: Path) -> dict:
    shape = (4, 8)
    np.savez_compressed(
        tmp_path / "world_data.npz",
        elevation=np.zeros(shape, dtype=np.float32),
        land=np.ones(shape, dtype=bool),
        temp_annual=np.full(shape, 15.0, dtype=np.float32),
    )
    (tmp_path / "world_config.json").write_text(json.dumps({
        "width": 8, "height": 4, "radius_km": 6100.0,
    }), encoding="utf-8")
    return build_map_catalog("world_tasks", str(tmp_path))


def test_the_suggested_questions_are_the_tasks():
    assert [task["title"] for task in MAP_TASKS] == [
        "Terrain & water", "Climate & seasons", "Life & land use",
        "Peoples & borders", "Hazards", "Travel & trade", "Story & lore",
        "Print & atlas"]
    assert len(set(TASK_IDS)) == len(TASK_IDS)
    for task in MAP_TASKS:
        assert task["description"].endswith(".")


@pytest.mark.parametrize("task_id", TASK_IDS)
def test_every_question_has_four_to_eight_views(task_id):
    views = _tagged(task_id)
    assert 4 <= len(views) <= 8, (task_id, views)


def test_every_tag_names_a_real_question_with_a_line():
    for view_id, lines in TASK_LINES.items():
        for task_id, line in lines.items():
            assert task_id in TASK_IDS, (view_id, task_id)
            # One plain line: no full stop, nothing that reads as cut off.
            assert line and line == line.strip(), view_id
            assert not line.endswith((".", "…", "...")), (view_id, line)
            assert len(line) <= 80, (view_id, line)


def test_the_built_catalogue_publishes_every_tagged_view(tmp_path):
    catalog = _catalog(tmp_path)
    listed = {view["id"] for view in catalog["views"]}
    assert [task["id"] for task in catalog["tasks"]] == TASK_IDS
    for task in catalog["tasks"]:
        shown = [row["id"] for row in task["views"]]
        # A view named by the shortlist and missing from the catalogue fails
        # here, as does one the catalogue silently dropped.
        assert set(shown) <= listed, (task["id"], set(shown) - listed)
        assert shown == _tagged(task["id"])
        assert all(row["line"] for row in task["views"])
    # Membership is published once, at the top, not repeated on each row.
    assert not any("tasks" in view for view in catalog["views"])


def test_every_view_stays_reachable_in_the_full_list(tmp_path):
    catalog = _catalog(tmp_path)
    groups = {group["id"] for group in MAP_GROUPS}
    for view in catalog["views"]:
        assert view.get("group") in groups, view["id"]
    shortlisted = {row["id"] for task in catalog["tasks"] for row in task["views"]}
    assert shortlisted <= {view["id"] for view in catalog["views"]}


def test_a_catalogue_without_a_view_cannot_shortlist_it():
    views = [{"id": view["id"]} for view in STATIC_MAP_VIEWS if view["id"] != "koppen"]
    climate = next(task for task in map_tasks(views) if task["id"] == "climate")
    assert "koppen" not in [row["id"] for row in climate["views"]]


def test_every_word_the_shortlist_shows_is_translated():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        rows = {row[0]: row for row in csv.reader(source, delimiter="\t")}
    words = ["Maps by question", "A short list for each thing you might ask", "Map questions",
             "Opened lately"]
    for task in MAP_TASKS:
        words += [task["title"], task["description"]]
    for lines in TASK_LINES.values():
        words += list(lines.values())
    missing = [word for word in words if word not in rows]
    assert not missing
    for word in words:
        assert len(rows[word]) == 6 and all(rows[word]), word


def _run(script: str) -> dict:
    if not NODE:
        pytest.skip("node is not installed")
    prelude = """
      const Tasks = require(%s);
      const nodes = {};
      function node(id) {
        return nodes[id] ||= {id, hidden: false, open: false, innerHTML: '',
          addEventListener(type, fn) { this[type] = fn; }, removeEventListener() {}};
      }
      const heard = {};
      const document = {getElementById: node,
        addEventListener(type, fn) { heard[type] = fn; }, removeEventListener() {}};
      const saved = new Map();
      const storage = {getItem: key => saved.get(key) ?? null,
                       setItem: (key, value) => saved.set(key, String(value))};
      let essentials = false;
      let recent = [];
      const picked = [];
      const state = {activeLayer: 'relief',
        mapCatalog: [
          {id: 'temperature', title: 'Annual temperature', available: true},
          {id: 'precipitation', title: 'Annual rainfall', available: true},
          {id: 'koppen', title: 'Köppen climate classification', available: false},
          {id: 'relief', title: 'Physical relief', available: true},
          {id: 'roads', title: 'Roads', available: true},
          {id: 'faults', title: 'Faults', available: false}],
        mapCatalogTasks: [
          {id: 'climate', title: 'Climate & seasons', description: 'How warm and wet.',
           views: [{id: 'temperature', line: 'Warmth'}, {id: 'precipitation', line: 'Rain'},
                   {id: 'koppen', line: 'Codes'}, {id: 'gone', line: 'Not in this catalogue'}]},
          {id: 'terrain_water', title: 'Terrain & water', description: 'Land.',
           views: [{id: 'relief', line: 'Height'}]},
          {id: 'hazards', title: 'Hazards', description: 'Danger.',
           views: [{id: 'faults', line: 'Faults'}]},
          {id: 'travel', title: 'Travel & trade', description: 'Ways.',
           views: [{id: 'roads', line: 'Roads'}]}]};
      function make() {
        const made = Tasks.create({state, document, storage,
          surfaceDepth: () => ({isEssentials: () => essentials}),
          recentViews: () => recent,
          selectMapView: id => { picked.push(id); state.activeLayer = id; made.render(); return true; }});
        made.init();
        return made;
      }
      let tasks = make();
      const click = target => node('map-tasks').click({target: {closest: selector =>
        selector === '[data-map-task-view]' ? target.view || null
          : selector === '[data-map-task]' ? target.task || null : null}});
      // A click elsewhere in the app: a tab or a tool button.
      const tab = id => heard.click({target: {closest: selector =>
        selector.startsWith('.tab-btn') ? {dataset: {tab: id}} : null}});
      const tool = id => heard.click({target: {closest: selector =>
        selector.includes('#' + id) ? {id} : null}});
      const pressed = () => (node('map-task-row').innerHTML.match(/data-map-task="(\\w+)" aria-pressed="true"/) || [])[1] || null;
    """ % json.dumps(str(ROOT / "web/map-tasks.js"))
    result = subprocess.run([NODE, "-e", prelude + script],
                            capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_picking_a_question_lists_its_views_and_opens_one():
    result = _run("""
      tasks.render();
      const before = node('map-task-views').hidden;
      click({task: {dataset: {mapTask: 'climate'}}});
      const html = node('map-task-views').innerHTML;
      click({view: {dataset: {mapTaskView: 'precipitation'}}});
      const after = node('map-task-views').innerHTML;
      click({task: {dataset: {mapTask: 'climate'}}});
      process.stdout.write(JSON.stringify({before, html, after, picked,
        closed: node('map-task-views').hidden, row: node('map-task-row').innerHTML}));
    """)
    assert result["before"] is True
    # Only views this world has: Köppen is unavailable, "gone" is not listed.
    assert result["html"].count("data-map-task-view=") == 2
    assert "Not in this catalogue" not in result["html"]
    assert "koppen" not in result["html"] and "disabled" not in result["html"]
    assert 'data-i18n="Warmth"' in result["html"]
    assert 'data-map-task-view="precipitation" aria-pressed="true"' in result["after"]
    assert result["picked"] == ["precipitation"]
    assert result["closed"] is True
    # A question none of whose views this world has is not offered.
    assert result["row"].count("data-map-task=") == 3
    assert 'data-map-task="hazards"' not in result["row"]
    assert 'data-i18n="Climate &amp; seasons"' in result["row"]


def test_what_the_author_was_doing_picks_the_question():
    result = _run("""
      const seen = {};
      tasks.render(); seen.map = pressed();
      tool('btn-open-sculptor'); seen.sculpt = pressed();
      tab('campaign'); seen.campaign = pressed();
      tab('studio'); seen.backOnTheMap = pressed();
      tool('btn-climate-lab'); seen.climate = pressed();
      tab('archive'); seen.library = pressed();
      // A workbench opened some other way says so too.
      heard.toggle({target: {id: 'editor-toolbar', open: true}}); seen.toggled = pressed();
      process.stdout.write(JSON.stringify(seen));
    """)
    assert result == {"map": None, "sculpt": "terrain_water", "campaign": "travel",
                      "backOnTheMap": "travel", "climate": "climate", "library": None,
                      "toggled": "terrain_water"}


def test_the_author_choice_is_remembered_for_that_work():
    result = _run("""
      tool('btn-open-sculptor');
      click({task: {dataset: {mapTask: 'climate'}}});
      tab('archive');
      click({task: {dataset: {mapTask: 'travel'}}});
      tab('campaign');
      click({task: {dataset: {mapTask: 'travel'}}});
      const stored = JSON.parse(saved.get('cartovox.mapTaskChoice.v1'));
      // A fresh library (the app reopened) reads the same memory.
      tasks.dispose(); tasks = make(); tasks.render();
      const plain = pressed();
      tool('btn-open-sculptor'); const sculpt = pressed();
      tab('campaign'); const campaign = pressed();
      process.stdout.write(JSON.stringify({stored, plain, sculpt, campaign}));
    """)
    assert result["stored"] == {"sculpt": "climate", "map": "travel", "campaign": ""}
    assert result["plain"] == "travel"
    assert result["sculpt"] == "climate"
    # Putting the list away while campaigning is remembered as well.
    assert result["campaign"] is None


def test_maps_opened_lately_are_offered_when_this_world_has_them():
    result = _run("""
      recent = ['relief', 'koppen', 'gone', 'roads', 'temperature', 'precipitation'];
      tasks.render();
      const html = node('map-task-recent').innerHTML;
      const shown = node('map-task-recent').hidden;
      click({view: {dataset: {mapTaskView: 'roads'}}});
      recent = [];
      tasks.render();
      process.stdout.write(JSON.stringify({html, shown, picked,
        empty: node('map-task-recent').hidden}));
    """)
    html = result["html"]
    assert result["shown"] is False
    # The map on screen, missing views and unavailable ones are left out.
    assert html.count("data-map-task-view=") == 3
    assert "relief" not in html and "koppen" not in html and "gone" not in html
    assert html.index('"roads"') < html.index('"temperature"') < html.index('"precipitation"')
    assert 'data-i18n="Opened lately"' in html
    assert result["picked"] == ["roads"]
    assert result["empty"] is True


def test_the_shortlist_stays_folded_below_the_list_until_asked_for():
    # Help me choose is folded under the maps at every depth (owner, 20 Dec:
    # the maps lead the window); an author who opens it keeps it open.
    result = _run("""
      const seen = [];
      tasks.render(); seen.push(node('map-tasks').open);
      essentials = true; tasks.render(); seen.push(node('map-tasks').open);
      node('map-tasks').open = true; tasks.render(); seen.push(node('map-tasks').open);
      essentials = false; tasks.render(); seen.push(node('map-tasks').open);
      tasks.render({hidden: true}); const searching = node('map-tasks').hidden;
      state.mapCatalogTasks = []; tasks.render(); const empty = node('map-tasks').hidden;
      process.stdout.write(JSON.stringify({seen, searching, empty}));
    """)
    assert result["seen"] == [False, False, True, False]
    assert result["searching"] is True
    assert result["empty"] is True
