"""Physical readings, availability and native-grid redraw invariants."""

from world import geosite_coastal, geosite_ground
import io
import json

import numpy as np
import pytest
from PIL import Image

from world import environment_maps as em, species_ranges, geosites, markets
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.dynamic_map_fields import _resampled_fields
from world.map_catalog import build_map_catalog, map_contract_report
from world.tectonics import RIDGE, RIFT, SUBDUCT


@pytest.fixture
def world(tmp_path):
    rows, cols = np.indices((24, 48))
    land = cols >= 24
    elevation = np.where(land, 500. + 100 * rows, -3000. - 25 * rows)
    fields = {
        "elevation": elevation, "land": land,
        "continental_crust": cols >= 22,
        "geologic_crust_age_myr": np.broadcast_to(cols * 4., land.shape),
        "temp_annual": 30. - np.abs(90 - (rows + .5) * 180 / 24) * .7,
        "temp_warmest": np.full(land.shape, 28.), "temp_coldest": np.full(land.shape, 5.),
        "precip_annual": np.full(land.shape, 1200.), "canopy": np.full(land.shape, .4),
        "soil_fertility": np.full(land.shape, .6), "soil_drainage": np.full(land.shape, .6),
        "biome_id": np.where(land, 12, 0), "ice_fraction": np.zeros(land.shape),
        "is_river": np.zeros(land.shape, bool), "lake": np.zeros(land.shape, bool),
        "drainage_km2": np.ones(land.shape), "salt_pan": np.zeros(land.shape, bool),
        "aridity": np.full(land.shape, .5), "depth_to_water_m": np.full(land.shape, 50.),
        "boundary_type": np.where(cols == 5, RIDGE, np.where(cols == 27, RIFT, 0)),
        "boundary_intensity": np.ones(land.shape), "resource_geothermal": np.zeros(land.shape),
        "wind_u": np.ones(land.shape), "wind_v": np.zeros(land.shape),
        "drainage_basin_id": np.where(land, np.where(cols > 35, 2, 1), 0),
        "evaporation_annual_mm": np.full(land.shape, 1300.),
        "ocean_evaporation_mm": np.where(land, 0., 1300.),
        "land_evapotranspiration_mm": np.where(land, 700., 0.),
        "realm": np.where(land, np.where(cols > 35, 1, 0), -1),
        "bio_realm": np.where(land, np.where(rows > 12, 1, 0), -1).astype(np.int16),
        # A linear dune field running north-south, then a star dune field.
        "dune_type_id": np.where(land & (rows > 8) & (rows < 16), np.where(cols < 36, 3, 4), 0).astype(np.int8),
        "dune_drift_deg": np.where(land & (rows > 8) & (rows < 16), 180., -1.).astype(np.float32),
    }
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    (tmp_path / "biogeographic_realms.json").write_text(json.dumps({"realms": [
        {"id": 0, "name": "Northern realm"}, {"id": 1, "name": "Southern realm"}]}))
    (tmp_path / "world_config.json").write_text(json.dumps({"width": 48, "height": 24, "radius_km": 6100, "seed": 42}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"mantle_plumes": [{"lat": 0, "lon": 179}],
        "cradles": [{"lat": 0, "lon": 20, "row": 12, "col": 26}],
        "towns": [{"lat": 20, "lon": 80, "row": 9, "col": 34}],
        "names": {"cities": {"C1": "Origin", "t1": "Destination"}, "realms": {"C1": "First realm", "C2": "Second realm"}}}))
    (tmp_path / "hydrology_graph.json").write_text(json.dumps({"drainage_basins": [
        {"id": 1, "terminal_kind": "ocean"}, {"id": 2, "terminal_kind": "closed_lake"}]}))
    return tmp_path, fields


@pytest.mark.parametrize("view", list(em.BY_ID))
def test_views_render_every_component_at_two_densities_without_changing_world(world, view):
    directory, fields = world
    before = (directory / "world_data.npz").read_bytes()
    spec = dynamic_map_spec(str(directory), view)
    assert spec
    variants = spec.get("variants") or [{"key": None}]
    for variant in variants:
        for scale in (1, 2):
            png = render_dynamic_map(str(directory), view, variant=variant["key"], scale=scale)
            with Image.open(io.BytesIO(png)) as image:
                assert image.size == (48 * scale, 24 * scale)
    assert (directory / "world_data.npz").read_bytes() == before


def test_ocean_only_age_uses_saved_age_excludes_submerged_continents(world):
    directory, f = world
    age = em.calculate("ocean_crust_age", f)["ocean_age_myr"]
    assert np.isnan(age[:, 22:]).all()
    np.testing.assert_equal(age[:, :22], f["geologic_crust_age_myr"][:, :22])
    depth = em.calculate("bathymetry", f)["ocean_depth_m"]
    assert np.isnan(depth[f["land"]]).all()
    np.testing.assert_equal(depth[~f["land"]], -f["elevation"][~f["land"]])
    png = render_dynamic_map(str(directory), "bathymetry")
    pixels = np.asarray(Image.open(io.BytesIO(png)))
    assert np.unique(pixels[3:21, 28:45].reshape(-1, 3), axis=0).shape[0] == 1


def test_closed_catchment_uses_saved_terminus_and_leaves_unknown(world):
    directory, f = world
    f["drainage_basin_id"][5, 40] = 99
    result = em.calculate("endorheic_basins", f, str(directory))["endorheic_basins_class"]
    assert result[8, 25] == 1 and result[8, 40] == 2 and result[5, 40] == 3
    assert not result[~f["land"]].any()


def test_longitude_wraps_without_joining_opposite_poles():
    elevation = np.zeros((8, 16))
    elevation[0, 0] = 1000
    relief, slope = em.relief_and_slope(elevation, 6100)
    assert relief[0, -1] == 1000
    assert not relief[-1].any() and not slope[-1].any()


def test_classification_is_independent_of_drawing_density(world):
    directory, f = world
    native = em.calculate("seafloor", f, str(directory), radius_km=6100)["seafloor_class"]
    with np.load(directory / "world_data.npz") as data:
        larger = _resampled_fields(data, "seafloor", 2, str(directory))["seafloor_class"]
    np.testing.assert_equal(larger, np.repeat(np.repeat(native, 2, axis=0), 2, axis=1))


def test_mantle_indicator_keeps_upwelling_and_subduction_separate(world):
    directory, f = world
    f["boundary_type"][10, 20] = SUBDUCT
    values = em.calculate("mantle_activity", f, str(directory), radius_km=6100)
    assert values["mantle_seam_indicator"][10, 5] > 0
    assert values["mantle_seam_indicator"][10, 20] < 0
    heat = values["mantle_heat_indicator"]
    assert heat[11, 0] > heat[11, 24] and heat[11, -1] > heat[11, 24], "the saved plume spans the longitude seam"


def test_orbital_sunlight_integrates_energy_and_scales_with_star(world):
    from world.orbit import fixed_orbital_state, annual_mean_stellar_flux, author_irradiance_wm2
    from world.config import PlanetConfig
    directory, f = world
    flux = em.calculate("annual_insolation", f, str(directory))["annual_insolation_wm2"]
    weights = np.cos(np.deg2rad(90 - (np.arange(24) + .5) * 180 / 24))
    # Shown on Earth's scale: the default star is Earth's 1361 W/m2.
    expected = author_irradiance_wm2(annual_mean_stellar_flux(fixed_orbital_state(PlanetConfig())) / 4)
    assert float(expected) == pytest.approx(1361.0 / 4)
    assert np.average(flux[:, 0], weights=weights) == pytest.approx(expected, rel=.003)
    config = json.loads((directory / "world_config.json").read_text())
    config["star_luminosity_solar"] = 2
    (directory / "world_config.json").write_text(json.dumps(config))
    np.testing.assert_allclose(em.calculate("annual_insolation", f, str(directory))["annual_insolation_wm2"], flux * 2)


def test_catalog_and_legacy_world_report_missing_evidence(world):
    directory, fields = world
    catalog = build_map_catalog("test", str(directory))
    views = {row["id"]: row for row in catalog["views"]}
    for key in em.BY_ID:
        assert views[key]["available"], key
        assert views[key]["contract"]["evidence"]["known_limitations"]
    report = map_contract_report([views[key] for key in em.BY_ID])
    assert all(report["summary"][key] == 0 for key in report["findings"])
    np.savez_compressed(directory / "world_data.npz", elevation=fields["elevation"], land=fields["land"])
    assert dynamic_map_spec(str(directory), "ocean_crust_age") is None
    assert dynamic_map_spec(str(directory), "endorheic_basins") is None
    assert dynamic_map_spec(str(directory), "bathymetry")


def test_environment_required_and_optional_sources_have_units():
    from world.map_catalog import _field_unit
    for view in em.SCALED_VIEWS.values():
        for field in (*view["required_fields"], *view.get("optional_fields", ())):
            assert _field_unit(field), field


def test_catalog_accepts_saved_channel_receivers_in_metallurgy_sources(world):
    directory, fields = world
    fields["channel_receiver"] = np.full(fields["land"].shape, -1, np.int32)
    np.savez_compressed(directory / "world_data.npz", **fields)
    before = (directory / "world_data.npz").read_bytes()
    catalog = build_map_catalog("test", str(directory))
    views = {row["id"]: row for row in catalog["views"]}
    for view_id in ("bronze_age", "iron_age"):
        assert views[view_id]["available"]
        sources = {row["id"]: row["unit"] for row in views[view_id]["contract"]["source"]["fields"]}
        assert sources["channel_receiver"] == "flattened cell index (-1 = no receiver)"
    assert (directory / "world_data.npz").read_bytes() == before


def test_insolation_reads_actual_saved_era_orbit_and_publishes_its_sources(world):
    directory, f = world
    configured = em.calculate("annual_insolation", f, str(directory))["annual_insolation_wm2"]
    f.update(orbital_distance_au=np.array([2.]), orbital_obliquity_deg=np.array([0.]),
             orbital_eccentricity=np.array([0.]), orbital_precession_deg=np.array([0.]))
    actual = em.calculate("annual_insolation", f, str(directory))["annual_insolation_wm2"]
    assert actual.max() < configured.max() / 2
    np.savez_compressed(directory / "world_data.npz", **f)
    with np.load(directory / "world_data.npz") as data:
        drawn = _resampled_fields(data, "annual_insolation", 1, str(directory), "flux")
    np.testing.assert_allclose(drawn["annual_insolation_wm2"], actual)
    catalog = build_map_catalog("test", str(directory))
    view = next(row for row in catalog["views"] if row["id"] == "annual_insolation")
    sources = {row["id"] for row in view["contract"]["source"]["fields"]}
    assert set(em.ORBIT_FIELDS) <= sources


def test_upscaled_ocean_age_does_not_blend_continental_nodata_as_young_crust(world):
    directory, f = world
    f["geologic_crust_age_myr"] = np.full(f["land"].shape, 60.)
    np.savez_compressed(directory / "world_data.npz", **f)
    with np.load(directory / "world_data.npz") as data:
        age = _resampled_fields(data, "ocean_crust_age", 2, str(directory), "age")["ocean_age_myr"]
    np.testing.assert_allclose(age[np.isfinite(age)], 60, atol=1e-3)


def test_landmarks_need_water_evidence_and_preserve_older_sites(world):
    directory, f = world
    f["elevation"][12, 30] = 3200
    f["is_river"][10, 32] = f["is_river"][9, 32] = True
    f["channel_receiver"] = np.full(f["land"].shape, -1, dtype=int)
    f["channel_receiver"][10, 32] = 9 * 48 + 32
    f["discharge_mean_m3s"] = np.where(f["is_river"], 10., 0.)
    f["depth_to_water_m"][8, 40] = 3
    f["aridity"][8, 40] = .4
    g = geosite_ground._Ground(f, radius_km=30)
    rows = geosite_coastal.landmarks(g, f, 42)
    assert {row["kind"] for row in rows} == {"peak", "waterfall", "oasis"}
    assert geosite_coastal.landmarks(g, f, 42) == rows
    without = {key: value for key, value in f.items() if key not in {"channel_receiver", "depth_to_water_m"}}
    assert {row["kind"] for row in geosite_coastal.landmarks(g, without, 42)} == {"peak"}


def test_adding_landmarks_does_not_move_previous_geosite_families(world, monkeypatch):
    directory, f = world
    actual, _ = geosites.place(f, seed=42)
    monkeypatch.setattr(geosites, "landmarks", lambda *args: [])
    previous, _ = geosites.place(f, seed=42)
    assert [row for row in actual if row["family"] != "landmark"] == previous


def test_manufacturing_requires_feedstocks_and_fuel():
    empty = {}
    markets.manufacture(empty)
    assert not empty
    unfired = {"iron": 2, "limestone": 1}
    markets.manufacture(unfired)
    assert "steel" not in unfired and "lime" not in unfired
    supplied = {"iron": 2, "coal": 1, "limestone": 1, "marble": 1, "garnet": 1, "timber": 2}
    markets.manufacture(supplied)
    assert {"steel", "lime", "dressed_marble", "abrasives", "paper", "cellulose", "lumber"} <= supplied.keys()


def test_added_species_stay_on_their_side_of_the_coast(world):
    directory, f = world
    habitat = species_ranges.Habitat(f)
    from world.species_catalog import ADDITIONAL_SPECIES
    for row in ADDITIONAL_SPECIES:
        fit = habitat.suitability(row)
        assert fit.shape == f["land"].shape
        assert np.isfinite(fit).all() and fit.min() >= 0 and fit.max() <= 1
        wrong = f["land"] if species_ranges.is_sea_species(row) else ~f["land"]
        assert not fit[wrong].any(), row["id"]


@pytest.mark.parametrize("crust", [False, True])
def test_shallow_seafloor_is_a_shelf_regardless_of_crust(world, crust):
    directory, f = world
    f["continental_crust"][:] = crust
    f["elevation"][:] = -100
    f["land"][:] = False
    f["boundary_type"][:] = 0
    assert (em.calculate("seafloor", f, str(directory))["seafloor_class"] == 1).all()


def test_dune_and_oasis_candidates_exclude_steppe(world):
    directory, f = world
    f["elevation"][:] = 100
    f["land"][:] = True
    f["boundary_type"][:] = 0
    f["aridity"][:] = .5
    f["aridity"][:, :12] = .49
    f["depth_to_water_m"][:] = 3
    dunes = em.calculate("dryland_landforms", f, str(directory))["dryland_landforms_class"]
    assert (dunes[:, :12] == 1).all()
    assert not dunes[:, 12:].any()
    oases = geosite_coastal.landmarks(geosite_ground._Ground(f), f, 42)
    assert oases and all(row["kind"] == "oasis" and row["col"] < 12 for row in oases)


def test_oasis_landmarks_are_the_oases_towns_use(world):
    from world.decision_maps import groundwater_sources
    directory, f = world
    f["aridity"][:] = .3
    f["depth_to_water_m"][:] = 30
    f["depth_to_water_m"][8, 40] = 3
    f["depth_to_water_m"][14, 30] = 4
    f["aquifer_thickness_m"] = np.full(f["land"].shape, 100.)
    f["aquifer_thickness_m"][8, 40] = 400.
    g = geosite_ground._Ground(f, radius_km=6100)
    oases = [row for row in geosite_coastal.landmarks(g, f, 42) if row["kind"] == "oasis"]
    # Shallow water over thin rock is not one; the one over a yielding well is.
    assert [(row["row"], row["col"]) for row in oases] == [(8, 40)]
    assert groundwater_sources(f)[8, 40] and not groundwater_sources(f)[14, 30]


def test_waterfall_gradient_uses_receiver_distance(world):
    directory, f = world
    f["elevation"][:] = 1000
    f["is_river"][12, 30] = f["is_river"][13, 30] = True
    f["elevation"][13, 30] = 900
    f["channel_receiver"] = np.full(f["land"].shape, -1, dtype=int)
    f["channel_receiver"][12, 30] = 13 * 48 + 30
    f["discharge_mean_m3s"] = np.where(f["is_river"], 10., 0.)
    assert not geosite_coastal.landmarks(geosite_ground._Ground(f), f, 42)
    rows = geosite_coastal.landmarks(geosite_ground._Ground(f, radius_km=30), f, 42)
    falls = [row for row in rows if row["kind"] == "waterfall"]
    assert len(falls) == 1 and falls[0]["reach_gradient"] > .01


def test_high_tilt_insolation_uses_exact_declination(world):
    from world.orbit import (fixed_orbital_state, daily_mean_insolation, orbital_time_weights,
                             stellar_flux_wm2, author_irradiance_wm2)
    from world.config import PlanetConfig
    directory, f = world
    f["orbital_obliquity_deg"] = np.array([60.])
    state = fixed_orbital_state(PlanetConfig(), {"obliquity_deg": 60.})
    phases = np.arange(360) / 360
    lat = np.deg2rad(90 - (np.arange(24) + .5) * 180 / 24)
    expected = sum(weight * daily_mean_insolation(lat,
        np.arcsin(-np.sin(np.deg2rad(60)) * np.cos(2 * np.pi * phase)),
        float(stellar_flux_wm2(state, phase)))
        for phase, weight in zip(phases, orbital_time_weights(state, phases)))
    expected = author_irradiance_wm2(expected)
    actual = em.calculate("annual_insolation", f, str(directory))["annual_insolation_wm2"]
    np.testing.assert_allclose(actual[:, 0], expected, rtol=1e-12)


def test_fixed_insolation_uses_saved_stationary_point_and_survives_render_resampling(world):
    directory, fields = world
    fields.update(illumination_fixed=np.array([1],dtype=np.uint8),
                  substellar_lat_deg=np.array([0.]), substellar_lon_deg=np.array([90.]))
    actual=em.calculate('annual_insolation',fields,str(directory))['annual_insolation_wm2']
    cols=actual.shape[1]; assert actual[:,cols//2:].max()>1000
    assert np.max(actual[:,:cols//2])<1e-10
    np.savez_compressed(directory/'world_data.npz',**fields)
    with np.load(directory/'world_data.npz') as data:
        rendered=_resampled_fields(data,'annual_insolation',1,str(directory),'flux')
    np.testing.assert_allclose(rendered['annual_insolation_wm2'],actual)


def test_clean_waterways_preserve_exact_gray_and_lake_priority(world):
    directory, fields=world
    fields['is_river']=np.zeros_like(fields['land']);fields['lake']=np.zeros_like(fields['land'])
    fields['is_river'][10,30:40]=True;fields['lake'][10,35]=True
    result=em.calculate('waterways',fields)['waterways_class']
    assert result[10,35]==3 and result[10,34]==2
    assert np.all(result[~fields['land']]==4)
    np.savez_compressed(directory/'world_data.npz',**fields)
    pixels=np.asarray(Image.open(io.BytesIO(render_dynamic_map(str(directory),'waterways'))))
    np.testing.assert_equal(pixels[12,26,:3],[229,231,232])


def test_population_view_uses_saved_places_and_no_opposite_pole_wrap(world):
    directory, fields=world
    (directory/'world_summary.json').write_text(json.dumps({'towns':[{'id':'north','lat':85,'lon':179}]}))
    result=em.calculate('settlement_distribution',fields,str(directory))['settlement_concentration']
    assert np.nanmax(result[:4])>0
    assert np.nanmax(result[-4:])==0
    assert np.nanmax(result)==1
