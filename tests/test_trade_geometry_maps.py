"""The ES-1 trade geometry on closer maps of a built world: a region map's
step windows and a continent map's owned tiles (world/trade_geometry.py;
docs/design/es1-geometry-reader.md, part 2)."""

import dataclasses
from collections import Counter

import numpy as np
import pytest

from world import trade_geometry as tg
from world.field_source import (ContinentFieldSource, RegionFieldSource, WorldFieldSource)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A Sketch world, its smallest continent generated and a small region
    on that continent (as tests/test_continent_catalog.py builds them)."""
    from generate import build_world
    from world import continent_generation as gen
    from world import continents as cn
    from world import region_generation as rg
    from world import region_maps as rm
    from world.generation_quality import enforce_studio_quality
    from world.presets import get_preset_config
    from test_region_maps import _room
    world = str(tmp_path_factory.mktemp("es1-maps") / "world")
    cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
    build_world(dataclasses.replace(cfg, seed=11, out_dir=world), atlas_enabled=False,
                prepare_deferred_atlas=False)
    analysis = cn.analyse(world)
    continent = min(analysis["continents"], key=lambda c: c["frames"]["standard"].frame.w
                    * c["frames"]["standard"].frame.h)
    number = continent["number"]
    gen.generate(world, number, workers=1)
    patch = pytest.MonkeyPatch()
    patch.setattr(rm, "DETAIL_LEVELS", {"standard": 300, "high": 600, "ultra": 1200})
    mainland = analysis["labels"] == continent["label"]
    lat, lon = cn.frame_centre(analysis["grid"], mainland)
    rid = rm.create_region(world, {"kind": "centre", "lat": round(lat, 6), "lon": round(lon, 6),
                                   "width": 300, "height": 240}, "Probe")["id"]
    rg.generate(world, rid, "standard", workers=1, room=_room())
    yield {"world": world, "number": number, "rid": rid}
    patch.undo()


def _owner_cells(graph):
    out = Counter()
    for node in graph.nodes:
        if node.kind == "land":
            out[node.owner] += node.cells
    return out


def _expected(land, realm):
    land = np.asarray(land, dtype=bool)
    realm = np.maximum(np.asarray(realm).astype(np.int64), -1)
    values, counts = np.unique(realm[land], return_counts=True)
    return Counter(dict(zip(values.tolist(), counts.tolist())))


def test_a_region_graph_reads_its_step_windows(built):
    world, rid = built["world"], built["rid"]
    source = RegionFieldSource(WorldFieldSource(world), rid, "standard")
    fields = source.fields(["land", "realm"])
    graph = tg.build_trade_graph(world, {"region": rid, "block": 16})
    geo = graph.geometry
    assert geo.kind == "region" and not geo.wraps_x and not geo.pole_join
    assert geo.frame.shape == source.frame.shape
    assert sum(n.cells for n in graph.nodes) == source.frame.h * source.frame.w
    assert _owner_cells(graph) == _expected(fields["land"], fields["realm"])
    assert all(n.id.startswith(f"region:{rid}:standard/") for n in graph.nodes)
    # Equal-area cells: every node's area is its cells times the cell's.
    cell = geo.frame.cell_km ** 2
    assert all(abs(n.area_km2 - n.cells * cell) < 1e-6 * max(1.0, n.area_km2)
               for n in graph.nodes)
    # A window reads only its own cells, and agrees with the source's window.
    h, w = source.frame.shape
    window = (h // 4, h // 2, w // 3, w // 3 + w // 4)
    part = tg.build_trade_graph(world, {"region": rid, "block": 16, "window": window})
    cut = source.fields(["land", "realm"],
                        window=(slice(window[0], window[1]), slice(window[2], window[3])))
    assert _owner_cells(part) == _expected(cut["land"], cut["realm"])
    # The step's LAEA frame both ways, never the globe's formula.
    rows = np.array([0.0, h / 2.0, h - 1.0])
    cols = np.array([0.0, w / 3.0, w - 1.0])
    lat, lon = geo.to_geo(rows, cols)
    assert np.allclose(np.column_stack(geo.to_native(lat, lon)), np.column_stack([rows, cols]),
                       atol=1e-6)
    assert np.allclose(lat, np.asarray(source.frame.lat_deg)[rows.astype(int), cols.astype(int)])


def test_a_regions_sites_are_placed_by_where_they_are(built):
    world, rid = built["world"], built["rid"]
    sites = tg.world_sites(world)
    assert Counter(s.kind for s in sites)["seat"] > 0
    graph = tg.build_trade_graph(world, {"region": rid, "block": 16, "sites": sites})
    placed = [n for n in graph.nodes if n.kind == "site"]
    assert len(placed) + len(graph.omitted) == len(sites)
    assert {o["reason"] for o in graph.omitted} <= {"outside", "excluded"}
    geo = graph.geometry
    by_id = {s.id: s for s in sites}
    for node in placed:
        site = by_id[node.id.rsplit(":", 1)[1]]
        row, col = geo.to_native(site.lat, site.lon)
        assert abs(float(row) - node.row) < 1e-6 and abs(float(col) - node.col) < 1e-6
        assert graph.neighbours(node.id)


def test_a_course_on_a_region_is_checked_in_its_own_cells(built):
    world, rid = built["world"], built["rid"]
    source = RegionFieldSource(WorldFieldSource(world), rid, "standard")
    land = np.asarray(source.fields(["land"])["land"], dtype=bool)
    h, w = land.shape
    row = int(np.argmax(land.sum(axis=1)))
    cols = np.flatnonzero(land[row])
    # The longest run of land along the row, and a course along it.
    breaks = np.flatnonzero(np.diff(cols) != 1)
    runs = np.split(cols, breaks + 1)
    run = max(runs, key=len)
    check = tg.verify_course(world, {"region": rid}, [(row, run[0]), (row, run[-1])])
    assert check.ok and check.cells == len(run)
    if run[-1] + 1 < w:
        over = tg.verify_course(world, {"region": rid}, [(row, run[0]), (row, run[-1] + 1)])
        assert (over.ok, over.reason, over.blocked_at) == (False, "water", (row, run[-1] + 1))
    outside = tg.verify_course(world, {"region": rid}, [(row, 0), (row, -3)], mode="any")
    assert outside.reason == "outside"


def test_a_continent_graph_reads_its_owned_tiles(built):
    world, number = built["world"], built["number"]
    source = ContinentFieldSource(WorldFieldSource(world), number)
    fields = source.fields(["land", "realm"])
    graph = tg.build_trade_graph(world, {"continent": number, "block": 32})
    geo = graph.geometry
    assert geo.kind == "continent" and geo.frame.shape == source.frame.shape
    assert sum(n.cells for n in graph.nodes) == source.frame.h * source.frame.w
    assert _owner_cells(graph) == _expected(fields["land"], fields["realm"])
    # Each tile archive is opened at most once per band of tiles it spans.
    from world import continents as cn
    tiles = len(cn.map_frame(world, number).tiles)
    assert 0 < graph.stats["tile_reads"] <= 3 * tiles * 2
    same = tg.build_trade_graph(world, {"continent": number, "block": 32}, block_rows=7)
    assert same.digest == graph.digest
