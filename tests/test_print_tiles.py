"""Interlocking map tiles for a 3D printer (world/print_tiles.py): every tile
a closed, consistently wound solid of positive volume; neighbours' edges at
the same points and heights; dovetails that mate with their clearance;
magnet sockets facing each other across every joint; the plan's bed check;
and the zip's STL, 3MF, assembly sheet and README."""

from __future__ import annotations

import io
import json
import struct
import zipfile
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from world import print_tiles as pt
from world.engine_pack import Ground


def _ground(scope="continent") -> Ground:
    """A round island 3 km high in a 2 km deep sea, ridged east to west,
    on 200 x 120 cells of 5 km."""
    h, w = 120, 200
    rows, cols = np.indices((h, w))
    elevation = (3000.0 * np.exp(-((rows - 60) ** 2 + (cols - 100) ** 2) / 800.0) - 2000.0
                 + 30.0 * np.sin(cols / 3.0)).astype(np.float32)
    return Ground(name="Testmark", scope=scope, elevation=elevation, land=elevation > 0,
                  cell_m=5000.0, detail_notes=["Relief finer than the world's cells is drawn."])


def _tiles(values):
    cfg = pt.settings(values)
    relief = pt.Relief(_ground(), cfg)
    return cfg, relief, pt.layout(relief.width_mm, relief.depth_mm, cfg)


def _signed(points, triangles):
    c = points[triangles]
    return ((c[:, 1, 0] - c[:, 0, 0]) * (c[:, 2, 1] - c[:, 0, 1])
            - (c[:, 1, 1] - c[:, 0, 1]) * (c[:, 2, 0] - c[:, 0, 0])) / 2.0


CASES = [
    {"shape": "square", "joint": "dovetail"},
    {"shape": "square", "joint": "magnet", "base_mm": 9},
    {"shape": "square", "joint": "none", "sea": "floor"},
    {"shape": "hex", "joint": "dovetail", "clearance_mm": 0.4},
    {"shape": "hex", "joint": "magnet", "base_mm": 10, "magnet_d_mm": 8, "sea": "shelf"},
]


@pytest.mark.parametrize("values", CASES)
def test_every_tile_is_a_closed_solid(values):
    """Every edge in exactly two triangles running opposite ways, no vertex
    twice at one point, no flat triangle, positive volume; and the top and
    underside cover the tile's outline exactly once (no fold, no gap)."""
    cfg, relief, tiles = _tiles({"width_mm": 400, "sample_mm": 1.5, **values})
    assert len(tiles) >= 6
    for tile in tiles:
        vertices, faces, holds = pt.tile_mesh(tile, relief, cfg, cfg["sample_mm"])
        vertices, faces = pt.compact(vertices, faces)
        check = pt.check_solid(vertices, faces)
        assert check["ok"], (tile["number"], check)
        # A slab under the lowest ground and the relief over it.
        assert check["volume_mm3"] > abs(pt._area(tile["outline"])) * (relief.base_mm - pt.BAND_GAP_MM) * 0.5
        assert vertices[:, 2].min() == 0.0
        assert vertices[:, 2].max() <= relief.top_mm + 1e-6
        loop, panels = pt._outer(tile, cfg, cfg["sample_mm"])
        labels, size = pt._label(tile, loop, cfg)
        loops = [loop] + [pt._densify(s, min(0.5, cfg["sample_mm"] / 2, size * 0.04)) for s in labels]
        top, top_points, bottom, bottom_points = pt._flat_faces(loops, panels, cfg["sample_mm"])
        area = abs(pt._area(loops[0]))
        for points, triangles in ((top_points, top), (bottom_points, bottom)):
            signed = _signed(points, triangles)
            assert (signed > 0).all()
            assert signed.sum() == pytest.approx(area, rel=1e-9)
        if cfg["joint"] == "magnet":
            assert holds["magnets"] == len(panels)


def test_the_number_and_north_arrow_are_pressed_into_the_underside():
    cfg, relief, tiles = _tiles({"width_mm": 400, "sample_mm": 2})
    tile = next(t for t in tiles if t["number"] == 5)
    vertices, faces, holds = pt.tile_mesh(tile, relief, cfg, 2.0)
    assert holds["label_mm"] >= 10
    # A pocket's ceiling faces down at the deboss depth.
    corners = vertices[faces]
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    ceiling = (np.abs(corners[:, :, 2] - pt.DEBOSS_MM) < 1e-9).all(axis=1) & (normal[:, 2] < 0)
    assert ceiling.any()
    # "5" is five segments, plus the arrow; mirrored so it reads from below:
    # the arrow points north and the digit's top bar is west of its right.
    shapes = pt.label_shapes(5, (0.0, 0.0), 10.0)
    assert len(shapes) == 6
    arrow = shapes[-1]
    assert arrow[:, 1].max() > max(s[:, 1].max() for s in shapes[:-1])
    for shape in shapes:
        assert pt._area(shape) > 0
    # Seven-segment "1" lies on the digit's right as written, so the mirror
    # puts it on the west (lower x).
    one = np.concatenate(pt.label_shapes(1, (0.0, 0.0), 10.0)[:-1])
    assert one[:, 0].mean() < 0


def test_a_map_never_ends_in_a_row_too_thin_to_print():
    # 200 x 102 cells at 600 mm: 306 mm deep, a third row of 6 mm. Printed
    # 588 mm across instead, it is two whole rows.
    ground = SimpleNamespace(**{**vars(_ground()), "elevation": np.ones((102, 200)), "land": np.ones((102, 200), bool)})
    facts = pt.plan(ground, {"width_mm": 600, "tile_mm": 150})
    assert (facts["rows"], facts["tiles"]) == (2, 8) and facts["map_mm"] == [588.2, 300.0]
    # A tile the map does fill, and a map of one tile, keep the size asked for.
    assert pt.plan(_ground(), {"width_mm": 400})["map_mm"][0] == 400
    assert pt._whole_tiles(100.0, .5, pt.settings({"width_mm": 100, "tile_mm": 150})) == 100.0


def test_the_height_said_is_the_height_printed():
    cells = np.zeros((500, 1000))
    cells[250, 500] = 1000.0
    ground = SimpleNamespace(**{**vars(_ground()), "elevation": cells, "land": np.ones((500, 1000), bool)})
    facts = pt.plan(ground, {"width_mm": 300, "sample_mm": 2})
    cfg = pt.settings({"width_mm": 300, "sample_mm": 2})
    assert facts["height_mm"] <= pt.Relief(ground, cfg).top_mm - 1
    assert "comes out lower" in pt.readme({**cfg, **facts})


def test_a_sliver_tile_carries_no_label_rather_than_a_cramped_one(monkeypatch):
    monkeypatch.setattr(pt, "SLIVER", 0.0)
    cfg, relief, tiles = _tiles({"width_mm": 310, "tile_mm": 150, "sample_mm": 2})
    sliver = [t for t in tiles if float(np.ptp(t["outline"][:, 0])) < 15]
    assert sliver
    loop, _panels = pt._outer(sliver[0], cfg, 2.0)
    assert pt._label(sliver[0], loop, cfg) == ([], 0.0)
    vertices, faces, _holds = pt.tile_mesh(sliver[0], relief, cfg, 2.0)
    assert pt.check_solid(*pt.compact(vertices, faces))["ok"]


def _shared(tiles):
    by_number = {tile["number"]: tile for tile in tiles}
    for tile in tiles:
        for edge in tile["edges"]:
            if edge["neighbour"] and tile["number"] < edge["neighbour"]:
                other = by_number[edge["neighbour"]]
                twin = next(e for e in other["edges"] if e["neighbour"] == tile["number"]
                            and np.allclose(e["p"], edge["q"]))
                yield tile, edge, other, twin


@pytest.mark.parametrize("shape", ["square", "hex"])
def test_neighbours_edges_meet_at_the_same_points_and_heights(shape):
    """With no clearance a tab and its socket are the same line; plain and
    magnet edges are always. The heights there come from one read."""
    for joint in ("dovetail", "magnet", "none"):
        cfg, relief, tiles = _tiles({"width_mm": 400, "shape": shape, "joint": joint,
                                     "clearance_mm": 0, "base_mm": 9, "sample_mm": 1.5})
        meshes = {}
        for tile in tiles:
            vertices, _faces, _holds = pt.tile_mesh(tile, relief, cfg, 1.5)
            meshes[tile["number"]] = vertices
        pairs = list(_shared(tiles))
        assert pairs
        for tile, edge, other, twin in pairs:
            mine, _ = pt._edge_path(edge, cfg, 1.5)
            theirs, _ = pt._edge_path(twin, cfg, 1.5)
            mine = np.array(mine + [edge["q"]])
            theirs = np.array(theirs + [twin["q"]])[::-1]
            assert mine.shape == theirs.shape
            np.testing.assert_allclose(mine, theirs, atol=1e-9)
            seam = np.column_stack((mine, relief.z(mine[:, 0], mine[:, 1])))
            for number in (tile["number"], other["number"]):
                gaps = np.linalg.norm(meshes[number][None, :, :] - seam[:, None, :], axis=2).min(axis=1)
                assert gaps.max() < 1e-9


def test_dovetails_alternate_and_mate_with_their_clearance():
    """The lower number holds the tab; the tab sits inside its socket, the
    clearance away from its sides and end, and the straight runs on either
    side of the joint still coincide."""
    gap = 0.3
    cfg, _relief, tiles = _tiles({"width_mm": 400, "joint": "dovetail", "clearance_mm": gap})
    count = 0
    for tile, edge, other, twin in _shared(tiles):
        assert edge["kind"] == "male" and twin["kind"] == "female"
        male = np.array(pt._edge_path(edge, cfg, 1e9)[0] + [edge["q"]])
        female = np.array(pt._edge_path(twin, cfg, 1e9)[0] + [twin["q"]])[::-1]
        # Ends and the necks' outer corners coincide.
        np.testing.assert_allclose(male[[0, 1, -2, -1]], female[[0, 1, -2, -1]], atol=1e-9)
        socket = female[1:-1]
        tab = male[2:-2]
        from matplotlib.path import Path
        assert Path(socket).contains_points(tab[1:-1]).all()
        # Distance from each tab corner to the socket's outline is the gap.
        def distance(point):
            best = np.inf
            for a, b in zip(socket[:-1], socket[1:]):
                t = np.clip(np.dot(point - a, b - a) / np.dot(b - a, b - a), 0, 1)
                best = min(best, np.linalg.norm(point - (a + t * (b - a))))
            return best
        for corner in tab[1:-1]:
            assert distance(corner) == pytest.approx(gap * 1.0, rel=0.25)
        count += 1
    assert count >= 7
    # Each tile has tabs only towards higher numbers.
    for tile in tiles:
        for edge in tile["edges"]:
            if edge["kind"] == "male":
                assert edge["neighbour"] > tile["number"]
            if edge["kind"] == "female":
                assert edge["neighbour"] < tile["number"]


@pytest.mark.parametrize("shape", ["square", "hex"])
def test_magnet_sockets_face_each_other_across_every_joint(shape):
    cfg, _relief, tiles = _tiles({"width_mm": 400, "shape": shape, "joint": "magnet", "base_mm": 9})
    panels = {}
    for tile in tiles:
        loop, own = pt._outer(tile, cfg, 1.0)
        panels[tile["number"]] = [loop[p["first"]] + p["along"] * p["spot"] for p in own]
    joints = 0
    for tile, edge, other, twin in _shared(tiles):
        assert edge["kind"] == twin["kind"] == "magnet"
        mine = [c for c in panels[tile["number"]] if _on(c, edge)]
        theirs = [c for c in panels[other["number"]] if _on(c, twin)]
        assert len(mine) == len(theirs) == len(edge["spots"]) >= 1
        for centre in mine:
            assert min(np.linalg.norm(centre - c) for c in theirs) < 1e-9
        joints += 1
    assert joints >= 7


def _on(point, edge):
    p, q = edge["p"], edge["q"]
    t = np.dot(point - p, q - p) / np.dot(q - p, q - p)
    return 0 < t < 1 and np.linalg.norm(p + t * (q - p) - point) < 1e-6


def test_the_annulus_round_a_socket_covers_its_panel_once():
    outer = np.array([(0, 0), (3, 0), (6, 0), (9, 0), (12, 0), (12, 8), (8, 8), (4, 8), (0, 8)], float)
    angle = np.linspace(-np.pi, np.pi, pt.CIRCLE_SIDES, endpoint=False)
    centre = np.array([6.0, 4.0])
    inner = centre + 3.0 * np.column_stack((np.cos(angle), np.sin(angle)))
    triangles = pt._annulus(outer, inner, centre)
    signed = _signed(np.concatenate((outer, inner)), triangles)
    assert (signed > 0).all()
    assert signed.sum() == pytest.approx(12 * 8 - abs(pt._area(inner)), rel=1e-9)


def test_settings_are_checked_by_name():
    assert pt.settings({})["exaggeration"] is None
    with pytest.raises(ValueError, match="Tile size must be between 60 and 250"):
        pt.settings({"tile_mm": 30})
    with pytest.raises(ValueError, match="Whole map width must be a number"):
        pt.settings({"width_mm": "wide"})
    with pytest.raises(ValueError, match="Choose a tile shape"):
        pt.settings({"shape": "triangle"})
    assert pt.settings({"threemf": "0"})["threemf"] is False


def test_the_plan_checks_the_bed_the_height_and_the_magnets():
    ground = _ground()
    fits = pt.plan(ground, {"width_mm": 600})
    assert fits["tiles"] == 12 and fits["columns"] == 4 and fits["rows"] == 3
    assert fits["fits_bed"] and fits["exaggeration_auto"]
    # A 150 mm tile with a 14 mm tab overhangs a 160 mm bed.
    small = pt.plan(ground, {"width_mm": 600, "bed_x_mm": 160, "bed_y_mm": 160})
    assert small["largest_mm"][0] > 160 and small["oversize"] and not small["fits_bed"]
    tall = pt.plan(ground, {"width_mm": 600, "exaggeration": 1000, "bed_z_mm": 100})
    assert tall["too_tall"] and not tall["fits_bed"]
    assert tall["height_mm"] == pytest.approx(5 + 1000 * 600 / (200 * 5000.0) * (tall["relief_m"][1] - tall["relief_m"][0]), rel=2e-3)
    # A base too thin for the magnet is raised to the least that holds it,
    # and the plan says from what; a thick enough base is left alone.
    raised = pt.plan(ground, {"joint": "magnet", "magnet_d_mm": 8, "base_mm": 5})
    assert raised["base_mm"] == 10.3 and raised["base_raised_from"] == 5
    assert pt.plan(ground, {"joint": "magnet"})["base_mm"] == 8.3
    kept = pt.plan(ground, {"joint": "magnet", "base_mm": 9})
    assert kept["base_mm"] == 9 and kept["base_raised_from"] is None
    assert fits["base_raised_from"] is None
    with pytest.raises(ValueError, match="the most is 400"):
        pt.plan(ground, {"width_mm": 5000, "tile_mm": 60})
    hexes = pt.plan(ground, {"width_mm": 600, "shape": "hex"})
    assert hexes["tiles"] > fits["tiles"]
    # Exaggeration is shared: the flat sea sits at the base.
    assert fits["relief_m"][0] == 0


def test_the_estimate_is_close_to_what_is_built():
    values = {"width_mm": 400, "sample_mm": 1.0}
    facts = pt.plan(_ground(), values)
    cfg, relief, tiles = _tiles(values)
    built = sum(len(pt.tile_mesh(t, relief, cfg, 1.0)[1]) for t in tiles)
    assert abs(built - facts["triangles"]) / built < 0.15


def test_the_zip_holds_stl_3mf_sheet_and_readme(tmp_path):
    result = pt.write_tiles(_ground(), str(tmp_path), {"width_mm": 450, "joint": "magnet", "base_mm": 9})
    assert result["download_name"] == "testmark_map_tiles_square_6.zip"
    archive = zipfile.ZipFile(result["path"])
    names = archive.namelist()
    stls = sorted(n for n in names if n.startswith("tiles/"))
    assert stls == [f"tiles/tile-0{k}.stl" for k in range(1, 7)]
    assert {"map-tiles.3mf", "assembly-sheet.pdf", "README.md"} <= set(names)
    total = 0
    for name in stls:
        data = archive.read(name)
        count = struct.unpack_from("<I", data, 80)[0]
        assert len(data) == 84 + 50 * count
        records = np.frombuffer(data, dtype=np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                                offset=84)
        # Laid at its own corner, flat side on the bed.
        assert records["v"][:, :, :2].min() == pytest.approx(0.0, abs=1e-4)
        assert records["v"][:, :, 2].min() == 0.0
        total += count
    assert total == result["facts"]["triangles"]
    model = zipfile.ZipFile(io.BytesIO(archive.read("map-tiles.3mf")))
    assert "[Content_Types].xml" in model.namelist() and "_rels/.rels" in model.namelist()
    ns = {"m": pt.THREEMF_CORE}
    root = ET.fromstring(model.read("3D/3dmodel.model"))
    assert root.get("unit") == "millimeter"
    objects = root.findall("m:resources/m:object", ns)
    items = root.findall("m:build/m:item", ns)
    assert len(objects) == len(items) == 6
    first = objects[0]
    vertices = first.findall("m:mesh/m:vertices/m:vertex", ns)
    triangles = np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")]
                          for t in first.findall("m:mesh/m:triangles/m:triangle", ns)])
    points = np.array([[float(v.get(k)) for k in "xyz"] for v in vertices])
    assert triangles.max() < len(points)
    assert pt.check_solid(points, triangles)["closed"]
    # Tile 2 is placed one tile east of tile 1.
    shift = [float(x) for x in items[1].get("transform").split()[9:11]]
    assert shift[0] == pytest.approx(150.0, abs=0.01)
    from world.print_text import page_count
    assert page_count(archive.read("assembly-sheet.pdf")) >= 2
    readme = archive.read("README.md").decode()
    assert "6 square tiles of 150 mm" in readme and "north pole out" in readme
    assert "Relief finer than the world's cells is drawn." in readme
    assert not list(tmp_path.glob(".print-tiles-*.3mf"))


def test_an_oversize_set_is_refused_rather_than_written(tmp_path):
    with pytest.raises(ValueError, match="larger than the printer's bed"):
        pt.write_tiles(_ground(), str(tmp_path), {"width_mm": 600, "tile_mm": 250})
    assert not list(tmp_path.iterdir())


def test_the_world_route_plans_and_refuses_a_flat_world(tmp_path):
    from studio_routes.world_exports import get_print_tiles
    world = tmp_path / "w"
    world.mkdir()
    ground = _ground()
    np.savez(world / "world_data.npz", elevation=ground.elevation, land=ground.land)
    (world / "world_summary.json").write_text(json.dumps({"planet": {"radius_km": 6371.0},
                                                          "names": {"world": "Testmark"}}))
    answer = get_print_tiles("w", str(world), {"plan": ["1"], "width_mm": ["600"]}, {})
    body = answer.body
    assert answer.status == 200 and body["scope"] == "world" and body["tiles"] == 12
    bad = get_print_tiles("w", str(world), {"plan": ["1"], "tile_mm": ["9"]}, {})
    assert bad.status == 400 and "Tile size" in bad.body["error"]
    (world / "world_config.json").write_text(json.dumps({"world_shape": "flat"}))
    flat = get_print_tiles("w", str(world), {"plan": ["1"]}, {})
    assert flat.status == 400 and "continent and region maps" in flat.body["error"]


def test_the_dialog_reads_its_plan_and_addresses_each_map():
    from node_helpers import WEB, run_commonjs
    out = run_commonjs(WEB / "print-tiles.js", """
      const plan = {tiles: 12, columns: 4, rows: 3, largest_mm: [164, 150], map_mm: [600, 360],
        exaggeration: 40, exaggeration_auto: true, relief_mm: 24.7, base_mm: 5, height_mm: 29.7,
        tile_triangles: 48210, bytes: 5242880, oversize: [1, 2], bed_mm: [160, 160, 250],
        too_tall: false, within_limit: true};
      return {
        text: api.describe(plan),
        world: api.tilesUrl({worldId: 'w 1', scope: 'world'}, 'plan=1'),
        continent: api.tilesUrl({worldId: 'w', scope: 'continent', number: 3}, 'plan=1'),
        region: api.tilesUrl({worldId: 'w', scope: 'region', region: 'r1', level: 'fine'}, 'plan=1'),
      };
    """)
    assert out["world"] == "/api/worlds/w%201/export/print-tiles?plan=1"
    assert out["continent"] == "/api/worlds/w/continent-print-tiles?number=3&plan=1"
    assert out["region"] == "/api/worlds/w/region-print-tiles?region=r1&level=fine&plan=1"
    assert "12 tiles (4 across, 3 down)" in out["text"]
    assert "chosen for you" in out["text"] and "Tiles 1, 2 are larger than the 160 × 160 mm bed." in out["text"]
    assert "5 MB" in out["text"]
