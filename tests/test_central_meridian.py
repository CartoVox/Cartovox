"""The World map's central meridian (world/presentation.py, web/map-projection.js).

An author can open a turnable projection about any meridian. It determines
where a continuous sheet opens, where an interrupted sheet's lobes fall, or
which hemisphere Orthographic shows. The meridian is saved with the world
and carried in the projection id, so pictures, overlays, exports and plates
agree on visible ground and cuts. The default is the prime meridian.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap

import numpy as np
import pytest
from PIL import Image

from world import presentation as pr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
MODULE = os.path.join(ROOT, "web", "map-projection.js")
MERIDIANS = (-170.25, -45.0, 33.5, 120.0, 179.99)


def _points():
    rng = np.random.default_rng(7)
    lon = np.concatenate([rng.uniform(-180.0, 180.0, 160), [-180.0, -179.999, 0.0, 179.999]])
    lat = np.concatenate([rng.uniform(-75.0, 75.0, 160), [0.0, 40.0, -60.0, 10.0]])
    return lon, lat


def _node(script):
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# -- the id ---------------------------------------------------------------

def test_the_meridian_rides_in_the_projection_id_and_the_prime_meridian_is_the_plain_id():
    assert pr.meridian_id("robinson", 0.0) == "robinson"
    assert pr.meridian_id("robinson", 360.0) == "robinson"
    assert pr.meridian_id("robinson", 45.5) == "robinson-meridian-p04550"
    assert pr.meridian_id("mercator", -180.0) == "mercator-meridian-m18000"
    assert pr.meridian_id("mercator", 180.0) == "mercator-meridian-m18000"
    # The double disk and the polyhedral sheets keep the prime meridian.
    for fixed in ("gott", "cahill", "waterman", "icosahedron"):
        assert pr.meridian_id(fixed, 30.0) == fixed
    shifted = pr.meridian_id("equal-earth", -123.45)
    assert pr.normalise_projection(shifted) == shifted
    assert pr.projection_base(shifted) == "equal-earth"
    assert pr.split_meridian(shifted) == ("equal-earth", -123.45)
    assert pr.sheet_aspect(shifted) == pr.sheet_aspect("equal-earth")
    assert pr.describe(shifted)["central_meridian"] == -123.45
    assert "central_meridian" not in pr.describe("equal-earth")


def test_a_new_world_opens_at_the_prime_meridian_and_the_choice_is_kept(tmp_path):
    world = str(tmp_path)
    assert "central_meridian" not in pr.load_presentation(world)
    assert pr.viewing_projection(world) == "equal-earth"
    saved = pr.save_presentation(world, {"central_meridian": 212.0})
    assert saved["central_meridian"] == -148.0
    assert pr.viewing_projection(world) == "equal-earth-meridian-m14800"
    assert pr.with_world_meridian(world, "robinson") == "robinson-meridian-m14800"
    assert pr.with_world_meridian(world, "gott") == "gott"
    # Back to the prime meridian is the file the world always wrote.
    assert "central_meridian" not in pr.save_presentation(world, {"central_meridian": 0})
    with open(os.path.join(world, pr.PRESENTATION_FILE), encoding="utf-8") as handle:
        assert "central_meridian" not in json.load(handle)


# -- forward, inverse and the seam, both lenses --------------------------

@pytest.mark.parametrize("base", pr.MERIDIAN_PROJECTIONS)
def test_forward_and_inverse_are_the_plain_sheet_turned(base):
    lon, lat = _points()
    for meridian in MERIDIANS:
        projection = pr.meridian_id(base, meridian)
        relative_lon = pr.wrap_longitude(lon - pr.normalise_meridian(meridian))
        visible = np.abs(relative_lon) <= 90 if base == "orthographic" else np.ones(lon.shape, dtype=bool)
        fx, fy = pr.forward_fraction(projection, lon, lat)
        px, py = pr.forward_fraction(base, relative_lon, lat)
        np.testing.assert_allclose([fx, fy], [px, py], rtol=0, atol=1e-12, equal_nan=True)
        assert np.isnan([fx[~visible], fy[~visible]]).all()
        back_lon, back_lat, valid = pr.inverse_fraction(projection, fx, fy)
        np.testing.assert_array_equal(valid, visible)
        assert np.abs(pr.wrap_longitude(back_lon[visible] - lon[visible])).max() < 1e-7
        assert np.abs(back_lat[visible] - lat[visible]).max() < 1e-7
        # The meridian itself is the middle of the sheet.
        mx, _my = pr.forward_fraction(projection, meridian, 0.0)
        assert float(mx) == pytest.approx(0.5, abs=1e-9)


@pytest.mark.skipif(not NODE, reason="node is required to exercise the browser module")
def test_the_browser_and_the_server_agree_to_a_billionth():
    lon, lat = _points()
    ids = [pr.meridian_id(base, meridian) for base in pr.MERIDIAN_PROJECTIONS for meridian in MERIDIANS]
    script = textwrap.dedent(f"""
      const p = require({json.dumps(MODULE)});
      const lon = {json.dumps(lon.tolist())}, lat = {json.dumps(lat.tolist())};
      const out = {{}};
      for (const id of {json.dumps(ids)}) {{
        out[id] = lon.map((x, i) => {{
          const f = p.toFraction(id, x, lat[i]);
          const b = p.fromFraction(id, f.x, f.y);
          return [f.x, f.y, b?.lon ?? null, b?.lat ?? null,
            p.tears(id, x, lat[i], lon[(i + 1) % lon.length], lat[(i + 1) % lon.length])];
        }});
        out[id + ':id'] = [p.normalise(id), p.base(id), p.meridianOf(id)];
      }}
      out.made = {json.dumps(pr.MERIDIAN_PROJECTIONS)}.map(id => p.meridianId(id, 33.5));
      process.stdout.write(JSON.stringify(out));
    """)
    browser = _node(script)
    assert browser["made"] == [pr.meridian_id(base, 33.5) for base in pr.MERIDIAN_PROJECTIONS]
    for projection in ids:
        base, meridian = pr.split_meridian(projection)
        assert browser[projection + ":id"] == [projection, base, meridian]
        fx, fy = pr.forward_fraction(projection, lon, lat)
        back_lon, back_lat, valid = pr.inverse_fraction(projection, fx, fy)
        for row, on_sheet in zip(browser[projection], valid, strict=True):
            if not on_sheet:
                assert row[:4] == [None, None, None, None], projection
        rows = np.asarray([row[:4] for row in browser[projection]], dtype=float)[valid]
        assert np.abs(rows[:, 0] - fx[valid]).max() < 1e-9, projection
        assert np.abs(rows[:, 1] - fy[valid]).max() < 1e-9, projection
        assert np.abs(pr.wrap_longitude(rows[:, 2] - back_lon[valid])).max() < 1e-9, projection
        assert np.abs(rows[:, 3] - back_lat[valid]).max() < 1e-9, projection
        seams = pr.crosses_cut(projection, lon, lat, np.roll(lon, -1), np.roll(lat, -1))
        assert [row[4] for row in browser[projection]] == seams.tolist(), projection


def test_the_server_parts_a_line_at_the_shifted_seam_and_nowhere_else():
    projection = pr.meridian_id("robinson", 90.0)
    lon = np.arange(-180.0, 180.0, 0.5)
    lat = np.full_like(lon, 20.0)
    breaks = pr.seam_breaks(projection, lon, lat)
    # The seam is at -90: one step crosses it, the plain date line does not.
    crossed = np.flatnonzero(breaks)
    assert len(crossed) == 1 and lon[crossed[0]] < -90.0 <= lon[crossed[0] + 1]
    # Every unbroken step is short on the sheet.
    fx, fy = pr.forward_fraction(projection, lon, lat)
    steps = np.hypot(np.diff(fx), np.diff(fy))
    assert steps[~breaks].max() < 0.01 and steps[breaks].min() > 0.5
    # At the prime meridian nothing changes: the date line is the callers' cut.
    assert not pr.seam_breaks("robinson", lon, lat).any()


@pytest.mark.skipif(not NODE, reason="node is required to exercise the browser module")
def test_the_browser_parts_lines_at_the_shifted_seam_with_each_end_on_its_side():
    script = textwrap.dedent(f"""
      const p = require({json.dumps(MODULE)});
      const id = p.meridianId('equal-earth', 90);
      const runs = p.lineRuns(id, [[-140, 10], [-60, 30], [20, 0], [110, -20], [170, 5]], 2);
      const drawn = runs.map(run => run.map(point => p.toFraction(id, point.lon, point.lat)));
      // The active lens with a turn on top: the seam follows the turn.
      p.setActive(id);
      p.setCentre(30);
      const turned = p.activeLineRuns([[-140, 10], [-60, 30]], 2);
      process.stdout.write(JSON.stringify({{ runs, drawn, turned, meridian: p.activeMeridian(),
        split: p.splitStep(id, -100, 0, -80, 10) }}));
    """)
    found = _node(script)
    # Seam at -90: the walk from -140 to 170 crosses it once.
    assert len(found["runs"]) == 2
    first, second = found["drawn"]
    assert first[-1]["x"] > 0.97 and second[0]["x"] < 0.03, "each end on its own edge"
    for run in found["drawn"]:
        xs = np.asarray([point["x"] for point in run])
        assert np.abs(np.diff(xs)).max() < 0.05, "no run steps across the sheet"
    # With a turn of 30 on a sheet about 90, the seam is at -60.
    assert found["meridian"] == pytest.approx(120.0)
    assert len(found["turned"]) == 2
    assert found["turned"][0][-1]["lon"] == pytest.approx(-60.0, abs=1e-6)
    (before, after), = found["split"]
    assert before["lon"] == pytest.approx(-90.0, abs=1e-6) and after["lon"] == pytest.approx(-90.0, abs=1e-6)
    assert before["lat"] == pytest.approx(5.0) and after["lat"] == pytest.approx(5.0)


# -- Centre on ocean ----------------------------------------------------

def test_centre_on_ocean_puts_the_seam_over_water_and_the_continent_in_the_middle():
    rows, columns = 90, 180
    land = np.zeros((rows, columns), dtype=bool)
    # A main continent across the date line (160°E to 140°W) and an island
    # in the middle of the other ocean.
    lon = -180.0 + (np.arange(columns) + 0.5) * 2.0
    across = (lon > 160.0) | (lon < -140.0)
    land[20:70, across] = True
    land[40:45, (lon > 0.0) & (lon < 8.0)] = True
    found = pr.ocean_meridian(land)
    assert found["prime_seam_land_share"] > 0.3, "the prime meridian's seam cuts the continent"
    assert found["seam_land_share"] == 0.0
    seam = pr.normalise_meridian(found["central_meridian"] + 180.0)
    fx, _fy = pr.forward_fraction(pr.meridian_id("equirectangular", found["central_meridian"]),
                                  lon[across], 0.0)
    # The continent is drawn in one piece near the middle of the sheet.
    assert fx.max() - fx.min() < 0.2
    assert abs(float(np.mean(fx)) - 0.5) < 0.1
    assert not ((seam > 160.0) or (seam < -140.0))


def test_centre_on_ocean_keeps_the_largest_landmass_whole_when_every_seam_crosses_land():
    rows, columns = 60, 120
    land = np.zeros((rows, columns), dtype=bool)
    lon = -180.0 + (np.arange(columns) + 0.5) * 3.0
    # A polar shelf all the way round, so no seam is clear; a large
    # continent and a small one.
    land[:3, :] = True
    land[15:45, (lon > -60.0) & (lon < 30.0)] = True
    land[25:30, (lon > 100.0) & (lon < 115.0)] = True
    found = pr.ocean_meridian(land)
    seam = pr.normalise_meridian(found["central_meridian"] + 180.0)
    assert not (-62.0 < seam < 32.0), "the seam leaves the large continent whole"


def test_the_presentation_route_finds_the_ocean_and_checks_degrees(tmp_path):
    from studio_routes.world_mutations import patch_presentation
    lon = -180.0 + (np.arange(72) + 0.5) * 5.0
    land = np.zeros((36, 72), dtype=bool)
    land[8:28, (lon > 150.0) | (lon < -150.0)] = True
    np.savez_compressed(os.path.join(str(tmp_path), "world_data.npz"), land=land)
    answer = patch_presentation("w", str(tmp_path), {"central_meridian": "ocean"}, {})
    assert answer.status == 200
    meridian = answer.body["central_meridian"]
    # The seam, opposite the middle, is over the open ocean.
    assert abs(pr.normalise_meridian(meridian + 180.0)) < 140.0
    assert answer.body["projection_detail"]["central_meridian"] == meridian
    for bad in (True, "east", 200, float("nan")):
        assert patch_presentation("w", str(tmp_path), {"central_meridian": bad}, {}).status == 400
    assert patch_presentation("w", str(tmp_path), {"central_meridian": -12.5}, {}).body["central_meridian"] == -12.5


# -- what is drawn about it --------------------------------------------

def test_a_picture_is_opened_about_the_meridian_exactly():
    width = 720
    sheet = np.zeros((360, width, 3), dtype=np.uint8)
    sheet[:, :, 0] = (np.arange(width) % 256)[None, :]
    sheet[:, :, 1] = (np.arange(width) // 256)[None, :]
    image = Image.fromarray(sheet)
    whole = pr.project_image(image, pr.meridian_id("equirectangular", 90.0))
    assert np.array_equal(np.asarray(whole), np.roll(sheet, -180, axis=1))
    # A curved sheet's middle column is the meridian's own column.
    curved = np.asarray(pr.project_image(image, pr.meridian_id("robinson", 45.0)))
    middle = curved[curved.shape[0] // 2, curved.shape[1] // 2]
    column = int(middle[0]) + 256 * int(middle[1])
    assert abs(column - (45.0 + 180.0) / 360.0 * width) <= 1.0
    # Mercator turns the same way.
    mercator = np.asarray(pr.project_image(image, pr.meridian_id("mercator", -90.0)))
    middle = mercator[mercator.shape[0] // 2, mercator.shape[1] // 2]
    assert abs(int(middle[0]) + 256 * int(middle[1]) - 0.25 * width) <= 1.0


def _world(tmp_path, meridian):
    from test_vector_map import _fields
    fields = _fields()
    fields["land"] = fields["elevation"] > 0.0
    np.savez_compressed(os.path.join(str(tmp_path), "world_data.npz"), **fields)
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (tmp_path / "manifest.json").write_text(json.dumps({"name": "Rockfall"}))
    (tmp_path / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "robinson", "map_style": "natural",
         "central_meridian": meridian}))
    return str(tmp_path)


def test_the_large_map_is_drawn_about_the_worlds_meridian(tmp_path):
    from world import large_maps as lm
    from world import world_large_map as wl
    world = _world(tmp_path, 150.0)
    subject = wl.WorldSubject(world, "robinson")
    assert subject.projection == "robinson-meridian-p15000"
    assert subject.describe()["central_meridian"] == 150.0
    # Its lines are cut at the shifted seam: a segment drawn across it would
    # join two places through a third far from both, read back.
    from world.icosahedral import cartesian
    # (A straight parallel's two-point piece can span more than half the
    # globe, which no midpoint can read, so the coast is what is read.)
    pieces = subject.coast()
    segments = np.concatenate([np.stack([piece[:-1], piece[1:]], axis=1) for piece in pieces])
    ends = []
    for points in (segments[:, 0], segments[:, 1], segments.mean(axis=1)):
        lat, lon = subject.frame.inverse_km(points[:, 0], points[:, 1])
        ends.append(cartesian(lon, lat))
    a, b, mid = ends
    angle = lambda p, q: np.degrees(np.arccos(np.clip((p * q).sum(axis=1), -1.0, 1.0)))  # noqa: E731
    span, around = angle(a, b), angle(a, mid) + angle(mid, b)
    read = np.isfinite(span) & np.isfinite(around)
    assert read.mean() > 0.5
    assert (around[read] <= 1.25 * span[read] + 3.0).all()
    request = lm.clean_request({"subject": {"kind": "world", "projection": "robinson"}, "size": 1024,
                                "format": "png", "view": "relief", "layers": ["coast"]})
    target = str(tmp_path / "world.png")
    result = lm.export(world, request, target)
    picture = np.asarray(Image.open(target).convert("RGB"))
    # Each pixel is the world's own cell at the place the shifted lens sends it.
    rows, cols = np.mgrid[30:result["height"] - 30:23, 30:result["width"] - 30:29]
    lon, lat, valid = pr.inverse_fraction(subject.projection, (cols + 0.5) / result["width"],
                                          (rows + 0.5) / result["height"])
    land = wl._sample(subject.field("land"), lon, lat, nearest=True)
    sample = picture[rows, cols].astype(int)
    warm = sample[valid & land][:, 0] - sample[valid & land][:, 2]
    blue = sample[valid & ~land][:, 2] - sample[valid & ~land][:, 0]
    assert np.median(warm) > 0 and np.median(blue) > 10


def test_the_vector_map_is_drawn_about_the_worlds_meridian(tmp_path):
    from world.vector_map import build_vector_map
    world = _world(tmp_path, -60.0)
    document = build_vector_map(world, layers=["land", "coastline", "graticule"])
    assert document.projection == "robinson"
    assert document.centre_lon == -60.0
    assert document.requested_projection == "robinson-meridian-m06000"
    assert "60°W" in document.description
    (tmp_path / "plain").mkdir()
    plain = build_vector_map(_world(tmp_path / "plain", 0.0), layers=["land"])
    assert plain.centre_lon == 0.0 and plain.requested_projection == "robinson"


def test_the_catalogue_names_the_meridian_in_each_sheet_it_projects():
    from world.map_catalog import _projection_contract
    row = _projection_contract({"_projection_id": "mollweide-meridian-p03000"})
    assert row["id"] == "mollweide-meridian-p03000" and row["central_meridian"] == 30.0
    assert "central_meridian" not in _projection_contract({"_projection_id": "mollweide"})
