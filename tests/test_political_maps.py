"""Saved political territories are distinct, filterable catalogue maps."""
from io import BytesIO
import json

import numpy as np
from PIL import Image
import pytest

from tests.test_divisions import _saved_world
from world import divisions, political_maps, provinces, render_cache
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_map_fields import _resampled_fields
from world.dynamic_maps import render_dynamic_map
from world.lore_override import reapply_to_world, save_lore_overrides
from world.map_catalog import build_map_catalog
from world.upsample import scaled_source_cache_key


@pytest.fixture
def political_world(tmp_path):
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"},
    }})
    reapply_to_world(str(path))
    return path


def test_layers_are_listed_beside_realms_without_creating_missing_divisions(tmp_path):
    path = _saved_world(tmp_path)
    catalog = build_map_catalog("test", str(path))
    views = catalog["views"]
    index = next(i for i, view in enumerate(views) if view["id"] == "realms")
    assert [view["id"] for view in views[index:index + 3]] == ["realms", "states", "counties"]
    for view in views[index + 1:index + 3]:
        assert view["group"] == "life_society" and not view["available"]
        assert "Political hierarchy" in view["contract"]["availability"]["message"]
        assert dynamic_map_spec(str(path), view["id"]) is None
    assert not (path / provinces.FILE).exists() and not (path / divisions.FILE).exists()


@pytest.mark.parametrize("view_id,filename,field", [
    ("states", provinces.RASTER, "province"),
    ("counties", divisions.RASTER, "level2"),
])
def test_each_layer_draws_and_filters_its_saved_territories(political_world, view_id, filename, field):
    path = str(political_world)
    with np.load(political_world / "world_data.npz") as data:
        land = data["land"].copy()
        regions = political_maps.regions(path, view_id, land)
        with np.load(political_world / filename) as saved:
            assert np.array_equal(regions["grid"][land], saved[field][land])
        dense = _resampled_fields(data, view_id, 4, path)["political_division"]
        assert np.array_equal(dense, np.repeat(np.repeat(regions["grid"], 4, axis=0), 4, axis=1))
    categories = dynamic_map_spec(path, view_id)["categories"]
    assert len(categories) >= 3
    first = categories[1]
    assert ("State" if view_id == "states" else "County") in first["label"]
    options = {"rivers": False, "lakes": False, "graticule": False}
    full = np.asarray(Image.open(BytesIO(render_dynamic_map(path, view_id, **options))))
    filtered = np.asarray(Image.open(BytesIO(render_dynamic_map(path, view_id, selected_keys=[first["key"]], **options))))
    neutral = np.asarray(Image.open(BytesIO(render_dynamic_map(path, view_id, selected_keys=[], **options))))
    selected = land & (regions["grid"] == first["value"])
    assert selected.any() and np.any(full[selected] != neutral[selected])
    assert np.array_equal(filtered[selected], full[selected])
    assert np.array_equal(filtered[~selected], neutral[~selected])
    assert np.array_equal(full[~land], neutral[~land])
    dense_picture = Image.open(BytesIO(render_dynamic_map(path, view_id, scale=2, **options)))
    assert dense_picture.size == (land.shape[1] * 2, land.shape[0] * 2)
    view = next(row for row in build_map_catalog("test", path)["views"] if row["id"] == view_id)
    assert view["available"] and view["resolution"]["selector"]
    assert f"dynamic-map?view={view_id}" in view["url"]
    assert "authored_override" in view["contract"]["evidence"]["included_classes"]


def test_renames_keep_colour_and_refresh_legends_and_cache_inputs(political_world):
    path = str(political_world)
    before = dynamic_map_spec(path, "counties")["categories"][1]
    revision = render_cache.view_revision(path, "counties")
    cache_key = scaled_source_cache_key(path, "counties", 2)
    settings = json.loads((political_world / "lore_overrides.json").read_text())["provinces"]
    settings["edits"] = {before["key"]: {"name": "Old Harbour County"}}
    save_lore_overrides(path, {"provinces": settings})
    after = next(row for row in dynamic_map_spec(path, "counties")["categories"] if row["key"] == before["key"])
    assert after["label"].startswith("Old Harbour County") and after["color"] == before["color"]
    assert render_cache.view_revision(path, "counties") != revision
    assert scaled_source_cache_key(path, "counties", 2) != cache_key


@pytest.mark.parametrize("bad_grid", [np.zeros((2, 3), dtype=np.int16), np.full((24, 48), 999, dtype=np.int16)])
def test_inconsistent_saved_ownership_is_unavailable(political_world, bad_grid):
    np.savez_compressed(political_world / divisions.RASTER, level2=bad_grid)
    assert dynamic_map_spec(str(political_world), "counties") is None
    assert dynamic_map_spec(str(political_world), "states") is not None
