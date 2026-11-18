"""World map land and settlement readings on a saved flat sheet with no closer map."""
import io
import json
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest
from PIL import Image

from studio_routes.parsers import BinaryResponse, FileResponse
from studio_routes.registry import dispatch_world_read_route
from world.flat_world import VOID_RGB
from world.sharpen_views import SETTLEMENT, VIEWS


@pytest.fixture(scope="module")
def sheet_world(tmp_path_factory):
    from world.config import PlanetConfig
    from world.flat_world import build
    out = tmp_path_factory.mktemp("flat-worlds") / "ellipse"
    build(PlanetConfig(width=180, height=120, seed=7, out_dir=str(out),
                       world_shape="flat", flat_width_km=6000, flat_height_km=4000,
                       flat_outline="ellipse"))
    return out


def picture(response):
    assert isinstance(response, (BinaryResponse, FileResponse)), getattr(response, "body", None)
    with Image.open(response.path if isinstance(response, FileResponse) else io.BytesIO(response.body)) as img:
        return np.array(img.convert("RGB"))


@pytest.mark.parametrize("view", [*VIEWS, SETTLEMENT])
def test_native_map_and_sharp_window_keep_the_same_outline(sheet_world, view):
    root, name = str(sheet_world.parent), sheet_world.name
    base = f"/api/worlds/{name}"
    catalog = dispatch_world_read_route(base + "/maps", query={}, worlds_root=root).body
    entry = next(row for row in catalog["views"] if row["id"] == ("flat_koppen" if view == "koppen" else view))
    if view != "koppen":  # Köppen already has a saved static map.
        url = urlsplit(entry["url"])
        native = picture(dispatch_world_read_route(url.path, query=parse_qs(url.query), worlds_root=root))
        assert np.array_equal(native[0, 0], VOID_RGB)
        assert not np.array_equal(native[native.shape[0] // 2, native.shape[1] // 2], VOID_RGB)
    query = {"view": [view], "north": ["60"], "south": ["45"], "west": ["-152"],
             "east": ["-128"], "scale": ["2"], "px": ["128"]}
    image = picture(dispatch_world_read_route(base + "/downscale/sharpen", query=query, worlds_root=root))
    lines = dispatch_world_read_route(base + "/downscale/sharpen", query={**query, "kind": ["geography"]},
                                      worlds_root=root).body
    assert lines["source"] == "downscale" and image.shape[:2] == (lines["height"], lines["width"])
    north, south, west, east = lines["extent"]
    h, w = image.shape[:2]
    with np.load(sheet_world / "world_data.npz") as archive:
        inside = archive["flat_inside"]
    rows = ((90 - north + (np.arange(h) + .5) / h * (north - south)) / 180 * inside.shape[0]).astype(int)
    cols = ((west + 180 + (np.arange(w) + .5) / w * (east - west)) / 360 * inside.shape[1]).astype(int)
    expected = inside[np.ix_(rows, cols)].astype(bool)
    assert 0 < expected.sum() < expected.size
    assert np.array_equal((image == VOID_RGB).all(axis=2), ~expected)


def test_torus_route_meets_both_edges_without_a_line_across_the_middle(tmp_path, monkeypatch):
    from world import transport_facts
    from world.sharpen_views import settlement_lines
    (tmp_path / "world_summary.json").write_text("{}", encoding="utf-8")
    feature = {"type": "Feature", "geometry": {"type": "LineString", "coordinates":
               [[175, 85], [-175, -85]]}, "properties": {"type": "road"}}
    monkeypatch.setattr(transport_facts, "saved_transport_features", lambda _path: [feature])
    geography = {"width": 360, "height": 180, "extent": [90, -90, -180, 180]}
    for edge in ("wrap", "sea"):
        (tmp_path / "world_config.json").write_text(json.dumps(
            {"world_shape": "flat", "flat_edge": edge}), encoding="utf-8")
        paths = settlement_lines(str(tmp_path), geography)["paths"]
        if edge == "wrap":
            assert len(paths) >= 2
            for path in paths:
                points = np.fromstring(path["d"].replace("M", "").replace(" L", " "), sep=" ").reshape(-1, 2)
                assert np.ptp(points, axis=0).max() <= 10.01
        else:
            assert len(paths) == 1 and "355.0 5.0 L5.0 175.0" in paths[0]["d"]
