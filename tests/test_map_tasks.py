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

from world.map_catalog import (MAP_GROUPS, MAP_TASKS, STATIC_MAP_VIEWS,
                               build_map_catalog, map_tasks)


ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
TASK_IDS = [task["id"] for task in MAP_TASKS]


def _tagged(task_id: str) -> list[str]:
    return [view["id"] for view in STATIC_MAP_VIEWS
            if task_id in (view.get("tasks") or {})]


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
        "Peoples & borders", "Hazards", "Travel & trade", "Story & lore"]
    assert len(set(TASK_IDS)) == len(TASK_IDS)
    for task in MAP_TASKS:
        assert task["description"].endswith(".")


@pytest.mark.parametrize("task_id", TASK_IDS)
def test_every_question_has_four_to_eight_views(task_id):
    views = _tagged(task_id)
    assert 4 <= len(views) <= 8, (task_id, views)


def test_every_tag_names_a_real_question_with_a_line():
    for view in STATIC_MAP_VIEWS:
        for task_id, line in (view.get("tasks") or {}).items():
            assert task_id in TASK_IDS, (view["id"], task_id)
            # One plain line: no full stop, nothing that reads as cut off.
            assert line and line == line.strip(), view["id"]
            assert not line.endswith((".", "…", "...")), (view["id"], line)
            assert len(line) <= 80, (view["id"], line)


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
    words = ["Maps by question", "A short list for each thing you might ask", "Map questions"]
    for task in MAP_TASKS:
        words += [task["title"], task["description"]]
    for view in STATIC_MAP_VIEWS:
        words += list((view.get("tasks") or {}).values())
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
      const document = {getElementById: node};
      let essentials = false;
      const picked = [];
      const state = {activeLayer: 'relief',
        mapCatalog: [
          {id: 'temperature', title: 'Annual temperature', available: true},
          {id: 'precipitation', title: 'Annual rainfall', available: true},
          {id: 'koppen', title: 'Köppen climate classification', available: false,
           contract: {availability: {message: 'Re-simulate to draw Köppen codes.'}}},
          {id: 'relief', title: 'Physical relief', available: true}],
        mapCatalogTasks: [
          {id: 'climate', title: 'Climate & seasons', description: 'How warm and wet.',
           views: [{id: 'temperature', line: 'Warmth'}, {id: 'precipitation', line: 'Rain'},
                   {id: 'koppen', line: 'Codes'}, {id: 'gone', line: 'Not in this catalogue'}]},
          {id: 'terrain_water', title: 'Terrain & water', description: 'Land.',
           views: [{id: 'relief', line: 'Height'}]}]};
      const tasks = Tasks.create({state, document,
        surfaceDepth: () => ({isEssentials: () => essentials}),
        selectMapView: id => { picked.push(id); state.activeLayer = id; tasks.render(); return true; }});
      tasks.init();
      const click = target => node('map-tasks').click({target: {closest: selector =>
        selector === '[data-map-task-view]' ? target.view || null
          : selector === '[data-map-task]' ? target.task || null : null}});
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
      click({view: {dataset: {mapTaskView: 'precipitation'}, disabled: false}});
      const after = node('map-task-views').innerHTML;
      click({view: {dataset: {mapTaskView: 'koppen'}, disabled: true}});
      click({task: {dataset: {mapTask: 'climate'}}});
      process.stdout.write(JSON.stringify({before, html, after, picked,
        closed: node('map-task-views').hidden, row: node('map-task-row').innerHTML}));
    """)
    assert result["before"] is True
    assert result["html"].count("data-map-task-view=") == 3
    assert "Not in this catalogue" not in result["html"]
    assert 'data-i18n="Warmth"' in result["html"]
    assert "Re-simulate to draw Köppen codes." in result["html"]
    assert 'data-map-task-view="precipitation" aria-pressed="true"' in result["after"]
    assert result["picked"] == ["precipitation"]
    assert result["closed"] is True
    assert result["row"].count("data-map-task=") == 2
    assert 'data-i18n="Climate &amp; seasons"' in result["row"]


def test_essentials_opens_the_shortlist_first_and_the_author_choice_stands():
    result = _run("""
      const seen = [];
      tasks.render(); seen.push(node('map-tasks').open);
      essentials = true; tasks.render(); seen.push(node('map-tasks').open);
      node('map-tasks').open = false; tasks.render(); seen.push(node('map-tasks').open);
      essentials = false; tasks.render(); seen.push(node('map-tasks').open);
      tasks.render({hidden: true}); const searching = node('map-tasks').hidden;
      state.mapCatalogTasks = []; tasks.render(); const empty = node('map-tasks').hidden;
      process.stdout.write(JSON.stringify({seen, searching, empty}));
    """)
    assert result["seen"] == [False, True, False, False]
    assert result["searching"] is True
    assert result["empty"] is True
