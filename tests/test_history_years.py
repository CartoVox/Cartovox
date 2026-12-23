"""The history years inside a history's prose follow the world's calendar.

A run marks which numbers of a sentence are years as it writes them
(world/history_years.py) and every surface that shows the sentence writes
those in the calendar as it is when read. Unmarked histories, and worlds
with no calendar, read exactly as saved.
"""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

import pytest

from tests import living_history_world as fixture
from tests.node_helpers import run_node
from world import calendar_eras, history_years as hy, living_history as lh
from world.historical_maps import load_historical_map, update_historical_map

WEB = Path(__file__).resolve().parents[1] / "web"
AGES = {"eras": [{"name": "the Third Age", "short": "TA", "start": 0, "first": 5204},
                 {"name": "the Fourth Age", "short": "FoA", "start": 150, "first": 7001}]}

SENTENCES = [
    ("96 of 1,096 in {}, and 96 ships", (96,)),
    ("The famine of {} killed 150 (at worst 1.5%)", ((149, 151),)),
    ("Years {} and {}: 12 towns, 120 km", (12, 120)),
    ("From {} the road–12 ran", (-4,)),
    ("No year here: 12 of 30", ()),
]


def _write(pattern, values):
    return pattern.format(*(hy.years(*v) if isinstance(v, tuple) else hy.year(v) for v in values))


@pytest.mark.parametrize("pattern,values", SENTENCES)
def test_a_marked_sentence_is_saved_plain_and_told_in_the_calendar(pattern, values):
    reckoning = calendar_eras.normalise(AGES)
    text, marks = hy.split(_write(pattern, values))
    assert text == pattern.format(*("%s–%s" % v if isinstance(v, tuple) else str(v) for v in values))
    assert hy.shown(text, marks, reckoning) == pattern.format(
        *(calendar_eras.span_label(reckoning, *v) if isinstance(v, tuple) else calendar_eras.label(reckoning, v)
          for v in values))
    # Without a calendar, or without marks, the sentence is what was saved.
    assert hy.shown(text, marks, None) == text == hy.shown(text, None, reckoning)
    assert hy.split(hy.join(text, marks)) == (text, marks)
    assert json.loads(json.dumps(marks)) == marks


def test_the_browser_writes_the_same_sentences():
    reckoning = calendar_eras.normalise(AGES)
    rows = [hy.split(_write(*row)) for row in SENTENCES]
    # A text shortened or edited since, and marks nobody could have written.
    rows += [("The famine of 149", rows[1][1]), ("96 ships", rows[0][1]), ("in 96", {"96": {"at": "x", "of": 1}})]
    told = run_node(f"""
      const api = require({json.dumps(str(WEB / 'world-calendar.js'))});
      const list = {json.dumps(reckoning['eras'])};
      console.log(JSON.stringify({json.dumps(rows)}.map(([text, marks]) => api.prose(text, marks, list))));""")
    assert told == [hy.shown(text, marks, reckoning) for text, marks in rows]


def test_an_authors_edit_keeps_the_years_it_left_and_marks_no_count():
    old = hy.settle({"title": f"The harvest of {hy.year(96)} fed 40 towns"}, ("title",))
    same = hy.carry({"title": old["title"]}, old, ("title",))
    assert same == old
    renamed = hy.carry({"title": "The great harvest of 96 fed 96 towns"}, old, ("title",))
    assert hy.told(renamed, "title", calendar_eras.normalise(AGES)) == "The great harvest of 5300 TA fed 96 towns"
    assert "dated" not in hy.carry({"title": "96 towns"}, old, ("title",))


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    folder = fixture.build(tmp_path_factory.mktemp("years") / "world")
    lh.run_history(str(folder), {"span": 300, "tempo": "turbulent"})
    # A trade run's event (world/trade_empire.py), its years in its title.
    era = load_historical_map(str(folder))["eras"][0]
    event = hy.settle({"title": f"Herds carry Pudora through the failed harvest of {hy.year(96)}", "year": 96,
                       "type": "trade", "description": f"Grain ran out in {hy.years(96, 98)}; 96 carts came."},
                      hy.EVENT_FIELDS)
    update_historical_map(str(folder), {"action": "save_event", "era_id": era["id"], "event": event})
    return folder


def _set(world, value):
    path = Path(world) / calendar_eras.FILE
    if value is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(json.dumps({"schema_version": 1, **value}))


def _events(world):
    return [event for era in load_historical_map(str(world))["eras"] for event in era["events"]]


def test_no_mark_is_left_in_any_saved_file(world):
    for root, _dirs, files in os.walk(world):
        for name in files:
            data = (Path(root) / name).read_bytes()
            assert "".encode() not in data and b"\\ue0f0" not in data, name


def test_a_run_marks_every_year_its_sentences_tell(world):
    """"in", "since", "of" before a bare number, in titles and causes, is a year."""
    events = _events(world)
    assert sum("dated" in event for event in events) > 40
    loose = []
    for event in events:
        rows = [(event, field) for field in hy.EVENT_FIELDS]
        rows += [(row, field) for row in event["measured_evidence"] for field in hy.CAUSE_FIELDS]
        for row, field in rows:
            loose += re.findall(r"\b(?:year|since|(?:famine|lean year|harvest|war|plague) of) \d+\b.{0,20}",
                                hy.written(row, field))
    assert not loose


def _surfaces(world):
    from world import gazetteer, player_chronicle, world_website
    folder = str(world)
    return {
        "booklet": player_chronicle.markdown(player_chronicle.contents(folder)),
        "website": json.dumps(world_website._timeline_events(folder, None), ensure_ascii=False),
        "dossiers": json.dumps([event for _era, event in gazetteer._World(folder).chronicle_events],
                               ensure_ascii=False),
    }


def test_every_page_tells_the_years_in_the_calendar_and_follows_it(world):
    picked = [event for event in _events(world)
              if "title" in event.get("dated", {}) and event["canon_status"] != "generated_proposal"]
    assert picked
    _set(world, None)
    before = _surfaces(world)
    assert all(picked[0]["title"] in text for text in before.values())
    try:
        for first in (5204, 9100):
            ages = copy.deepcopy(AGES)
            ages["eras"][0]["first"] = first
            _set(world, ages)
            reckoning = calendar_eras.load(str(world))
            told = [hy.told(event, "title", reckoning) for event in picked]
            assert all(a != b["title"] for a, b in zip(told, picked))
            for name, text in _surfaces(world).items():
                assert all(title in text for title in told), name
                assert picked[0]["title"] not in text, name
    finally:
        _set(world, None)
    assert _surfaces(world) == before


def test_a_history_saved_before_marks_reads_as_it_did(world, tmp_path):
    raw = json.loads((world / "historical_map.json").read_text())

    def unmark(value):
        if isinstance(value, dict):
            return {key: unmark(item) for key, item in value.items() if key != "dated"}
        return [unmark(item) for item in value] if isinstance(value, list) else value

    (tmp_path / "historical_map.json").write_text(json.dumps(unmark(raw)))
    (tmp_path / "world_data.npz").write_bytes((world / "world_data.npz").read_bytes())
    _set(tmp_path, AGES)
    from world import gazetteer
    was = {event["id"]: (event["title"], event["description"]) for event in _events(tmp_path)}
    assert was == {event["id"]: (event["title"], event["description"])
                   for _era, event in gazetteer._World(str(tmp_path)).chronicle_events}


def test_an_event_edited_in_the_chronicle_keeps_its_years(world):
    path = world / "historical_map.json"
    saved = path.read_bytes()
    try:
        data = load_historical_map(str(world))
        era, event = next((era, event) for era in data["eras"] for event in era["events"]
                          if "title" in event.get("dated", {}))
        sent = {key: value for key, value in event.items() if key != "dated"}
        sent["title"] = event["title"] + ", as the songs tell"
        update_historical_map(str(world), {"action": "save_event", "era_id": era["id"], "event": sent})
        now = next(row for row in _events(world) if row["id"] == event["id"])
        reckoning = calendar_eras.normalise(AGES)
        assert now["title"] == sent["title"]
        assert hy.told(now, "title", reckoning) == hy.told(event, "title", reckoning) + ", as the songs tell"
        assert now["dated"]["description"] == event["dated"]["description"]
    finally:
        path.write_bytes(saved)
