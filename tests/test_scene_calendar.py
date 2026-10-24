"""A scene's Day and Hour are read on the world's own calendar.

A hands-on report (24 October 2026): on a world of 402 local days of 26
hours, the Manuscript's scene fields prompted "Day of year 1–365" and
"Hour 0–23", Earth's calendar, on every world.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world.manuscript import (ManuscriptError, create_book, create_chapter, list_manuscript,
                              set_scene_details)
from world.manuscript.scenes import world_calendar

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(tmp_path, *, year=None, day=None):
    from professionalization_world import build_professionalization_world
    world = build_professionalization_world(tmp_path)
    config = json.loads((world / "world_config.json").read_text())
    if year is not None:
        config["year_length_days"] = year
    if day is not None:
        config["day_length_hours"] = day
    (world / "world_config.json").write_text(json.dumps(config))
    return world


def test_a_long_year_of_long_days_is_the_range_the_fields_offer(tmp_path):
    world = _world(tmp_path, year=402.0, day=26.0)
    calendar = world_calendar(str(world))
    assert (calendar["last_day"], calendar["last_hour"]) == (402, 25)
    assert list_manuscript(str(world))["calendar"] == calendar


def test_an_earthlike_world_keeps_earths_calendar(tmp_path):
    calendar = world_calendar(str(_world(tmp_path, year=365.25, day=24.0)))
    assert (calendar["last_day"], calendar["last_hour"]) == (365, 23)


def test_a_scene_outside_the_worlds_calendar_is_refused_with_its_range(tmp_path):
    world = str(_world(tmp_path, year=402.0, day=26.0))
    create_book(world, "Lantern Sea")
    create_chapter(world, "Lantern Sea", "The Monsoon Road", markdown="By dusk.\n")
    book = set_scene_details(world, "Lantern Sea", "The Monsoon Road", "open", {"day": 400, "hour": 25})
    scene = book["chapters"][0]["scenes"][0]
    assert (scene["day"], scene["hour"]) == (400, 25)
    with pytest.raises(ManuscriptError, match="1 to 402"):
        set_scene_details(world, "Lantern Sea", "The Monsoon Road", "open", {"day": 403})
    with pytest.raises(ManuscriptError, match="0 to 25 in this world’s 26-hour day"):
        set_scene_details(world, "Lantern Sea", "The Monsoon Road", "open", {"hour": 26})


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_fields_prompt_the_worlds_range():
    source = textwrap.dedent(f"""
        const Text = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const day = {{}}, hour = {{}};
        Text.applySceneCalendar(day, hour, {{ last_day: 402, last_hour: 25 }});
        const earth = {{}};
        Text.applySceneCalendar(earth, null, null);
        process.stdout.write(JSON.stringify({{ day, hour, earth }}));
    """)
    result = json.loads(subprocess.run([NODE, "-e", source], capture_output=True, text=True,
                                       check=True, timeout=60).stdout)
    assert result["day"] == {"min": "1", "max": "402", "placeholder": "1–402"}
    assert result["hour"] == {"min": "0", "max": "25", "placeholder": "0–25"}
    assert result["earth"]["placeholder"] == "1–365"
