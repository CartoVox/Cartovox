"""Everything a GeoJSON file holds is carried, or the review says what was not."""
import json

import numpy as np

from world import drawn_rivers as dr
from world import geojson_geometry as gg
from world.import_workshop import inspect
from world.terrain_interchange import geojson_land, ring_cells


def box(west, south, east, north):
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def feature(properties, kind, coordinates):
    return {"type": "Feature", "properties": properties,
            "geometry": {"type": kind, "coordinates": coordinates}}


def collection(*features):
    return {"type": "FeatureCollection", "features": list(features)}


MAINLAND = feature({"name": "Mainland"}, "Polygon", [box(-60, -30, 60, 40)])


def test_a_lake_polygon_is_water_in_the_land_under_it():
    mask, meta = geojson_land(json.dumps(collection(
        MAINLAND, feature({"name": "Mirror", "natural": "lake"}, "Polygon", [box(-10, -10, 10, 10)]))).encode())
    height, width = mask.shape
    assert not mask[height // 2, width // 2]
    assert mask[height // 2, int(width * (40 + 180) / 360)]
    assert meta["water"] == 1


def test_a_file_of_only_water_is_land_everywhere_else():
    mask, _meta = geojson_land(json.dumps(collection(
        feature({"name": "The Deep", "type": "ocean"}, "Polygon", [box(-180, -90, 0, 90)]))).encode())
    height, width = mask.shape
    assert not mask[height // 2, width // 4] and mask[height // 2, 3 * width // 4]


def test_a_detailed_coastline_is_not_too_complex_to_read():
    angle = np.linspace(0, 2 * np.pi, 20001)
    radius = 30 + 2 * np.sin(angle * 300)
    rings = [[np.round(np.c_[centre + radius * np.cos(angle), radius * np.sin(angle)], 5).tolist()]
             for centre in (-100, -20, 80)]
    mask, _meta = geojson_land(json.dumps(collection(
        feature({"name": "Isles"}, "MultiPolygon", rings))).encode())
    assert 0.12 < mask.mean() < 0.16


def test_the_ring_filler_agrees_with_an_even_odd_test():
    ring = np.array([[3.2, 2.1], [33.7, 6.4], [21.1, 18.9], [35.6, 28.3], [8.4, 25.2], [3.2, 2.1]])
    y, x = np.mgrid[:32, :40].astype(float)
    inside = np.zeros((32, 40), bool)
    for (ax, ay), (bx, by) in zip(ring[:-1], ring[1:]):
        with np.errstate(all="ignore"):
            inside ^= ((ay > y) != (by > y)) & (x < ax + (y - ay) * (bx - ax) / (by - ay))
    assert np.array_equal(ring_cells(ring, (0, 0, 39, 31)), inside) and inside.sum() > 200


def test_a_realm_of_islands_keeps_every_island():
    document = collection(MAINLAND, feature(
        {"name": "Isle League", "type": "kingdom"}, "MultiPolygon",
        [[box(-50, -20, -30, 0)], [box(0, 0, 20, 20)], [box(30, -20, 50, -10)]]))
    realm, = dr.normalise_realms(gg.read(document)["realms"])
    mask = dr.realm_mask(realm, 360, 180)
    for longitude, latitude in ((-40, -10), (10, 10), (40, -15)):
        assert mask[90 - latitude, longitude + 180]
    assert not mask[90, 180 - 15]


def test_what_is_over_a_limit_is_counted_on_the_review():
    towns = [feature({"name": f"Town {i}", "place": "town"}, "Point",
                     [-59 + (i % 118), -29 + (i // 118) * 5]) for i in range(dr.MAX_CITIES + 25)]
    document = collection(MAINLAND, *towns)
    assert gg.read(document)["skipped"]["cities"] == 25
    report = inspect(json.dumps(document).encode(), "world.geojson")["report"]
    left = next(row for row in report["not_carried"] if row["what"] == "Left out of the file")
    assert left["detail"].startswith("25 settlements.") and str(dr.MAX_CITIES) in left["detail"]


def test_an_ordinary_world_is_inside_the_limits():
    raw = {"cities": [{"name": f"T{i}", "lon": i % 300 - 150, "lat": i % 120 - 60} for i in range(450)],
           "realms": [{"name": f"R{i}", "points": box(i * 4 - 100, 0, i * 4 - 97, 5)} for i in range(32)]}
    assert len(dr.normalise_cities(raw["cities"])) == 450
    assert len(dr.normalise_realms(raw["realms"])) == 32
    assert not any(dr.left_out(raw, {"cities": dr.normalise_cities(raw["cities"]),
                                     "realms": dr.normalise_realms(raw["realms"])}).values())


def test_an_outline_is_filled_the_same_in_small_batches(monkeypatch):
    """A jagged outline's crossings are counted in batches, to bound memory."""
    import numpy as np
    from matplotlib.path import Path as PolygonPath
    from world import terrain_interchange

    rng = np.random.default_rng(7)
    angle = np.sort(rng.uniform(0, 2 * np.pi, 400))
    reach = rng.uniform(8, 48, 400)
    ring = np.column_stack([60 + reach * np.cos(angle), 50 + reach * np.sin(angle)])
    ring = np.vstack([ring, ring[:1]])
    bounds = (0, 0, 119, 99)
    whole = terrain_interchange.ring_cells(ring, bounds)
    y, x = np.mgrid[0:100, 0:120]
    expected = PolygonPath(ring).contains_points(
        np.column_stack([x.ravel(), y.ravel()])).reshape(whole.shape)
    assert np.array_equal(whole, expected)
    monkeypatch.setattr(terrain_interchange, "RING_CROSSINGS_AT_ONCE", 37)
    assert np.array_equal(terrain_interchange.ring_cells(ring, bounds), whole)
