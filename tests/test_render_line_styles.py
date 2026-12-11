"""Coast water lines, hatched shores and realm border line styles.

A sheet that names none of these draws exactly what it drew before they
existed: the pinned hashes below were taken from the renderer before the
options were added, and an explicit default must equal an absent one.
"""

from __future__ import annotations

import hashlib
import platform
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from world import cartography
from world import render_studio as rs
from test_render_studio import world  # noqa: F401  (fixture)

SVG = {"s": "http://www.w3.org/2000/svg"}
LAYERS = ["ocean", "land", "coastline", "borders", "mountains", "forests", "objects"]

#: Every layer of a default 512-wide sheet of the synthetic world, and its
#: geography.svg, as rendered before Delta V16's line styles existed, then
#: re-taken when 1.0 drew every sheet's coast from the World map's drawn
#: coast (world/coastline.py). The shaded snow and dry-basin tint in
#: f78f33272 changed only the land and mountain layers. The land layer
#: alone was re-taken for two deliberate relief changes, each bisected:
#: 45cd6933b's continuous-ridge detail noise and caf697b91's continuous
#: height bounds (no cell-centre hairlines).
BEFORE = {
    "ocean": "2050e596d06f259a", "land": "908f059ab0e217b2",
    "coastline": "f44b01c082bf5fc1", "mountains": "05e7926ff7f34869",
    "forests": "1a123af88fe36b2c", "borders": "aede78447c44e44b",
    "objects": "07854d2fef297a06", "svg": "2b2d7131fbb376a5",
}


def _hashes(world, out, **options):
    manifest = rs.render(world, str(out), resolution=512, layers=LAYERS, **options)
    found = {}
    for item in manifest["layers"]:
        pixels = np.asarray(Image.open(out / item["file"]).convert("RGBA"))
        found[item["id"]] = hashlib.sha256(pixels.tobytes()).hexdigest()[:16]
    found["svg"] = hashlib.sha256((out / "geography.svg").read_text().encode()).hexdigest()[:16]
    return found


def _layer(world, out, layer, styles, **options):
    manifest = rs.render(world, str(out), resolution=512, layers=[layer],
                         appearance={"layer_styles": styles}, **options)
    item = next(entry for entry in manifest["layers"] if entry["id"] == layer)
    return np.asarray(Image.open(out / item["file"]).convert("RGBA"))


@pytest.mark.skipif(platform.system() != "Darwin" or platform.machine() != "arm64",
                    reason="pinned on the Apple silicon build the hashes were taken on")
def test_a_default_sheet_draws_what_it_drew_before_the_line_styles(world, tmp_path):
    assert _hashes(world, tmp_path / "default") == BEFORE


def test_explicit_defaults_draw_the_same_sheet_as_absent_ones(world, tmp_path):
    styles = {"coastline": {"coast_style": "plain", "lines": 4, "spacing": 1, "fade": .7},
              "borders": {"dash": "solid", "tint": 0, "tint_opacity": .45}}
    assert (_hashes(world, tmp_path / "absent")
            == _hashes(world, tmp_path / "explicit", appearance={"layer_styles": styles}))


def test_water_lines_add_ink_at_sea_only_and_fade_outwards(world, tmp_path):
    plain = _layer(world, tmp_path / "plain", "coastline", {})
    lined = _layer(world, tmp_path / "lined", "coastline", {"coastline": {"coast_style": "water_lines"}})
    added = (lined[..., 3] > 0) & (plain[..., 3] == 0)
    # Against the coast's own line, its anti-aliased fringe aside.
    assert added.sum() > 2 * (plain[..., 3] > 127).sum()
    plan = rs.plan(world, resolution=512, layers=["coastline"])
    source = rs.Source(world)
    land = rs._Window(source, plan, {"x": 0, "y": 0, "width": 512, "height": 256}, None).land
    assert (added & land).sum() < 0.03 * added.sum()
    lines = rs.water_lines(source, plan, {})
    assert [round(opacity, 3) for opacity, _ in lines] == [
        round(rs.WATER_LINE_OPACITY * .7 ** k, 3) for k in range(4)]


def test_water_lines_are_one_drawing_across_tiles(world, tmp_path):
    styles = {"layer_styles": {"coastline": {"coast_style": "water_lines", "lines": 3}}}
    whole = rs.render(world, str(tmp_path / "w"), plan=rs.plan(
        world, resolution=512, tile=512, layers=["coastline"], appearance=styles))
    tiled = rs.render(world, str(tmp_path / "t"), plan=rs.plan(
        world, resolution=512, tile=128, layers=["coastline"], appearance=styles))
    a = np.asarray(Image.open(tmp_path / "w" / whole["layers"][0]["file"]))
    b = np.asarray(Image.open(tmp_path / "t" / tiled["layers"][0]["file"]))
    assert np.array_equal(a, b)


def test_a_hatched_shore_rules_level_strokes_beside_the_coast(world, tmp_path):
    plan = rs.plan(world, resolution=512, layers=["coastline"],
                   appearance={"layer_styles": {"coastline": {"coast_style": "hatched"}}})
    strokes = rs.shore_hatching(rs.Source(world), plan, {})
    assert len(strokes) > 20
    assert all(len(stroke) == 2 and stroke[0][1] == stroke[1][1] for stroke in strokes)


def test_patterned_borders_draw_each_frontier_once(world, tmp_path):
    solid = _layer(world, tmp_path / "solid", "borders", {})
    dashed = _layer(world, tmp_path / "dashed", "borders", {"borders": {"dash": "dashed"}})
    dotted = _layer(world, tmp_path / "dotted", "borders", {"borders": {"dash": "dotted"}})
    assert 0 < (dashed[..., 3] > 0).sum() < (solid[..., 3] > 0).sum()
    # Dots are rounder than the line is wide, so only their presence is read.
    assert (dotted[..., 3] > 0).sum() > 0
    source = rs.Source(world)
    cache = {}
    once = sum(len(line) for line in rs.frontier_polylines(source, cache))
    twice = sum(len(line) for line in rs.border_polylines(source, cache))
    # Each frontier between two realms is traced from both sides; the
    # patterned line keeps one.
    assert 0.35 * twice < once < 0.65 * twice


def test_a_tint_band_paints_each_realm_inside_its_own_border(world, tmp_path):
    pixels = _layer(world, tmp_path / "tint", "borders",
                    {"borders": {"tint": 2, "color": "#203040"}})
    source = rs.Source(world)
    realm = rs.sample_categorical(source.realm, (0, 0, source.columns, source.rows), (512, 256))
    tinted = pixels[..., 3] > 0
    assert tinted.sum() > (_layer(world, tmp_path / "bare", "borders", {})[..., 3] > 0).sum()
    # The line takes the chosen colour, laid over the band.
    near_ink = np.abs(pixels[tinted][:, :3].astype(int) - (0x20, 0x30, 0x40)).max(axis=1) <= 16
    assert near_ink.sum() > 50
    # The band is in the realms' own colours, not flattened to the line's.
    for identifier in (1, 2):
        tint = rs._realm_tint(identifier)
        assert any(np.all(pixels[realm == identifier][:, :3] == tint, axis=1))


def test_the_vectors_carry_the_chosen_line_looks(world, tmp_path):
    styles = {"coastline": {"coast_style": "water_lines", "lines": 2},
              "borders": {"dash": "dash_dot", "tint": 1}}
    rs.render(world, str(tmp_path / "out"), resolution=512, layers=["coastline", "borders"],
              appearance={"layer_styles": styles})
    root = ET.parse(tmp_path / "out" / "geography.svg").getroot()
    groups = {g.attrib["id"]: g for g in root.findall("s:g", SVG)}
    assert {"coastline", "water-lines", "border-tint", "borders"} <= set(groups)
    assert len(groups["water-lines"].findall("s:g", SVG)) == 2
    assert groups["borders"].attrib["stroke-dasharray"].count(" ") == 3
    assert groups["border-tint"].findall(".//s:clipPath", SVG)


def test_line_styles_are_checked_and_belong_to_their_own_layer():
    clean = cartography.clean_appearance(
        {"layer_styles": {"coastline": {"coast_style": "hatched", "lines": 3},
                          "borders": {"dash": "double", "tint": 1.5}}}, rs.LAYER_IDS)
    assert clean["layer_styles"]["coastline"] == {"coast_style": "hatched", "lines": 3}
    for bad in ({"coastline": {"coast_style": "wavy"}}, {"coastline": {"lines": 2.5}},
                {"coastline": {"lines": 30}}, {"borders": {"dash": "zigzag"}},
                {"borders": {"tint": 9}}, {"rivers": {"dash": "dashed"}},
                {"borders": {"coast_style": "plain"}}):
        with pytest.raises(ValueError):
            cartography.clean_appearance({"layer_styles": bad}, rs.LAYER_IDS)
    catalogue = rs.catalog()["line_styles"]
    assert catalogue["coastline"]["coast_style"]["choices"][0]["id"] == "plain"
    assert catalogue["borders"]["tint"]["default"] == 0
