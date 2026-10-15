"""Polar continents and outlines on the antimeridian keep their land.

Review of d7bc0158: an EPSG:3031 ring of radius 2,000 km round the South Pole
came back as a zero-area line along one latitude, so the continent vanished
with no warning; a 300 km EPSG:3031 island centred on 180 degrees became a
band of land round the globe (6,848 cells against 352 on 0 degrees), and so did
a plain longitude/latitude ring that crossed the antimeridian.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from test_terrain_imports import _polygon_record, shapefile, zipped
from world import crs
from world.import_workshop import inspect, prepare_generation
from world.terrain_interchange import geojson_land, shapefile_field

WIDTH, HEIGHT = 720, 360


def circle(cx, cy, radius, count=360, clockwise=False):
    angle = np.linspace(0, 2 * np.pi, count, endpoint=False)
    if clockwise:
        angle = -angle
    points = [[float(cx + radius * np.cos(a)), float(cy + radius * np.sin(a))] for a in angle]
    return points + [points[0]]


def named(code, *polygons):
    return json.dumps({"type": "FeatureCollection",
                       "crs": {"type": "name", "properties": {"name": f"EPSG:{code}"}},
                       "features": [{"type": "Feature", "properties": {},
                                     "geometry": {"type": "Polygon", "coordinates": rings}}
                                    for rings in polygons]}).encode()


def land(data):
    return geojson_land(data, WIDTH, HEIGHT)[0] > 0.5


def row_of(lat):
    return (90 - lat) / 180 * HEIGHT - .5


@pytest.mark.parametrize("code, pole", [(3031, -90), (3413, 90)])
@pytest.mark.parametrize("clockwise", [False, True])
def test_a_continent_round_the_pole_is_a_polar_cap(code, pole, clockwise):
    ring = circle(0, 0, 2_000_000, clockwise=clockwise)
    _lon, lat = crs.from_epsg(code).to_lonlat(*np.array(ring).T)
    edge = row_of(float(lat[0]))
    mask = land(named(code, [ring]))
    rows = np.arange(HEIGHT)
    cap = rows > edge + 1 if pole < 0 else rows < edge - 1
    sea = rows < edge - 1 if pole < 0 else rows > edge + 1
    assert mask[cap].all(), "every cell between the coast and the pole is land"
    assert not mask[sea].any()


def test_the_pole_closes_along_the_antimeridian_in_the_reprojected_file():
    document = json.loads(named(3031, [circle(0, 0, 2_000_000)]))
    ring = crs.reproject_geojson(document, crs.from_epsg(3031))["features"][0]["geometry"]["coordinates"][0]
    lon, lat = np.array(ring).T
    assert np.abs(lon).max() <= 180 and lat.min() == -90 and ring[0] == ring[-1]
    assert {(180.0, -90.0), (-180.0, -90.0)} <= {tuple(point) for point in ring}


def test_a_polar_ring_keeps_its_third_value_and_its_hole():
    """An annulus of land round an open polar sea, with heights on its rings."""
    outer = [point + [12.0] for point in circle(0, 0, 3_000_000)]
    hole = [point + [3.0] for point in circle(0, 0, 1_500_000, clockwise=True)]
    data = named(3413, [outer, hole])
    reprojected = crs.reproject_geojson(json.loads(data), crs.from_epsg(3413))
    rings = reprojected["features"][0]["geometry"]["coordinates"]
    assert {len(point) for ring in rings for point in ring} == {3}
    mask = land(data)
    _lon, inner = crs.from_epsg(3413).to_lonlat(0.0, 1_500_000.0)
    _lon, coast = crs.from_epsg(3413).to_lonlat(0.0, 3_000_000.0)
    assert not mask[:int(row_of(float(inner))) - 1].any(), "the polar sea stays sea"
    assert mask[int(row_of(float(inner))) + 2:int(row_of(float(coast))) - 1].all()


def test_a_polar_shapefile_is_a_polar_cap_too():
    """Shapefile outer rings run clockwise; the .prj says EPSG:3031."""
    prj = ('PROJCS["WGS 84 / Antarctic Polar Stereographic",GEOGCS["WGS 84",DATUM["WGS_1984",'
           'SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],'
           'UNIT["degree",0.0174532925199433]],PROJECTION["Polar_Stereographic"],'
           'PARAMETER["latitude_of_origin",-71],PARAMETER["central_meridian",0],'
           'PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1],'
           'AUTHORITY["EPSG","3031"]]')
    ring = circle(0, 0, 2_000_000, clockwise=True)
    data = zipped({"ant/ant.shp": shapefile([_polygon_record(1, [ring])], bbox=(-2e6, -2e6, 2e6, 2e6)),
                   "ant/ant.prj": prj.encode()})
    field, _meta = shapefile_field(data, "ant.zip", WIDTH, HEIGHT)
    assert field.mean() > .09
    np.testing.assert_array_equal(field > .5, land(named(3031, [circle(0, 0, 2_000_000)])))


def test_the_review_and_the_build_keep_a_polar_continent():
    data = named(3031, [circle(0, 0, 2_000_000)], [circle(2_900_000, 0, 300_000)])
    review = inspect(data, "antarctica.geojson")
    assert review["after"]["land_share"] > .09 and review["after"]["landmasses"] == 2
    prepared = prepare_generation(data, "antarctica.geojson")
    assert prepared["report"]["specks_removed"] == 0


@pytest.mark.parametrize("code, lat, radius", [(3031, -75, 300_000), (3413, 71, 150_000)])
def test_an_island_on_the_antimeridian_is_the_same_island(code, lat, radius):
    system = crs.from_epsg(code)
    masks = {}
    for lon in (0.0, 180.0):
        x, y = system.from_lonlat(lon, lat)
        masks[lon] = land(named(code, [circle(float(x), float(y), radius)]))
    assert masks[180.0].sum() == masks[0.0].sum() > 0
    columns = np.flatnonzero(masks[180.0].any(axis=0))
    assert ((columns < WIDTH * .1) | (columns > WIDTH * .9)).all(), "no band round the world"


def test_a_lonlat_ring_written_across_the_antimeridian_is_not_a_band():
    angle = np.linspace(0, 2 * np.pi, 360, endpoint=False)

    def ring(centre):
        points = [[float((centre + 8 * np.cos(a) + 180) % 360 - 180), float(-75 + 2.5 * np.sin(a))]
                  for a in angle]
        return points + [points[0]]

    seam = land(json.dumps({"type": "Polygon", "coordinates": [ring(180)]}).encode())
    middle = land(json.dumps({"type": "Polygon", "coordinates": [ring(0)]}).encode())
    assert seam.sum() == middle.sum()
    np.testing.assert_array_equal(seam, np.roll(middle, WIDTH // 2, axis=1))


def test_a_hole_written_across_the_antimeridian_stays_a_hole():
    outer = [[170, -10], [-170, -10], [-170, 10], [170, 10], [170, -10]]
    hole = [[178, -2], [178, 2], [-178, 2], [-178, -2], [178, -2]]
    mask = land(json.dumps({"type": "Polygon", "coordinates": [outer, hole]}).encode())
    assert mask[int(row_of(5)), int((175 + 180) / 360 * WIDTH)]
    assert not mask[int(row_of(0)), 0] and not mask[int(row_of(0)), WIDTH - 1]
    assert mask.sum() == pytest.approx((20 * 20 - 4 * 4) * (WIDTH / 360) ** 2, rel=.05)


def test_a_lonlat_ring_round_the_pole_without_a_closure_is_closed_through_it():
    ring = [[float(lon), -70.0] for lon in np.arange(-180, 180, 2.0)][::-1]
    ring.append(ring[0])
    mask = land(json.dumps({"type": "Polygon", "coordinates": [ring]}).encode())
    assert mask[int(row_of(-70)) + 2:].all() and not mask[:int(row_of(-70)) - 1].any()


@pytest.mark.parametrize("ring, share", [
    # Natural Earth's Antarctica: along the coast, then back along the pole.
    ([[-180, -80], [-90, -78], [0, -80], [90, -78], [180, -80], [180, -90], [-180, -90], [-180, -80]], None),
    # The whole sheet, and a band right round the equator.
    ([[-180, -90], [180, -90], [180, 90], [-180, 90], [-180, -90]], 1.0),
    ([[-180, -10], [180, -10], [180, 10], [-180, 10], [-180, -10]], 20 / 180),
])
def test_rings_that_run_along_the_antimeridian_are_read_as_drawn(ring, share):
    mask = land(json.dumps({"type": "Polygon", "coordinates": [ring]}).encode())
    if share is None:
        assert mask[int(row_of(-82)):].all() and not mask[:int(row_of(-76))].any()
    else:
        assert mask.mean() == pytest.approx(share, abs=.01)
