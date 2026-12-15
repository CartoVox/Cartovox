"""The ES-1 trade geometry graph on every world shape
(world/trade_geometry.py; docs/design/es1-geometry-reader.md, part 2)."""

import math
from collections import Counter

import numpy as np
import pytest

import es1_worlds
from world import trade_geometry as tg
from world.field_source import WorldFieldSource


def _cells_by_kind(graph, kind):
    return sum(n.cells for n in graph.nodes if n.kind == kind)


def _edge(graph, a_pred, b_pred, seam=None):
    for e in graph.edges:
        na, nb = graph.node(e.a), graph.node(e.b)
        if (a_pred(na) and b_pred(nb)) or (a_pred(nb) and b_pred(na)):
            if seam is None or e.seam == seam:
                return e
    return None


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("es1-shapes")
    return {
        "globe": es1_worlds.globe(root / "globe"),
        "sheet": es1_worlds.sheet(root / "sheet"),
        "wrap": es1_worlds.sheet(root / "wrap", edge="wrap"),
        "ellipse": es1_worlds.sheet(root / "ellipse", outline="ellipse"),
        "torus": es1_worlds.sheet(root / "torus", torus=True),
        "disc": es1_worlds.disc(root / "disc"),
        "disc1": es1_worlds.disc(root / "disc1", faces=1),
        "ring": es1_worlds.ring(root / "ring"),
        "system": es1_worlds.ring_system(root / "system"),
    }


def test_each_world_opens_as_its_own_shape(worlds):
    kinds = {name: tg.open_geometry(path).kind for name, path in worlds.items()}
    assert kinds == {"globe": "globe", "sheet": "sheet", "wrap": "sheet", "ellipse": "sheet",
                     "torus": "torus", "disc": "disc", "disc1": "disc", "ring": "ring",
                     "system": "ring"}
    flags = {name: (tg.open_geometry(path).wraps_x, tg.open_geometry(path).wraps_y)
             for name, path in worlds.items()}
    assert flags["globe"] == (True, False)
    assert flags["sheet"] == (False, False)
    assert flags["wrap"] == flags["torus"] == (True, True)
    assert flags["ring"] == (True, False)


def test_the_globe_joins_its_date_line_and_pole_and_keeps_the_strait(worlds):
    graph = tg.build_trade_graph(worlds["globe"], {"block": 8})
    land, realm = es1_worlds.globe_land()
    assert _cells_by_kind(graph, "land") == int(land.sum())
    # Areas are the Grid's own.
    frame = WorldFieldSource(worlds["globe"]).frame
    assert math.isclose(sum(n.area_km2 for n in graph.nodes),
                        float(np.asarray(frame.cell_area_km2).sum()), rel_tol=1e-9)
    # Realm 1 (west of the date line) meets realm... nothing: realm 1 sits at
    # columns 58..63 and the land east of the line (0..1) is realm 2.
    east = lambda n: n.kind == "land" and n.owner == 2 and n.col < 2  # noqa: E731
    west = lambda n: n.kind == "land" and n.owner == 1  # noqa: E731
    assert _edge(graph, west, east, seam="x") is not None
    # The pole joins the two halves of realm 3.
    near = lambda n: n.owner == 3 and n.col < 10  # noqa: E731
    far = lambda n: n.owner == 3 and n.col > 30  # noqa: E731
    pole = _edge(graph, near, far, seam="pole")
    assert pole is not None and pole.kind == "land"
    # The strait at column 2: no land edge joins columns 0..1 and 3..5.
    left = lambda n: n.kind == "land" and n.owner == 2 and n.col < 2  # noqa: E731
    right = lambda n: n.kind == "land" and n.owner == 2 and n.col > 2.5  # noqa: E731
    assert _edge(graph, left, right) is None
    assert Counter(e.kind for e in graph.edges)["coast"] > 0


def test_ids_and_digest_do_not_depend_on_how_many_rows_are_read(worlds):
    first = tg.build_trade_graph(worlds["globe"], {"block": 8})
    for rows in (1, 3, 8, 32):
        other = tg.build_trade_graph(worlds["globe"], {"block": 8}, block_rows=rows)
        assert other.digest == first.digest
        assert [n.id for n in other.nodes] == [n.id for n in first.nodes]
    assert list(first.nodes) == sorted(first.nodes, key=lambda n: n.id)
    assert all(e.a < e.b for e in first.edges)


def test_a_flat_sheet_measures_on_the_sheet_and_wraps_only_where_its_edge_does(worlds):
    sheet = tg.build_trade_graph(worlds["sheet"], {"block": 10})
    assert not any(e.seam for e in sheet.edges)
    geo = sheet.geometry
    # 6000 km over 60 cells: 100 km a cell, both ways.
    assert math.isclose(float(geo.distance_km(0, 0, 0, 10)), 1000.0)
    assert math.isclose(float(geo.distance_km(0, 0, 3, 4)), 500.0)
    assert all(math.isclose(n.area_km2, n.cells * 10000.0) for n in sheet.nodes)
    wrap = tg.build_trade_graph(worlds["wrap"], {"block": 10})
    assert {e.seam for e in wrap.edges} >= {"x", "y"}
    # Across the east-west seam the short way round.
    assert math.isclose(float(wrap.geometry.distance_km(10, 0, 10, 59)), 100.0)


def test_the_void_outside_an_outline_is_never_a_node(worlds):
    graph = tg.build_trade_graph(worlds["ellipse"], {"block": 10})
    from world.planar_grid import outline_mask
    inside = outline_mask("ellipse", 60, 40)
    assert sum(n.cells for n in graph.nodes) == int(inside.sum())
    with np.load(f"{worlds['ellipse']}/world_data.npz") as data:
        assert _cells_by_kind(graph, "land") == int((data["land"] & inside).sum())


def test_a_torus_joins_both_seams_and_uses_its_own_metric(worlds):
    graph = tg.build_trade_graph(worlds["torus"], {"block": 10})
    assert {e.seam for e in graph.edges} >= {"x", "y"}
    from world.grid_for import world_config
    from world.planar_grid import saved_planar_grid
    grid = saved_planar_grid(world_config(worlds["torus"]), 60, 40)
    assert math.isclose(sum(n.area_km2 for n in graph.nodes),
                        float(np.asarray(grid.cell_area_km2).sum() if np.ndim(grid.cell_area_km2) == 2
                              else np.asarray(grid.cell_area_km2).sum() * 60),
                        rel_tol=1e-6)
    # The land at the top and bottom rows meets across the north-south seam.
    top = lambda n: n.kind == "land" and n.row < 4 and 20 <= n.col < 30  # noqa: E731
    bottom = lambda n: n.kind == "land" and n.row > 35 and 20 <= n.col < 30  # noqa: E731
    assert _edge(graph, top, bottom, seam="y") is not None


def test_a_two_sided_disc_keeps_its_faces_apart_and_its_hub_whole(worlds):
    graph = tg.build_trade_graph(worlds["disc"], {"block": 8})
    faces = Counter(n.face for n in graph.nodes)
    assert set(faces) == {"front", "back"}
    for e in graph.edges:
        assert graph.node(e.a).face == graph.node(e.b).face
    # Nothing past the rim: the rows round the equator (|lat| < 30).
    geo = graph.geometry
    for n in graph.nodes:
        lat, _lon = geo.to_geo(n.row, n.col)
        assert abs(float(lat)) >= 25.0
    # The hub is one place: the pole joins its two halves.
    near = lambda n: n.owner == 4 and n.col < 10  # noqa: E731
    far = lambda n: n.owner == 4 and n.col > 30  # noqa: E731
    assert _edge(graph, near, far, seam="pole") is not None
    back = tg.build_trade_graph(worlds["disc"], {"block": 8, "face": "back"})
    assert {n.face for n in back.nodes} == {"back"}
    assert {n.owner for n in back.nodes if n.kind == "land"} == {6}
    with pytest.raises(tg.ScopeError):
        tg.build_trade_graph(worlds["disc1"], {"face": "back"})
    one = tg.build_trade_graph(worlds["disc1"], {"block": 8})
    assert {n.face for n in one.nodes} == {"front"}
    assert 6 not in {n.owner for n in one.nodes}


def test_a_ring_leaves_out_its_rim_walls_and_joins_east_to_west(worlds):
    graph = tg.build_trade_graph(worlds["ring"], {"block": 10})
    geo = graph.geometry
    rims = geo._rim_rows
    assert rims[0] and rims[-1] and not rims[10]
    assert all(not rims[int(round(n.row))] for n in graph.nodes)
    assert "x" in {e.seam for e in graph.edges}
    assert "y" not in {e.seam for e in graph.edges}


def test_a_ring_systems_members_are_graphs_of_their_own(worlds):
    alpha = tg.build_trade_graph(worlds["system"], {"block": 10})
    beta = tg.build_trade_graph(worlds["system"], {"block": 10, "member": "beta"})
    assert alpha.geometry.member == "alpha" and beta.geometry.member == "beta"
    assert all(n.id.startswith("ring:alpha/") for n in alpha.nodes)
    assert all(n.id.startswith("ring:beta/") for n in beta.nodes)
    assert beta.geometry.w == 90
    with pytest.raises(tg.ScopeError):
        tg.build_trade_graph(worlds["system"], {"member": "gamma"})
    with pytest.raises(tg.ScopeError):
        tg.build_trade_graph(worlds["globe"], {"member": "alpha"})


@pytest.mark.parametrize("name", ["globe", "sheet", "ellipse", "torus", "disc", "ring"])
def test_frames_go_both_ways(worlds, name):
    geo = tg.open_geometry(worlds[name])
    rows = np.array([0.0, 3.0, geo.h / 2.0, geo.h - 1.0])
    cols = np.array([0.0, 7.0, geo.w / 3.0, geo.w - 1.0])
    lat, lon = geo.to_geo(rows, cols)
    back_r, back_c = geo.to_native(lat, lon)
    assert np.allclose(back_r, rows, atol=1e-9)
    assert np.allclose(np.mod(back_c, geo.w), cols, atol=1e-9)
    assert geo.round_trip_error(lat, lon) < 1e-9


def test_sites_are_nodes_joined_to_the_piece_they_stand_in(worlds):
    sites = [
        {"id": "capital", "kind": "seat", "row": 12, "col": 60, "name": "Ost"},
        {"id": "harbour", "kind": "port", "row": 12, "col": 1},
        {"id": "pass", "kind": "pass", "lat": 35.0, "lon": -170.0},
        {"id": "far", "kind": "town", "row": 2, "col": 40},
    ]
    graph = tg.build_trade_graph(worlds["globe"], {"block": 8, "sites": sites,
                                                   "window": (8, 24, 0, 64)})
    seat = graph.node("site:seat:capital")
    assert seat.owner == 1 and seat.name == "Ost"
    port = graph.neighbours("site:port:harbour")
    kinds = sorted(graph.node(n).kind for n in port)
    assert kinds == ["land", "water", "water"] or kinds[:2] == ["land", "water"]
    assert {o["id"]: o["reason"] for o in graph.omitted} == {"far": "outside"}
    # A pass at sea is still placed: it joins the water it lies in.
    assert graph.node("site:pass:pass").kind == "site"
    with pytest.raises(tg.ScopeError):
        tg.Scope.of({"sites": [{"id": "x", "kind": "castle", "row": 1, "col": 1}]})
    disc = tg.build_trade_graph(worlds["disc"], {
        "block": 8, "face": "front",
        "sites": [{"id": "back", "kind": "town", "row": 22, "col": 41}]})
    assert disc.omitted == ({"id": "back", "kind": "town", "reason": "face"},)


def test_a_window_may_cross_the_date_line(worlds):
    whole = tg.build_trade_graph(worlds["globe"], {"block": 8})
    window = tg.build_trade_graph(worlds["globe"], {"block": 8, "window": (8, 24, 56, 72)})
    assert _cells_by_kind(window, "land") == int(es1_worlds.globe_land()[0][8:24, 56:].sum()
                                                 + es1_worlds.globe_land()[0][8:24, :8].sum())
    assert all(0 <= n.col < 64 for n in window.nodes)
    assert window.digest != whole.digest
    with pytest.raises(tg.ScopeError):
        tg.build_trade_graph(worlds["sheet"], {"window": (0, 10, 50, 70)})


def test_too_many_nodes_names_a_block_that_fits(worlds, monkeypatch):
    monkeypatch.setattr(tg, "MAX_NODES", 10)
    with pytest.raises(tg.ScopeTooLarge) as caught:
        tg.build_trade_graph(worlds["globe"], {"block": 4})
    assert caught.value.block == 8


def test_a_course_is_checked_cell_by_cell(worlds):
    globe = worlds["globe"]
    # Across the date line on land: realm 1 to realm 2.
    ok = tg.verify_course(globe, None, [(15, 60), (15, 1)])
    assert ok.ok and ok.cells == 6
    assert math.isclose(ok.length_km, 5 * 2 * math.pi * 6371.0 / 64 * math.cos(math.radians(
        90 - 15.5 * 180 / 32)), rel_tol=0.01)
    # Over the strait at column 2.
    strait = tg.verify_course(globe, None, [(15, 1), (15, 4)])
    assert (strait.ok, strait.reason, strait.blocked_at) == (False, "water", (15, 2))
    assert tg.verify_course(globe, None, [(15, 1), (15, 4)], mode="any").ok
    assert tg.verify_course(globe, None, [(25, 10), (25, 20)], mode="water").ok
    assert tg.verify_course(globe, None, [(25, 10), (15, 4)], mode="water").reason == "land"
    # A diagonal step may not slip between two sea corners.
    from es1_worlds import write_world, arrays_for
    import os
    land = np.zeros((8, 8), dtype=bool)
    land[2, 2] = land[3, 3] = True
    corner = write_world(os.path.join(os.path.dirname(globe), "corner"),
                         {"radius_km": 6371.0}, arrays_for(land, np.ones((8, 8), np.int16)))
    assert tg.verify_course(corner, None, [(2, 2), (3, 3)]).reason == "water"
    # The void, the far face and beyond the rim.
    ellipse = tg.verify_course(worlds["ellipse"], None, [(1, 1), (1, 5)], mode="any")
    assert ellipse.reason == "excluded"
    disc = tg.verify_course(worlds["disc"], {"face": "front"}, [(9, 41), (22, 41)], mode="any")
    assert disc.reason in ("excluded", "face") and not disc.ok
    ring = tg.verify_course(worlds["ring"], None, [(10, 2), (0, 2)], mode="any")
    assert ring.reason == "excluded"
    # A torus goes the short way over both seams.
    torus = tg.verify_course(worlds["torus"], None, [(1, 25), (38, 25)], mode="any")
    assert torus.ok and torus.cells == 4
    sheet = tg.verify_course(worlds["sheet"], None, [(1, 25), (45, 25)], mode="any")
    assert sheet.reason == "outside"
    by_place = tg.verify_course(globe, None, [{"lat": -0.0, "lon": 175.0},
                                              {"lat": -0.0, "lon": -175.0}], mode="any")
    assert by_place.ok and by_place.length_km < 1200
