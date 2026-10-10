"""Saved ground fields must not become observations of a water surface."""

import hashlib

import numpy as np
import pytest

from world.biomes import BIOME_INDEX
from world.cell_inspector import _coastal_land, inspect_world_cell
from world.sphere import Grid


@pytest.fixture
def saved_surface_world(tmp_path):
    shape = (8, 16)
    land = np.ones(shape, dtype=bool)
    land[:, 0] = False
    lake = np.zeros(shape, dtype=bool)
    lake[4, [1, 7]] = True  # One lake touches an ocean cell at this resolution.
    salt_pan = np.zeros(shape, dtype=bool)
    salt_pan[4, 9] = True
    biome = np.full(shape, BIOME_INDEX["temperate_forest"], dtype=np.int16)
    biome[~land] = BIOME_INDEX["ocean"]
    biome[lake] = BIOME_INDEX["lake"]
    biome[salt_pan] = BIOME_INDEX["salt_pan"]
    fields = {
        "land": land, "lake": lake, "salt_pan": salt_pan, "biome_id": biome,
        "elevation": np.where(land, 204.0, -2400.0),
        "lake_depth_m": np.where(lake, 23.3, 0.0),
        "bedrock_id": np.ones(shape, dtype=np.int16),
        "soil_id": np.ones(shape, dtype=np.int16),
        "soil_depth_m": np.full(shape, 1.71),
        "soil_fertility": np.full(shape, 0.8),
        "soil_rockiness": np.full(shape, 0.39),
        "soil_drainage": np.full(shape, 0.46),
        "soil_organic_carbon": np.full(shape, 0.06),
        "surface_crust_age_myr": np.full(shape, 120.0),
        "igneous_province_intensity": np.full(shape, 0.2),
        "canopy": np.ones(shape),
        "temp_annual": np.full(shape, 22.0),
        "precip_annual": np.full(shape, 1200.0),
        "tidal_range_m": np.full(shape, 4.11),
        "coastal_tidal_range_m": np.full(shape, 4.11),
        "intertidal_fraction": np.full(shape, 0.1),
        "current_u": np.full(shape, 0.3),
        "current_v": np.full(shape, 0.4),
        "sst_anomaly": np.full(shape, 0.7),
    }
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    return tmp_path, fields


def _inspect(root, col):
    return inspect_world_cell(str(root), -11.25, -180 + (col + 0.5) * 22.5)


@pytest.mark.parametrize('col',[6,7,0])
def test_ground_metric_keeps_land_lake_bed_and_ocean_bed_scope(saved_surface_world,col):
    root,fields=saved_surface_world
    assert _inspect(root,col)['surface']['terrain_slope_m_m'] is None
    fields['terrain_slope_m_m']=np.full(fields['land'].shape,.012345)
    np.savez_compressed(root/'world_data.npz',**fields)
    assert _inspect(root,col)['surface']['terrain_slope_m_m'] is None
    fields['terrain_slope_schema']=np.asarray(1,np.int16)
    np.savez_compressed(root/'world_data.npz',**fields)
    assert _inspect(root,col)['surface']['terrain_slope_m_m']==.012345
    fields['terrain_slope_schema']=np.asarray(999,np.int16)
    np.savez_compressed(root/'world_data.npz',**fields)
    assert _inspect(root,col)['surface']['terrain_slope_m_m'] is None


@pytest.mark.parametrize('model_version', [1, 2, 3])
def test_drainage_terrain_inspection_preserves_missing_zero_and_signed_changes(saved_surface_world, model_version):
    root, fields = saved_surface_world
    legacy = _inspect(root, 6)['hydrology']
    assert legacy['terrain_repair_model'] is None
    assert legacy['terrain_repair_m'] is None
    assert legacy['terrain_repair_protected'] is None
    shape = fields['land'].shape
    fields['drainage_terrain_schema'] = np.asarray(model_version, dtype=np.int16)
    fields['drainage_terrain_delta_m'] = np.zeros(shape)
    fields['drainage_terrain_delta_m'][4, 6] = -12.345
    fields['drainage_terrain_protected'] = np.zeros(shape, dtype=bool)
    fields['drainage_terrain_protected'][4, 8] = True
    np.savez_compressed(root/'world_data.npz', **fields)
    lowered = _inspect(root, 6)['hydrology']
    assert lowered['terrain_repair_model'] == model_version
    assert lowered['terrain_repair_m'] == -12.345
    assert lowered['terrain_repair_protected'] is False
    kept = _inspect(root, 8)['hydrology']
    assert kept['terrain_repair_m'] == 0
    assert kept['terrain_repair_protected'] is True


@pytest.mark.parametrize("col,water_body", [(0, "ocean"), (1, "lake"), (7, "lake")])
def test_open_water_keeps_geology_but_not_terrestrial_surface_readings(
        saved_surface_world, col, water_body):
    root, _ = saved_surface_world
    archive = root / "world_data.npz"
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    cell = _inspect(root, col)
    assert cell["surface"]["kind"] == "water"
    assert cell["surface"]["water_body"] == water_body
    assert cell["ecology"]["canopy_fraction"] is None
    assert cell["climate"]["koppen"] is None
    assert cell["climate"]["temperature_annual_c"] == 22.0
    assert cell["climate"]["precipitation_annual_mm"] == 1200.0
    geology = cell["surface_geology"]
    for field in ("soil_id", "soil", "soil_depth_m", "fertility", "rockiness",
                  "drainage", "organic_carbon"):
        assert geology[field] is None, field
    assert geology["bedrock"]
    assert geology["surface_crust_age_myr"] == 120.0
    assert geology["flood_basalt_intensity"] == 0.2
    target = next(t for t in cell["why_here"]["targets"] if t["id"] == "biome")
    evidence = {e["label"]: e for e in target["evidence"]}
    assert "Canopy cover" not in evidence
    assert "Köppen climate" not in evidence
    if water_body == "lake":
        assert cell["surface"]["elevation_m"] == 204.0
        assert cell["hydrology"]["lake_depth_m"] == 23.3
        assert "Lake-bed elevation" in evidence
        assert "not its water-surface level" in evidence["Lake-bed elevation"]["note"]
        assert cell["climate"]["current_speed"] is None
        assert cell["climate"]["current_units"] is None
        assert cell["climate"]["sst_anomaly_c"] is None
    else:
        assert "Seafloor elevation" in evidence
        assert cell["climate"]["current_speed"] == 0.5
        assert cell["climate"]["current_units"] == "relative vector"
        assert "not calibrated" in cell["climate"]["current_basis"]
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("col,scope", [
    (0, "ocean"), (1, "lake_unresolved"), (7, "lake_unresolved"),
    (9, "inland"), (10, "inland"), (15, "coastal"),
])
def test_tides_only_apply_to_ocean_and_shoreline(saved_surface_world, col, scope):
    root, _ = saved_surface_world
    hydro = _inspect(root, col)["hydrology"]
    assert hydro["tidal_scope"] == scope
    expected = 4.11 if scope in ("ocean", "coastal") else None
    assert hydro["tidal_range_m"] == expected
    assert hydro["coastal_tidal_range_m"] == expected
    assert hydro["intertidal_fraction"] == (0.1 if expected is not None else None)


@pytest.mark.parametrize("col", [9, 10, 15])
def test_salt_pan_inland_and_coastal_land_retain_soil_and_canopy(saved_surface_world, col):
    root, _ = saved_surface_world
    cell = _inspect(root, col)
    assert cell["surface"]["kind"] == "land"
    assert cell["surface"]["water_body"] is None
    assert cell["ecology"]["canopy_fraction"] == 1.0
    assert cell["surface_geology"]["soil_depth_m"] == 1.71
    assert cell["surface_geology"]["rockiness"] == 0.39
    assert cell["surface_geology"]["soil"]
    assert cell["hydrology"]["salt_pan"] == (col == 9)


@pytest.mark.parametrize("value", [None, 0.0])
def test_missing_tide_is_distinct_from_a_recorded_zero(saved_surface_world, value):
    root, fields = saved_surface_world
    for field in ("tidal_range_m", "coastal_tidal_range_m", "intertidal_fraction"):
        if value is None:
            fields.pop(field)
        else:
            fields[field][:] = value
    np.savez_compressed(root / "world_data.npz", **fields)
    for col in (0, 15):
        assert _inspect(root, col)["hydrology"]["tidal_range_m"] == value


def test_missing_land_mask_does_not_claim_a_local_tide(saved_surface_world):
    root, fields = saved_surface_world
    fields.pop("land")
    np.savez_compressed(root / "world_data.npz", **fields)
    hydro = _inspect(root, 0)["hydrology"]
    assert hydro["tidal_scope"] == "unavailable"
    assert hydro["tidal_range_m"] is None


def test_point_shoreline_matches_tides_grid_including_seam_and_poles():
    grid = Grid(16, 8, 6371)
    # Isolated ocean cells exercise diagonals, seam wrap and both polar flips.
    for ocean_cell in ((4, 0), (0, 8), (7, 8)):
        land = np.ones((grid.h, grid.w), dtype=bool)
        land[ocean_cell] = False
        coast = land & ~grid.neighbors8(land).all(axis=0)
        for row, col in np.argwhere(land):
            assert _coastal_land(land, row, col) == bool(coast[row, col])


def test_missing_currents_are_unknown_while_zero_is_a_calm_relative_vector(saved_surface_world):
    root, fields = saved_surface_world
    for key in ('current_u', 'current_v'):
        fields[key][:] = 0.
    np.savez_compressed(root / 'world_data.npz', **fields)
    calm = _inspect(root, 0)['climate']
    assert calm['current_speed'] == 0.
    assert calm['current_units'] == 'relative vector'
    fields.pop('current_v')
    np.savez_compressed(root / 'world_data.npz', **fields)
    missing = _inspect(root, 0)['climate']
    assert missing['current_speed'] is None and missing['current_units'] is None


@pytest.mark.parametrize("regime,name", [(3, "Salt lake"), (2, "Freshwater lake"), (1, "Freshwater lake"),
                                         (4, "Freshwater lake"), (0, "Lake")])
def test_a_closed_saline_lake_is_not_read_out_as_freshwater(saved_surface_world, regime, name):
    root, fields = saved_surface_world
    fields = {**fields, "lake_regime_id": np.where(fields["lake"], regime, 0).astype(np.int8)}
    np.savez_compressed(root / "world_data.npz", **fields)
    cell = _inspect(root, 7)
    assert cell["hydrology"]["lake_regime_id"] == (regime or None)
    assert cell["ecology"]["biome"] == name
    assert cell["ecology"]["biome_id"] == BIOME_INDEX["lake"]
    # The gazetteer's sensory prompts describe the water the cell reports.
    from world.gazetteer import BIOME_SENSES
    assert name in BIOME_SENSES
