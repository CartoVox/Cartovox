"""A realm's page tells its history run: the run's turning points, each opening in the Chronicle."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import living_history_world as fixture  # noqa: E402

from world import gazetteer as gz  # noqa: E402
from world import living_history as lh  # noqa: E402
from world.historical_maps import load_historical_map  # noqa: E402


def test_a_realm_page_lists_the_run_events_it_took_part_in(tmp_path):
    world = fixture.build(tmp_path / "world")
    lh.run_history(str(world), {"span": 300, "tempo": "turbulent"})
    events = {row["id"]: row for era in load_historical_map(str(world))["eras"] for row in era["events"]}
    counts = {}
    for row in events.values():
        for name in row["participants"]:
            counts[name] = counts.get(name, 0) + 1
    name = max(counts, key=counts.get)
    section = gz._chronicle_section(gz._World(str(world)), {"name": name, "kind": "realms", "id": "realms:x"})
    assert section and section["id"] == "chronicle"
    linked = [item for item in section["items"] if item.get("chronicle_event")]
    assert linked and all(item["chronicle_event"] in events for item in linked)
    assert all(item["status"] == gz.MODELLED for item in linked)
    assert len(linked) <= gz.MAX_LIST * 2
    if counts[name] > gz.MAX_LIST * 2:
        # More than the page shows: the rest are counted, and the shown ones run in order.
        assert str(section["items"][-1]["title"]).endswith("more in the Chronicle")
        years = [events[item["chronicle_event"]]["year"] for item in linked]
        assert years == sorted(years)


def test_spread_keeps_the_first_and_last():
    assert gz._spread(list(range(10)), 3) == [0, 4, 9]
    assert gz._spread([1, 2], 5) == [1, 2] and gz._spread([1, 2], 0) == []


def test_dossiers_share_one_read_of_the_filed_events_until_an_edit(tmp_path, monkeypatch):
    from world import historical_maps
    from world.manifest import atomic_write_json

    path = tmp_path / historical_maps.HISTORY_FILE
    doc = {"eras": [{"id": "one", "events": [{"id": "lh_first", "title": "Old title"}]}]}
    atomic_write_json(str(path), doc)
    normalise = historical_maps._normalise_all
    reads = []

    def counted(rows):
        reads.append(len(rows))
        return normalise(rows)

    monkeypatch.setattr(historical_maps, "_normalise_all", counted)
    for _ in range(2):
        assert gz._World(str(tmp_path)).chronicle_events[0][1]["title"] == "Old title"
    doc["eras"][0]["events"][0]["title"] = "New title"
    atomic_write_json(str(path), doc)
    assert gz._World(str(tmp_path)).chronicle_events[0][1]["title"] == "New title"
    assert reads == [1, 1]
