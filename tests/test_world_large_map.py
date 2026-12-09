"""The whole world as a large map (world/world_large_map.py through
world/large_maps.py): planned and exported in the World map's projections,
the polyhedral sheet among them, pole up and turned.

Held here: a whole-world PNG in the icosahedron is the size asked, paper off
the twenty faces and the world's colours on them, each pixel the world's own
cell at the place the projection sends it back to; its coast and borders are
cut at the seams (no line jumps across the sheet); the plan offers the World
map's projections and the layers a whole world can draw; the route takes
``scope=world``; nothing of the world is written.
"""
from __future__ import annotations

import io
import json
import os

import numpy as np
import pytest
from PIL import Image

from world import icosahedral as ico
from world import large_maps as lm
from world import presentation as pr
from world import world_large_map as wl

from test_vector_map import _fields


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = tmp_path_factory.mktemp("world_large_map")
    fields = _fields()
    fields["land"] = fields["elevation"] > 0.0
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **fields)
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (directory / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "icosahedron", "map_style": "natural",
         "polyhedral_turn": "fewest-cuts"}))
    (directory / "manifest.json").write_text(json.dumps({"name": "Rockfall"}))
    return directory


def _request(projection, **choices):
    body = {"subject": {"kind": "world", "projection": projection}, "size": 1024,
            "format": "png", "view": "relief", "layers": []}
    body.update(choices)
    return lm.clean_request(body)


def _hashes(directory):
    out = {}
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, directory)] = hash(handle.read())
    return out


@pytest.mark.parametrize("turned", [False, True])
def test_the_whole_world_in_the_icosahedron_is_drawn_through_the_projection(world, tmp_path, turned):
    projection = pr.viewing_projection(str(world)) if turned else "icosahedron"
    assert ico.is_turn_id(projection) == turned
    request = _request(projection, layers=["coast", "borders", "graticule", "furniture"])
    target = str(tmp_path / "world.png")
    result = lm.export(str(world), request, target)
    picture = np.asarray(Image.open(target).convert("RGB"))
    assert picture.shape == (result["height"], result["width"], 3)
    assert result["width"] == 1024
    assert result["height"] == round(1024 / pr.sheet_aspect("icosahedron"))
    # Paper off the faces; the world's land and sea on them, each pixel the
    # world's own cell at the place the projection sends it back to.
    subject = lm.subject_for(str(world), request["subject"])
    rows, cols = np.mgrid[40:result["height"] - 40:37, 30:result["width"] - 30:41]
    lon, lat, valid = pr.inverse_fraction(projection, (cols + 0.5) / result["width"],
                                          (rows + 0.5) / result["height"])
    off = picture[rows[~valid], cols[~valid]]
    assert np.abs(off.astype(int) - wl.PAPER_RGB.astype(int)).max() <= 1
    land = wl._sample(subject.field("land"), lon, lat, nearest=True)
    green = picture[rows, cols].astype(int)
    # Land is drawn warmer than the sea everywhere it is not under a line.
    blue_sea = green[valid & ~land][:, 2] - green[valid & ~land][:, 0]
    warm_land = green[valid & land][:, 0] - green[valid & land][:, 2]
    assert np.median(blue_sea) > 10 and np.median(warm_land) > 0
    assert result["counts"]["coast"] > 0 and result["counts"]["borders"] > 0


@pytest.mark.parametrize("size", [8192, 16384])
def test_large_relief_has_subcell_detail_across_tile_edges(tmp_path, size, monkeypatch):
    from world import relief_detail
    from PIL import ImageFilter

    # A saved grid with 45 km cells and a mountain range across a tile edge.
    row, col = np.mgrid[:72, :144]
    elevation = (1800 + 900 * np.sin(col) * np.cos(row)).astype(np.float32)
    np.savez(tmp_path / "world_data.npz", elevation=elevation, land=elevation > 0)
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 45 * 144 / (2 * np.pi)}))
    subject = wl.WorldSubject(str(tmp_path), "equirectangular")
    layout = lm.Layout(subject.frame, size, 1)
    names = lm.view_fields(subject, "relief", None)
    x, y = size // 16 - 32, size // 4 - 45

    def draw(x0, y0, w, h):
        return subject.paint_pixels(layout, "relief", None, names, y0, h, x0, w)

    pixels = draw(x, y, 96, 80)
    np.testing.assert_array_equal(draw(x + 32, y + 45, 64, 35), pixels[45:, 32:])
    # Compare with the old enlarged grid at exactly the same coordinates.
    monkeypatch.setattr(relief_detail, "shows", lambda scale: False)
    enlarged = draw(x, y, 96, 80)

    def contrast(image):
        channel = image[..., 0].astype(float)
        blurred = Image.fromarray(image[..., 0]).filter(ImageFilter.GaussianBlur(2))
        return np.std(channel - np.asarray(blurred))

    assert contrast(pixels) > contrast(enlarged) + 0.5


def test_lines_are_cut_where_the_sheet_is_cut(world):
    subject = wl.WorldSubject(str(world), "icosahedron")
    width = subject.frame.w * subject.frame.cell_km
    pieces = subject.coast() + subject.borders() + subject.graticule()
    assert pieces
    # A segment drawn across a cut joins two places far apart on the globe
    # through a third unrelated to both: its middle, read back, is not
    # between its ends.
    from world.icosahedral import cartesian
    frame = subject.frame
    segments = np.concatenate([np.stack([piece[:-1], piece[1:]], axis=1) for piece in pieces])
    ends = []
    for points in (segments[:, 0], segments[:, 1], segments.mean(axis=1)):
        lat, lon = frame.inverse_km(points[:, 0], points[:, 1])
        ends.append(cartesian(lon, lat))
    a, b, mid = ends
    angle = lambda p, q: np.degrees(np.arccos(np.clip((p * q).sum(axis=1), -1.0, 1.0)))
    span, around = angle(a, b), angle(a, mid) + angle(mid, b)
    # (Points exactly on the sheet's outline may read back off it.)
    read = np.isfinite(span) & np.isfinite(around)
    assert read.mean() > 0.5 and width > 0
    assert (around[read] <= 1.25 * span[read] + 3.0).all()


def test_the_plan_offers_the_world_maps_projections(world):
    from studio_routes.world_read import dispatch_world_read_route
    before = _hashes(world)
    planned = dispatch_world_read_route(
        f"/api/worlds/{world.name}/large-map/plan",
        query={"scope": ["world"], "projection": ["icosahedron"], "size": ["16k"],
               "view": ["relief"], "layers": ["coast,rivers"]},
        worlds_root=str(world.parent))
    assert planned.status == 200, planned.body
    body = json.loads(json.dumps(planned.body))
    assert body["subject"]["kind"] == "world" and body["width"] == 16384
    assert {row["id"] for row in body["projections"]} >= {"equirectangular", "icosahedron", "mollweide"}
    assert body["layers"] == list(wl.WORLD_LAYERS)
    assert any(view["id"] == "relief" for view in body["views"])
    assert body["detail"]["enlarged"] and body["detail"]["fine_relief"]
    assert body["detail"]["grid_km"] == pytest.approx(2 * np.pi * 6100 / _fields()["elevation"].shape[1])
    for bad in ({"subject": {"kind": "world", "projection": "invented"}},
                {"subject": {"kind": "world", "projection": "icosahedron-turn-p1"}}):
        with pytest.raises(lm.LargeMapError):
            lm.clean_request(bad)
    # The plan reads the world; it writes nothing of it.
    assert _hashes(world) == before


@pytest.mark.parametrize("projection", ["equirectangular", "robinson", "cahill",
                                        "orthographic", "winkel-tripel", "sinusoidal", "goode-homolosine"])
def test_other_projections_draw_whole_sheets(world, tmp_path, projection):
    request = _request(projection, size=1024, layers=["coast"], view="biomes")
    result = lm.export(str(world), request, str(tmp_path / f"{projection}.png"))
    assert result["width"] == 1024
    assert result["height"] == round(1024 / pr.sheet_aspect(projection))
    with Image.open(tmp_path / f"{projection}.png") as picture:
        assert picture.size == (result["width"], result["height"])


@pytest.mark.parametrize("projection", ["equirectangular", "equal-earth"])
def test_the_whole_world_carries_its_geographic_names_through_the_projection(tmp_path, projection):
    """Export › Large map of the whole world letters its oceans and lands as
    the World map does, each letter carried through the sheet's projection."""
    directory = tmp_path / "named"
    directory.mkdir()
    fields = _fields()
    fields["land"] = fields["elevation"] > 0.0
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **fields)
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (directory / "manifest.json").write_text(json.dumps({"name": "Rockfall"}))
    land = fields["land"]
    rows, cols = np.nonzero(~land)
    middle = len(rows) // 2
    (directory / "world_summary.json").write_text(json.dumps({"names": {
        "continents": {"L1": "Westmark", "L2": "Eastholm"},
        "ocean_sites": [{"row": int(rows[middle]), "col": int(cols[middle]), "name": "The Long Sea",
                         "shore_distance_km": 3000.0}]}}))
    subject = wl.WorldSubject(str(directory), projection)
    assert "labels" in subject.LAYERS
    result = lm.export(str(directory), _request(projection, size=2048, layers=["labels"]),
                       str(tmp_path / "named.png"))
    assert result["names"] >= 1


def test_the_large_map_writes_summit_heights_when_asked(tmp_path):
    """Export › Large map › Peak heights writes each summit's height after
    its name in the units chosen; names alone otherwise."""
    directory = tmp_path / "peaks"
    directory.mkdir()
    fields = _fields()
    fields["land"] = fields["elevation"] > 0.0
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **fields)
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (directory / "manifest.json").write_text(json.dumps({"name": "Rockfall"}))
    rows, cols = np.nonzero(fields["land"])
    middle = len(rows) // 2
    (directory / "world_summary.json").write_text(json.dumps({"names": {
        "peaks": {"S1": "Mount Ithra"},
        "peak_sites": [{"id": "S1", "row": int(rows[middle]), "col": int(cols[middle]),
                        "name": "Mount Ithra", "height_m": 2900, "range": "M1"}]}}))
    assert "peak_heights" not in _request("equirectangular", peak_heights="off")
    asked = _request("equirectangular", peak_heights="imperial", layers=["labels"])
    assert asked["peak_heights"] == "imperial"
    subject = wl.WorldSubject(str(directory), "equirectangular")
    texts = lambda: [row["text"] for row in subject.labels()["placed"]["labels"]  # noqa: E731
                     if row["id"] == "S1"]
    assert texts() == ["Mount Ithra"]
    subject.peak_heights = asked["peak_heights"]
    assert texts() == ["Mount Ithra 9,514 ft"]


def test_the_whole_world_colours_its_sea_from_a_softened_floor(world):
    """A large map of the whole world ends its shelves in a soft edge, as the
    World map does: the water's colour is read from the floor softened by
    the tiles' own amount, while land and every saved depth stay as saved."""
    subject = wl.WorldSubject(str(world), "equirectangular")
    assert "_sea_floor" in lm.view_fields(subject, "relief", None)
    assert "_sea_floor" not in lm.view_fields(subject, "biomes", None)
    elevation = np.asarray(subject.field("elevation"), dtype=np.float32)
    land = np.asarray(subject.field("land"), dtype=bool)
    floor = subject.field("_sea_floor")
    assert floor.shape == elevation.shape
    sea = ~land
    # Softened: neighbouring sea cells differ less than they did.
    raw_steps = np.abs(np.diff(np.where(sea, elevation, np.nan), axis=1))
    soft_steps = np.abs(np.diff(np.where(sea, floor, np.nan), axis=1))
    assert np.nanmax(soft_steps) < np.nanmax(raw_steps)
    with np.load(os.path.join(str(world), "world_data.npz")) as data:
        assert np.array_equal(data["elevation"], elevation)


@pytest.mark.parametrize("fmt", ["svg", "pdf"])
def test_story_pins_are_drawn_with_their_icons_and_names(world, tmp_path, fmt):
    """The author's story pins stand on a large map as on the World map: a
    disc in the pin's colour, its icon in white, its name beside it."""
    directory = tmp_path / "pinned"
    directory.mkdir()
    for name in ("world_data.npz", "world_config.json", "manifest.json"):
        (directory / name).write_bytes((world / name).read_bytes())
    (directory / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": "p1", "name": "Hollow Gate", "lat": 12.0, "lon": 30.0, "icon": "tower",
         "colour": "#3366cc"},
        {"id": "p2", "name": "Nowhere", "lat": "x", "lon": 0.0}]}))
    subject = wl.WorldSubject(str(directory), "equirectangular")
    layout = lm.Layout(subject.frame, 1024, 1.0)
    marks, letters = lm.story_pins(subject, layout, names=True)
    discs = [mark for mark in marks if isinstance(mark, lm.Shape)]
    assert len(discs) == 1 and len(letters) == 1
    # Where the projection puts 12° N, 30° E: the disc's middle.
    x, y = layout.px(np.stack(subject.frame.forward_km(np.array([12.0]), np.array([30.0])), axis=-1))[0]
    middle = discs[0].vertices[:-1, :2].mean(axis=0)
    assert middle == pytest.approx((x, y), abs=1.0)
    assert any(isinstance(mark, lm.Line) for mark in marks), "the icon's white strokes"
    assert "".join(glyph[0] for glyph in letters[0].glyphs) == "Hollow Gate"
    result = lm.export(str(directory), _request("equirectangular", format=fmt,
                                                layers=["pins", "labels"]),
                       str(tmp_path / f"pins.{fmt}"))
    assert result["pins"] == 1
    # Unticked, no pin is drawn.
    plain = lm.export(str(directory), _request("equirectangular", format=fmt, layers=["labels"]),
                      str(tmp_path / f"plain.{fmt}"))
    assert "pins" not in plain
