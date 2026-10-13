"""Bound the new-world workflow without substituting a different simulator."""
from __future__ import annotations

from dataclasses import replace
from contextlib import contextmanager, nullcontext
from collections.abc import Mapping
import json
from typing import Any

PROFILE = 'low_memory'
LIMIT_BYTES = 4_000_000_000
BOUNDS = {'width': 720, 'height': 360, 'moisture_iterations': 140,
          'current_iterations': 500, 'climate_samples_per_year': 4,
          'data_map_detail_scale': 1, 'globe_size': 520}


def normalize(value: Any) -> str:
    name = 'standard' if value is None or value == '' else value
    if not isinstance(name, str):
        raise ValueError('Choose Standard or Low memory.')
    if name not in ('standard', PROFILE):
        raise ValueError('Choose Standard or Low memory.')
    return name


def saved(value: Any) -> str:
    """The profile a world or recipe recorded: Low memory, or the default.

    Standard is every run that is not Low memory, so any other recorded value
    (an older build's Fast, which only solved climate seasons side by side as
    every run now does) reads as the default.
    """
    return PROFILE if value == PROFILE else 'standard'


def saved_profile(world_dir: str) -> str:
    """Read the world's build policy, including completed older worlds.

    Initial generation metadata owns the legacy profile; the active revision
    may be an edit with no build metadata. New worlds record it before their
    first simulation so an interrupted initial build retains the policy too.
    """
    from .manifest import load_manifest
    manifest = load_manifest(world_dir) or {}
    return _saved_profile(manifest)


def _saved_profile(manifest: Mapping) -> str:
    if 'memory_profile' in manifest:
        return saved(manifest['memory_profile'])
    for revision in manifest.get('revisions') or []:
        if isinstance(revision, Mapping) and revision.get('kind') == 'generation':
            metadata = revision.get('metadata') or {}
            return saved(metadata.get('memory_profile') if isinstance(metadata, Mapping) else None)
    return 'standard'


def saved_worker_limit(world_dir: str) -> int | None:
    """The saved serial preference, independent of a finer world's profile.

    A resolution upgrade keeps the worker cap without claiming the new grid
    qualifies for the Quick-only Low memory build profile.
    """
    from .manifest import load_manifest
    manifest = load_manifest(world_dir) or {}
    explicit = manifest.get('generation_worker_limit')
    return 1 if (type(explicit) is int and explicit == 1
                 or _saved_profile(manifest) == PROFILE) else None


@contextmanager
def saved_worker_policy(world_dir: str):
    with worker_policy(PROFILE if saved_worker_limit(world_dir) == 1 else 'standard'):
        yield


@contextmanager
def worker_policy(profile: str):
    """Keep Low memory serial, leaving ordinary runs' enclosing limit intact."""
    from .generation_performance import worker_limit
    with worker_limit(1) if saved(profile) == PROFILE else nullcontext():
        yield


def validate_run(profile: str, *, tier: str, atlas: bool) -> None:
    if normalize(profile) == PROFILE and (tier != 'quick' or atlas):
        raise ValueError('Low memory uses Quick detail with illustrated plates deferred. Choose Standard for other runs.')


def resolve(cfg: Any, profile: str) -> tuple[Any, dict[str, dict[str, Any]]]:
    """The run's settings under ``profile``; Low memory also solves one season at a time
    (``generation_performance.worker_limit``, applied by the build)."""
    if normalize(profile) != PROFILE:
        return cfg, {}
    corrections = {key: {'requested': getattr(cfg, key), 'effective': value, 'tier': 'low memory'}
                   for key, value in BOUNDS.items() if getattr(cfg, key) != value}
    return replace(cfg, **BOUNDS), corrections


def offer(memory: dict[str, Any], *, active: bool = False) -> dict[str, Any]:
    total = memory.get('total_bytes') or 0
    reference = measured_reference()
    return {'id': PROFILE, 'active': active, 'offered': bool(total and total <= 8.5 * 1024**3),
            'tier': 'quick', 'atlas': False, 'grid': [720, 360],
            'target_bytes': LIMIT_BYTES,
            'reference': reference,
            'text': 'Low memory: fixed 720 × 360, four seasons solved one at a time and standard map detail. Illustrated plates stay deferred.',
            'scope': 'New-world build profile; later publication atlases and large imported files have their own costs.'}


def measured_reference() -> dict[str, Any] | None:
    from .paths import resource_path
    from .build_stamp import current_stamp
    try:
        path = resource_path('assets', 'low-memory', 'measurement.json')
        if path.stat().st_size > 512 * 1024:
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or data.get('schema_version') != 1
                or data.get('bounds') != BOUNDS or data.get('made_with') != current_stamp()):
            return None
        run = data.get('integrated_run') or {}
        peak = run.get('server_high_water_plus_children_sampled_peak_bytes')
        if run.get('status') != 'complete' or not isinstance(peak, int) or not 0 < peak < LIMIT_BYTES:
            return None
        return {'peak_bytes': peak, 'text': f'Reference build and opened map: {peak / 1_000_000_000:.2f} GB on an Apple Silicon Mac.',
                'scope': run.get('scope')}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def estimate_bytes() -> int:
    from types import SimpleNamespace
    from .generation_preflight import memory_estimate
    return int(memory_estimate(SimpleNamespace(**BOUNDS), workers=1)['estimate_bytes'])
