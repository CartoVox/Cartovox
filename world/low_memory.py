"""Bound the new-world workflow without substituting a different simulator."""
from __future__ import annotations

from dataclasses import replace
from contextlib import contextmanager, nullcontext
from collections.abc import Mapping
import json
import hashlib
import sys
import platform
from typing import Any

PROFILE = 'low_memory'
LIMIT_BYTES = 4_000_000_000
REFERENCE_CASES = (('balanced', 2026100508), ('archipelago', 2026100509),
                   ('young_violent', 2026100510), ('rifted', 2026100509))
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
    measurement = measured_status()
    reference = measurement.get('reference')
    return {'id': PROFILE, 'active': active, 'offered': bool(total and total <= 8.5 * 1024**3),
            'tier': 'quick', 'atlas': False, 'grid': [720, 360],
            'target_bytes': LIMIT_BYTES,
            'reference': reference,
            'measurement': measurement,
            'text': 'Low memory: fixed 720 × 360, four seasons solved one at a time and standard map detail. Illustrated plates stay deferred.',
            'scope': 'New-world build profile; later publication atlases and large imported files have their own costs.'}


def source_identity() -> dict[str, str]:
    """Source-runtime inputs, excluding the receipt itself and generated data.

    This reference measures source Python and Chromium, not a frozen desktop
    binary. A native build needs its own measurement rather than inheriting it.
    """
    from .paths import project_root
    root = project_root()
    paths = {root / 'generate.py', root / 'studio.py', root / 'desktop/version.py'}
    paths.update(root.glob('studio_*.py'))
    for folder, suffixes in (('world', {'.py'}), ('studio_routes', {'.py'}),
                             ('web', None), ('assets', None)):
        paths.update(p for p in (root / folder).rglob('*') if p.is_file()
                     and '__pycache__' not in p.parts
                     and not p.name.startswith('.')
                     and (suffixes is None or p.suffix in suffixes)
                     and p != root / 'assets/low-memory/measurement.json')
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths)}


def identity_sha256(hashes: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def runtime_identity() -> dict[str, Any]:
    from importlib.metadata import version, PackageNotFoundError
    dependencies = {}
    for name in ('numpy', 'scipy', 'matplotlib', 'Pillow', 'numba', 'psutil', 'playwright'):
        try:
            dependencies[name] = version(name)
        except PackageNotFoundError:
            dependencies[name] = None
    return {'python': sys.version, 'platform': platform.platform(),
            'architecture': platform.machine(), 'dependencies': dependencies}


def measured_status() -> dict[str, Any]:
    from .paths import resource_path
    from .build_stamp import current_stamp
    def unavailable(status, text):
        return {'status': status, 'text': text, 'reference': None}
    try:
        path = resource_path('assets', 'low-memory', 'measurement.json')
        if path.stat().st_size > 512 * 1024:
            return unavailable('invalid', 'Low memory reference measurement is unavailable.')
        data = json.loads(path.read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or data.get('schema_version') != 2
                or data.get('bounds') != BOUNDS or data.get('profile') != PROFILE
                or data.get('target_bytes') != LIMIT_BYTES):
            return unavailable('stale', 'Low memory reference needs remeasurement for this build.')
        if (data.get('made_with') != current_stamp() or getattr(sys, 'frozen', False)
                or data.get('runtime') != runtime_identity()
                or data.get('source_hashes') != source_identity()
                or data.get('source_identity_sha256') != identity_sha256(data['source_hashes'])):
            return unavailable('stale', 'Low memory reference needs remeasurement for this runtime.')
        runs = data.get('cold_process_runs') or []
        if not isinstance(runs, list):
            runs = []
        by_case = {(r.get('preset'), r.get('seed')): r for r in runs if isinstance(r, dict)}
        if any(case not in by_case for case in REFERENCE_CASES):
            return unavailable('partial', 'Low memory reference measurements are incomplete.')
        run = data.get('integrated_run') or {}
        peak = run.get('server_high_water_plus_children_sampled_peak_bytes')
        all_runs = [by_case[case] for case in REFERENCE_CASES] + [run]
        if any(r.get('status') != 'complete' or r.get('source_unchanged') is not True
               or r.get('source_identity_sha256') != data.get('source_identity_sha256')
               or r.get('runtime') != data.get('runtime')
               or r.get('bounds') != BOUNDS or r.get('profile') != PROFILE for r in all_runs):
            return unavailable('partial', 'Low memory reference measurements are incomplete or changed during execution.')
        if any(r.get('grid') != [BOUNDS['width'], BOUNDS['height']]
               or r.get('exit_code') != 0 or r.get('missing_styles') != [] for r in all_runs[:-1]):
            return unavailable('partial', 'Low memory cold reference builds are incomplete.')
        if (type(run.get('sample_count')) is not int or run['sample_count'] <= 0
                or run.get('sample_access_errors') != []):
            return unavailable('partial', 'Low memory browser reference sampling is incomplete.')
        peaks = [r.get('peak_rss_bytes') for r in all_runs[:-1]] + [peak]
        if any(type(p) is not int or p <= 0 for p in peaks):
            return unavailable('invalid', 'Low memory reference measurement is unavailable.')
        if max(peaks) >= LIMIT_BYTES:
            return unavailable('over_budget', 'Local Low memory measurement exceeded the 4 GB reference target. The bounded profile remains available.')
        runtime = data['runtime']
        architecture = runtime.get('architecture') or 'unknown architecture'
        system = str(runtime.get('platform') or 'unknown platform').split('-')[0]
        machine = ('an Apple Silicon Mac' if system == 'macOS' and architecture == 'arm64'
                   else f'a {system} {architecture} machine')
        reference = {'peak_bytes': peak, 'text': f'Reference build and opened map: {peak / 1_000_000_000:.2f} GB on {machine}.',
                     'scope': run.get('scope')}
        return {'status': 'qualified', 'text': reference['text'], 'reference': reference}
    except (OSError, ValueError, TypeError, AttributeError):
        return unavailable('invalid', 'Low memory reference measurement is unavailable.')


def measured_reference() -> dict[str, Any] | None:
    return measured_status().get('reference')


def estimate_bytes() -> int:
    from types import SimpleNamespace
    from .generation_preflight import memory_estimate
    return int(memory_estimate(SimpleNamespace(**BOUNDS), workers=1)['estimate_bytes'])
