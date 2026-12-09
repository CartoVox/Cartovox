"""The observed-Earth cutter writes the documented formats and manifest."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "observed_earth_data", ROOT / "tools" / "observed_earth_data.py")
cutter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cutter)


def _synthetic_assets():
    shape = (4, 8)
    return {
        "temp_min_monthly": np.full((12,) + shape, -5, dtype=np.int16),
        "temp_max_monthly": np.full((12,) + shape, 15, dtype=np.int16),
        "precip_monthly": np.full((12,) + shape, 500, dtype=np.uint16),
        "koppen": np.full(shape, 15, dtype=np.uint8),
        "land_cover": np.full(shape, 255, dtype=np.uint8),
        "river_rank": np.zeros(shape, dtype=np.uint8),
        "river_names": json.dumps(["", "Nile"], ensure_ascii=False),
        "lake_names": json.dumps(["", "Huron"], ensure_ascii=False),
        "lake_levels": json.dumps({"1": 176.0}),
        "feature_names": json.dumps({"oceans": ["", "Pacific Ocean"]}),
        **{name: np.zeros(shape, dtype=np.uint16) for name in (
            "rivers", "lakes", "oceans", "waters", "ranges", "deserts",
            "continents")},
    }


def test_bundle_shapes_dtypes_and_manifest_sha_match(tmp_path):
    assets = _synthetic_assets()
    manifest = cutter.write_bundle(tmp_path, assets, [])
    bundle = tmp_path / cutter.BUNDLE
    assert bundle.is_file()
    record = manifest["bundle"]
    assert record["bytes"] == bundle.stat().st_size
    assert record["sha256"] == cutter._sha256(bundle)
    assert manifest["grid"]["width"] == 1440
    assert manifest["grid"]["height"] == 720
    with np.load(bundle, allow_pickle=False) as archive:
        assert archive["temp_min_monthly"].shape == (12, 4, 8)
        assert archive["temp_min_monthly"].dtype == np.int16
        assert archive["temp_max_monthly"].dtype == np.int16
        assert archive["precip_monthly"].dtype == np.uint16
        assert archive["koppen"].dtype == np.uint8
        assert archive["land_cover"].dtype == np.uint8
        assert archive["rivers"].shape == (4, 8)
        assert json.loads(str(archive["river_names"])) == ["", "Nile"]
        assert int(archive["schema_version"][0]) == 1
    for name in ("temp_min_monthly", "temp_max_monthly", "precip_monthly",
                 "koppen", "land_cover", "river_rank", "rivers", "feature_names"):
        assert manifest["assets"][name]["compressed_bytes"] > 0
    assert cutter._check(tmp_path / "observed-earth-025deg.json") == 0


def test_a_tampered_bundle_is_refused(tmp_path):
    cutter.write_bundle(tmp_path, _synthetic_assets(), [])
    bundle = tmp_path / cutter.BUNDLE
    body = bytearray(bundle.read_bytes())
    body[-1] ^= 0xFF
    bundle.write_bytes(bytes(body))
    assert cutter._check(tmp_path / "observed-earth-025deg.json") == 1


def test_continuous_resample_is_an_area_mean():
    source = np.array([[0.0, 4.0], [8.0, 12.0]], dtype=np.float32)
    out = cutter._resample_continuous(source, (2, 2))
    assert out.shape == (2, 2)
    assert np.allclose(out, source)
    # A field with no data stays no data instead of becoming zero.
    empty = np.full((2, 2), np.nan, dtype=np.float32)
    assert np.isnan(cutter._resample_continuous(empty, (2, 2))).all()


def test_categorical_resample_takes_the_majority():
    source = np.array([[0, 0, 1, 1],
                       [0, 0, 1, 1],
                       [2, 2, 3, 3],
                       [2, 2, 3, 3]], dtype=np.uint8)
    out = cutter._resample_categorical(source, 4, (2, 2))
    assert out.tolist() == [[0, 1], [2, 3]]
    assert out.dtype == np.uint8


def test_a_manifest_without_its_bundle_is_reported(tmp_path, capsys):
    cutter.write_bundle(tmp_path, _synthetic_assets(), [])
    (tmp_path / cutter.BUNDLE).unlink()
    assert cutter._check(tmp_path / "observed-earth-025deg.json") == 1
    assert "missing" in capsys.readouterr().out


def test_terraclimate_band_stays_at_source_latitudes():
    # The THREDDS coordinate axis runs to 56.48 S, while the output reaches the pole.
    lats = 81.5165277777 - .2 * np.arange(691)
    source = np.broadcast_to(lats[:, None], (691, 1800)).astype(np.float32)
    field = cutter._terraclimate_grid(source)
    for row in (40, 200, 365, 575):
        assert abs(field[row, 720] - (90 - (row + .5) / 4)) < .02
    assert np.isnan(field[-1, 720])


def test_categorical_plurality_survives_without_an_absolute_majority():
    source = np.array([[2, 2, 2], [2, 1, 1], [1, 3, 3]], dtype=np.uint8)
    assert cutter._resample_categorical(source, 4, (1, 1)).item() == 2


def test_thirty_year_monthly_normals_decode_annual_units_and_require_every_year(monkeypatch):
    monkeypatch.setattr(cutter, "TERRACLIMATE_ROWS", 1)
    monkeypatch.setattr(cutter, "TERRACLIMATE_COLS", 2)
    def year_field(raw, variable, year):
        readings = np.broadcast_to(9900 + 100 * np.arange(12)[:, None, None] + year - 1991,
                                   (12, 1, 2)).copy()
        if year == 1995:
            readings[8, 0, 1] = -32768
        return readings.astype(">i4")
    monkeypatch.setattr(cutter, "annual_samples", year_field)
    means = cutter.fetch_terraclimate(None, "tmin")
    np.testing.assert_allclose(means[:, 0, 0], np.arange(12) + .145, atol=1.e-5)
    assert np.isnan(means[8, 0, 1])


def test_lake_surfaces_come_from_the_survey_and_are_rasterised_for_each_tier(tmp_path, monkeypatch):
    from tools import hydrolakes_shapes
    monkeypatch.setattr(cutter, "HEIGHT", 8)
    monkeypatch.setattr(cutter, "_download", lambda url, path: path)
    boundary = np.array([[-45, 0], [0, 0], [0, 45], [-45, 45], [-45, 0]], dtype=float)
    monkeypatch.setattr(hydrolakes_shapes, "lake_shapes",
                        lambda path: [(1000, 1, "Caspian Sea", -29, [boundary])])
    names = {"masks": {"lakes": np.zeros((8, 16), np.uint16)}, "names": {"lakes": [""]}}
    levels, quick = cutter.observed_lakes(tmp_path, names)
    assert levels == {1: -29}
    assert names["names"]["lakes"] == ["", "Caspian Sea"]
    assert names["masks"]["lakes"][2:4, 6:8].min() == 1
    assert quick.shape == (4, 8) and quick[1, 3] == 1


def test_modis_unclassified_pixels_do_not_vote_for_the_closest_land_colour():
    colours = np.array([[100, 100, 100], [134, 202, 227], [33, 138, 33], [255, 0, 0]])
    assert cutter.modis_codes(colours).tolist() == [0, 0, 1, 13]


def test_noaa_wraps_longitudes_and_interpolates_at_actual_gaussian_latitudes():
    latitude = np.array([80., 30., -30., -80.])
    longitude = np.arange(0., 360., 90.)
    values = latitude[:, None] + np.array([0., 10., 20., 10.])
    field = cutter.noaa_grid(values, latitude, longitude, (6, 4))
    np.testing.assert_allclose(field, (75. - np.arange(6) * 30)[:, None] + [15., 5., 5., 15.])


def test_sword_links_preserve_mainstem_through_bends_and_confluences():
    from tools.sword_channels import network, encode
    # Paths run upstream. Native survey geometry doubles back within one
    # cell at a bend. A smaller tributary joins the main stem at cell 13.
    reaches = {1: ((), 100, 0, 0, [11,12,13]), 2: ((1,), 80, 0, 20, [13,14,13,14,15]),
               3: ((1,), 10, 0, 15, [13,23,33])}
    down = network(reaches, 5)
    assert down[[11,12,13,14,15,23,33]].tolist() == [-1,11,12,13,14,13,23]
    assert encode(down,5)[1,1] == 0
