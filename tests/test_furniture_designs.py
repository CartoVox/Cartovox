"""Compass roses and borders an author designs (owner idea #12, 26 November
2026): a few checked numbers that make the shapes a Render Studio sheet, its
furniture.svg and an atlas plate all draw, kept on the world's shelf."""

import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from studio_routes.furniture_designs import (get_furniture_design_preview, get_furniture_designs,
                                             patch_furniture_designs)
from world import furniture_designs as fd, map_furniture as mf


def test_choices_are_checked_and_the_defaults_fill_the_rest():
    assert fd.clean_params("compass", {"points": 16}) == {**fd.COMPASS_DEFAULT, "points": 16}
    assert fd.clean_params("border", None) == fd.BORDER_DEFAULT
    for kind, bad in [("compass", {"points": 6}), ("compass", {"rings": 9}), ("compass", {"fleur": "yes"}),
                      ("compass", {"letters": "NE"}), ("border", {"pattern": "tartan"}),
                      ("border", {"rules": 3}), ("border", {"ink": "red"}), ("compass", {"shine": 1}),
                      ("lamp", {})]:
        with pytest.raises(ValueError):
            fd.clean_params(kind, bad)


def test_more_points_more_shapes_and_the_fleur_takes_norths_letter():
    count = lambda **choices: len(fd.rose_ops(100, 100, 50, choices, letter=12))
    assert count(points=4) < count(points=8) < count(points=16) < count(points=32)
    texts = lambda **choices: [op["text"] for op in fd.rose_ops(100, 100, 50, choices, letter=12) if op["kind"] == "text"]
    assert texts(letters="NESW") == ["N", "E", "S", "W"]
    assert texts(letters="NESW", fleur=True) == ["E", "S", "W"]
    assert texts(letters="none") == []


@pytest.mark.parametrize("pattern", fd.PATTERNS)
def test_every_border_pattern_draws_inside_its_frame(pattern):
    ops = fd.border_ops(10, 10, 410, 310, 12, 1.2, {"pattern": pattern})
    assert len(ops) >= (2 if pattern == "plain" else 20)
    cache = {}
    for op in ops:
        x0, y0, x1, y1 = mf._bounds(op, cache)
        assert x0 >= 10 - 4 and y0 >= 10 - 4 and x1 <= 410 + 4 and y1 <= 310 + 4, (pattern, op["kind"])


def test_a_preview_is_an_svg_of_the_same_shapes():
    svg = fd.preview_svg("compass", {"points": 32, "rings": 2, "ticks": True})
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and len(list(root)) > 60
    border = ET.fromstring(fd.preview_svg("border", {"pattern": "vine"}))
    assert len(list(border)) > 20


def test_render_studio_keeps_a_design_in_the_composition():
    clean = mf.clean_style("compass", {"design": "custom", "custom": {"points": 32, "fleur": True}})
    assert clean["design"] == "custom" and clean["custom"]["points"] == 32
    assert "custom" in mf.DESIGNS["compass"] and "custom" in mf.DESIGNS["border"]
    with pytest.raises(ValueError):
        mf.clean_style("legend", {"custom": {}})


def test_the_shelf_saves_reads_and_previews(tmp_path):
    world = str(tmp_path)
    saved = patch_furniture_designs("w", world, {"designs": [
        {"name": "Sea chart", "kind": "compass", "params": {"points": 32}},
        {"name": "Vine", "kind": "border", "params": {"pattern": "vine"}}]}, {}).body
    assert [row["id"] for row in saved["designs"]] == ["sea-chart", "vine"]
    assert get_furniture_designs("w", world, {}, {}).body["designs"][1]["params"]["pattern"] == "vine"
    assert patch_furniture_designs("w", world, {"designs": [{"name": "x", "kind": "lamp"}]}, {}).status == 400
    preview = get_furniture_design_preview("w", world, {"kind": ["border"], "params": [json.dumps({"pattern": "chequer"})]}, {})
    assert preview.content_type == "image/svg+xml" and b"<rect" in preview.body
    assert get_furniture_design_preview("w", world, {"kind": ["compass"], "params": ["{\"points\": 5}"]}, {}).status == 400


def test_an_atlas_plate_keeps_its_own_rose_and_paints_it():
    from PIL import Image
    rose = fd.clean_params("compass", {"points": 16, "ink": "#aa0000"})
    image = Image.new("RGB", (200, 120), (255, 255, 255))
    fd.paint_rose(image, 100, 60, 40, rose, 0.0, letter=10)
    pixels = np.asarray(image)
    assert (pixels[..., 0].astype(int) - pixels[..., 1]).max() > 80
    # North turned a quarter: the cardinal tip moves from above to the right.
    upright = fd.rose_ops(0, 0, 10, rose, letter=4)
    turned = fd.turn_ops(upright, 0, 0, np.pi / 2)
    points = lambda ops: [point for op in ops if op["kind"] == "poly" for point in op["rings"][0]]
    assert min(y for _x, y in points(upright)) == pytest.approx(-9.6)
    assert max(x for x, _y in points(turned)) == pytest.approx(9.6)


def test_an_atlas_plate_change_sets_and_clears_its_rose():
    from world import atlas_plate_edits as edits
    doc, _ = edits.apply_change({}, {"plate": "12-n", "compass_rose": {"points": 32, "fleur": True}})
    look = edits.PlateLook(doc, "12-n")
    assert look.compass_rose["points"] == 32 and look.compass_rose["fleur"] is True
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "compass_rose": None})
    assert "compass_rose" not in json.dumps(doc)
    with pytest.raises(ValueError):
        edits.apply_change(doc, {"plate": "12-n", "compass_rose": {"points": 7}})
