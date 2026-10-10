"""Public native channel records preserve all branches and interval units."""
import numpy as np
import pytest

from tests.test_finite_water_state import session
from world.finite_channel_graph import _reaches, channel_graph_water_cycle
from world.finite_water_state import FiniteWaterSession


def expected_edges(geometry, water):
    result = {}
    flow = water.channel_flow
    for values, receivers in ((flow.runoff_edge_a_m3, geometry.split_flow.receiver_a),
                              (flow.runoff_edge_b_m3, geometry.split_flow.receiver_b)):
        for cell in np.flatnonzero(values.ravel()):
            edge = (int(cell), int(receivers.ravel()[cell]))
            before = result.get(edge, (0., 0.))
            result[edge] = (before[0] + values.ravel()[cell], before[1])
    for edge, amount in zip(flow.spill_edges, flow.spill_edge_m3):
        pair = tuple(map(int, edge)); before = result.get(pair, (0., 0.))
        result[pair] = (before[0], before[1] + amount)
    return result


def verify_partition(graph):
    assigned = []
    for number, reach in enumerate(graph.reaches):
        np.testing.assert_array_equal(graph.edges[reach.edge_indices], np.column_stack((reach.cells[:-1], reach.cells[1:])))
        assigned.extend(reach.edge_indices)
        assert not reach.cells.flags.writeable and not reach.edge_indices.flags.writeable
        for parent in reach.upstream_reaches:
            assert number in graph.reaches[parent].downstream_reaches
            assert graph.reaches[parent].cells[-1] == reach.cells[0]
        for child in reach.downstream_reaches:
            assert number in graph.reaches[child].upstream_reaches
            assert graph.reaches[child].cells[0] == reach.cells[-1]
    assert sorted(assigned) == list(range(len(graph.edges)))
    assert len({reach.id for reach in graph.reaches}) == len(graph.reaches)


@pytest.mark.parametrize('cut', [0, 1, 5, 12, 13, 24, 25])
def test_each_elapsed_native_edge_and_spill_keeps_original_interval_volume(cut, tmp_path):
    s = session(); state = s.start()
    if cut: state, _ = s.advance(state, steps=cut)
    path = tmp_path / 'water.npz'; revision = s.save(path, state); before = path.read_bytes()
    restored, saved, token = FiniteWaterSession.restore(path); assert token == revision
    graph = channel_graph_water_cycle(restored, saved)
    edges = list(map(tuple, graph.edges))
    assert edges == sorted(set(edges))
    for index, frame in enumerate(graph.catalogue.recovery.frames):
        original = expected_edges(restored.geometry, frame.water)
        for column, edge in enumerate(edges):
            expected = original.get(edge, (0., 0.))
            assert graph.runoff_volume_m3[index, column] == expected[0]
            assert graph.spill_volume_m3[index, column] == expected[1]
        rates = graph.edge_discharge_m3s(index)
        np.testing.assert_array_equal(rates, np.asarray([
            sum(original.get(edge, (0., 0.))) / frame.duration_seconds for edge in edges]))
    verify_partition(graph)
    assert not graph.edges.flags.writeable and not graph.runoff_volume_m3.flags.writeable
    assert not graph.spill_volume_m3.flags.writeable
    assert path.read_bytes() == before


def test_join_split_rejoin_partitions_both_forks_and_preserves_connections():
    edges = np.array([[0, 1], [1, 2], [1, 3], [2, 4], [3, 4], [4, 5], [5, 6]], dtype='<i8')
    paths = _reaches(edges, 7, 'native-terrain')
    assert [reach.cells.tolist() for reach in paths] == [[0, 1], [1, 2, 4], [1, 3, 4], [4, 5, 6]]
    assert paths[0].downstream_reaches == (1, 2)
    assert paths[3].upstream_reaches == (1, 2)
    assert paths[1].downstream_reaches == paths[2].downstream_reaches == (3,)
    assert paths[1].upstream_reaches == paths[2].upstream_reaches == (0,)
    assert {reach.id for reach in _reaches(edges[::-1], 7, 'native-terrain')} == {reach.id for reach in paths}


def test_cycle_cannot_be_silently_dropped_from_reaches():
    edges = np.array([[0, 1], [1, 2], [2, 0]], dtype='<i8')
    with pytest.raises(ValueError, match='acyclic reach partition'):
        _reaches(edges, 3, 'bad-cycle')


def test_exact_total_retention_bound_includes_reach_paths_and_interval_matrices():
    s = session(); state, _ = s.advance(s.start(), steps=5)
    graph = channel_graph_water_cycle(s, state)
    expected = graph.catalogue.recorded_array_bytes + graph.edges.nbytes + graph.runoff_volume_m3.nbytes + graph.spill_volume_m3.nbytes
    expected += sum(reach.cells.nbytes + reach.edge_indices.nbytes for reach in graph.reaches)
    assert graph.recorded_array_bytes == expected
    with pytest.raises(ValueError, match='channel graph arrays.*byte budget'):
        channel_graph_water_cycle(s, state, max_record_bytes=expected - 1)
    assert channel_graph_water_cycle(s, state, max_record_bytes=expected).recorded_array_bytes == expected


def test_actual_substep_duration_changes_mean_discharge_not_interval_volumes():
    s = session(); state, _ = s.advance(s.start(), steps=5)
    first = channel_graph_water_cycle(s, state)
    longer = FiniteWaterSession(s.geometry, s.cycle, year_seconds=s.year_seconds * 2)
    other, _ = longer.advance(longer.start(), steps=5)
    second = channel_graph_water_cycle(longer, other)
    np.testing.assert_array_equal(first.edges, second.edges)
    np.testing.assert_array_equal(first.runoff_volume_m3, second.runoff_volume_m3)
    np.testing.assert_array_equal(first.spill_volume_m3, second.spill_volume_m3)
    assert [r.id for r in first.reaches] == [r.id for r in second.reaches]
    for index in range(5):
        np.testing.assert_array_equal(first.edge_discharge_m3s(index), second.edge_discharge_m3s(index) * 2)


@pytest.mark.parametrize('index', [True, -1, 5, .5])
def test_missing_or_invalid_interval_cannot_be_reported_as_zero_discharge(index):
    s = session(); state, _ = s.advance(s.start(), steps=5)
    graph = channel_graph_water_cycle(s, state)
    with pytest.raises(ValueError, match='elapsed interval'):
        graph.edge_discharge_m3s(index)


def test_source_free_cold_world_has_no_invented_channels():
    from tests.test_production_storage_forcing import production
    _, hydrology, _ = production(cold=True)
    s = FiniteWaterSession.from_hydrology(hydrology)
    state, _ = s.advance(s.start(), steps=4)
    graph = channel_graph_water_cycle(s, state)
    assert graph.edges.shape == (0, 2) and not graph.reaches
    # This no-climate fixture records one annual season. Four advances are
    # four cycles; recovery correctly returns only the last completed cycle.
    assert graph.runoff_volume_m3.shape == graph.spill_volume_m3.shape == (1, 0)
    assert graph.edge_discharge_m3s(0).shape == (0,)


def test_unrepresentable_discharge_is_refused_without_clamping():
    s = session(); tiny = FiniteWaterSession(s.geometry, s.cycle, year_seconds=1e-310)
    state, _ = tiny.advance(tiny.start(), steps=5)
    graph = channel_graph_water_cycle(tiny, state)
    with pytest.raises(ValueError, match='finite numeric range'):
        graph.edge_discharge_m3s(0)


def test_sloping_native_source_keeps_both_positive_downhill_branches():
    from types import MappingProxyType
    from world.sphere import Grid
    from world.depression_storage import StorageGeometry
    from world.lake_forcing import StorageCycle
    grid = Grid(24, 12, 100.); grid.cell_area_km2[:] = 1e-6
    y, x = np.indices((12, 24)); z = (1000. - x * 3. - y).astype('<f8')
    geometry = StorageGeometry(grid, z, np.ones(z.shape, dtype=bool))
    source = np.zeros(z.shape); source[6, 10] = 1.
    forcing = {'runoff_m3': source, 'rain_m': np.zeros(z.shape),
               'evaporation_m': np.zeros(z.shape), 'seepage_m': np.zeros(z.shape)}
    for field in forcing.values(): field.setflags(write=False)
    cycle = StorageCycle(('annual',), (1.,), 1, (MappingProxyType(forcing),), 'explicit-split-plane')
    s = FiniteWaterSession(geometry, cycle, year_seconds=100.)
    state, _ = s.advance(s.start()); graph = channel_graph_water_cycle(s, state)
    cell = 6 * grid.w + 10
    targets = [int(receiver[6, 10]) for receiver in (geometry.split_flow.receiver_a, geometry.split_flow.receiver_b)]
    assert targets[0] != targets[1] and min(targets) >= 0
    positions = {tuple(edge): index for index, edge in enumerate(graph.edges)}
    for target, fraction in zip(targets, (geometry.split_flow.fraction_a, geometry.split_flow.fraction_b)):
        assert fraction[6, 10] > 0
        assert graph.runoff_volume_m3[0, positions[(cell, target)]] == fraction[6, 10]
    verify_partition(graph)
