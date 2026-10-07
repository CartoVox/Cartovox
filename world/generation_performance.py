"""Bound parallel season solves by spare CPU and memory, without changing physics."""
from __future__ import annotations

from dataclasses import replace
import os

MAX_WORKERS = 4
EXTRA_BYTES_PER_CELL = 768  # scratch planes and source tracers per additional season
RESERVE_BYTES = 2 * 1024**3


def extra_memory(cfg, workers=None):
    workers = int(getattr(cfg, 'climate_workers', 1) if workers is None else workers)
    return max(0, workers - 1) * int(cfg.width) * int(cfg.height) * EXTRA_BYTES_PER_CELL


def workers_for(cfg, *, memory=None, cpus=None, backend=None):
    requested = max(1, min(MAX_WORKERS, int(getattr(cfg, 'climate_workers', 1))))
    if requested == 1:
        return 1
    if backend is None:
        from .gpu_acceleration import choice
        backend = choice()
    # GPU kernels already share one device queue and its separate memory budget.
    if backend != 'cpu':
        return 1
    if memory is None:
        from .generation_preflight import memory_estimate
        memory = memory_estimate(replace(cfg, climate_workers=1))
    available = int(memory.get('available_bytes') or 0)
    baseline = int(memory.get('estimate_bytes') or 0)
    if available <= 0 or baseline <= 0:
        return 1
    spare = max(0, available - baseline - max(RESERVE_BYTES, available // 5))
    per_worker = max(1, int(cfg.width) * int(cfg.height) * EXTRA_BYTES_PER_CELL)
    return max(1, min(requested, len(cfg.seasons), cpus or os.cpu_count() or 1,
                      1 + spare // per_worker))


def describe(cfg):
    workers = int(getattr(cfg, 'climate_workers', 1))
    return {'workers': workers, 'extra_memory_bytes': extra_memory(cfg),
            'text': (f'Fast: up to {workers} climate seasons at once; resolution and simulation settings stay the same.'
                     if workers > 1 else 'Fast selected; climate stays serial because spare CPU/RAM or the selected processor limits concurrency.')}
