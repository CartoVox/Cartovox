"""A run's history reads as cause and effect: each event names the earlier events behind it."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import living_history_world as fixture  # noqa: E402

from test_chronicle_connections import world as connections_world  # noqa: E402,F401
from world import living_history as lh  # noqa: E402
from world.chronicle_connections import event_connections  # noqa: E402
from world.history_engine import Engine, RunParams  # noqa: E402
from world.history_events import cause  # noqa: E402
from world.history_ground import build_ground, read_world  # noqa: E402
from world.historical_maps import load_historical_map, update_historical_map  # noqa: E402


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = fixture.build(tmp_path_factory.mktemp("causes") / "world")
    lh.run_history(str(folder), {"span": 300, "tempo": "turbulent"})
    import json
    return str(folder), json.loads(Path(folder, lh.RUN_FILE).read_text())


def test_a_cause_names_only_the_events_it_cites():
    assert "events" not in cause("Treasuries", "Both were full.", "treasury")
    assert cause("Famine", "The famine of 12.", "realm record", events=["y12-famine-r", None, "y12-famine-r"])[
        "events"] == ["y12-famine-r"]


def test_every_cited_cause_is_an_earlier_event_of_the_same_run(run):
    _, log = run
    by_id = {row["id"]: row for row in log["events"]}
    cited = [(row, item) for row in log["events"] for reason in row["causes"] for item in reason.get("events") or []]
    assert cited, "a turbulent run tells no event that another led to"
    for row, item in cited:
        assert item in by_id, f"{row['id']} cites {item}, which the run never told"
        assert by_id[item]["year"] <= row["year"]
    # The wars, collapses and abandonments say which shocks lay behind them.
    assert {row["kind"] for row, _ in cited} & {"conquest", "annexation", "war", "collapse", "secession",
                                               "town_abandoned", "migration"}


def test_a_note_keeps_the_event_that_told_it(tmp_path):
    folder = fixture.build(tmp_path / "world")
    engine = Engine(build_ground(read_world(str(folder)), fixture.SEED), fixture.SEED, RunParams(span=100))
    row = engine.note(0, 5, "succession", "the succession crisis of 5", "y5-succession-realm_1")
    assert row == [5, "succession", "the succession crisis of 5", "y5-succession-realm_1"]
    assert engine.realms[0]["notes"][-1] is row


def test_the_chronicle_files_every_cause_a_told_event_cites(run):
    world, log = run
    data = load_historical_map(world, branch="canon")
    events = {row["id"]: row for era in data["eras"] for row in era["events"]}
    linked = [row for row in events.values() if row.get("led_from")]
    assert linked
    for row in linked:
        # Lesser events (a succession crisis, a lean year) are filed when a told event names them.
        assert set(row["led_from"]) <= set(events), row["id"]
    lesser = {"lh_" + row["id"] for row in log["events"] if row["prominence"] < lh.CHRONICLE_MIN_PROMINENCE}
    cited = {item for row in linked for item in row["led_from"]}
    assert lesser & cited, "no lesser cause (a succession crisis, a lean year) was filed"
    assert not (lesser - cited) & set(events), "a lesser event nobody cites was filed"


def test_connections_say_what_led_to_an_event_and_what_it_led_to(run):
    world, _ = run
    data = load_historical_map(world, branch="canon")
    events = {row["id"]: row for era in data["eras"] for row in era["events"]}
    later = next(row for row in events.values() if row.get("led_from"))
    earlier = later["led_from"][0]
    report = event_connections(world, later["id"])
    assert earlier in [row["id"] for row in report["because"]]
    assert all({"id", "title", "year", "era", "type"} <= set(row) for row in report["because"])
    back = event_connections(world, earlier)
    assert later["id"] in [row["id"] for row in back["followed"]]
    years = [row["year"] for row in back["followed"]]
    assert years == sorted(years)


def test_an_author_event_has_no_invented_causes_and_a_deleted_cause_is_left_out(connections_world):
    world = str(connections_world)
    report = event_connections(world, "event_charter")
    assert report["because"] == [] and report["followed"] == []
    era = load_historical_map(world)["eras"][0]["id"]
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_toll", "title": "The toll war", "year": 30, "led_from": ["event_charter", "event_gone"]}})
    report = event_connections(world, "event_toll")
    assert [row["id"] for row in report["because"]] == ["event_charter"]
    assert [row["id"] for row in event_connections(world, "event_charter")["followed"]] == ["event_toll"]
