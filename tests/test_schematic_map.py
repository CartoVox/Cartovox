"""The schematic network map (world/schematic_map.py): a world's routes as a
transit diagram whose every segment runs at a multiple of 45 degrees."""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from world import schematic_map as sm

PLACES = {"C1": (8, 8), "t1": (8, 20), "t2": (14, 21), "t3": (20, 30), "s1": (9, 44),
          "t4": (12, 33), "t5": (24, 12)}
NAMES = {"C1": "Aldmoor", "t1": "Brack", "t2": "Cindle", "t3": "Dunholm", "s1": "Eskby",
         "t4": "Fallow", "t5": "Gorse"}


def _line(a, b):
    """Grid cells from one place to another, one step at a time."""
    (r0, c0), (r1, c1) = a, b
    steps = max(abs(r1 - r0), abs(c1 - c0))
    return [[round(r0 + (r1 - r0) * k / steps), round(c0 + (c1 - c0) * k / steps)]
            for k in range(steps + 1)]


def _world(root: Path, *, markets=True) -> Path:
    roads = [("C1", "t1"), ("t1", "t2"), ("t2", "t3"), ("t1", "t4"), ("t4", "s1"), ("C1", "t5")]
    settlement = {
        "roads": [_line(PLACES[a], PLACES[b]) for a, b in roads],
        "road_ends": [[a, b] for a, b in roads],
        "road_drawn": [None] * len(roads), "road_names": [None] * len(roads),
        "road_class": ["trunk", "trunk", "spur", "track", "track", "spur"],
        "sea_lanes": [_line(PLACES["t3"], PLACES["s1"])], "sea_lane_roles": [["t3", "s1"]],
        "sea_lane_drawn": [None], "sea_lane_names": [None],
        "railways": [_line(PLACES["C1"], PLACES["t2"])], "railway_ends": [["C1", "t2"]],
        "railway_drawn": ["edit_rail_1"], "railway_names": ["The Iron Way"],
        "railway_class": ["mainline"],
        "route_places": {role: list(cell) for role, cell in PLACES.items()},
    }
    source = {"schema_version": 1, "grid": {"width": 64, "height": 32, "radius_km": 6371.0},
              "coordinate_units": "grid row, column", "settlement": settlement,
              "names": {"cities": NAMES}}
    root.mkdir(parents=True, exist_ok=True)
    (root / "transport_source.json").write_text(json.dumps(source))
    (root / "world_config.json").write_text(json.dumps({"seed": 3, "leyline_max_km": 9000.0}))
    powers = [{"name": "Glasswaste", "lat": 10.0, "lon": 20.0, "theme": "volcanic"},
              {"name": "Ashlands", "lat": 15.0, "lon": 30.0, "theme": "volcanic"},
              {"name": "Maelstrom", "lat": -20.0, "lon": -60.0, "theme": "ocean"}]
    (root / "world_summary.json").write_text(json.dumps({
        "names": {"world": "Vorgoth", "cities": NAMES, "continents": {"L1": "Ithiliath", "L2": "Sam"}},
        "places_of_power": powers}))
    lore = {"markets": []}
    if markets:
        # Salt is bought at Dunholm from Aldmoor along roads 1, 2 and 3.
        lore["markets"] = [{"id": "m1", "name": "Dunholm market", "settlement": "t3",
                            "prices": {"salt": {"price": 1.4, "origin": "C1",
                                                "path_ids": ["road_1", "road_2", "road_3"]}}}]
    (root / "world_lore.json").write_text(json.dumps(lore))
    landmass = np.zeros((32, 64), dtype=np.int32)
    landmass[:, :38] = 1
    landmass[:, 40:] = 2
    np.savez(root / "world_data.npz", landmass_id=landmass)
    return root


def _segments(svg: str, layer: str):
    tree = ET.fromstring(svg)
    namespace = {"svg": "http://www.w3.org/2000/svg"}
    group = next(g for g in tree.iter("{http://www.w3.org/2000/svg}g") if g.get("id") == layer)
    out = []
    for path in group.findall("svg:path", namespace):
        for part in re.findall(r"M([^M]+)", path.get("d") or ""):
            points = [tuple(map(float, pair.split())) for pair in part.split("L")]
            out.extend(zip(points, points[1:]))
    return out


def _octilinear(start, end, tolerance=0.6):
    angle = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])) % 45.0
    return min(angle, 45.0 - angle) <= tolerance or math.dist(start, end) < 0.5


def test_a_course_runs_only_at_multiples_of_45_degrees():
    for end in [(5, 0), (0, 4), (3, 3), (5, 2), (-4, 7), (2, -6), (-7, -1)]:
        course = sm.octilinear_course((0, 0), end, [])
        assert course[0] == (0, 0) and course[-1] == end and len(course) <= 3
        for (x0, y0), (x1, y1) in zip(course, course[1:]):
            dx, dy = x1 - x0, y1 - y0
            assert dx == 0 or dy == 0 or abs(dx) == abs(dy)


def test_a_course_bends_away_from_a_station_in_its_way():
    # Diagonal first would bend on (2, 2), where a station stands.
    course = sm.octilinear_course((0, 0), (5, 2), [(2, 2)])
    assert (2, 2) not in course


def test_the_layout_gives_every_station_its_own_point_and_is_repeatable():
    geo = np.array([[0.0, 0.0], [1.0, 0.1], [1.1, 0.2], [3.0, 2.0], [8.0, 0.0], [8.5, 1.0]])
    edges = [(0, 1), (1, 2), (2, 3), (4, 5)]
    first = sm.network_layout(geo, edges)
    assert len({tuple(point) for point in first.tolist()}) == len(geo)
    assert np.array_equal(first, sm.network_layout(geo, edges))
    # West stays west: the far network is laid to the east of the near one.
    assert first[4:, 0].min() > first[:4, 0].min()


def test_the_network_reads_the_saved_routes_and_marks_interchanges(tmp_path):
    world = _world(tmp_path / "w")
    network = sm.build_network(str(world), stations="all")
    kinds = sorted({line["kind"] for line in network["lines"]})
    assert kinds == ["railway", "road", "sea_lane"]
    assert len(network["stations"]) == len(PLACES)
    # Cindle is on a railway and a road: an interchange. Gorse ends one road.
    assert network["stations"]["t2"]["interchange"] and network["stations"]["t2"]["hub"]
    assert not network["stations"]["t5"]["hub"]
    rail = next(line for line in network["lines"] if line["kind"] == "railway")
    road = next(line for line in network["lines"] if line["id"] == "road_1")
    # A train is far quicker than a rider over its distance.
    assert rail["days"] / rail["km"] < road["days"] / road["km"]


def test_folding_keeps_interchanges_and_counts_the_stops_it_folds(tmp_path):
    world = _world(tmp_path / "w")
    every = sm.build_network(str(world), network="roads", stations="all")
    hubs = sm.build_network(str(world), network="roads", stations="hubs")
    # Fallow is only a stop between Brack and Eskby; Cindle between Brack and Dunholm.
    assert "t4" in every["stations"] and "t4" not in hubs["stations"]
    folded = next(line for line in hubs["lines"] if {line["a"], line["b"]} == {"t1", "s1"})
    assert folded["via"] == 1
    assert "C1" in hubs["stations"] and "s1" in hubs["stations"]


def test_trade_draws_only_the_routes_the_markets_use(tmp_path):
    world = _world(tmp_path / "w")
    network = sm.build_network(str(world), network="trade", stations="all")
    assert sorted(line["id"] for line in network["lines"]) == ["road_1", "road_2", "road_3"]


def test_ley_lines_join_places_of_power_of_one_theme(tmp_path):
    world = _world(tmp_path / "w")
    network = sm.build_network(str(world), network="ley")
    assert [sorted(network["stations"][end]["name"] for end in (line["a"], line["b"]))
            for line in network["lines"]] == [["Ashlands", "Glasswaste"]]


def test_an_area_keeps_one_landmass_and_its_sea_lanes(tmp_path):
    world = _world(tmp_path / "w")
    plan = sm.plan(str(world), scope="L2", stations="all")
    assert plan["scope_name"] == "Sam"
    # Eskby alone stands on L2: its road from Fallow crosses to L1, but its
    # sea lane to Dunholm is kept with Dunholm at the edge.
    assert plan["lines"] == 1 and plan["stations"] == 2
    assert [row["id"] for row in plan["scopes"]] == ["L1"]


def test_the_svg_is_octilinear_and_names_the_interchanges(tmp_path):
    world = _world(tmp_path / "w")
    result = sm.export_schematic_map(str(world), fmt="svg", stations="all")
    svg = Path(result["path"]).read_text(encoding="utf-8")
    assert result["content_type"] == "image/svg+xml" and result["stations"] == len(PLACES)
    segments = _segments(svg, "layer-lines")
    assert segments
    # Lines sharing a course are drawn side by side, offset in parallel: the
    # mitred offsets of a bend keep their 45 degree legs.
    assert all(_octilinear(a, b) for a, b in segments)
    for name in ("Aldmoor", "Cindle", "Vorgoth"):
        assert name in svg
    assert re.search(r'id="time-\d+"[^>]*>[^<]* d<', svg) or " h<" in svg


def test_the_pdf_is_written_with_live_text(tmp_path):
    world = _world(tmp_path / "w")
    result = sm.export_schematic_map(str(world), fmt="pdf", network="trade", stations="all")
    payload = Path(result["path"]).read_bytes()
    assert payload.startswith(b"%PDF") and b"/Font" in payload and result["lines"] == 3
    # With only interchanges kept, the market's one way folds into one line.
    assert sm.plan(str(world), network="trade")["lines"] == 1


def test_bad_choices_and_empty_networks_are_refused(tmp_path):
    world = _world(tmp_path / "w", markets=False)
    with pytest.raises(ValueError):
        sm.export_schematic_map(str(world), network="canals")
    with pytest.raises(ValueError):
        sm.export_schematic_map(str(world), scope="../x")
    with pytest.raises(ValueError, match="no routes"):
        sm.export_schematic_map(str(world), network="trade")


def test_the_export_routes_answer_the_plan_and_the_file(tmp_path):
    from studio_routes.world_exports import get_schematic_map, get_schematic_map_plan
    world = _world(tmp_path / "w")
    plan = get_schematic_map_plan("w", str(world), {"network": ["all"], "stations": ["all"]}, {})
    assert plan.status == 200 and plan.body["stations"] == len(PLACES)
    preview = plan.body["preview"]
    assert len(preview["source"]) == len(preview["diagram"]) > 0
    assert preview["source"] != preview["diagram"]
    empty = get_schematic_map_plan("w", str(tmp_path), {}, {})
    assert empty.status == 200 and empty.body["lines"] == 0
    response = get_schematic_map("w", str(world), {"format": ["pdf"]}, {})
    assert response.download_name.endswith("_schematic_map.pdf")
    refused = get_schematic_map("w", str(world), {"network": ["nothing"]}, {})
    assert refused.status == 400


def _save_city_with_arterials(world_dir: Path, place_id: str = "C1", name: str = "Aldmoor") -> Path:
    folder = world_dir / "cities" / place_id
    folder.mkdir(parents=True, exist_ok=True)
    header = {
        "format": "cartovox-city",
        "version": 1,
        "id": place_id,
        "name": name,
        "seed": 7,
        "engine": {"id": "cartovox-city", "version": "1.0.0"},
        "population": {"target": 12000, "placed": 12000},
        "frame": {"units": "m", "axes": "x-east-y-south", "extent": [-400, -400, 800, 800], "site": None},
        "terrain": {"cell_m": 10.0, "origin": [-400, -400], "cols": 80, "rows": 80,
                    "height": "terrain/height.i16.gz", "water": "terrain/water.json"},
        "intent": {},
        "revision": 1,
        "plan": {
            "districts": [],
            "gates": [
                {"id": "gate:north", "point": [0, -240]},
                {"id": "gate:east", "point": [260, 0]},
                {"id": "gate:south", "point": [0, 240]},
                {"id": "gate:west", "point": [-250, 0]},
            ],
            "squares": [{"id": "square-1", "point": [0, 0]}],
            "bridges": [{"id": "arterials:bridge:0", "a": [120, 0], "b": [180, 0]}],
            "arterials": {
                "nodes": [{"id": "core", "point": [0, 0], "kind": "centre"}],
                "edges": [
                    {"id": "e1", "kind": "radial", "class": "royal", "points": [[0, 0], [0, -240]]},
                    {"id": "e2", "kind": "radial", "class": "royal", "points": [[0, 0], [120, 0]]},
                    {"id": "e3", "kind": "bridge", "class": "royal", "points": [[120, 0], [180, 0]]},
                    {"id": "e4", "kind": "radial", "class": "royal", "points": [[180, 0], [260, 0]]},
                    {"id": "e5", "kind": "radial", "class": "royal", "points": [[0, 0], [0, 240]]},
                    {"id": "e6", "kind": "radial", "class": "royal", "points": [[0, 0], [-250, 0]]},
                    {"id": "e7", "kind": "ring", "class": "main", "points": [[0, -240], [120, -120], [260, 0]]},
                    {"id": "e8", "kind": "ring", "class": "main", "points": [[260, 0], [120, 120], [0, 240]]},
                    {"id": "e9", "kind": "ring", "class": "main", "points": [[0, 240], [-120, 120], [-250, 0]]},
                ],
            },
        },
        "districts": [],
    }
    (folder / "city.json").write_text(json.dumps(header), encoding="utf-8")
    (folder / "names.json").write_text(json.dumps({
        "names": {
            "gate:north": "Northgate",
            "gate:east": "Harbour Gate",
            "gate:south": "Rivergate",
            "gate:west": "Old West Gate",
            "square-1": "Market Cross",
            "arterials:bridge:0": "Stone Bridge",
        }
    }), encoding="utf-8")
    return folder


def test_city_arterial_streets_render_as_octilinear_svg_and_pdf(tmp_path):
    world = _world(tmp_path / "w")
    _save_city_with_arterials(world, "C1", "Aldmoor")

    cities = sm.city_scopes(str(world))
    assert cities == [{"id": "city:C1", "place_id": "C1", "name": "Aldmoor", "streets": 9}]

    city_plan = sm.plan(str(world), scope="city:C1", stations="all")
    assert city_plan["lines"] >= 6
    assert city_plan["stations"] >= 5
    assert city_plan["cities"] == cities

    svg_res = sm.export_schematic_map(str(world), scope="city:C1", fmt="svg", stations="all", pace="foot")
    svg = Path(svg_res["path"]).read_text(encoding="utf-8")
    assert svg_res["content_type"] == "image/svg+xml"
    segments = _segments(svg, "layer-lines")
    assert segments and all(_octilinear(a, b) for a, b in segments)
    for label in ("Aldmoor", "Arterial streets", "Market Cross", "Northgate"):
        assert label in svg

    pdf_res = sm.export_schematic_map(str(world), network="city_streets", fmt="pdf", stations="hubs", pace="foot")
    payload = Path(pdf_res["path"]).read_bytes()
    assert payload.startswith(b"%PDF") and b"/Font" in payload


def test_dense_sheet_samples_the_same_routes_on_both_sides_without_cutting_the_export():
    stations = {f"C{n}": {"cell": [n // 20, n % 20]} for n in range(300)}
    lines = [{"a": f"C{n}", "b": f"C{n+1}"} for n in range(299)]
    preview = sm._comparison({"stations": stations, "lines": lines, "plane": True})
    assert preview["sample"] and len(preview["source"]) == len(preview["diagram"]) == 255
    assert len(lines) == 299 and len(stations) == 300
