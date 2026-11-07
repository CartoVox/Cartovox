"""Final climate, rainfall routing and authored choices share one terrain."""
from dataclasses import replace
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.climate import Climate
from world.climate_coupling import field_fingerprint, report, saved_check, terrain_change
from world.config import CONFIG
from world.hydrology import Hydrology
from world.override import _simulate_terrain
from world.progress import FULL_PIPELINE, Progress
from world.sphere import Grid


def context(tmp_path, **settings):
    from world.generation_policy import story_config
    cfg = replace(CONFIG, **(dict(seed=60613, width=96, height=48, out_dir=str(tmp_path),
                  moisture_iterations=20, current_iterations=40) | settings))
    tmp_path.mkdir(exist_ok=True)
    ctx = SimpleNamespace(cfg=cfg, grid=Grid(cfg.width, cfg.height, cfg.radius_km),
        seed=cfg.seed, out_dir=str(tmp_path), overrides_data={}, terrain_protection=None,
        previous_summary={}, names_before=None, name_continuity=False,
        step=lambda *_a, **_k: None, prog=Progress(FULL_PIPELINE, None),
        local_paths={}, emit_preview=None, generation=False)
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = ctx.story_cfg.seed
    return ctx


def simulate(ctx, monkeypatch):
    """The terrain stage, with every climate pass it solved."""
    climates = []
    climate_run = Climate.run

    def capture_climate(self, *args, **kwargs):
        result = climate_run(self, *args, **kwargs)
        climates.append(self)
        return result

    monkeypatch.setattr(Climate, "run", capture_climate)
    terrain = _simulate_terrain(ctx)
    monkeypatch.setattr(Climate, "run", climate_run)
    return terrain, climates


def final_reference(ctx, terrain, climates):
    """An independent solve on the final terrain, from the first pass's air
    and soil.

    The final pass starts where the first pass left each season's air, and
    its land returns what the first pass's soil evaporated
    (world/override.py), so the same start reproduces it bit for bit. The
    ground is the final ground before the lake outlets the final climate's
    water cut (world/basin_outlets.py), which ``climate_coupling.json``
    lists; :func:`climate_ground` checks that is all that differs."""
    return Climate(ctx.grid, ctx.cfg, climate_ground(terrain), terrain.land,
                   orbital_state=terrain.clim.orbital_state).run(
                       **first_pass_start(ctx, climates))


def climate_ground(terrain):
    """The final ground with the second outlet pass's channels put back."""
    ground = np.asarray(terrain.clim.elev, dtype=np.float64)
    moved = np.asarray(terrain.elev, dtype=np.float64) != ground
    listed = terrain.published['climate_coupling'].get('outlet_cuts_after_climate')
    assert int(moved.sum()) == (listed["cells"] if listed else 0)
    assert np.all(np.asarray(terrain.elev)[moved] < ground[moved])
    return ground


def first_pass_start(ctx, climates):
    """What a build's final climate pass is handed from its first."""
    if len(climates) < 2:
        return {}
    from world.soil_water import climate_evaporation
    first = climates[0]
    return {"warm_start": first.moisture_states(),
            "land_evaporation": climate_evaporation(ctx.grid, ctx.cfg, first, first.land)}


def as_saved(ctx, climate):
    """The final climate at the archive's precision.

    A build rounds its final climate this way before routing the final water
    (385c9e55), so a local rebuild routing the saved fields again finds the
    same rivers; an independent solve is compared once it is rounded too."""
    from world.stage_checkpoint import round_ground
    round_ground(ctx.grid, climate)
    return climate


@pytest.mark.parametrize("changed", [True, False])
def test_final_climate_and_water_use_finished_ground_without_a_second_erosion(tmp_path, monkeypatch, changed):
    # The unchanged case disables all four terrain-changing stages. Drainage
    # repair can change ground independently of erosion or glaciation, and so
    # can the lake outlets (world/basin_outlets.py): basins with no age cut
    # none. This world's two humid lakes were kept only while every cell
    # within 100 km of a rift counted as graben; since the half-grabens
    # (docs/scientific-evidence/rift-segments-2026-10-23/) they overflow and
    # cut their outlets.
    settings = {} if changed else dict(hydro_micro_depression_depth_m=0., hydro_breach_max_depth_m=0.)
    if not changed:
        monkeypatch.setattr("world.basin_outlets.BASIN_AGE_YR", 0.0)
    ctx = context(tmp_path, erosion_passes=2 if changed else 0, glaciation_enabled=changed, **settings)
    climates, routing = [], []
    climate_run, hydro_run = Climate.run, Hydrology.run

    def capture_climate(self, *args, **kwargs):
        result = climate_run(self, *args, **kwargs)
        climates.append(self)
        return result

    def capture_hydrology(self, *args, **kwargs):
        result = hydro_run(self, *args, **kwargs)
        routing.append((self, kwargs.get("erosion_passes", ctx.cfg.erosion_passes)))
        return result

    monkeypatch.setattr(Climate, "run", capture_climate)
    monkeypatch.setattr(Hydrology, "run", capture_hydrology)
    terrain = _simulate_terrain(ctx)
    assert len(climates) == (2 if changed else 1)
    # After the drainage repair the water is routed once more on the finished
    # coast, where prograding deltas build land (world/delta_building.py).
    assert [passes for _water, passes in routing] == ([2, 0, 0] if changed else [0])
    # The climate's ground is the finished ground, less the lake outlets the
    # final climate's water cut (listed in climate_coupling.json); the final
    # water is routed on the ground with them.
    np.testing.assert_array_equal(climate_ground(terrain), routing[0][0].elev)
    np.testing.assert_array_equal(climate_ground(terrain), terrain.clim.elev)
    np.testing.assert_array_equal(terrain.elev, routing[-1][0].elev)
    np.testing.assert_array_equal(terrain.hyd.precip, terrain.clim.precip_annual)
    np.testing.assert_array_equal(terrain.hyd.temp, terrain.clim.temp_annual)
    assert terrain.hyd.climate is terrain.clim
    # The aquifer survey must use the reconciled reservoir's actual input,
    # rather than a fraction of quickflow + baseflow surface runoff.
    aq = terrain.aquifers
    assert aq['recharge_provenance']['field'] == 'groundwater_recharge_mm_yr'
    for index, body in enumerate(aq['aquifers']):
        mask = aq['aquifer_map'] == index
        expected = np.sum(terrain.hyd.groundwater_recharge_mm_yr[mask] * ctx.grid.cell_area_km2[mask]) / 1e6
        assert body['annual_recharge_km3'] == round(float(expected), 3)
    # The final rainfall solve does no further erosion, but keeps the actual
    # historical erosion basis rather than dropping it with the old object.
    assert getattr(terrain.hyd, 'erosion_flow_model_version', None) == (2 if changed else None)
    assert ('erosion_flow_model_version' in terrain.hyd.export_fields()) == changed
    # An independent solve on the final terrain (less the second outlet
    # pass's channels, :func:`climate_ground`) gives the published
    # temperature and rainfall, without any lapse-only shortcut. It starts
    # from the first pass's air and soil, as the build's final pass does.
    reference = as_saved(ctx, climate_run(Climate(ctx.grid, ctx.cfg, climate_ground(terrain),
                                                  terrain.land,
                                                  orbital_state=terrain.clim.orbital_state),
                                           **first_pass_start(ctx, climates)))
    if changed:
        np.testing.assert_array_equal(reference.temp_annual, terrain.clim.temp_annual)
        np.testing.assert_array_equal(reference.precip_annual, terrain.clim.precip_annual)
    else:
        # Unchanged ground is solved once, on the heights before they were
        # rounded to the archive's precision; rounding is not a change of
        # ground worth a second solve, so the two agree to a float32 step.
        np.testing.assert_allclose(reference.temp_annual, terrain.clim.temp_annual,
                                   rtol=4e-7, atol=1e-6)
        np.testing.assert_allclose(reference.precip_annual, terrain.clim.precip_annual,
                                   rtol=4e-7, atol=1e-4)
    if changed:
        assert all(season["moisture_solve"][0]["warm_start"]
                   for season in terrain.clim.seasons.values())
    evidence = json.loads((tmp_path / "climate_coupling.json").read_text())
    assert evidence == terrain.published["climate_coupling"]
    assert evidence["climate_passes"] == len(climates)
    assert evidence["final_fields"]["elevation"] == field_fingerprint(terrain.elev)


def test_drainage_repair_alone_reconciles_climate_without_erosion(tmp_path, monkeypatch):
    ctx = context(tmp_path, erosion_passes=0, glaciation_enabled=False)
    passes = []
    run = Hydrology.run

    def capture(self, *args, **kwargs):
        passes.append(kwargs.get('erosion_passes', ctx.cfg.erosion_passes))
        return run(self, *args, **kwargs)

    monkeypatch.setattr(Hydrology, 'run', capture)
    terrain, climates = simulate(ctx, monkeypatch)
    evidence = terrain.published['climate_coupling']
    assert evidence['terrain_repair']['changed_cells'] > 0
    assert evidence['climate_passes'] == 2
    assert passes == [0, 0, 0]  # erosion-free, repaired, then the delta coast
    reference = as_saved(ctx, final_reference(ctx, terrain, climates))
    np.testing.assert_array_equal(reference.precip_annual, terrain.hyd.precip)
    np.testing.assert_array_equal(reference.temp_annual, terrain.hyd.temp)
    np.testing.assert_array_equal(climate_ground(terrain), terrain.clim.elev)


def test_author_desert_zone_is_reapplied_once_to_the_final_solve(tmp_path, monkeypatch):
    from world.climate_zones import apply_zones, reference_anchors, rotate_anchors
    zones = [{"climate": "desert", "where": "centre", "size": "large"}]
    (tmp_path / "world_brief.json").write_text(json.dumps({"climate_zones": zones}))
    ctx = context(tmp_path)
    terrain, climates = simulate(ctx, monkeypatch)
    reference = final_reference(ctx, terrain, climates)
    unsteered = reference.precip_annual.copy()
    # Laid where the card laid it: resolved on the reference structure and
    # turned by this world's seam shift, as the build lays it, on the ground
    # the climate was solved on (a late outlet cut in the zone lowers its
    # uplands' aim otherwise).
    anchors = rotate_anchors(reference_anchors(ctx.cfg, zones, seed=ctx.cfg.seed),
                             terrain.seam_shift * 360.0 / ctx.grid.w)
    apply_zones(reference, ctx.grid, terrain.land, zones, cfg=ctx.cfg, seed=ctx.cfg.seed,
                anchors=anchors, elevation=climate_ground(terrain))
    assert np.max(np.abs(unsteered - reference.precip_annual)) > 100
    as_saved(ctx, reference)
    np.testing.assert_array_equal(reference.precip_annual, terrain.clim.precip_annual)
    np.testing.assert_array_equal(reference.temp_annual, terrain.clim.temp_annual)
    np.testing.assert_array_equal(reference.precip_annual, terrain.hyd.precip)


def test_imported_ground_kept_as_supplied_is_not_reshaped_by_reconciliation(tmp_path, monkeypatch):
    from PIL import Image
    from world import terrain_import
    r, c = np.indices((48, 96))
    land = ((r-24)/16)**2 + ((c-48)/30)**2 < 1
    tones = np.where(land, 190 + 50*np.sin(c/6)**2, 35).astype(np.uint8)
    path = tmp_path / "supplied.png"
    Image.fromarray(tones).save(path)
    original_import = terrain_import.import_heightfield
    imported = []

    def capture(*args, **kwargs):
        value = original_import(*args, **kwargs)
        imported.append((value.elevation.copy(), value.land.copy()))
        return value

    monkeypatch.setattr(terrain_import, "import_heightfield", capture)
    ctx = context(tmp_path, terrain_heightmap_path=str(path), terrain_image_mode="heightfield",
                  terrain_sea_level_fraction=.5, terrain_sea_level_auto=False,
                  terrain_ground="as_supplied", erosion_passes=3)
    terrain = _simulate_terrain(ctx)
    np.testing.assert_array_equal(terrain.elev, imported[0][0])
    np.testing.assert_array_equal(terrain.land, imported[0][1])
    np.testing.assert_array_equal(terrain.elev, terrain.clim.elev)


def test_painted_climate_intent_is_applied_to_the_final_imported_terrain(tmp_path, monkeypatch):
    from tests.map_fixtures import _png, biome_map
    from world import import_workshop, map_intent
    prepared = import_workshop.prepare_generation(_png(biome_map()), "biomes.png", kind="colour-map")
    path = tmp_path / "source_heightfield.png"
    path.write_bytes(prepared["data"])
    map_intent.write_sidecar(map_intent.sidecar_path(str(path)), prepared["class_index"])
    ctx = context(tmp_path, terrain_heightmap_path=str(path),
                  terrain_image_mode=prepared["terrain_image_mode"],
                  terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"])
    terrain, climates = simulate(ctx, monkeypatch)
    reference = final_reference(ctx, terrain, climates)
    response = map_intent.apply_configured_climate_intent(reference, terrain.tec, terrain.land, ctx.cfg)
    assert response["applied"]
    as_saved(ctx, reference)
    np.testing.assert_array_equal(reference.precip_annual, terrain.clim.precip_annual)
    np.testing.assert_array_equal(reference.temp_annual, terrain.clim.temp_annual)
    np.testing.assert_array_equal(reference.precip_annual, terrain.hyd.precip)


def test_described_sand_temperature_is_reapplied_without_accumulating_twice(tmp_path, monkeypatch):
    from world import region_briefs, climate_zones, desert_ground
    ctx = context(tmp_path)
    # Cover the globe so this exercises an authored material on actual land,
    # independently of where the seeded continents stand.
    regions = [{"shape": "circle", "lat": 0., "lon": 0., "radius_km": 22000.,
                "text": "a desert of white gypsum sand"}]
    ctx.overrides_data["region_briefs"] = regions
    terrain, climates = simulate(ctx, monkeypatch)
    reference = final_reference(ctx, terrain, climates)
    masks, climates = region_briefs.climate_masks(ctx.grid, regions)
    climate_zones.apply_zones(reference, ctx.grid, terrain.land, [], cfg=ctx.cfg, masks=masks,
                              mask_climates=climates, seed=ctx.seed, elevation=climate_ground(terrain))
    response = desert_ground.apply_air_temperature(reference, ctx.grid, ctx.cfg, terrain.land, regions)
    assert response["applied"]
    as_saved(ctx, reference)
    np.testing.assert_array_equal(reference.temp_annual, terrain.clim.temp_annual)
    np.testing.assert_array_equal(reference.temp_annual, terrain.hyd.temp)


@pytest.mark.parametrize("settings", [
    {"radius_km": 3200., "axial_tilt_deg": 50., "glacial_history_strength": 2.},
    {"atmospheric_greenhouse_c": 20., "erosion_strength": 2., "day_length_hours": 36.},
])
def test_extreme_worlds_have_bounded_reconciliation_and_consistent_water(tmp_path, settings):
    terrain = _simulate_terrain(context(tmp_path, **settings))
    assert terrain.published["climate_coupling"]["climate_passes"] <= 2
    # The climate's ground is the final ground but for the outlets the final
    # climate's water cut, which climate_coupling.json lists (since the
    # half-grabens, the small planet cuts one).
    np.testing.assert_array_equal(climate_ground(terrain), terrain.clim.elev)
    np.testing.assert_array_equal(terrain.clim.precip_annual, terrain.hyd.precip)
    assert np.isfinite(terrain.hyd.discharge_mean_m3s).all()
    assert (terrain.hyd.discharge_mean_m3s >= 0).all()


def test_a_removed_river_is_measured_on_the_channels_the_world_keeps(tmp_path):
    # Delta V7: removing a river with the Select tool failed every rebuild at
    # publication ("hydrology.terrain_repair: assessed_reaches differs from
    # saved river geometry"). The channel heights were measured before the
    # removal retraced the rivers, and the validator measures the saved ones.
    from world.drainage_validation import reach_elevation_report
    first = _simulate_terrain(context(tmp_path / "first"))
    longest = max(first.hyd.river_reaches, key=lambda reach: len(reach["path"]))
    ctx = context(tmp_path / "removed")
    row, col = divmod(int(longest["path"][len(longest["path"]) // 2]), ctx.grid.w)
    ctx.overrides_data = {"feature_removals": [{
        "id": "edit_remove_river", "domain": "hydrology", "feature_type": "river",
        "action": "remove", "enabled": True,
        "lat": 90.0 - (row + 0.5) * 180.0 / ctx.grid.h,
        "lon": (col + 0.5) * 360.0 / ctx.grid.w - 180.0}]}
    terrain = _simulate_terrain(ctx)
    assert terrain.feature_edit_report["hydrology"][0]["status"] == "applied"
    cells = lambda water: {int(cell) for reach in water.river_reaches for cell in reach["path"]}
    assert cells(terrain.hyd) < cells(first.hyd)
    recorded = terrain.published["climate_coupling"]["terrain_repair"]
    for field, value in reach_elevation_report(terrain.elev, terrain.hyd.river_reaches).items():
        assert recorded[field] == value, field


@pytest.fixture
def saved_fields(tmp_path):
    grid = Grid(8, 4, 3200)
    elevation = np.full((4, 8), 200.)
    land = np.ones((4, 8), bool)
    climate = SimpleNamespace(temp_annual=elevation/10, precip_annual=elevation*2)
    change = terrain_change(grid, elevation+100, elevation, land, 6.)
    assert change["land_mean_absolute_m"] == pytest.approx(100)
    assert change["land_mean_absolute_lapse_estimate_c"] == pytest.approx(.6)
    evidence = report(grid, change, elevation, land, climate, recomputed=True)
    (tmp_path / "climate_coupling.json").write_text(json.dumps(evidence))
    fields = {"elevation": elevation, "land": land, "temp_annual": climate.temp_annual,
              "precip_annual": climate.precip_annual, "climate_coupling_schema": np.array(1)}
    assert saved_check(tmp_path, fields).status == "pass"
    return fields


@pytest.mark.parametrize("field", ["elevation", "land", "temp_annual", "precip_annual"])
def test_climate_terrain_evidence_refuses_changed_fields(tmp_path, saved_fields, field):
    saved_fields[field][1, 2] = 0
    result = saved_check(tmp_path, saved_fields)
    assert result.status == "error" and field in result.message


def test_missing_declared_evidence_fails_but_legacy_is_unverified(tmp_path, saved_fields):
    (tmp_path / "climate_coupling.json").unlink()
    assert saved_check(tmp_path, saved_fields).status == "error"
    saved_fields.pop("climate_coupling_schema")
    assert saved_check(tmp_path, saved_fields).status == "warning"


def test_climate_evidence_rejects_a_different_planet_radius(tmp_path, saved_fields):
    path = tmp_path / "world_config.json"
    path.write_text(json.dumps({"radius_km": 3200.}))
    assert saved_check(tmp_path, saved_fields).status == "pass"
    path.write_text(json.dumps({"radius_km": 6371.}))
    result = saved_check(tmp_path, saved_fields)
    assert result.status == "error" and "radius" in result.message


def test_summary_and_companion_must_describe_the_same_climate_solve(tmp_path, saved_fields):
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 3200.}))
    evidence = json.loads((tmp_path / "climate_coupling.json").read_text())
    path = tmp_path / "world_summary.json"
    path.write_text(json.dumps({"climate_coupling": evidence}))
    assert saved_check(tmp_path, saved_fields).status == "pass"
    evidence["climate_passes"] = 1
    path.write_text(json.dumps({"climate_coupling": evidence}))
    result = saved_check(tmp_path, saved_fields)
    assert result.status == "error" and "summary" in result.message
    # An intentionally omitted optional summary is not evidence for this run.
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 3200., "save_json": False}))
    assert saved_check(tmp_path, saved_fields).status == "pass"


@pytest.mark.parametrize("change", [
    {"schema_version": 99}, {"climate_passes": 3},
    {"final_routing_erosion_passes": 1}, {"shape": [8, 4]},
])
def test_incompatible_coupling_report_cannot_certify_fields(tmp_path, saved_fields, change):
    path = tmp_path / "climate_coupling.json"
    evidence = json.loads(path.read_text())
    path.write_text(json.dumps(evidence | change))
    assert saved_check(tmp_path, saved_fields).status == "error"


def test_fingerprint_uses_saved_precision_and_not_array_memory_order():
    array = np.arange(32).reshape(4, 8)/3
    assert field_fingerprint(array) == field_fingerprint(array.astype('>f4'))
    assert field_fingerprint(array) == field_fingerprint(np.asfortranarray(array))
