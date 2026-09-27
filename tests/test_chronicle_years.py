"""The Chronicle read by year (F-2): dated eras and events, what holds in a year, and two years compared."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.historical_maps import _normalise_era, _year, update_historical_map, load_historical_map

MODULE = Path(__file__).resolve().parents[1] / "web" / "chronicle.js"


def test_a_year_is_read_only_from_a_number():
    assert [_year(value) for value in ("340", "Year 12", "-80 BR", "y. 5", 7, 12.9)] == [340, 12, -80, 5, 7, 12]
    assert [_year(value) for value in ("Deep time", "The present", "", None, True, "123456789")] == [None] * 6


def test_eras_and_events_keep_their_years_and_an_era_reads_its_label():
    era = _normalise_era({"title": "The Long Peace", "year_label": "Year 300 to 410",
                          "events": [{"title": "The charter", "year": "312", "end_year": 340},
                                     {"title": "Undated", "year": "Present"}]}, 0)
    assert (era["start_year"], era["end_year"]) == (300, None)
    assert [(row["year"], row["end_year"]) for row in era["events"]] == [(312, 340), (None, None)]
    given = _normalise_era({"title": "A", "year_label": "Year 5", "start_year": -20, "end_year": 40}, 0)
    assert (given["start_year"], given["end_year"]) == (-20, 40)


def test_years_survive_the_editing_commands(tmp_path):
    update_historical_map(str(tmp_path), {"action": "add_era", "era": {"title": "Founding", "start_year": 1}})
    data = load_historical_map(str(tmp_path))
    era = data["eras"][0]
    update_historical_map(str(tmp_path), {"action": "save_event", "era_id": era["id"], "event": {
        "id": "event_wall", "type": "war", "title": "The wall war", "year": 40, "end_year": 52,
        "geometry": {"type": "point", "coordinates": [10, 10]}}})
    update_historical_map(str(tmp_path), {"action": "update_era", "era_id": era["id"], "updates": {"end_year": 100}})
    era = load_historical_map(str(tmp_path))["eras"][0]
    assert (era["start_year"], era["end_year"]) == (1, 100)
    assert (era["events"][0]["year"], era["events"][0]["end_year"]) == (40, 52)


def test_what_holds_in_a_year_and_what_changes_between_two():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    eras = [
        {"start_year": 100, "events": [{"id": "war", "year": 110, "end_year": 130},
                                       {"id": "crown", "persistent": True},
                                       {"id": "plague", "year": 150}]},
        {"start_year": 200, "events": [{"id": "proposal", "year": 205, "persistent": True,
                                        "canon_status": "generated_proposal"},
                                       {"id": "fair"}]},
        {"title": "The present", "events": [{"id": "undated"}]},
    ]
    script = f"""const c=require({json.dumps(str(MODULE))});
const eras={json.dumps(eras)};
const ids=rows=>rows.map(row=>row.event.id);
const out={{range:c.yearRange(eras)}};
for (const y of [100,115,150,199,200,205,260]) out[y]=[ids(c.atYear(eras,y)),ids(c.atYear(eras,y,{{cumulative:false}})),c.eraAt(eras,y)];
const d=c.compareYears(eras,115,200); out.compare=[ids(d.began),ids(d.ended),ids(d.held)];
process.stdout.write(JSON.stringify(out));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["range"] == {"min": 100, "max": 205}
    assert out["100"] == [["crown"], ["crown"], 0]
    assert out["115"] == [["war", "crown"], ["war", "crown"], 0]
    # Without an end, an event holds for the rest of its era; a lasting one
    # for good, unless persistent consequences are off.
    assert out["199"] == [["crown", "plague"], ["crown", "plague"], 0]
    assert out["200"] == [["crown", "fair"], ["fair"], 1]
    # A proposal nobody has accepted stays in its own era.
    assert out["205"] == [["crown", "proposal", "fair"], ["proposal", "fair"], 1]
    assert out["260"] == [["crown"], [], 1]
    assert out["compare"] == [["fair"], ["war"], ["crown"]]
