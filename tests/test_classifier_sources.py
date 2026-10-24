"""The computed views read their fields through a field source.

Each classifier that used to open world_data.npz itself now takes a source.
On a saved world its world_dir reader and its source reader give the same
bytes; on a frame that is not the world's (a continent's LAEA grid) the
source reader runs with no world folder at all.
"""

import numpy as np
import pytest

from tests.test_hazard_maps import _world
from world import biodiversity, hazard_maps, koppen, marine, sea_ice, uv_exposure, vegetation_types
from world.field_source import MemoryFieldSource, WorldFieldSource
from world.frames import GlobalFrame, LAEAFrame


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    root = tmp_path_factory.mktemp("classifier-sources")
    fields = _world(str(root))
    # The vegetation and habitat readers also want biomes and soils.
    with np.load(root / "world_data.npz") as data:
        arrays = dict(data)
    land = arrays["land"]
    arrays["biome_id"] = np.where(land, 5, 0).astype(np.int16)
    arrays["soil_fertility"] = np.where(land, 0.6, 0.0).astype(np.float32)
    arrays["soil_drainage"] = np.where(land, 0.5, 0.0).astype(np.float32)
    np.savez_compressed(root / "world_data.npz", **arrays)
    del fields
    return str(root), arrays


def _memory(root, arrays):
    h, w = arrays["land"].shape
    return MemoryFieldSource(arrays, GlobalFrame(w, h, 6371.0), world_dir=root)


def _same(a, b):
    if isinstance(a, dict):
        assert set(a) == set(b)
        for key in a:
            _same(a[key], b[key])
        return
    if isinstance(a, (list, tuple)):
        assert len(a) == len(b)
        for x, y in zip(a, b):
            _same(x, y)
        return
    if isinstance(a, np.ndarray):
        assert a.dtype == np.asarray(b).dtype and a.tobytes() == np.asarray(b).tobytes()
        return
    if hasattr(a, "__dict__") and not isinstance(a, type):
        _same(vars(a), vars(b))
        return
    assert a == b


@pytest.mark.parametrize("reader,source_reader", [
    (koppen.classify_saved_world, koppen.classify_source),
    (sea_ice.classify_saved_world, sea_ice.classify_source),
    (marine.classify_saved_world, marine.classify_source),
    (marine.productivity_saved_world, marine.productivity_source),
    (vegetation_types.classify_saved_world, vegetation_types.classify_source),
    (uv_exposure.uv_saved_world, uv_exposure.uv_source),
    (biodiversity.biodiversity_saved_world, biodiversity.biodiversity_source),
    (hazard_maps.seismic, hazard_maps.seismic_from),
    (hazard_maps.tsunami, hazard_maps.tsunami_from),
    (hazard_maps.snow, hazard_maps.snow_from),
    (hazard_maps.monsoon, hazard_maps.monsoon_from),
    (hazard_maps.storms, hazard_maps.storms_from),
])
def test_a_saved_world_reads_the_same_through_any_source(saved, reader, source_reader):
    root, arrays = saved
    expected = reader(root)
    _same(source_reader(WorldFieldSource(root)), expected)
    _same(source_reader(_memory(root, arrays)), expected)


def test_geosites_measure_the_same_ground_through_a_source(saved):
    from world import geosites
    root, arrays = saved
    expected = geosites.build(root)
    found = geosites.build_from_source(_memory(root, arrays))
    assert found["sites"] == expected["sites"]
    _same(found["_volcanic_ground"], expected["_volcanic_ground"])


def test_classifiers_run_on_a_continent_frame_without_a_world_folder():
    frame = LAEAFrame(72.0, 179.5, 40.0, 48, 36, 6371.0)
    lat = frame.lat_deg
    land = (np.abs(frame.x_km)[None, :] < 600.0) & (np.abs(frame.y_km)[:, None] < 400.0)
    cold = (-5.0 - 0.3 * (lat - 70.0)).astype(np.float32)
    arrays = {
        "elevation": np.where(land, 300.0, -2500.0).astype(np.float32),
        "land": land,
        "temp_annual": cold,
        "temp_coldest": cold - 15.0,
        "temp_warmest": cold + 12.0,
        "ice_fraction": np.where(~land & (lat > 75.0), 0.8, 0.0).astype(np.float32),
        "precip_annual": np.full(frame.shape, 400.0, dtype=np.float32),
        # The orbit, as a saved world keeps it.
        "orbital_obliquity_deg": np.array(23.4), "orbital_eccentricity": np.array(0.017),
        "orbital_precession_deg": np.array(102.0),
        "annual_mean_stellar_flux_wm2": np.array(340.0),
    }
    source = MemoryFieldSource(arrays, frame)
    classes = sea_ice.classify_source(source)
    assert classes.shape == frame.shape
    assert (classes[~land & (lat > 75.0)] == 3).all()
    assert (classes[land] == 0).all()
    zones = marine.classify_source(source)
    assert zones.shape == frame.shape and (zones[land] == 0).all()
    uv = uv_exposure.uv_source(source)
    assert uv["uv_index_open"].shape == frame.shape
    assert np.isfinite(uv["uv_index_open"]).all()


def test_sources_answer_with_the_worlds_documents(saved):
    root, arrays = saved
    source = _memory(root, arrays)
    # The orbit's season weights come from the source's world config.
    np.testing.assert_array_equal(koppen.season_weights_from(source),
                                  koppen._season_weights(root))
    assert sea_ice.freezing_onset_from(source) == sea_ice._freezing_onset(root)
