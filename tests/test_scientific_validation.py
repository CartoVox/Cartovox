from pathlib import Path

import numpy as np
import pytest

from world.reference_worlds import BUILDERS, catalog
from world.scientific_validation import (
    array_contract, budget_closure, downstream_graph, downhill_flow,
    route_connectivity, seasonal_temperature_order, simulation_state_digest,
    validate_saved_archive,
)


def _valid_legacy_fields(shape=(4, 8)):
    return dict(elevation=np.zeros(shape), land=np.ones(shape, dtype=bool),
                temp_annual=np.full(shape, 12.0), temp_warmest=np.full(shape, 20.0),
                temp_coldest=np.full(shape, 4.0), precip_annual=np.full(shape, 800.0),
                biome_id=np.full(shape, 12, dtype=np.int16))


@pytest.mark.parametrize(("name", "value"), [
    ("biome_id", np.array([np.nan])),
    ("biome_id", np.full((4, 8), 999, dtype=np.int16)),
    ("biome_id", np.full((4, 8), 12.0)),
    ("land", np.full((4, 8), 2.5)),
    ("land", np.ones((4, 8), dtype=np.uint8)),
    ("elevation", np.array(100.0)),
    ("elevation", np.zeros((4, 8), dtype=complex)),
    ("elevation", np.empty((0, 8))),
    ("resource_copper", np.full((4, 8), np.inf)),
    ("resource_copper", np.full((4, 8), 1.5)),
    ("flow_receiver_a", np.full((4, 8), 1.5)),
    ("season_spring_temperature", np.ones((4, 8))),
])
def test_corrupt_saved_fields_are_rejected_without_crashing_world_checks(tmp_path, name, value):
    from world.scientific_validation import validate_saved_world
    fields = _valid_legacy_fields()
    fields[name] = value
    np.savez(tmp_path / "world_data.npz", **fields)
    for report in (validate_saved_archive(tmp_path / "world_data.npz"),
                   validate_saved_world(tmp_path)):
        assert not report["passed"], report
        assert report["counts"]["error"] >= 1


@pytest.mark.parametrize("shape", [(4, 8), (5, 9), (3, 7)])
def test_seasonal_frames_use_their_actual_compressed_storage_contract(tmp_path, shape):
    from types import SimpleNamespace
    from world.climate import seasonal_frames
    fields = _valid_legacy_fields(shape)
    fields.update(seasonal_frames(SimpleNamespace(seasons={
        "spring": {"temperature": fields["temp_annual"]}})))
    np.savez(tmp_path / "world_data.npz", **fields)
    assert validate_saved_archive(tmp_path / "world_data.npz")["passed"]


def test_versioned_archive_cannot_masquerade_as_a_minimal_legacy_save(tmp_path):
    fields = _valid_legacy_fields()
    fields["archive_schema_version"] = np.array(1, dtype=np.int16)
    path = tmp_path / "world_data.npz"
    np.savez(path, **fields)
    report = validate_saved_archive(path)
    missing = next(row for row in report["checks"] if row["id"] == "archive.required_fields")
    assert not report["passed"]
    assert "flow_receiver_a" in missing["evidence"]["missing"]
    assert "precip_ocean_source_mm" in missing["evidence"]["missing"]
    assert "season_autumn_temperature" in missing["evidence"]["missing"]


@pytest.mark.parametrize("version", [np.array([1]), np.array(1.0), np.array(999)])
def test_archive_version_itself_is_typed_and_supported(tmp_path, version):
    fields = _valid_legacy_fields()
    fields["archive_schema_version"] = version
    np.savez(tmp_path / "world_data.npz", **fields)
    assert not validate_saved_archive(tmp_path / "world_data.npz")["passed"]


def test_a_legacy_group_marker_requires_the_evidence_it_claims(tmp_path):
    fields = _valid_legacy_fields()
    fields["moisture_provenance_schema"] = np.array([2], dtype=np.int16)
    np.savez(tmp_path / "world_data.npz", **fields)
    report = validate_saved_archive(tmp_path / "world_data.npz")
    assert not report["passed"]
    assert report["checks"][0]["evidence"]["missing"]


def test_rejected_generation_preserves_the_exact_previous_archive(tmp_path):
    from world.manifest import atomic_savez_compressed
    target = tmp_path / "world_data.npz"
    atomic_savez_compressed(str(target), **_valid_legacy_fields())
    before = target.read_bytes()
    candidate = _valid_legacy_fields()
    candidate["archive_schema_version"] = np.array(1, dtype=np.int16)
    with pytest.raises(ValueError, match="World archive validation failed"):
        atomic_savez_compressed(str(target), **candidate)
    assert target.read_bytes() == before
    assert not list(tmp_path.glob(".tmp-*.npz"))


def test_unreadable_archive_and_object_payload_are_failures(tmp_path):
    path = tmp_path / "world_data.npz"
    path.write_bytes(b"not an archive")
    assert not validate_saved_archive(path)["passed"]
    fields = _valid_legacy_fields()
    fields["unexpected_object"] = np.array({"payload": "never unpickle"}, dtype=object)
    np.savez(path, **fields)
    assert not validate_saved_archive(path)["passed"]


def test_invalid_sidecar_is_an_actionable_error(tmp_path):
    from world.scientific_validation import validate_saved_world
    np.savez(tmp_path / "world_data.npz", **_valid_legacy_fields())
    (tmp_path / "moisture_provenance.json").write_text("{broken")
    report = validate_saved_world(tmp_path)
    assert not report["passed"]
    assert any(row["id"] == "companion.moisture_provenance" and row["status"] == "error"
               for row in report["checks"])


def test_saved_world_connectivity_uses_compact_routes_without_optional_atlas(tmp_path):
    from types import SimpleNamespace
    from world.scientific_validation import validate_saved_world
    from world.transport_facts import write_transport_source
    from world.sphere import Grid
    np.savez(tmp_path / "world_data.npz", **_valid_legacy_fields())
    write_transport_source(tmp_path, SimpleNamespace(
        railways=[[[1, 1], [1, 6]]], railway_ends=[['C1', 't1']]), Grid(8, 4, 3200),
        {'cities': {'C1': 'Ash', 't1': 'Cedar'}})
    result = next(row for row in validate_saved_world(tmp_path)['checks']
                  if row['id'] == 'routes.connectivity')
    assert result['status'] == 'pass'
    assert result['evidence']['node_count'] == 2
    import json
    path = tmp_path / 'transport_source.json'
    mismatched = json.loads(path.read_text())
    mismatched['grid']['height'] = 8
    path.write_text(json.dumps(mismatched))
    assert not validate_saved_world(tmp_path)['passed']
    # A corrupt authoritative source must not silently fall back to an old atlas.
    (tmp_path / 'transport_source.json').write_text('{broken')
    (tmp_path / 'atlas_source.json').write_text('{}')
    report = validate_saved_world(tmp_path)
    assert not report['passed']
    assert any(row['id'] == 'companion.transport_source' and row['status'] == 'error'
               for row in report['checks'])


def test_ratio_and_intensity_units_match_the_saved_equations(tmp_path):
    from world.scientific_export import build_data_dictionary
    fields = _valid_legacy_fields()
    # These exceed one by design: a percentile-normalised intensity and melt
    # input compared with runoff after losses. Neither is a fractional share.
    fields.update(boundary_intensity=np.full((4, 8), 1.3),
                  snowmelt_fraction=np.full((4, 8), 1.2))
    np.savez(tmp_path / "world_data.npz", **fields)
    assert validate_saved_archive(tmp_path / "world_data.npz")["passed"]
    dictionary = build_data_dictionary(fields, radius_km=3200)
    assert dictionary["schema_version"] == 11
    assert "1.4" in dictionary["fields"]["boundary_intensity"]["units"]
    assert "may exceed 1" in dictionary["fields"]["snowmelt_fraction"]["units"]
    assert "not a fraction of runoff" in dictionary["fields"]["snowmelt_fraction"]["note"]


def test_unusual_fantasy_values_are_reviewed_without_being_called_corrupt(tmp_path):
    fields = _valid_legacy_fields()
    fields.update(elevation=np.full((4, 8), 50000.0),
                  temp_annual=np.full((4, 8), 130.0),
                  temp_warmest=np.full((4, 8), 150.0),
                  temp_coldest=np.full((4, 8), 110.0),
                  precip_annual=np.full((4, 8), 50000.0))
    np.savez(tmp_path / "world_data.npz", **fields)
    report = validate_saved_archive(tmp_path / "world_data.npz")
    assert report["passed"]
    assert report["counts"]["warning"] == 5
    assert not report["counts"]["error"]


def test_invalid_scalar_metadata_reports_its_location_and_angle_rounding_is_allowed(tmp_path):
    fields = _valid_legacy_fields()
    fields["lithology_model_version"] = np.array(0, dtype=np.int16)
    np.savez(tmp_path / "world_data.npz", **fields)
    report = validate_saved_archive(tmp_path / "world_data.npz")
    failed = next(row for row in report["checks"] if row["id"] == "array.lithology_model_version")
    assert failed["status"] == "error"
    assert failed["location"] == {"index": 0}
    del fields["lithology_model_version"]
    fields["flow_angle_rad"] = np.full((4, 8), 2 * np.pi, dtype=np.float32)
    np.savez(tmp_path / "world_data.npz", **fields)
    assert validate_saved_archive(tmp_path / "world_data.npz")["passed"]


def test_temperature_order_does_not_treat_nan_as_a_success():
    assert seasonal_temperature_order(np.array([20.0]), np.array([np.nan]),
                                      np.array([5.0])).status == "error"
from world.tectonics import COLLIDE, RIDGE


def test_reference_catalog_contains_all_documented_analytical_worlds():
    expected = {
        "tilted-plane", "cone", "two-sided-ridge", "closed-bowl",
        "saddle-pass", "connected-storage-basins", "island-chain", "separated-harbour-basins", "rain-shadow-transect",
        "zonal-strips", "signed-plate-boundaries", "wind-driven-basin",
        "polar-lowland",
        "ground-atmosphere-columns",
        "seasonal-groundwater",
        "fractional-coast",
        "seasonal-snow",
        'seasonal-snow-reflection',
        'freshwater-phase-columns',
        'freshwater-surface-columns',
        'freshwater-flow-columns',
        'freshwater-vapor-inflow-columns',
        'freshwater-sublimation-columns',
        'surface-energy-columns',
        'moist-air-columns', 'water-saturation-columns',
    }
    expected.add("grassland-transect")
    expected.add("reviewed-numeric-coast")
    expected.add("authored-plate-partition")
    report = catalog()
    assert set(BUILDERS) == expected
    assert {row["id"] for row in report["worlds"]} == expected
    for row in report["worlds"]:
        assert row["exact"]
        assert row["tolerances"]


def test_reference_worlds_satisfy_their_exact_geometric_contracts():
    plane = BUILDERS["tilted-plane"](65, 33).fields["elevation"]
    np.testing.assert_allclose(np.diff(plane, axis=1), np.diff(plane, axis=1)[0, 0])
    np.testing.assert_allclose(np.diff(plane, axis=0), np.diff(plane, axis=0)[0, 0])

    cone = BUILDERS["cone"](65, 33).fields["elevation"]
    assert np.unravel_index(np.argmax(cone), cone.shape) == (16, 32)
    bowl = BUILDERS["closed-bowl"](65, 33).fields["elevation"]
    assert np.unravel_index(np.argmin(bowl), bowl.shape) == (16, 32)

    ridge = BUILDERS["two-sided-ridge"](65, 33).fields["elevation"]
    assert np.all(np.argmax(ridge, axis=1) == 32)
    islands = BUILDERS["island-chain"](65, 33).fields["land"]
    from world.analysis import label_components
    from world.sphere import Grid
    _labels, components = label_components(
        Grid(65, 33, 6371.0), islands, min_area_km2=1.0)
    assert len(components) == 5

    signed = BUILDERS["signed-plate-boundaries"](65, 33).fields
    response = signed["elevation_response"]
    assert np.median(response[signed["boundary_type"] == COLLIDE]) > \
        np.median(response[signed["boundary_type"] == RIDGE]) > 0


def test_array_contract_reports_units_bounds_and_first_bad_location():
    clean = array_contract(
        "fraction", np.full((2, 3), 0.5), shape=(2, 3), units="fraction",
        minimum=0.0, maximum=1.0)
    assert clean.status == "pass"
    assert clean.evidence["units"] == "fraction"

    bad = np.full((2, 3), 0.5)
    bad[1, 2] = np.nan
    result = array_contract(
        "fraction", bad, shape=(2, 3), units="fraction",
        minimum=0.0, maximum=1.0)
    assert result.status == "error"
    assert result.location == {"row": 1, "column": 2}


def test_temperature_and_budget_invariants_are_actionable():
    annual = np.array([[10.0, 12.0]])
    assert seasonal_temperature_order(
        annual + 5, annual, annual - 8).status == "pass"
    violation = seasonal_temperature_order(
        annual - 1, annual, annual - 8)
    assert violation.status == "error"
    assert violation.location == {"row": 0, "column": 0}

    closed = budget_closure(
        "water", sources=[100, 20], sinks=[115], storage_change=5,
        relative_tolerance=1e-9, units="km3/year")
    assert closed.status == "pass"
    open_budget = budget_closure(
        "moisture", sources=[100], sinks=[70], relative_tolerance=0.01,
        units="mm/year")
    assert open_budget.status == "error"
    assert open_budget.evidence["residual"] == 30


def test_downstream_graph_downhill_and_route_connectivity_find_real_failures():
    receivers = np.array([1, 2, 3, -1])
    assert downstream_graph(receivers).status == "pass"
    assert downstream_graph(np.array([1, 2, 0])).status == "error"
    assert downstream_graph(np.array([4, -1])).message == (
        "A downstream receiver points outside the grid")

    elevation = np.array([4.0, 3.0, 5.0, 0.0])
    uphill = downhill_flow(elevation, receivers)
    assert uphill.status == "error"
    exceptions = np.array([False, True, False, False])
    assert downhill_flow(
        elevation, receivers, exception_mask=exceptions).status == "pass"

    assert route_connectivity(
        ["A", "B", "C"], [("A", "B"), ("B", "C")]).status == "pass"
    disconnected = route_connectivity(
        ["A", "B", "C"], [("A", "B")])
    assert disconnected.status == "error"
    assert disconnected.evidence["unreachable"] == ["C"]


def test_render_files_do_not_participate_in_simulation_state_digest(tmp_path):
    (tmp_path / "world_config.json").write_text('{"seed": 7}')
    (tmp_path / "world_data.npz").write_bytes(b"canonical fields")
    before = simulation_state_digest(tmp_path)
    (tmp_path / "new-render.png").write_bytes(b"render only")
    assert simulation_state_digest(tmp_path) == before
    (tmp_path / "world_data.npz").write_bytes(b"changed fields")
    assert simulation_state_digest(tmp_path) != before


def test_saved_archive_checks_required_fields_bounds_and_seasonal_order(tmp_path):
    path = tmp_path / "world_data.npz"
    shape = (3, 4)
    np.savez_compressed(
        path, elevation=np.zeros(shape), land=np.ones(shape, dtype=bool),
        temp_annual=np.full(shape, 12.0), temp_warmest=np.full(shape, 20.0),
        temp_coldest=np.full(shape, 4.0), precip_annual=np.full(shape, 800.0),
        biome_id=np.ones(shape, dtype=np.int16),
        soil_fertility=np.full(shape, 0.5))
    report = validate_saved_archive(path)
    assert report["passed"] is True
    assert report["counts"]["error"] == 0

    broken = tmp_path / "broken.npz"
    np.savez_compressed(
        broken, elevation=np.zeros(shape), land=np.ones(shape, dtype=bool),
        temp_annual=np.full(shape, 12.0), temp_warmest=np.full(shape, 5.0),
        temp_coldest=np.full(shape, 4.0), precip_annual=np.full(shape, -1.0),
        biome_id=np.ones(shape, dtype=np.int16))
    report = validate_saved_archive(broken)
    assert report["passed"] is False
    assert report["counts"]["error"] == 2


def test_scientific_change_protocol_requires_every_evidence_decision():
    root = Path(__file__).resolve().parents[1]
    protocol = (root / "docs/SCIENTIFIC-CHANGE-PROTOCOL.md").read_text().lower()
    for requirement in (
        "hypothesis", "equations", "units", "references", "synthetic",
        "ensemble before and after", "performance and memory",
        "saved-world and schema impact", "ui and provenance wording",
        "model-version decision", "rollback plan",
    ):
        assert requirement in protocol


def test_fixed_light_fields_have_a_contract_and_bounds(tmp_path):
    fields = _valid_legacy_fields()
    fields.update(illumination_model_version=np.array([1], dtype=np.int16),
                  illumination_fixed=np.array([1], dtype=np.uint8),
                  substellar_lat_deg=np.array([12.5], dtype=np.float32),
                  substellar_lon_deg=np.array([-40.0], dtype=np.float32))
    np.savez(tmp_path / "world_data.npz", **fields)
    report = validate_saved_archive(tmp_path / "world_data.npz")
    unknown = [row for row in report["checks"] if row["id"] == "archive.unknown_fields"]
    assert report["passed"] and not unknown, unknown
    fields["substellar_lat_deg"] = np.array([95.0], dtype=np.float32)
    np.savez(tmp_path / "world_data.npz", **fields)
    assert not validate_saved_archive(tmp_path / "world_data.npz")["passed"]


def test_observed_cells_have_typed_shapes_units_and_a_distinct_missing_value():
    from world.field_schema import OBSERVED_FIELDS, storage_contract

    shape = (2, 4)
    for name in OBSERVED_FIELDS:
        contract = storage_contract(name, shape)
        dtype = {"uint64": np.uint64, "integer": np.int32, "real": np.float32}[contract["kind"]]
        values = np.ones(contract["shape"], dtype=dtype)
        if contract["missing"] is not None:
            values.flat[0] = contract["missing"]
        assert array_contract(name, values, **contract).status == "pass"
    rainfall = storage_contract("observed_precip_monthly", shape)
    assert array_contract("rain", np.zeros((11, *shape)), **rainfall).status == "error"
    assert array_contract("rain", np.full((12, *shape), -1.), **rainfall).status == "error"
    shore = storage_contract("observed_lake_subcells", shape)
    assert array_contract("shore", np.zeros((4, *shape), np.uint32), **shore).status == "error"
    cover = storage_contract("observed_land_cover", shape)
    assert array_contract("cover", np.full(shape, 254, np.uint8), **cover).status == "error"
