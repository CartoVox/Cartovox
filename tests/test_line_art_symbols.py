"""The line-art symbol family (world/map_symbols.py ``line_art``) and the path
reader that draws symbols outside a browser (world/symbol_paths.py)."""
import json

import pytest

from world import map_symbols
from world.symbol_paths import subpaths


def test_line_art_has_its_own_drawings_in_ink_alone():
    line = map_symbols.library(map_symbols.LINE_ART)
    colour = map_symbols.library("relief")
    assert set(line["symbols"]) == set(colour["symbols"])
    assert set(line["paint"]) == {"paper", "ink", "dot"}
    for symbol_id, drawing in line["symbols"].items():
        roles = {layer["role"] for layer in drawing["layers"]}
        assert roles <= {"paper", "ink", "dot"}, symbol_id
        assert "ink" in roles or "dot" in roles, symbol_id
    # A mountain is hatched, not shaded: strokes on its face from a closer look.
    mountain = line["symbols"]["mountain.0"]["layers"]
    assert any(layer.get("stroke") and layer["lod"] >= 1 for layer in mountain)
    assert line["symbols"]["mountain.0"] != colour["symbols"]["mountain.0"]


def test_snow_leaves_the_summit_bare():
    def hatch(snow):
        layers = map_symbols._ink_massif(0, snow, False)
        tops = []
        for layer in layers[3:5]:
            for points, _closed in subpaths(layer["d"]):
                tops.append(points[0][1])
        return min(tops)
    # The highest hatch stroke starts lower down the more snow there is.
    assert hatch(0) < hatch(1) < hatch(2)


def test_every_library_path_reads_back_as_points():
    for name in map_symbols.SETS:
        for drawing in map_symbols.library(name)["symbols"].values():
            for layer in drawing["layers"]:
                parts = subpaths(layer["d"])
                assert parts and all(len(points) >= 2 for points, _ in parts)


def test_a_circle_reads_back_round():
    (points, closed), = subpaths(map_symbols._circle(0.1, 0.2, 0.3))
    assert closed
    for x, y in points:
        assert abs(((x - 0.1) ** 2 + (y - 0.2) ** 2) ** 0.5 - 0.3) < 1e-9
    with pytest.raises(ValueError):
        subpaths("M0 0C1 1 2 2 3 3")


def test_the_route_draws_any_look_in_line_art(tmp_path):
    from studio_routes.map_symbols import get_map_symbols
    from tests.test_map_symbols import _save_world
    root = _save_world(tmp_path / "world")
    plain = get_map_symbols("w", str(root), {"kind": ["library"]}, {})
    inked = get_map_symbols("w", str(root), {"kind": ["library"], "set": ["line_art"]}, {})
    assert plain.status == inked.status == 200
    assert plain.body["set"] == "relief" and inked.body["set"] == "line_art"
    assert inked.body["revision"] == plain.body["revision"]
    assert json.dumps(inked.body["library"]["paint"]) != json.dumps(plain.body["library"]["paint"])
    assert get_map_symbols("w", str(root), {"set": ["crayon"]}, {}).status == 400


def test_render_studio_stamps_in_line_art():
    from types import SimpleNamespace
    from world import map_illustration as ill
    from world.line_art_stamps import LineArtStamps
    from world.map_painted_stamps import clean_style
    assert clean_style("line_art") == "line_art"
    window = SimpleNamespace(plan={"appearance": {"stamp_style": "line_art"}}, source=SimpleNamespace(seed=4))
    sprites = ill.stamps(window, {})
    assert isinstance(sprites, LineArtStamps)
    image, ax, ay = sprites.mountain(1, 80, 2, False)
    flipped, fx, fy = sprites.mountain(1, 80, 2, True)
    assert image.mode == "RGBA" and fy == ay and fx == image.width - 1 - ax
    # The foot stands near the sprite's foot, inside the drawn stamps' reach.
    assert image.height - 12 <= ay <= image.height and max(image.size) <= 80 * 1.3 * 2
    for kind in range(5):
        tree, _x, _y = sprites.tree(kind, 2, 30, False)
        assert tree.getbbox() is not None
