"""Plate boundaries painted roughly over a render of the author's own map
(world/tectonic_painted.py): several GeoJSON continents, one stitched JPEG
with thick and thin red strokes, gaps and a loose end."""
from __future__ import annotations

import io
import json
import math
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import import_workshop as iw
from world import tectonic_guide as tg
from world import tectonic_painted as tp
from world import vector_merge as vm


def blob(cx, cy, rx, ry, seed, n=72):
    rng = np.random.default_rng(seed)
    phase = rng.uniform(0, 2 * math.pi, 3)
    ring = []
    for i in range(n):
        a = 2 * math.pi * i / n
        r = 1 + .16 * math.sin(3 * a + phase[0]) + .08 * math.sin(5 * a + phase[1])
        ring.append([round(cx + rx * r * math.cos(a), 4), round(cy + ry * r * math.sin(a), 4)])
    return ring + [ring[0]]


CONTINENTS = {"northwest.geojson": (-38, 20, 22, 16, 1), "northeast.geojson": (32, 22, 24, 14, 2),
              "southwest.geojson": (-30, -22, 20, 15, 3), "southeast.geojson": (36, -20, 22, 16, 4)}


def case(width=900, margin=0.0, gaps=True):
    """The GeoJSON files, the painted JPEG, its extent in degrees and the
    lines the author meant, as (lon, lat) polylines."""
    rings = {name: blob(*spec) for name, spec in CONTINENTS.items()}
    files = [{"data": json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": name[:-8]},
         "geometry": {"type": "Polygon", "coordinates": [ring]}}]}).encode(), "filename": name}
        for name, ring in rings.items()]
    every = np.array([p for ring in rings.values() for p in ring])
    west, south = every.min(axis=0) - margin
    east, north = every.max(axis=0) + margin
    height = int(round(width * (north - south) / (east - west)))

    def px(lon, lat):
        return ((lon - west) / (east - west) * width, (north - lat) / (north - south) * height)

    image = Image.new("RGB", (width, height), (96, 140, 190))
    draw = ImageDraw.Draw(image)
    for ring, fill in zip(rings.values(), [(150, 180, 110), (196, 178, 120), (120, 160, 100), (176, 150, 110)]):
        draw.polygon([px(*p) for p in ring], fill=fill, outline=(60, 60, 60))
    meant = [[(2, north), (-2, 25), (4, 5), (-3, -15), (3, south)],
             [(2, 0), (15, 14), (30, 22), (45, 20), (east, 24)],
             [(west, 2), (-45, -1), (-20, 3), (2, 0)]]
    widths = [max(4, width // 110), max(2, width // 500), max(3, width // 180)]
    holes = {0: (.42, .46), 1: (.55, .58)} if gaps else {}
    rng = np.random.default_rng(7)
    for index, points in enumerate(meant):
        xy = np.array([px(*p) for p in points])
        lengths = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
        t = np.linspace(0, lengths[-1], 300)
        path = np.c_[np.interp(t, lengths, xy[:, 0]), np.interp(t, lengths, xy[:, 1])]
        share = t / lengths[-1]
        for a, b, s in zip(path[:-1], path[1:], share[:-1]):
            hole = holes.get(index)
            if hole and hole[0] <= s <= hole[1]:
                continue
            colour = (222 + int(rng.integers(-12, 12)), 32 + int(rng.integers(-12, 12)), 38)
            draw.line([tuple(a), tuple(b)], fill=colour, width=widths[index])
    draw.line([px(-40, -30), px(-36, -36)], fill=(225, 35, 40), width=widths[2])  # a loose end
    stream = io.BytesIO()
    image.save(stream, format="JPEG", quality=85)
    return files, stream.getvalue(), {"west": west, "east": east, "south": south, "north": north}, meant


def painted(data, **settings):
    return {"tectonic": {"data": data, "filename": "stitched.jpg", "format": "painted-lines", **settings}}


def boundary_follows(plate_id, meant, sheet_shape, *, slack=3):
    """The share of the meant lines (inside the picture) that run within
    ``slack`` sheet cells of a plate boundary."""
    height, width = sheet_shape
    covered = plate_id >= 0
    edge = np.zeros(plate_id.shape, bool)
    for axis in (0, 1):
        for shift in (-1, 1):
            moved = np.roll(plate_id, shift, axis=axis)
            edge |= covered & (moved >= 0) & (moved != plate_id)
    import cv2
    near = cv2.dilate(edge.astype(np.uint8), np.ones((2 * slack + 1,) * 2, np.uint8)) > 0
    hits = total = 0
    for points in meant:
        for (lon0, lat0), (lon1, lat1) in zip(points[:-1], points[1:]):
            for f in np.linspace(0, 1, 40):
                lon, lat = lon0 + f * (lon1 - lon0), lat0 + f * (lat1 - lat0)
                row = min(height - 1, int((90 - lat) / 180 * height))
                col = min(width - 1, int((lon + 180) / 360 * width))
                if covered[row, col]:
                    total += 1
                    hits += bool(near[row, col])
    return hits / max(1, total)


def test_four_continents_and_a_rough_painting_make_plates_that_follow_the_strokes():
    files, jpeg, extent, meant = case()
    merged = vm.merge(files)
    review = iw.inspect(merged["data"], merged["filename"], guides=painted(jpeg))
    assert not review["guides"]["errors"]
    layer = review["guides"]["layers"]["tectonic"]
    report = layer["painted"]
    assert layer["plate_count"] == 4 and layer["format"] == "painted-lines"
    assert report["colour_source"] == "detected"
    assert tp.parse_colour(report["line_colour"])[0] > 180  # the red, not the sea
    assert report["placement_source"] == "fitted"
    degrees = report["placement_degrees"]
    for key in ("west", "east", "north", "south"):
        assert abs(degrees[key] - extent[key]) < 1.0, (key, degrees, extent)
    assert report["loose_ends"] >= 1 and report["bridged_share"] > 0
    for key in ("preview_data_url", "lines_preview_data_url", "align_preview_data_url"):
        assert layer[key].startswith("data:image/png;base64,")
    prepared = iw.prepare_generation(merged["data"], merged["filename"], guides=painted(jpeg))
    guide = prepared["tectonic_guide"]
    ids = guide["plate_id"]
    assert sorted(np.unique(ids).tolist()) == [-1, 0, 1, 2, 3]
    assert boundary_follows(ids, meant, ids.shape) > .9
    # Saved records carry no pictures, and say how the painting was read.
    saved = prepared["report"]["guides"]["layers"]["tectonic"]
    assert not [key for key in saved if key.endswith("data_url")]
    assert guide["report"]["painted"]["line_colour"] == report["line_colour"]


def test_gap_bridging_and_colour_are_the_authors_to_change():
    files, jpeg, _extent, _meant = case()
    merged = vm.merge(files)
    source = iw.read_source(merged["data"], merged["filename"])
    bridged = tg.read(jpeg, "s.jpg", source, format="painted-lines")
    unbridged = tg.read(jpeg, "s.jpg", source, format="painted-lines", options={"gap": 0})
    assert bridged["report"]["plate_count"] == 4
    assert unbridged["report"]["plate_count"] < 4
    assert unbridged["report"]["painted"]["loose_ends"] > bridged["report"]["painted"]["loose_ends"]
    with pytest.raises(ValueError, match="within the colour tolerance"):
        tg.read(jpeg, "s.jpg", source, format="painted-lines",
                options={"line_colour": "#00ff00", "tolerance": 20})
    chosen = tg.read(jpeg, "s.jpg", source, format="painted-lines", options={"line_colour": "#de2026"})
    assert chosen["report"]["painted"]["colour_source"] == "chosen"
    assert chosen["report"]["plate_count"] == 4


def test_a_render_with_a_sea_margin_is_fitted_and_an_author_placement_wins():
    files, jpeg, extent, meant = case(margin=10.0)
    merged = vm.merge(files)
    source = iw.read_source(merged["data"], merged["filename"])
    fitted = tg.read(jpeg, "s.jpg", source, format="painted-lines")
    degrees = fitted["report"]["painted"]["placement_degrees"]
    assert fitted["report"]["painted"]["placement_source"] == "fitted"
    assert all(abs(degrees[key] - extent[key]) < 1.0 for key in degrees), (degrees, extent)
    assert boundary_follows(fitted["plate_id"], meant, fitted["plate_id"].shape) > .9
    box = {"left": .25, "top": .3, "width": .3, "height": .3}
    placed = tg.read(jpeg, "s.jpg", source, format="painted-lines", options={"placement": box})
    ids = placed["plate_id"]
    rows, cols = np.nonzero(ids >= 0)
    height, width = ids.shape
    assert abs(rows.min() / height - .3) < .01 and abs(cols.min() / width - .25) < .01
    assert abs((cols.max() + 1) / width - .55) < .01
    assert placed["report"]["painted"]["placement_source"] == "chosen"


def test_land_extent_wraps_across_the_seam_and_placement_is_bounded():
    land = np.zeros((10, 40), bool)
    land[2:5, 36:] = land[3:8, :4] = True
    assert tp.land_extent(land) == {"left": .9, "top": .2, "width": .2, "height": .6}
    assert tp.land_extent(np.zeros((4, 8), bool)) is None
    assert tp.normalise_placement({"left": 5, "top": -9, "width": 3, "height": 0}) == {
        "left": 1.0, "top": -.0, "width": 1.0, "height": .02}
    assert tp.normalise_placement({"left": "x"}) is None


def test_a_jpeg_past_pils_bomb_limit_is_decoded_small(monkeypatch):
    image = Image.new("RGB", (16384, 64), (90, 130, 180))
    stream = io.BytesIO()
    image.save(stream, format="JPEG")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10_000)  # 16384 x 64 is past twice this
    rgb, original = tp.decode(stream.getvalue())
    assert original == [64, 16384] and rgb.shape[1] <= tp.DETECT_WIDTH
    with pytest.raises(ValueError, match="540 megapixels"):
        png = io.BytesIO()
        image.save(png, format="PNG")
        tp.decode(png.getvalue())


def test_settings_survive_the_browser_decoder_and_the_world_recipe(tmp_path):
    import base64
    from world.import_guides import decode_guides
    from world.world_recipe import _guides_from_world, _normalise_guides
    files, jpeg, _extent, _meant = case()
    merged = vm.merge(files)
    box = {"left": .33, "top": .27, "width": .34, "height": .45}
    raw = {"tectonic": {"name": "s.jpg", "data_url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
                        "format": "painted-lines", "line_colour": "#DE2026", "tolerance": 70,
                        "gap": .05, "placement": box}}
    guides, _follow = decode_guides(raw, 10 ** 8)
    entry = guides["tectonic"]
    assert entry["line_colour"] == "#de2026" and entry["tolerance"] == 70 and entry["gap"] == .05
    assert entry["placement"] == box
    prepared = iw.prepare_generation(merged["data"], merged["filename"], guides=guides)
    for name, data in prepared["guide_files"]:
        (tmp_path / name).write_bytes(data)
    recipe = _guides_from_world(str(tmp_path), prepared["report"], [], embed=True, room=10 ** 8)
    assert recipe["tectonic"]["format"] == "painted-lines"
    assert recipe["tectonic"]["placement"] == box and recipe["tectonic"]["gap"] == .05
    problems = []
    normal = _normalise_guides(recipe, problems, 10 ** 8)
    assert not problems and normal["tectonic"]["line_colour"] == "#de2026"
    again, _ = decode_guides({"tectonic": {**normal["tectonic"]}}, 10 ** 8)
    rebuilt = iw.prepare_generation(merged["data"], merged["filename"], guides=again)
    np.testing.assert_array_equal(rebuilt["tectonic_guide"]["plate_id"], prepared["tectonic_guide"]["plate_id"])


def test_the_painted_plates_drive_the_real_solver(tmp_path):
    from world.config import CONFIG
    from world.sphere import Grid
    from world.tectonics import Tectonics
    files, jpeg, _extent, meant = case()
    merged = vm.merge(files)
    prepared = iw.prepare_generation(merged["data"], merged["filename"], guides=painted(jpeg))
    path = tmp_path / ("foundation" + prepared["extension"])
    path.write_bytes(prepared["data"])
    tg.write_sidecar(tg.sidecar_path(path), prepared["tectonic_guide"])
    guide = tg.load_sidecar(path, 360, 180)
    cfg = replace(CONFIG, seed=7, width=360, height=180, out_dir=str(tmp_path / "world"),
                  terrain_heightmap_path=str(path), terrain_image_mode=prepared["terrain_image_mode"])
    grid = Grid(360, 180, cfg.radius_km)
    guided = Tectonics(grid, cfg, np.random.default_rng(7), plate_guide=guide)
    guided.run()
    covered = guide["plate_id"] >= 0
    np.testing.assert_array_equal(guided.plate_id[covered], guide["plate_id"][covered])
    assert boundary_follows(np.where(covered, guided.plate_id, -1), meant, (180, 360), slack=2) > .85


def _guided_sheet(tmp_path, width, height):
    files, jpeg, _extent, _meant = case()
    merged = vm.merge(files)
    prepared = iw.prepare_generation(merged["data"], merged["filename"], guides=painted(jpeg))
    path = tmp_path / ("foundation" + prepared["extension"])
    path.write_bytes(prepared["data"])
    tg.write_sidecar(tg.sidecar_path(path), prepared["tectonic_guide"])
    return tg.load_sidecar(path, width, height)


def test_the_authors_land_is_the_continental_crust_under_a_guide(tmp_path):
    """Relief is built from the craton field: under a guide it is the
    author's land, so the generated relief stands up inside their coast
    rather than lying under it as ocean floor."""
    from world.config import CONFIG
    from world.sphere import Grid
    from world.tectonics import Tectonics
    guide = _guided_sheet(tmp_path, 360, 180)
    covered, land = guide["plate_id"] >= 0, guide["authored_land"]
    cfg = replace(CONFIG, seed=1999, width=360, height=180)
    tec = Tectonics(Grid(360, 180, cfg.radius_km), cfg, np.random.default_rng(1999), plate_guide=guide)
    elevation = tec.run()
    crust = tec.craton_field > 0
    assert (crust[covered] == tec.continental_mask[covered]).all()
    assert (crust & covered & land).sum() > .9 * (covered & land).sum()
    assert float((elevation[land] > 0).mean()) > .5


def test_painted_continental_contacts_lean_toward_collision(tmp_path, monkeypatch):
    from world import tectonics
    from world.config import CONFIG
    from world.sphere import Grid
    guide = _guided_sheet(tmp_path, 180, 90)
    ids, land = guide["plate_id"], guide["authored_land"]
    contact = np.zeros(ids.shape, bool)
    for axis in (0, 1):
        for shift in (-1, 1):
            moved = np.roll(ids, shift, axis=axis)
            contact |= (ids >= 0) & (moved >= 0) & (moved != ids)
    contact &= land

    def convergent(lean):
        monkeypatch.setattr(tectonics, "GUIDED_COLLISION_LEAN", lean)
        hits = total = 0
        for seed in (1, 5, 8, 12):
            cfg = replace(CONFIG, seed=seed, width=180, height=90)
            tec = tectonics.Tectonics(Grid(180, 90, cfg.radius_km), cfg, np.random.default_rng(seed),
                                      plate_guide=guide)
            tec.run()
            kinds = tec.btype[contact]
            hits += int(np.isin(kinds, (tectonics.COLLIDE, tectonics.SUBDUCT, tectonics.ARC)).sum())
            total += kinds.size
        return hits / total

    assert convergent(tectonics.GUIDED_COLLISION_LEAN) > convergent(0.0) + .2


def test_black_lines_on_a_light_picture_are_found_without_picking_a_colour():
    """A plate map drawn for Boundary lines -- black on white -- reads as
    painted lines by itself; on a dark picture black is not looked for."""
    def sheet(background):
        image = Image.new("RGB", (800, 400), background)
        draw = ImageDraw.Draw(image)
        draw.line([(0, 200), (800, 200)], fill=(0, 0, 0), width=3)
        for x in (200, 600):
            draw.line([(x, 0), (x, 200)], fill=(0, 0, 0), width=3)
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        return stream.getvalue()

    source = {"field": np.zeros((180, 360))}
    read = tg.read(sheet((255, 255, 255)), "lines.png", source, format="painted-lines")
    assert read["report"]["plate_count"] == 3
    assert read["report"]["painted"]["colour_source"] == "detected"
    assert read["report"]["painted"]["line_colour"] == "#000000"
    with pytest.raises(ValueError, match="no dark one on a light picture"):
        tg.read(sheet((70, 90, 120)), "dusk.png", source, format="painted-lines")
