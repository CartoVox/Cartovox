"""Saved political territories are distinct, filterable catalogue maps."""
from io import BytesIO
import json
import os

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


def test_missing_divisions_are_generated_and_listed_beside_realms(tmp_path, monkeypatch):
    path = _saved_world(tmp_path)
    catalog = build_map_catalog("test", str(path))
    views = catalog["views"]
    index = next(i for i, view in enumerate(views) if view["id"] == "realms")
    assert [view["id"] for view in views[index:index + 3]] == ["realms", "states", "counties"]
    for view in views[index + 1:index + 3]:
        assert view["group"] == "life_society" and view["available"]
        assert dynamic_map_spec(str(path), view["id"]) is not None
    assert provinces.read(str(path))["provinces"] and divisions.named_rows(str(path))
    assert (path / "codex/_generated/Divisions.md").is_file()
    saved = {name: ((path / name).read_bytes(), (path / name).stat().st_mtime_ns)
             for name in (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER,
                          "world_lore.json", "world_summary.json")}

    def unexpected(*args, **kwargs):
        pytest.fail("Existing divisions must be reused")

    monkeypatch.setattr(provinces, "divide", unexpected)
    monkeypatch.setattr(divisions, "divide", unexpected)
    build_map_catalog("test", str(path))
    political_maps.ensure_saved(str(path))
    assert saved == {name: ((path / name).read_bytes(), (path / name).stat().st_mtime_ns)
                     for name in saved}


def test_missing_counties_keep_existing_states_and_applied_world_edits(tmp_path):
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {"depth": 3, "size": "more", "edits": {
        "province_C1": {"name": "Harbour State", "description": "The signed charter."}}}})
    reapply_to_world(str(path))
    before = {name: (path / name).read_bytes() for name in (provinces.FILE, provinces.RASTER)}
    lore = json.loads((path / "world_lore.json").read_text())
    lore["realms"][0]["notes"] = "Keep this directly saved world note."
    (path / "world_lore.json").write_text(json.dumps(lore))
    divisions.remove(str(path))
    political_maps.ensure_saved(str(path))
    assert all((path / name).read_bytes() == data for name, data in before.items())
    assert json.loads((path / "world_lore.json").read_text()) == lore
    assert divisions.read(str(path))["depth"] == 3
    assert any(row["parent_name"] == "Harbour State" for row in divisions.named_rows(str(path)))
    assert dynamic_map_spec(str(path), "counties") is not None


def test_saved_depth_and_size_are_reused_without_override_keys(tmp_path):
    from world.lore_override import get_lore_overrides
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {"depth": 3, "size": "more",
                                                "realm_depths": {"realm_0": 2}}})
    reapply_to_world(str(path))
    before = {name: (path / name).read_bytes() for name in
              (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER)}
    (path / "lore_overrides.json").unlink()
    political_maps.ensure_saved(str(path))
    settings = get_lore_overrides(str(path))["provinces"]
    assert settings["depth"] == 3 and settings["size"] == "more"
    assert settings["realm_depths"] == {"realm_0": 2}
    assert divisions.named_rows(str(path))
    assert all((path / name).read_bytes() == data for name, data in before.items())


def test_an_explicit_states_only_world_does_not_gain_counties(tmp_path):
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {"depth": 1}})
    political_maps.ensure_saved(str(path))
    assert dynamic_map_spec(str(path), "states") is not None
    assert dynamic_map_spec(str(path), "counties") is None
    assert not (path / divisions.FILE).exists()


@pytest.mark.parametrize("filename", [provinces.RASTER, divisions.RASTER])
def test_a_missing_ownership_archive_is_repaired(political_world, filename):
    (political_world / filename).unlink()
    political_maps.ensure_saved(str(political_world))
    assert dynamic_map_spec(str(political_world), "states") is not None
    assert dynamic_map_spec(str(political_world), "counties") is not None


def test_simultaneous_first_reads_generate_once(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    path = _saved_world(tmp_path)
    calls = []
    original = divisions.divide

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(divisions, "divide", counted)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(political_maps.ensure_saved, [str(path)] * 4))
    assert len(calls) == 1
    assert dynamic_map_spec(str(path), "counties") is not None


@pytest.mark.parametrize("module,raster", [
    (divisions, {"level2": np.zeros((4, 8), dtype=np.int16)}),
    (provinces, np.zeros((4, 8), dtype=np.int16)),
])
def test_two_writers_of_one_worlds_divisions_both_finish(tmp_path, monkeypatch, module, raster):
    """The first open of a Delta V6 world divides it on the read path while
    the app's other reads (the Divisions panel) or an author's rename divide
    it too. Both used one fixed temporary file, so the slower writer's rename
    found it already moved and the world failed to open with a 500."""
    import threading
    barrier = threading.Barrier(2, timeout=10)
    original = np.savez_compressed

    def both_written(*args, **kwargs):
        original(*args, **kwargs)
        try:
            barrier.wait()  # each archive is on disk before either is renamed
        except threading.BrokenBarrierError:
            pass

    monkeypatch.setattr(np, "savez_compressed", both_written)
    errors = []

    def write():
        try:
            module.write(str(tmp_path), {"schema_version": 1}, raster)
        except Exception as exc:  # the race surfaced as FileNotFoundError
            errors.append(exc)

    threads = [threading.Thread(target=write) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    with np.load(tmp_path / module.RASTER) as saved:
        assert saved.files
    assert not [name for name in os.listdir(tmp_path) if "tmp" in name]


@pytest.mark.parametrize("filename,damaged", [
    ("world_lore.json", b"{broken lore"),
    ("world_summary.json", b"{broken summary"),
    ("world_data.npz", b"PK\x03\x04broken archive"),
])
def test_missing_divisions_never_replace_unreadable_world_data(tmp_path, filename, damaged):
    path = _saved_world(tmp_path)
    (path / filename).write_bytes(damaged)
    political_maps.ensure_saved(str(path))
    assert (path / filename).read_bytes() == damaged
    assert not (path / provinces.FILE).exists() and not (path / divisions.FILE).exists()
    assert dynamic_map_spec(str(path), "counties") is None


@pytest.mark.parametrize("phase", ["preparing", "writing"])
def test_an_active_build_supplies_its_own_divisions(tmp_path, phase):
    path = _saved_world(tmp_path)
    (path / "publication_state.json").write_text(json.dumps({"phase": phase}))
    political_maps.ensure_saved(str(path))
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
