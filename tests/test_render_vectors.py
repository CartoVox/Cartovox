"""A render bundle carries its geography as editable vectors on its own lines."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image

from world import render_studio as rs
from world.render_vectors import geography_svg
from test_render_studio import world  # noqa: F401  (fixture)

SVG = {"s": "http://www.w3.org/2000/svg"}


def _points(d):
    return [(float(x), float(y)) for x, y in re.findall(r"[ML]([-\d.]+) ([-\d.]+)", d)]


def test_a_bundle_writes_the_chosen_layers_as_vector_groups(world, tmp_path):
    manifest = rs.render(world, str(tmp_path / "out"), resolution=512,
                         layers=["ocean", "land", "lakes", "coastline", "rivers", "borders",
                                 "contours", "graticule"])
    assert manifest["geography_svg"] == "geography.svg"
    tree = ET.parse(tmp_path / "out" / "geography.svg")
    root = tree.getroot()
    assert (root.attrib["width"], root.attrib["height"]) == ("512", "256")
    groups = [g.attrib["id"] for g in root.findall("s:g", SVG)]
    assert "coastline" in groups and "graticule" in groups
    # In the layers' own order.
    order = [layer for layer in ("lakes", "contours", "coastline", "rivers", "borders", "graticule")
             if layer in groups]
    assert groups == [g for g in groups if g in order] and [g for g in groups if g in order] == order
    assert "geography.svg" in (tmp_path / "out" / "README.txt").read_text()


def test_the_coastline_vectors_sit_on_the_coastline_pixels(world, tmp_path):
    manifest = rs.render(world, str(tmp_path / "out"), resolution=512, layers=["coastline"])
    layer = next(item for item in manifest["layers"] if item["id"] == "coastline")
    alpha = np.asarray(Image.open(tmp_path / "out" / layer["file"]).convert("RGBA"))[..., 3]
    coast = ET.parse(tmp_path / "out" / "geography.svg").getroot().find("s:g[@id='coastline']", SVG)
    points = [p for path in coast.findall("s:path", SVG) for p in _points(path.attrib["d"])]
    assert len(points) > 20
    # Every vertex lies within a pixel of the inked line (rounding at half pixels).
    inked = alpha > 0
    near = inked.copy()
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            near |= np.roll(np.roll(inked, dr, axis=0), dc, axis=1)
    assert all(near[min(255, max(0, int(round(y)))), min(511, max(0, int(round(x))))]
               for x, y in points)


def test_a_window_keeps_only_what_reaches_its_sheet(world, tmp_path):
    whole = rs.render(world, str(tmp_path / "whole"), resolution=512, layers=["coastline"])
    part = rs.render(world, str(tmp_path / "part"), resolution=512, layers=["coastline"],
                     window={"north": 60, "south": 0, "west": -120, "east": 0})
    size = lambda folder: (tmp_path / folder / "geography.svg").stat().st_size
    assert size("part") < size("whole")
    root = ET.parse(tmp_path / "part" / "geography.svg").getroot()
    width, height = float(root.attrib["width"]), float(root.attrib["height"])
    for path in root.findall(".//s:path", SVG):
        xs = [x for x, _ in _points(path.attrib["d"])]
        ys = [y for _, y in _points(path.attrib["d"])]
        assert max(xs) >= 0 and min(xs) <= width and max(ys) >= 0 and min(ys) <= height


def test_a_sheet_without_these_layers_writes_no_file(world, tmp_path):
    manifest = rs.render(world, str(tmp_path / "out"), resolution=256, layers=["ocean", "land"])
    assert "geography_svg" not in manifest
    assert not (tmp_path / "out" / "geography.svg").exists()
    assert geography_svg(rs.Source(world), {"coordinates": {"space": "local"}}, ["coastline"], {}) is None
