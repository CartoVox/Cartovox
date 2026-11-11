"""What a Deep Time crust remembers (world/geologic_history.py RECORD_FIELDS):
every episode that shaped it in order, the kinds of event it ever went
through as ore belts, and the time it lay under a shallow sea as fossil beds
and limestone; and how the viewer reads them back (world/geologic_history_eras.py,
web/deep-time-viewer.js)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import numpy as np
import pytest

from world.geologic_history import (
    CONTINENTAL, EVENT_ARC, EVENT_COLLISION, EVENT_HISTORY_DEPTH, EVENT_RIFTING,
    EVENT_SPREADING, EVENT_SUBDUCTION, EVENT_SUTURE, OCEANIC, CycleConfig,
    GeologicCycle, _record_events, empty_record, ore_belts, save_history)
from world.geologic_history_eras import ensure_era_view, era_probe, load_era

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SMALL = dict(seed=60613, width=64, height=32, duration_myr=100.0, step_myr=5.0,
             snapshot_interval_myr=25.0, breakup_end_myr=36.0,
             convergence_start_myr=46.0, n_plates=6)


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    folder = tmp_path_factory.mktemp("history") / "history_record"
    cycle = GeologicCycle(dataclasses.replace(CycleConfig(), **SMALL))
    save_history(cycle.run(), str(folder))
    return folder


def _push(record, code, time_myr, gap=12.5):
    mask = np.ones((1, 1), dtype=bool)
    _record_events(record, mask, np.full((1, 1), code, dtype=np.uint8), time_myr, gap)


def test_an_episode_runs_on_and_a_new_one_begins_after_a_quiet_spell():
    record = empty_record((1, 1))
    for time_myr in (5.0, 10.0, 15.0):
        _push(record, EVENT_ARC, time_myr)
    _push(record, EVENT_RIFTING, 20.0)
    _push(record, EVENT_RIFTING, 60.0)
    codes = record["event_codes"][0, 0]
    assert codes[:3].tolist() == [EVENT_ARC, EVENT_RIFTING, EVENT_RIFTING]
    assert record["event_from_myr"][0, 0, 0] == 5.0 and record["event_to_myr"][0, 0, 0] == 15.0
    assert record["event_from_myr"][0, 0, 2] == 60.0
    assert record["event_mask"][0, 0] == (1 << EVENT_ARC) | (1 << EVENT_RIFTING)


def test_a_collision_and_its_suture_are_one_orogeny():
    record = empty_record((1, 1))
    _push(record, EVENT_COLLISION, 10.0)
    _push(record, EVENT_SUTURE, 15.0)
    _push(record, EVENT_COLLISION, 20.0)
    _push(record, EVENT_SUBDUCTION, 25.0)
    _push(record, EVENT_ARC, 30.0)
    codes = record["event_codes"][0, 0]
    assert codes[:2].tolist() == [EVENT_SUTURE, EVENT_ARC]
    assert record["event_to_myr"][0, 0, 0] == 20.0
    # Each kind is still remembered as a bit for the ore belts.
    for code in (EVENT_COLLISION, EVENT_SUTURE, EVENT_SUBDUCTION, EVENT_ARC):
        assert record["event_mask"][0, 0] & (1 << code)


def test_a_full_record_forgets_its_oldest_episode():
    record = empty_record((1, 1))
    for index in range(EVENT_HISTORY_DEPTH + 2):
        _push(record, EVENT_ARC if index % 2 else EVENT_RIFTING, 100.0 * index)
    starts = record["event_from_myr"][0, 0]
    assert np.count_nonzero(record["event_codes"][0, 0]) == EVENT_HISTORY_DEPTH
    assert starts.tolist() == [100.0 * index for index in range(2, EVENT_HISTORY_DEPTH + 2)]


def test_the_record_rides_with_the_crust(saved):
    era = load_era(str(saved), 4)
    arrays = era["arrays"]
    codes = arrays["event_codes"]
    # Ocean floor made at a ridge during the run begins its story there, and
    # its age is the time since, wherever it has been carried.
    born = ((arrays["crust_kind"] == OCEANIC) & (codes[..., 0] == EVENT_SPREADING))
    assert born.any()
    since = era["age_myr"] - arrays["event_from_myr"][..., 0][born]
    assert np.all(np.abs(since - arrays["crust_age_myr"][born]) <= SMALL["step_myr"] + 1e-3)
    # Episodes are in order and none ends before it begins.
    filled = codes > 0
    starts = arrays["event_from_myr"]
    assert np.all(arrays["event_to_myr"][filled] >= starts[filled])
    assert np.all(np.diff(starts, axis=-1)[filled[..., 1:]] >= 0)
    # Only flooded continent keeps a sea's record.
    assert not np.any(arrays["shelf_sea_myr"][arrays["crust_kind"] == OCEANIC] > 0)
    assert np.all(arrays["warm_shelf_myr"] <= arrays["shelf_sea_myr"] + 1e-3)


def test_the_probe_tells_the_whole_story_in_order(saved):
    era = load_era(str(saved), 4)
    arrays = era["arrays"]
    depth = np.count_nonzero(arrays["event_codes"], axis=-1) \
        * (arrays["crust_kind"] == CONTINENTAL)
    row, col = np.unravel_index(int(np.argmax(depth)), depth.shape)
    assert depth[row, col] >= 2
    probe = era_probe(era, (col + 0.5) / SMALL["width"], (row + 0.5) / SMALL["height"])
    history = probe["history"]
    assert len(history) == depth[row, col]
    assert [entry["from_myr"] for entry in history] == sorted(entry["from_myr"] for entry in history)
    assert all(entry["began_before_era_myr"] >= entry["before_era_myr"] for entry in history)
    belts = ore_belts(arrays["event_mask"], arrays["crust_kind"] == CONTINENTAL)
    assert probe["ore_belts"] == [key for key, mask in belts.items() if mask[row, col]]
    assert probe["shelf_sea_myr"] == pytest.approx(float(arrays["shelf_sea_myr"][row, col]), abs=0.1)


def test_the_fossil_and_ore_views_draw_from_the_record(saved):
    from PIL import Image
    era = load_era(str(saved), 4)
    arrays = era["arrays"]
    assert (arrays["shelf_sea_myr"] >= 10).any()
    assert any(mask.any() for mask in ore_belts(arrays["event_mask"],
                                                arrays["crust_kind"] == CONTINENTAL).values())
    for view in ("fossils", "ores"):
        with Image.open(ensure_era_view(str(saved), 4, view)) as image:
            colours = len(image.convert("RGB").getcolors(1 << 20) or [])
        assert colours > 3


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_probe_card_lists_every_episode_oldest_first():
    probe = {"lat": 12.5, "lon": -40, "surface": "land", "elevation_m": 820,
             "crust": "continental", "thickness_km": 44, "rock_age_myr": 1800,
             "last_event": {"kind": "terrane suture", "before_era_myr": 20},
             "history": [
                 {"kind": "island-arc volcanism", "began_before_era_myr": 240, "before_era_myr": 200},
                 {"kind": "continental rifting", "began_before_era_myr": 150, "before_era_myr": 150},
                 {"kind": "terrane suture", "began_before_era_myr": 30, "before_era_myr": 20}],
             "history_complete": False, "shelf_sea_myr": 60, "warm_shelf_myr": 25,
             "ore_belts": ["suture", "arc"],
             "fragment": 2, "plate": 3, "welded_with": [], "speed_cm_yr": 4.25,
             "temperature_c": 4, "precipitation_mm": 640}
    script = textwrap.dedent(f"""
      const viewer = require({json.dumps(str(ROOT / 'web' / 'deep-time-viewer.js'))});
      const say = (key, values = {{}}) => key.replace(/\\{{(\\w+)\\}}/g, (m, n) => String(values[n]));
      console.log(JSON.stringify(viewer.probeLines({json.dumps(probe)}, say, value => value + ' C')));
    """)
    result = json.loads(subprocess.run([NODE, "-e", script], check=True,
                                       capture_output=True, text=True).stdout)
    assert result["story"] == [
        "Older episodes are beyond what this crust remembers.",
        "Island arc, 240–200 million years before this era.",
        "Continental rift, 150 million years before this era.",
        "Suture, 30–20 million years before this era.",
    ]
    assert ("Under a shallow sea for 60 million years, 25 of them warm: limestone and fossil beds."
            in result["lines"])
    assert ("Ore belts here: jade and chromite of an old suture; copper of an old volcanic arc."
            in result["lines"])
