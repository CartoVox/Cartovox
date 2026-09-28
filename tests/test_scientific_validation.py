from pathlib import Path

import numpy as np

from world.reference_worlds import BUILDERS, catalog
from world.scientific_validation import (
    array_contract, budget_closure, downstream_graph, downhill_flow,
    route_connectivity, seasonal_temperature_order, simulation_state_digest,
    validate_saved_archive,
)
from world.tectonics import COLLIDE, RIDGE


def test_reference_catalog_contains_all_documented_analytical_worlds():
    expected = {
        "tilted-plane", "cone", "two-sided-ridge", "closed-bowl",
        "saddle-pass", "island-chain", "rain-shadow-transect",
        "zonal-strips", "signed-plate-boundaries", "wind-driven-basin",
        "polar-lowland",
    }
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
