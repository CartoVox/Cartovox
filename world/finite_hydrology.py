"""One native finite-water observation for maps and public scientific outputs.

This is a separate, explicitly elapsed product, not an annual Hydrology V2
object. Endpoint lake facts and historical channel quantities share one source
context. Unknown salinity, permanence and bank geometry are not fabricated.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sys
from types import MappingProxyType

import numpy as np

from .finite_channel_graph import channel_graph_water_cycle
from .finite_river_display import select_river_display
from .finite_water_state import FiniteWaterSession, _json
from .lake_display import LakeDisplaySelection


SCHEMA_VERSION = 2
GRAPH_SCHEMA_VERSION = 3
DERIVED_SOURCES = ('finite_hydrology', 'finite_channel_graph', 'finite_lake_catalogue',
                   'finite_river_display', 'water_cycle_replay', 'lake_display', 'render',
                   'hydrology_export', 'finite_observation_archive')


def _source_identity():
    if getattr(sys, 'frozen', False):
        from .finite_water_state import _source_identity as executable_identity
        return executable_identity()
    return {name: hashlib.sha256(Path(__file__).with_name(name + '.py').read_bytes()).hexdigest()
            for name in DERIVED_SOURCES}


def _array(value, dtype=None):
    result = np.asarray(value, dtype=dtype)
    result.setflags(write=False)
    return result


def _csr(rows):
    lengths = np.fromiter((len(row) for row in rows), dtype='<i8', count=len(rows))
    offsets = np.concatenate((np.zeros(1, dtype='<i8'), np.cumsum(lengths)))
    values = np.concatenate(rows).astype('<i8', copy=False) if rows else np.empty(0, dtype='<i8')
    return _array(offsets), _array(values)


def _identity(descriptor, fields):
    digest = hashlib.sha256(descriptor.encode())
    for name in sorted(fields):
        values = np.ascontiguousarray(fields[name])
        digest.update(_json([name, values.shape, values.dtype.str]).encode())
        if values.size:
            digest.update(memoryview(values).cast('B'))
    return digest.hexdigest()


@dataclass(frozen=True)
class FiniteHydrologyObservation:
    session: FiniteWaterSession
    state: object
    graph: object
    finite_river_display: object
    _fields: object
    _descriptor_json: str
    _sha256: str
    recorded_array_bytes: int
    finite_hydrology_schema: int = SCHEMA_VERSION

    @classmethod
    def from_state(cls, session, state, *, excluded=None, drawing_policy=None,
                   max_events=100000, max_record_bytes=512 * 1024**2):
        """Observe the latest elapsed endpoint; zero steps means no past flow."""
        session.validate(state)
        graph = channel_graph_water_cycle(session, state, max_events=max_events,
                                         max_record_bytes=max_record_bytes)
        recovery = graph.catalogue.recovery
        display = (select_river_display(session, graph, len(recovery.frames) - 1,
                    excluded=excluded, max_record_bytes=max_record_bytes,
                    **(drawing_policy or {})) if recovery.frames else None)
        geometry = session.geometry
        if display is None:
            blocked = np.zeros(geometry.land.shape, dtype=bool) if excluded is None else np.array(excluded, copy=True)
            if blocked.shape != geometry.land.shape or blocked.dtype.kind != 'b':
                raise ValueError('Finite observation exclusion needs a native boolean mask')
            blocked = _array(blocked)
        else:
            blocked = display.excluded_mask
        snapshot = graph.catalogue.snapshots[-1]
        water = _array(snapshot.depth_m > 0)
        river = np.zeros(water.shape, dtype=bool)
        if display is not None:
            river.ravel()[display.edges[:, 0]] = True
        fields = {
            'finite_elevation_m': geometry.elevation, 'finite_land': geometry.land,
            'finite_ocean_level_m': _array(geometry.ocean_level_m, '<f8'),
            'finite_water_depth_m': snapshot.depth_m, 'finite_lake_id': snapshot.pool_id,
            'finite_water': water, 'finite_river_ink': _array(river),
            'finite_channel_exclusion': blocked,
            'finite_origin_depth_m': state.origin_depth_m,
            'finite_cycle_start_depth_m': state.cycle_start_depth_m,
            'finite_budget_totals_m3': state.totals_m3,
            'finite_channel_edges': graph.edges,
            'finite_runoff_volume_m3': graph.runoff_volume_m3,
            'finite_spill_volume_m3': graph.spill_volume_m3,
            'finite_interval_start_step': _array([frame.start_step for frame in recovery.frames], '<i8'),
            'finite_interval_end_step': _array([frame.end_step for frame in recovery.frames], '<i8'),
            'finite_interval_duration_seconds': _array([frame.duration_seconds for frame in recovery.frames], '<f8'),
            'finite_display_edge_indices': display.edge_indices if display else _array([], '<i8'),
            'finite_display_edges': display.edges if display else _array(np.empty((0, 2)), '<i8'),
            'finite_display_end_fraction': display.end_fraction if display else _array([], '<f8'),
            'finite_display_mean_discharge_m3s': display.mean_discharge_m3s if display else _array([], '<f8'),
            'finite_display_drawing_source_area_m2': display.drawing_source_area_m2 if display else _array([], '<f8'),
            'finite_display_drawing_source_cells': display.drawing_source_cells if display else _array([], '<f8'),
            'finite_display_drawing_convergence': display.drawing_convergence if display else _array([], '<f8'),
            **{f'finite_grid_{name}': _array(value, '<f8') for name, value in geometry.grid_inputs.items()},
        }
        for name, values in (
                ('cells', [reach.cells for reach in graph.reaches]),
                ('edges', [reach.edge_indices for reach in graph.reaches]),
                ('upstream', [reach.upstream_reaches for reach in graph.reaches]),
                ('downstream', [reach.downstream_reaches for reach in graph.reaches])):
            fields[f'finite_reach_{name}_offsets'], fields[f'finite_reach_{name}'] = _csr(values)
        known = {id(array) for array in (geometry.elevation, geometry.land, snapshot.depth_m,
                 snapshot.pool_id, graph.edges, graph.runoff_volume_m3, graph.spill_volume_m3)}
        known.update(id(value) for value in geometry.grid_inputs.values() if isinstance(value, np.ndarray))
        if display is not None:
            known.update(id(value) for value in (display.edge_indices, display.end_fraction,
                         display.edges, display.mean_discharge_m3s, display.excluded_mask,
                         display.drawing_source_area_m2, display.drawing_source_cells,
                         display.drawing_convergence))
        recorded = display.recorded_array_bytes if display else graph.recorded_array_bytes
        if display is None:
            recorded += geometry.elevation.nbytes + geometry.land.nbytes
            recorded += sum(value.nbytes for value in geometry.grid_inputs.values() if isinstance(value, np.ndarray))
        # Composed retained payload, not solver/Python-object/process memory.
        recorded += state.depth_m.nbytes
        recorded += sum(value.nbytes for value in fields.values() if id(value) not in known)
        if recorded > max_record_bytes:
            raise ValueError('Finite observation arrays exceed the configured byte budget')
        descriptor = _json({
            'schema_version': GRAPH_SCHEMA_VERSION, 'model': 'Finite hydrology observation',
            'observation_schema': SCHEMA_VERSION, 'context_sha256': session.context_sha256,
            'geometry_sha256': graph.catalogue.geometry_sha256, 'derived_sources': _source_identity(),
            'numerical_sources': json.loads(session._context_json)['source_modules'],
            'summary': session.summary(state),
            'observed_window': {'start_step': recovery.start_step, 'end_step': recovery.end_step,
                                'complete_cycle': recovery.complete,
                                'intervals': [{'start_step': f.start_step, 'end_step': f.end_step,
                                               'season': f.season, 'substep': f.substep,
                                               'duration_seconds': f.duration_seconds} for f in recovery.frames]},
            'lake_snapshot': {'completed_steps': snapshot.completed_steps,
                'volume_m3': snapshot.volume_m3,
                'pools': [{'id': p.id, 'level_m': p.level_m, 'head_spread_m': p.head_spread_m,
                    'area_m2': p.area_m2, 'volume_m3': p.volume_m3, 'maximum_depth_m': p.maximum_depth_m,
                    'cell_count': len(p.cells)} for p in snapshot.pools]},
            'channel_graph': {'model_version': graph.model_version, 'scope': graph.scope,
                'edge_count': len(graph.edges), 'reach_count': len(graph.reaches),
                'reach_identity': 'channel:<geometry_sha256>:<sha256 of native int64 cells>',
                'reach_storage': 'CSR offsets and values; multiple reciprocal links; native edge indices'},
            'river_display': {'model_version': display.model_version if display else None,
                'start_step': display.start_step if display else None,
                'end_step': display.end_step if display else None,
                'policy': dict(display.selection_policy) if display else None,
                'scope': display.scope if display else 'No elapsed interval; no channel flow observation'},
            'missing_evidence': ['lake salinity', 'lake permanence', 'physical lake ice/thermal forcing',
                'returned lake seepage', 'instantaneous river rate', 'bank geometry', 'unelapsed intervals'],
            'fields': {name: {'shape': list(values.shape), 'dtype': values.dtype.str}
                       for name, values in fields.items()},
            'units': {'elevation/depth': 'm', 'pool area': 'm2', 'storage/edge volumes': 'm3',
                      'duration': 's', 'display rate': 'm3/s', 'reach cells': 'native flat indices',
                      'lake_id': 'positive hierarchy id;0=no observed liquid'},
        })
        observation = cls(session, state, graph, display, MappingProxyType(fields), descriptor,
                          _identity(descriptor, fields), recorded)
        observation.validate()
        return observation

    @classmethod
    def from_hydrology(cls, hydrology, *, completed_steps, initial_depth_m,
                       steps_per_season=3, ocean_level_m=0., **kwargs):
        """Capture real final production sources; require an explicit time/origin."""
        if type(completed_steps) is not int or completed_steps < 0:
            raise ValueError('Finite observation requires an explicit nonnegative step count')
        session = FiniteWaterSession.from_hydrology(hydrology, steps_per_season=steps_per_season,
                                                  ocean_level_m=ocean_level_m)
        state = session.start(initial_depth_m=initial_depth_m)
        session.clock(completed_steps)
        from .progress import checkpoint
        for _ in range(completed_steps):
            checkpoint()
            # Recovery supplies the selected cycle. Advance one step at a time
            # so the tuple of returned water rasters cannot retain every year.
            state = session.advance(state, steps=1, record_channel_flow=False,
                                    max_events=kwargs.get('max_events', 100000))[0]
        excluded = getattr(hydrology, 'channel_exclusion_mask', None)
        return cls.from_state(session, state, excluded=excluded, **kwargs)

    @classmethod
    def from_checkpoint(cls, path, *, excluded, max_bytes=512 * 1024**2, **kwargs):
        """Restore exact sources; the caller must supply the drawing exclusions.

        Checkpoint2 binds liquid inputs, not authored channel-display masks.
        A zero runoff cell cannot prove that it was unsealed or unexcluded.
        """
        session, state, _revision = FiniteWaterSession.restore(path, max_bytes=max_bytes)
        return cls.from_state(session, state, excluded=excluded, **kwargs)

    def validate(self, grid=None, elevation=None, land=None):
        self.session.validate(self.state)
        descriptor = json.loads(self._descriptor_json)
        if (self.finite_hydrology_schema != SCHEMA_VERSION
                or descriptor['context_sha256'] != self.session.context_sha256
                or descriptor['derived_sources'] != _source_identity()
                or self._sha256 != _identity(self._descriptor_json, self._fields)
                or not np.array_equal(self.state.depth_m, self.lake_depth)
                or descriptor['summary'] != self.session.summary(self.state)):
            raise ValueError('Finite observation source, clock or public fields changed')
        recovery = self.graph.catalogue.recovery
        snapshot = self.graph.catalogue.snapshots[-1]
        if (recovery.context_sha256 != self.session.context_sha256
                or recovery.end_step != self.state.completed_steps
                or not np.array_equal(snapshot.depth_m, self.lake_depth)
                or not np.array_equal(snapshot.pool_id, self.lake_id)
                or bool(recovery.frames) != (self.finite_river_display is not None)):
            raise ValueError('Finite observation graph and endpoint disagree')
        display = self.finite_river_display
        if display is not None:
            if (display.context_sha256 != self.session.context_sha256
                    or display.end_step != self.state.completed_steps
                    or any(not np.array_equal(getattr(display, attr), self._fields['finite_display_' + attr])
                           for attr in ('edges', 'edge_indices', 'end_fraction', 'mean_discharge_m3s'))):
                raise ValueError('Finite observation display and endpoint disagree')
        if grid is not None:
            if (grid.h, grid.w) != self.land.shape or any(
                    not np.array_equal(getattr(grid, name), expected)
                    for name, expected in self.session.geometry.grid_inputs.items()):
                raise ValueError('Finite observation and rendered native grid disagree')
        if elevation is not None and not np.array_equal(elevation, self.elev):
            raise ValueError('Finite observation and rendered terrain disagree')
        if land is not None and not np.array_equal(land, self.land):
            raise ValueError('Finite observation and rendered land disagree')

    @property
    def elev(self): return self._fields['finite_elevation_m']
    @property
    def land(self): return self._fields['finite_land']
    @property
    def water(self): return self._fields['finite_water']
    @property
    def lake(self): return self.water  # drawable liquid, salinity explicitly unknown
    @property
    def lake_depth(self): return self._fields['finite_water_depth_m']
    @property
    def lake_id(self): return self._fields['finite_lake_id']
    @property
    def is_river(self): return self._fields['finite_river_ink']
    @property
    def channel_exclusion_mask(self): return self._fields['finite_channel_exclusion']
    @property
    def finite_water_context_sha256(self): return self.session.context_sha256
    @property
    def salt_pan(self):
        # Rendering convenience only; no salt-pan evidence exists in this model.
        return _array(np.zeros(self.land.shape, dtype=bool))

    def lake_display(self, grid, *, profile='balanced'):
        self.validate(grid)
        return LakeDisplaySelection(self.water, self.salt_pan, {
            'schema_version': 1, 'profile': 'finite-observed', 'requested_profile': profile,
            'context_sha256': self.session.context_sha256, 'completed_steps': self.state.completed_steps,
            'lake_count': len(self.graph.catalogue.snapshots[-1].pools),
            'displayed_count': len(self.graph.catalogue.snapshots[-1].pools), 'hidden_count': 0,
            'scope': 'Every observed liquid cell; no annual size, residence, salt or permanence inference',
            'scientific_data_unchanged': True})

    def export_fields(self):
        self.validate()
        metadata = self.manifest()
        return {**self._fields, 'finite_metadata': _array(np.frombuffer(_json(metadata).encode(), dtype='uint8'))}

    def manifest(self):
        self.validate()
        return {**json.loads(self._descriptor_json), 'public_fields_sha256': self._sha256,
                'recorded_array_bytes': self.recorded_array_bytes}


def validate_finite_observation(hydrology, grid=None, elevation=None, land=None):
    from .finite_observation_archive import SavedFiniteObservation
    if not isinstance(hydrology, (FiniteHydrologyObservation, SavedFiniteObservation)):
        raise ValueError('Finite hydrology requires a typed native observation')
    hydrology.validate(grid, elevation, land)
