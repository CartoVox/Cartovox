"""Natural-colour maps interpret saved evidence without altering the world."""
from io import BytesIO
import hashlib

import numpy as np
from PIL import Image
import pytest

from world.biomes import BIOME_INDEX
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_map_fields import _resampled_fields
from world.dynamic_maps import render_dynamic_map
from world.map_catalog import build_map_catalog
from world.natural_colour import native_rgb, render_native_png, source_spec


def _fields():
    shape = (12, 24)
    land = np.zeros(shape, bool)
    land[:, 8:] = True
    return {"elevation": np.where(land, 250., -900.), "land": land,
            "biome_id": np.where(land, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"]).astype(np.int16)}


def _save(tmp_path, fields):
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    return str(tmp_path)


def _pixels(content):
    return np.asarray(Image.open(BytesIO(content)))


def test_legacy_world_offers_honest_annual_view_and_native_export(tmp_path):
    fields = _fields()
    world_dir = _save(tmp_path, fields)
    spec = dynamic_map_spec(world_dir, "natural_colour")
    assert spec["parameters"][0]["options"] == [{"key": "annual", "label": "Annual"}]
    assert "Canopy is unavailable" in spec["reading_note"]
    assert "permanent ice biomes only" in spec["reading_note"]
    native = _pixels(render_native_png(world_dir))
    dynamic = _pixels(render_dynamic_map(world_dir, "natural_colour"))
    assert native.shape == fields["land"].shape + (3,)
    np.testing.assert_array_equal(native, dynamic)
    assert native[5, 3, 2] > native[5, 3, 1]  # ocean blue
    assert native[5, 16, 1] > native[5, 16, 0]  # forest green
    with pytest.raises(ValueError, match="season must be one of annual"):
        render_dynamic_map(world_dir, "natural_colour", season="midwinter")


def test_saved_seasons_change_snow_dormancy_and_sea_ice_without_mutation(tmp_path):
    fields = _fields()
    shape = fields["land"].shape
    fields["temp_annual"] = np.full(shape, 9.)
    fields["canopy"] = np.full(shape, .65)
    fields["snow_reflection_model_version"] = np.asarray(1, np.int16)
    for season, temperature, snow in (("midwinter", -15., 1.), ("spring", 7., .3),
                                      ("midsummer", 25., 0.), ("autumn", 9., .1)):
        fields[f"season_{season}_temperature"] = np.full((6, 12), temperature)
        fields[f"snow_reflection_{season}_fraction"] = np.where(fields["land"], snow, 0.)
    snapshots = {name: value.copy() for name, value in fields.items()}
    world_dir = _save(tmp_path, fields)
    source = tmp_path / "world_data.npz"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    spec = dynamic_map_spec(world_dir, "natural_colour")
    assert len(spec["parameters"][0]["options"]) == 5
    winter = _pixels(render_dynamic_map(world_dir, "natural_colour", season="midwinter"))
    summer = _pixels(render_dynamic_map(world_dir, "natural_colour", season="midsummer"))
    assert winter[5, 16].mean() > summer[5, 16].mean() + 100  # saved land snow
    assert winter[5, 3].mean() > summer[5, 3].mean() + 100  # thermal sea-ice appearance
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    native_rgb(fields, "spring", radius_km=6100.)
    for name in fields:
        np.testing.assert_array_equal(fields[name], snapshots[name])


def test_seasonal_dormancy_uses_saved_temperature_without_reclassifying_biomes():
    fields = _fields()
    fields["temp_annual"] = np.full((12, 24), 10.)
    fields["season_midwinter_temperature"] = np.full((12, 24), -10.)
    fields["season_midsummer_temperature"] = np.full((12, 24), 25.)
    winter = native_rgb(fields, "midwinter", radius_km=6100.)
    summer = native_rgb(fields, "midsummer", radius_km=6100.)
    assert winter[4, 16, 0] > summer[4, 16, 0]
    assert winter[4, 16, 1] < summer[4, 16, 1]
    assert fields["biome_id"][4, 16] == BIOME_INDEX["temperate_forest"]


def test_annual_sea_ice_uses_saved_fraction_even_when_annual_temperature_is_warm():
    fields = _fields()
    fields["temp_annual"] = np.full((12, 24), 20.)
    fields["ice_fraction"] = np.full((12, 24), 1.)
    annual = native_rgb(fields, radius_km=6100.)
    np.testing.assert_array_equal(annual[4, 3], (220., 236., 238.))
    fields["season_midsummer_temperature"] = np.full((12, 24), 20.)
    summer = native_rgb(fields, "midsummer", radius_km=6100.)
    assert summer[4, 3].mean() < 100


def test_density_keeps_native_coastline_domains_and_finite_colours(tmp_path):
    fields = _fields()
    world_dir = _save(tmp_path, fields)
    with np.load(tmp_path / "world_data.npz", allow_pickle=False) as data:
        grown = _resampled_fields(data, "natural_colour", 3, world_dir)
    assert grown["natural_colour_rgb"].shape == (36, 72, 3)
    assert np.isfinite(grown["natural_colour_rgb"]).all()
    np.testing.assert_array_equal(grown["land"], np.repeat(np.repeat(fields["land"], 3, 0), 3, 1))
    rgb = grown["natural_colour_rgb"]
    assert (rgb[:, 23, 2] > rgb[:, 23, 1]).all()
    assert (rgb[:, 24, 1] > rgb[:, 24, 0]).all()
    assert _pixels(render_dynamic_map(world_dir, "natural_colour", scale=3)).shape == (36, 72, 3)


@pytest.mark.parametrize("name,value", [
    ("elevation", np.full((12, 24), np.nan)),
    ("land", np.ones((3, 4), bool)),
    ("biome_id", np.full((12, 24), 999, np.int16)),
])
def test_invalid_required_fields_are_rejected_and_not_advertised(tmp_path, name, value):
    fields = _fields()
    fields[name] = value
    world_dir = _save(tmp_path, fields)
    assert dynamic_map_spec(world_dir, "natural_colour") is None
    from world.map_catalog import _view_row, STATIC_MAP_VIEWS
    definition = next(row for row in STATIC_MAP_VIEWS if row["id"] == "natural_colour")
    view = _view_row("world_invalid", world_dir, definition)
    assert not view["available"]
    assert "Natural-colour source unavailable" in view["source_issue"]
    with pytest.raises(ValueError):
        render_native_png(world_dir)


def test_invalid_optional_evidence_has_explicit_fallback_and_no_fabricated_season(tmp_path):
    fields = _fields()
    fields.update(temp_annual=np.full((12, 24), 10.), canopy=np.full((3, 4), .5),
                  season_midwinter_temperature=np.full((6, 12), np.inf),
                  snow_reflection_model_version=np.asarray(1),
                  snow_reflection_midwinter_fraction=np.ones((12, 24)))
    world_dir = _save(tmp_path, fields)
    spec = dynamic_map_spec(world_dir, "natural_colour")
    assert len(spec["parameters"][0]["options"]) == 1
    assert "Invalid canopy is omitted" in spec["reading_note"]
    assert "Invalid midwinter temperature is omitted" in spec["reading_note"]
    assert "Invalid saved snow reflection is omitted" in spec["reading_note"]
    assert "canopy" not in spec["optional_source_fields"]
    assert _pixels(render_native_png(world_dir)).shape == (12, 24, 3)


def test_catalogue_offers_existing_dynamic_map_route_with_saved_provenance(tmp_path):
    world_dir = _save(tmp_path, _fields())
    catalogue = build_map_catalog("world_natural_test", world_dir)
    view = next(view for view in catalogue["views"] if view["id"] == "natural_colour")
    assert view["available"] and view["inspectable"]
    assert view["dynamic"]["mode"] == "natural"
    assert "natural_colour" in view["url"]
    assert view["contract"]["evidence"]["primary_class"] == "heuristic"
    assert "biome_id" in view["contract"]["evidence"]["provenance"]["source_fields"]
    assert view["contract"]["visual_encoding"]["legend"]["mode"] == "illustrative"
    from world.map_key import catalog_key
    key = catalog_key(world_dir, "natural_colour", {"season": "annual"})
    assert key["choices"] == ["Season: Annual"]
    assert len(key["swatches"]) == 5
    assert key["scale"] is None
