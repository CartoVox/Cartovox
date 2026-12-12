"""Travel's From and To list every settlement a journey can be planned between.

A hands-on report (24 October 2026) found the pickers offering 128 places on
a world of 458: only the 90 most suitable towns were listed, so Jarlefjordr
and Garheimr could be reached only through their dossiers' "Journey from
here", which Travel then accepted.
"""

from __future__ import annotations

import json

from world.travel_inputs import travel_places


def _world_with_towns(tmp_path, count):
    from professionalization_world import _lat, _lon, build_professionalization_world
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["towns"] = [{
        "row": 12, "col": 10 + index % 16, "lat": _lat(12), "lon": _lon(10 + index % 16),
        "kind": "market town", "port": False, "coast_distance_km": 400.0,
        "shore_distance_km": 350.0, "suitability": 1.0 - index / (count + 1),
    } for index in range(count)]
    summary["names"]["cities"].update({f"t{index + 1}": f"Town {index + 1}" for index in range(count)})
    (world / "world_summary.json").write_text(json.dumps(summary))
    return world


def test_every_town_is_offered_not_only_the_most_suitable(tmp_path):
    world = _world_with_towns(tmp_path, 150)
    places = travel_places(str(world))["places"]
    ids = {place["id"] for place in places}
    # Both centres and all 150 towns, the least suitable among them.
    assert len(places) == 152
    assert {"C1", "s1", "t1", "t150"} <= ids


def test_a_caller_may_still_ask_for_fewer_towns_and_keep_the_ones_it_names(tmp_path):
    world = _world_with_towns(tmp_path, 150)
    trimmed = {place["id"] for place in travel_places(str(world), town_limit=90, include=["t150"])["places"]}
    assert "t150" in trimmed and "t149" not in trimmed and len(trimmed) == 93


def test_chronicle_targets_keep_every_place_in_travel_order_without_reading_modes(tmp_path, monkeypatch):
    from world import travel_inputs
    from world.historical_state import map_targets

    world = str(_world_with_towns(tmp_path, 150))
    expected = [{"id": row["id"], "title": row["name"]} for row in travel_places(world)["places"]]

    def unused(*args, **kwargs):
        raise AssertionError("The Chronicle needs no route modes")

    monkeypatch.setattr(travel_inputs, "travel_places", unused)
    assert map_targets(world)["settlements"] == expected
