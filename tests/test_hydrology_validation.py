"""Saved flow evidence must distinguish terrain differences from real defects."""
import numpy as np
import pytest

from world.scientific_validation import (
    downstream_graph, reach_graph_consistency, saved_hydrology_checks,
)


def world():
    return {
        'land': np.array([[True, True, True, False]]),
        'elevation': np.array([[4., 3., 2., 0.]]),
        'hydrology_filled_elevation_m': np.array([[4., 3., 2., 0.]]),
        'hydrology_routing_elevation_m': np.array([[4., 3., 2., 0.]]),
        'flow_receiver_a': np.array([[1, 2, 3, -1]]),
        'flow_receiver_b': np.array([[1, 2, 3, -1]]),
        'flow_fraction_a': np.array([[1., 1., 1., 0.]]),
        'flow_fraction_b': np.zeros((1, 4)),
        'is_river': np.array([[True, True, True, False]]),
        'lake': np.zeros((1, 4), dtype=bool),
        'depression_id': np.full((1, 4), -1),
    }


def checks(fields):
    return {row.id: row for row in saved_hydrology_checks(fields)}


def test_zero_fraction_slots_are_not_edges_or_uphill_rivers():
    fields = world()
    fields['flow_receiver_b'][0] = [0, 0, 999, -5]
    rows = checks(fields)
    assert all(row.status == 'pass' for row in rows.values())
    graph = rows['hydrology.downstream_graph']
    assert graph.evidence['active_edge_count'] == 3
    assert graph.evidence['ignored_zero_fraction_slots'] == 3


def test_branch_a_can_be_unused_while_branch_b_carries_the_water():
    fields = world()
    fields['flow_fraction_b'] = fields['flow_fraction_a'].copy()
    fields['flow_fraction_a'][:] = 0
    fields['flow_receiver_a'][0] = [0, 0, 0, -1]
    rows = checks(fields)
    assert all(row.status == 'pass' for row in rows.values())


@pytest.mark.parametrize('fraction', [.5, 1e-14])
def test_cycle_that_alternates_branches_is_an_error(fraction):
    fields = world()
    fields['flow_receiver_b'][0, 1] = 0
    fields['flow_fraction_a'][0, 1] = 1 - fraction
    fields['flow_fraction_b'][0, 1] = fraction
    row = checks(fields)['hydrology.downstream_graph']
    assert row.status == 'error'
    assert row.evidence['blocked_node_count'] >= 2


def test_self_loops_are_errors_in_cell_and_reach_graphs():
    assert downstream_graph(np.array([0])).status == 'error'
    assert reach_graph_consistency({'river_reaches':[
        {'id': 7, 'downstream_reach': 7}]}).status == 'error'
    fields = world()
    fields['flow_receiver_a'][0, 0] = 0
    assert checks(fields)['hydrology.downstream_graph'].status == 'error'


def test_a_second_branch_rise_is_counted_once_per_source_cell():
    fields = world()
    # Two outlets with the same lower filled potential; one has higher displayed ground.
    fields['land'][0, 2] = False
    fields['flow_fraction_a'][0, 2] = 0
    fields['flow_receiver_a'][0, 1] = 2
    fields['flow_receiver_b'][0, 1] = 3
    fields['flow_fraction_a'][0, 1] = fields['flow_fraction_b'][0, 1] = .5
    fields['elevation'][0, 3] = 8
    rows = checks(fields)
    assert rows['hydrology.downstream_graph'].status == 'pass'
    assert rows['hydrology.downhill_flow_filled_elevation'].status == 'pass'
    raw = rows['hydrology.downhill_flow_saved_elevation']
    assert raw.status == 'warning'
    assert raw.evidence['violation_count'] == 1
    assert raw.evidence['river_violation_share'] == .5
    assert raw.location == {'row': 0, 'column': 1}


def test_breach_rises_are_disclosed_and_filled_surface_is_still_strict():
    fields = world()
    fields['hydrology_routing_elevation_m'][0, 0] = 1
    fields['elevation'][0, 0] = 1
    fields['depression_id'][0, 0] = 0
    rows = checks(fields)
    routing = rows['hydrology.downhill_flow_routing_elevation']
    assert routing.status == 'pass'
    assert routing.evidence['exception_rise_count'] == 1
    assert routing.evidence['maximum_exception_rise_m'] == 2
    fields['hydrology_filled_elevation_m'][0, 0] = 1
    assert checks(fields)['hydrology.downhill_flow_filled_elevation'].status == 'error'
    fields['depression_id'][0, 0] = -1
    assert checks(fields)['hydrology.downhill_flow_routing_elevation'].status == 'error'


@pytest.mark.parametrize('missing', [
    'flow_fraction_a', 'flow_receiver_b', 'hydrology_filled_elevation_m',
    'hydrology_routing_elevation_m',
])
def test_missing_evidence_is_unavailable_not_a_false_pass(missing):
    fields = world()
    del fields[missing]
    rows = checks(fields)
    incomplete = [row for row in rows.values() if missing in row.evidence.get('missing', [])]
    assert len(incomplete) == 1 and incomplete[0].status == 'warning'
    if missing.startswith('hydrology_'):
        raw = rows['hydrology.downhill_flow_saved_elevation']
        assert raw.evidence['conditioned_surfaces_saved'] is False


@pytest.mark.parametrize('field,value', [
    ('flow_receiver_b', np.array([[1, 2, 3]])),
    ('flow_receiver_a', np.array([[1., 2., 3., -1.]])),
    ('flow_fraction_a', np.array([[np.nan, 1., 1., 0.]])),
    ('flow_fraction_a', np.array([[1.1, 1., 1., 0.]])),
    ('flow_fraction_b', np.array([[-.1, 0., 0., 0.]])),
    ('hydrology_routing_elevation_m', np.array([[np.inf, 3., 2., 0.]])),
    ('lake', np.ones((2, 3))),
])
def test_malformed_fields_report_errors_without_crashing(field, value):
    fields = world()
    fields[field] = value
    assert any(row.status == 'error' for row in checks(fields).values())


@pytest.mark.parametrize('receiver', [-1, 999])
def test_positive_fraction_requires_an_in_range_receiver(receiver):
    fields = world()
    fields['flow_receiver_a'][0, 0] = receiver
    row = checks(fields)['hydrology.flow_evidence']
    assert row.status == 'error' and row.evidence['invalid_receiver_count'] == 1


def test_fraction_closure_and_explicit_sinks():
    fields = world()
    fields['flow_fraction_a'][0, 0] = .2
    assert checks(fields)['hydrology.flow_evidence'].status == 'error'
    fields['flow_fraction_a'][0, 0] = 0
    assert checks(fields)['hydrology.downstream_graph'].status == 'pass'


def test_float64_surface_rises_survive_float32_rounding():
    fields = world()
    fields['hydrology_filled_elevation_m'][0, :2] = [10000., 10000.00002]
    assert np.float32(10000.) == np.float32(10000.00002)
    row = checks(fields)['hydrology.downhill_flow_filled_elevation']
    assert row.status == 'error' and row.evidence['violation_count'] == 1
