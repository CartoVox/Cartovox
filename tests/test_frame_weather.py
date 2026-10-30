"""The living world on a continent or region map (world/frame_weather.py):
the weather year resampled into a map's frame keeps every world cell's own
value as its mean, the night's lights fall on the map's own places, and a
region journey's weather reads the region's own coast."""

import dataclasses
import io
import json

import numpy as np
import pytest
from PIL import Image

from tests.test_region_maps import EXTENT, _room, _world, small_levels  # noqa: F401
from world import frame_weather as fw
from world import region_generation as rg
from world import region_maps as rm
from world import region_peoples as rp
from world.frames import LAEAFrame

SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def _field(shape):
    """A world field with structure at every scale: a pole-to-equator
    gradient, waves along longitude and a sharp front."""
    rows, cols = shape
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    return (25.0 - 0.5 * np.abs(la) + 6.0 * np.sin(np.radians(3.0 * lo))
            + np.where(lo > 175.0, 8.0, 0.0) + 3.0 * np.cos(np.radians(5.0 * la)))


@pytest.mark.parametrize("lat0, lon0, width_km", [
    (48.0, 20.0, 3200.0),     # a continent in the mid-latitudes
    (2.0, 179.0, 1800.0),     # across the date line, where longitude wraps
    (78.0, -40.0, 2400.0),    # near the pole, where world cells narrow
])
def test_a_resampled_frame_keeps_each_world_cells_mean(lat0, lon0, width_km):
    shape = (45, 90)
    world = _field(shape)
    frame = LAEAFrame(lat0, lon0, width_km / 400.0, 400, 300, 6100.0)
    fy = (np.arange(300) + 0.5) / 300
    fx = (np.arange(400) + 0.5) / 400
    lat, lon = frame.lonlat_at(*np.meshgrid(fx, fy))
    values = fw.resample(world, lat, lon)
    assert np.isfinite(values).all()
    means, counts = fw.cell_means(values, lat, lon, shape)
    held = counts >= 4
    assert held.sum() >= 6
    spread = float(world.max() - world.min())
    # Every world cell the frame covers keeps its own value as its mean.
    assert np.nanmax(np.abs(means[held] - world[held])) < 1e-6 * spread
    # Plain bilinear does not: the correction is doing the work.
    plain, _ = fw.cell_means(fw.bilinear(world, lat, lon), lat, lon, shape)
    assert np.nanmax(np.abs(plain[held] - world[held])) > 0.003 * spread
    # And it stays smooth: no step between neighbouring pixels larger than
    # the world's own steps between neighbouring cells.
    world_step = max(np.abs(np.diff(world, axis=0)).max(), np.abs(np.diff(world, axis=1)).max())
    assert np.abs(np.diff(values, axis=1)).max() < world_step
    assert np.abs(np.diff(values, axis=0)).max() < world_step


def test_a_frame_inside_one_world_cell_reads_that_cells_value():
    world = _field((45, 90))
    frame = LAEAFrame(40.0, -140.0, 0.08, 200, 200, 6100.0)
    lat, lon = frame.lonlat_at(*np.meshgrid((np.arange(200) + 0.5) / 200,
                                            (np.arange(200) + 0.5) / 200))
    values = fw.resample(world, lat, lon)
    means, counts = fw.cell_means(values, lat, lon, world.shape)
    for r, c in zip(*np.nonzero(counts)):
        assert abs(means[r, c] - world[r, c]) < 1e-6


def _with_seasons(world):
    """Seasonal frames at half resolution in the test world's saved data, as
    the climate solver keeps them."""
    path = world / "world_data.npz"
    with np.load(path, allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    annual = fields["temp_annual"]
    half = (annual.shape[0] // 2, annual.shape[1] // 2)
    small = annual[::2, ::2][:half[0], :half[1]]
    rows = np.linspace(1.0, -1.0, half[0])[:, None]
    for index, name in enumerate(SEASONS):
        swing = (-8.0, 0.0, 8.0, 0.0)[index] * rows
        fields[f"season_{name}_temperature"] = (small + swing).astype(np.float16)
        fields[f"season_{name}_pressure"] = np.full(half, index - 1.5, dtype=np.float16)
        fields[f"season_{name}_wind_u"] = np.full(half, 5.0, dtype=np.float16)
        fields[f"season_{name}_wind_v"] = np.full(half, -1.0, dtype=np.float16)
        fields[f"season_{name}_precip_raw"] = np.full(half, 1.0 + index, dtype=np.float16)
    np.savez_compressed(path, **fields)
    config = json.loads((world / "world_config.json").read_text())
    config.update({"seasons": list(SEASONS), "year_length_days": 360.0, "day_length_hours": 24.0})
    (world / "world_config.json").write_text(json.dumps(config))


@pytest.fixture
def region_world(tmp_path, small_levels):  # noqa: F811
    """The region test world, with a weather year, settled at Standard."""
    from world.region_worlds import record_choice
    world = _world(tmp_path)
    _with_seasons(world)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["towns"] = [{"row": 35, "col": 0, "lat": 2.25, "lon": 179.5, "port": False,
                         "suitability": 0.8, "kind": "rain-fed agrarian heartland"}]
    summary["names"].update({"cities": {"t1": "Oldbridge"}, "realms": {"C1": "Kerrowmark"},
                             "languages": {"C1": "vahlen"}})
    (world / "world_summary.json").write_text(json.dumps(summary))
    made = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())
    rid = made["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    size = {"width": 140, "height": 120, "unit": "km", "width_km": 140.0, "height_km": 120.0}
    record_choice(str(world), rid, EXTENT["lat"], EXTENT["lon"], size, "standard")
    record = rp.build(str(world), rid, "standard")
    fw._KEPT.clear()
    fw._GEO.clear()
    return world, rid, record


def test_the_night_lights_fall_on_the_regions_own_places(region_world):
    world, rid, record = region_world
    fm = fw.frame_map(str(world), region=rid, level="standard")
    lights, roads = fw.map_lights(fm)
    assert len(lights) == len(record["places"]) and roads
    field = fw.light_field(fm, lights, [])
    h, w = field.shape
    at = [(min(h - 1, int(p["at"][1] * h)), min(w - 1, int(p["at"][0] * w)))
          for p in record["places"]]
    lit = np.array([field[r, c] for r, c in at])
    # Every place glows where it stands, and away from all of them it is dark.
    assert (lit > 0.2).all()
    near = np.zeros(field.shape, dtype=bool)
    for r, c in at:
        near[max(0, r - 12):r + 13, max(0, c - 12):c + 13] = True
    assert field[~near].max() < 0.02
    # At midnight the night picture shows them: warm light at each place,
    # dark ground between.
    picture = np.asarray(Image.open(io.BytesIO(fw.night_png(str(world), fm, "midwinter", 0.0)))
                         .convert("RGBA"), dtype=np.float32)
    assert picture.shape[:2] == (h, w)
    warm = picture[..., 0] - picture[..., 2]
    assert np.median([warm[r, c] for r, c in at]) > 40
    assert np.median(warm[~near]) < 5


def test_the_weather_frames_clouds_and_a_point_on_a_region(region_world):
    from studio_routes.world_read import dispatch_world_read_route
    world, rid, record = region_world
    root = world.parent

    def get(**query):
        query = {"region": rid, "level": "standard", **query}
        return dispatch_world_read_route(f"/api/worlds/{world.name}/region-weather",
                                         query={k: [str(v)] for k, v in query.items()},
                                         worlds_root=str(root))

    radar = get(kind="radar", layer="temperature", step=3, steps=12)
    assert radar.status == 200 and radar.body[:4] == b"\x89PNG"
    image = Image.open(io.BytesIO(radar.body)).convert("RGBA")
    assert max(image.size) == fw.SHEET_PX and image.getextrema()[3] == (255, 255)
    clouds = get(kind="clouds", season="midsummer", frame=2)
    assert clouds.status == 200 and clouds.body[:4] == b"RIFF"
    sky = get(kind="sky", season="midsummer")
    assert sky.status == 200 and sky.body["night"]["towns"] == len(record["places"])
    place = max(record["places"], key=lambda p: p.get("population") or 0)
    here = get(kind="at", fx=place["at"][0], fy=place["at"][1], step=6, steps=12)
    assert here.status == 200, here.body
    reading = here.body
    assert reading["available"] and reading["land"] and reading["hemisphere"] == "northern"
    # Midsummer in the north: the weather year's day at the place's latitude.
    assert reading["season"] == "summer" and abs(reading["latitude"] - place["lat"]) < 0.01
    assert np.isfinite(reading["temperature_c"]) and reading["wind_ms"] > 0
    assert get(kind="nonsense").status == 400


def test_a_region_journey_reads_the_regions_own_coast(region_world, monkeypatch):
    from world import region_travel as rt
    from world import weather_route
    world, rid, record = region_world
    rt._GROUNDS.clear()
    towns = sorted(record["places"], key=lambda p: -(p.get("population") or 0))
    a, b = towns[0], towns[1]
    walk = rt.solve(str(world), a["id"], b["id"], mode="foot")
    real = weather_route.load_year

    def all_sea(world_dir, **options):
        # A planet cell the region lies in that is sea whole (a coastal
        # region of a coarse world): the region's own ground still says land.
        year = real(world_dir, **options)
        return dataclasses.replace(year, land=np.zeros_like(year.land))
    monkeypatch.setattr(weather_route, "load_year", all_sea)
    coords = walk["route"]["coordinates"]
    planet = weather_route.route_weather(str(world), coords, walk["travel_days"], mode="foot",
                                         sweep=4)
    assert planet["available"] and all(row["at_sea"] for row in planet["chosen"]["timeline"])
    region = rt.route_weather(str(world), coordinates=coords, travel_days=walk["travel_days"],
                              mode="foot", sweep=4)
    rows = region["chosen"]["timeline"]
    assert region["available"] and rows and not any(row["at_sea"] for row in rows)
    assert all(row["season"] == row["northern_season"] for row in rows)
    assert all("region_offset_c" in row for row in rows)
