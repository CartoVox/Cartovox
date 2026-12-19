"""Reproducible cold-process generation measurements in a disposable library.

Run with the application's Python environment, for example::

    python -m scripts.benchmark_generation --output /tmp/atlas-quick --tier quick

Each invocation creates a fresh process and refuses an existing output folder.
OS file caches are not flushed. Peak RSS is the child's process high-water mark,
including imports. ``rss-by-step.json`` also holds the memory sampled every
50 ms (the larger of resident size and, on macOS, the physical footprint)
against the progress step running at the time: the highest sample of each
step, and the step that held the whole build's highest sample.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import traceback


ROOT = Path(__file__).resolve().parents[1]


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tier', choices=('sketch', 'quick', 'full'),
                        default='quick')
    parser.add_argument('--seed', type=int, default=822666382)
    parser.add_argument('--grid', metavar='WIDTHxHEIGHT',
                        help='simulate this 2:1 grid instead of the tier default')
    parser.add_argument('--preset', help='Use the preset directly instead of a compiled brief')
    parser.add_argument('--memory-profile', choices=('standard', 'low_memory'), default='standard')
    parser.add_argument('--climate-workers', type=int, metavar='N',
                        help='solve at most N climate seasons at once (as generate.py --climate-workers)')
    parser.add_argument('--brief', type=Path)
    parser.add_argument('--heightmap', type=Path)
    parser.add_argument('--world-plate', choices=('none', 'draft', 'publication'), default='none')
    parser.add_argument('--profile', action='store_true', help='profile Python calls; adds timing overhead')
    parser.add_argument('--experiment', choices=('none', 'omit-styles', 'eager-styles'), default='none',
                        help='eager-styles measures all optional styles; omit-styles is the legacy default-policy alias')
    parser.add_argument('--implementation', choices=('reference', 'buffers', 'cache'), default='buffers')
    parser.add_argument('--portable-reference', action='store_true',
                        help='benchmark the previous portable implementation with identical settings')
    parser.add_argument('--cold-identity', action='store_true',
                        help='do not seed the checkpoint source-identity cache (pays the AST walk installed builds skip)')
    parser.add_argument('--warm-cache', type=Path,
                        default=Path(os.environ.get('CARTOVOX_BENCHMARK_CACHE')
                                     or Path.home() / '.cache' / 'cartovox-benchmark'),
                        help='persistent folder for the source-identity cache and the Matplotlib font cache')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--warm', action='store_true', help=argparse.SUPPRESS)
    return parser.parse_args()


def footprint_bytes():
    """``(now, peak)`` physical footprint on macOS, else ``(0, 0)``.

    The footprint counts pages the memory compressor holds, which resident
    size does not: on a Mac short of memory a build's resident size falls
    while it still needs every byte. The peak is the kernel's own ledger.
    """
    if sys.platform != 'darwin':
        return 0, 0
    import ctypes
    import struct
    lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    lib.mach_task_self.restype = ctypes.c_uint32
    buffer = (ctypes.c_uint64 * 64)()
    count = ctypes.c_uint32(128)
    # TASK_VM_INFO: phys_footprint at byte 144, ledger_phys_footprint_peak at 168.
    if lib.task_info(lib.mach_task_self(), 22, ctypes.byref(buffer), ctypes.byref(count)) != 0:
        return 0, 0
    raw = bytes(buffer)
    return struct.unpack_from('<Q', raw, 144)[0], struct.unpack_from('<q', raw, 168)[0]


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def provenance():
    source_hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                     for name in ('generate.py',
                                  *(p.relative_to(ROOT).as_posix()
                                    for p in sorted((ROOT / 'world').glob('*.py'))),
                                  'native/atlas_alloc/atlas_alloc.c',
                                  'scripts/generation_reference.py',
                                  'scripts/portable_generation_reference.py')}
    def git(*args):
        return subprocess.check_output(
            ['git', *args], cwd=ROOT, text=True, encoding='utf-8',
            errors='replace', stderr=subprocess.DEVNULL).strip()
    try:
        return {'source_hashes': source_hashes, 'commit': git('rev-parse', 'HEAD'), 'dirty': bool(git('status', '--porcelain')),
                'tracked_diff_sha256': hashlib.sha256(git('diff', '--binary').encode()).hexdigest(),
                'benchmark_script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    except (OSError, subprocess.CalledProcessError):
        return {'source_hashes': source_hashes, 'commit': None, 'dirty': None}


def worker(args):
    # Imports belong inside the measured child, after the parent starts its clock.
    import dataclasses
    from concurrent.futures import ThreadPoolExecutor
    from world import allocator
    from world.power_throttling import keep_full_speed
    keep_full_speed()  # as the app's server worker does
    os.environ[allocator.ENV] = '1' if args.implementation == 'cache' else '0'
    if getattr(args, 'portable_reference', False):
        from scripts.portable_generation_reference import install
        install()
    if args.implementation == 'reference':
        from scripts.generation_reference import install
        install()
    if args.implementation == 'cache' and allocator._extension() is None:
        raise RuntimeError('Build native/atlas_alloc first; refusing to time a missing cache')
    from world.brief import compile_brief, starter_brief
    from world.generation_quality import apply_atlas_finish, enforce_studio_quality
    from world.process_memory import peak_rss_mb
    from world.build_history import directory_size
    from world.progress import FULL_PIPELINE
    from generate import build_world

    output = args.output.resolve()
    world_dir = output / 'data' / 'worlds' / 'benchmark'
    world_dir.mkdir(parents=True)
    width = height = None
    if args.grid:
        try:
            width, height = (int(part) for part in args.grid.lower().split('x', 1))
        except ValueError:
            raise SystemExit('--grid expects WIDTHxHEIGHT, for example 2880x1440')
        if width < 2 or height < 1 or width != 2 * height:
            raise SystemExit('--grid expects a 2:1 grid such as 2880x1440')
    if args.preset:
        if args.brief:
            raise ValueError('Choose a preset or a brief, not both')
        from world.presets import get_preset_config
        cfg = dataclasses.replace(get_preset_config(args.preset), seed=args.seed)
        if width:
            cfg = dataclasses.replace(cfg, width=width, height=height)
        brief, messages = None, []
    else:
        brief = json.loads(args.brief.read_text(encoding='utf-8')) if args.brief else starter_brief()
        cfg, brief, messages = compile_brief(brief, seed=args.seed,
                                             width=width, height=height)
    cfg, adjustments = enforce_studio_quality(cfg, tier=args.tier)
    from contextlib import nullcontext
    from world.generation_performance import worker_limit
    from world.low_memory import resolve as resolve_memory, validate_run
    validate_run(args.memory_profile, tier=args.tier, atlas=args.world_plate != 'none')
    cfg, memory_adjustments = resolve_memory(cfg, args.memory_profile)
    adjustments.update(memory_adjustments)
    cfg = dataclasses.replace(cfg, out_dir=str(world_dir))
    if args.heightmap:
        cfg = dataclasses.replace(cfg, terrain_heightmap_path=str(args.heightmap.resolve()))
    if args.world_plate != 'none':
        cfg = apply_atlas_finish(cfg, args.world_plate)
    if brief is not None:
        write_json(world_dir / 'world_brief.json', brief)
    write_json(output / 'resolved-config.json', dataclasses.asdict(cfg))

    phase_peaks = {}
    current_phase = None
    worker_allocator = {}
    import threading
    from world.process_memory import current_rss_bytes
    sampled = {'label': 'start', 'steps': {}, 'order': [], 'timeline': []}
    sampling = threading.Event()

    def sample_rss():
        # Resident memory now, every 50 ms, filed under the step running: the
        # high-water mark alone says how much a build needed, not where.
        last_kept = 0.0
        while not sampling.wait(0.05):
            rss = max(current_rss_bytes(), footprint_bytes()[0])
            label = sampled['label']
            if label not in sampled['steps']:
                sampled['order'].append(label)
            sampled['steps'][label] = max(rss, sampled['steps'].get(label, 0))
            now = time.perf_counter()
            if now - last_kept >= 0.5:
                sampled['timeline'].append((round(now - started, 2), rss // 1024 ** 2, label))
                last_kept = now

    def progress(fraction, label):
        nonlocal current_phase
        sampled['label'] = str(label)
        worker_allocator.update(allocator.stats())
        phase = next((key for key, title, _weight in FULL_PIPELINE if label.startswith(title)), None)
        peak = round(peak_rss_mb(), 2)
        if current_phase:
            phase_peaks[current_phase] = peak
        if phase and phase != current_phase:
            current_phase = phase
        with (output / 'progress.jsonl').open('a', encoding='utf-8') as stream:
            # Process CPU (all threads) at each step: on a shared machine it
            # moves far less with load than the wall clock does.
            stream.write(json.dumps({'at_monotonic': time.monotonic(), 'fraction': fraction,
                                     'label': label, 'process_cpu_seconds': time.process_time(),
                                     'process_peak_rss_mib': peak}) + '\n')

    profiler = None
    if args.profile:
        import cProfile
        profiler = cProfile.Profile()
    from world.styles import STYLE_RENDERERS
    expected_styles = sorted(f'style_{key}.png' for key in STYLE_RENDERERS)
    started = time.perf_counter()
    sampler = threading.Thread(target=sample_rss, daemon=True)
    sampler.start()
    result = {'status': 'failed', 'tier': args.tier, 'seed': args.seed,
              'preset': args.preset, 'memory_profile': args.memory_profile,
              'climate_workers': getattr(args, 'climate_workers', None),
              'experiment': args.experiment, 'profiled': args.profile,
              'implementation': args.implementation,
              'portable_reference': bool(getattr(args, 'portable_reference', False)),
              'grid': [cfg.width, cfg.height], 'quality_adjustments': adjustments,
              'brief_messages': messages, 'world_plate': args.world_plate}
    try:
        def generate_in_worker():
            if profiler:
                profiler.enable()
            # Low memory solves one climate season at a time, as in the Studio.
            seasons = (worker_limit(1) if args.memory_profile == 'low_memory'
                       else worker_limit(args.climate_workers) if getattr(args, 'climate_workers', None)
                       else nullcontext())
            try:
                with seasons:
                    return build_world(cfg, atlas_enabled=args.world_plate != 'none',
                        prepare_deferred_atlas=True, progress_callback=progress,
                        atlas_plan={'include_world': True, 'include_continents': False,
                                    'include_regions': False, 'label_output': 'named',
                                    'quality': args.world_plate})
            finally:
                if profiler:
                    profiler.disable()
        # The desktop runs generation on a job thread. Exercise that path's
        # NumPy execution context instead of measuring only the main thread.
        with ThreadPoolExecutor(max_workers=1) as pool:
            stats = pool.submit(generate_in_worker).result()
        if args.implementation == 'cache' and not worker_allocator.get('active'):
            raise RuntimeError('The cache was not active in the generation worker')
        world_ready_seconds = round(time.perf_counter() - started, 3)
        first_use_style_seconds = {}
        if args.experiment == 'eager-styles':
            from world.styles import render_saved_derived_style
            for key in STYLE_RENDERERS:
                style_start = time.perf_counter()
                render_saved_derived_style(str(world_dir), key)
                first_use_style_seconds[key] = round(time.perf_counter() - style_start, 3)
        style_files = sorted(p.name for p in (world_dir / 'styles').glob('*.png'))
        style_state = stats.get('style_render') or {}
        deferred_keys = {row['key'] for row in style_state.get('styles', []) if row.get('state') == 'deferred'} if style_state.get('policy') == 'draw_on_first_use' else set()
        deferred_styles = sorted('style_' + key + '.png' for key in deferred_keys)
        accepted_deferred = set(deferred_styles) if args.experiment != 'eager-styles' else set()
        missing_styles = sorted(set(expected_styles) - set(style_files) - accepted_deferred)
        atlas_complete = (args.world_plate == 'none'
                          or bool((stats.get('atlas_render') or {}).get('complete')))
        result.update(status='partial' if missing_styles or not atlas_complete else 'complete',
                      build_timings=stats.get('build_timings'),
                      atlas_render=stats.get('atlas_render'),
                      style_files=style_files, missing_styles=missing_styles,
                      style_render=style_state, deferred_styles=deferred_styles,
                      world_ready_seconds=world_ready_seconds, first_use_style_seconds=first_use_style_seconds)
    except BaseException as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        traceback.print_exc()
    finally:
        sampling.set()
        sampler.join()
        steps = [{'step': label, 'max_rss_mib': round(sampled['steps'][label] / 1024 ** 2, 1)}
                 for label in sampled['order']]
        top = max(steps, key=lambda row: row['max_rss_mib'], default=None)
        write_json(output / 'rss-by-step.json', {'sample_seconds': 0.05, 'peak_step': top,
                                                  'steps': steps, 'timeline': sampled['timeline']})
        if profiler:
            profiler.disable()
            profiler.dump_stats(str(output / 'generation.prof'))
        result.update(build_call_seconds=round(time.perf_counter() - started, 3),
                      process_cpu_seconds=round(time.process_time(), 3),
                      peak_rss_mib=round(peak_rss_mb(), 2),
                      peak_footprint_mib=round(footprint_bytes()[1] / 1024 ** 2, 2),
                      process_high_water_at_phase_end_mib=phase_peaks,
                      output_bytes=directory_size(str(world_dir)),
                      worker_allocator=worker_allocator)
        write_json(output / 'worker-result.json', result)
    if result['status'] == 'complete':
        import numpy as np
        from PIL import Image
        fingerprints = {}
        for archive in sorted(world_dir.rglob('*.npz')):
            with np.load(archive, allow_pickle=False) as data:
                for key in sorted(data.files):
                    array = data[key]
                    digest = hashlib.sha256()
                    digest.update(str((array.dtype.str, array.shape)).encode())
                    digest.update(array.tobytes())
                    fingerprints[f'{archive.relative_to(world_dir).as_posix()}:{key}'] = digest.hexdigest()
        for path in sorted(world_dir.rglob('*.png')):
            with Image.open(path) as picture:
                digest = hashlib.sha256(str((picture.mode, picture.size)).encode() + picture.tobytes()).hexdigest()
                fingerprints[path.relative_to(world_dir).as_posix()] = digest
        write_json(output / 'output-fingerprints.json', fingerprints)
    return 0 if result['status'] == 'complete' else 1


def warm():
    """Fill the persistent caches an author's second build already has.

    Runs untimed, in its own process, with CARTOVOX_DATA_DIR and MPLCONFIGDIR
    pointing at the persistent warm-cache folder. The source identity is keyed
    by the source bytes, so an edited checkout recomputes it here, not in the
    measured child. Installed builds skip the walk altogether.
    """
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.font_manager  # noqa: F401  builds the font cache once
    from world import stage_checkpoint as cp
    cp._secret(create=True)
    for stage in ('terrain', 'simulation'):
        cp._process_stage_identity(stage)
    return 0


def seed_caches(args, data_dir):
    """Copy the warmed identity cache into a fresh library; return the font cache dir."""
    import shutil
    cache = args.warm_cache.expanduser().resolve()
    (cache / 'data').mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CARTOVOX_DATA_DIR=str(cache / 'data'),
               MPLCONFIGDIR=os.environ.get('MPLCONFIGDIR') or str(cache / 'matplotlib'),
               PYTHONUNBUFFERED='1')
    subprocess.run([sys.executable, '-m', 'scripts.benchmark_generation', '--output', str(args.output),
                    '--warm'], cwd=ROOT, env=env, check=True)
    if not args.cold_identity:
        data_dir.mkdir(parents=True, exist_ok=True)
        for path in (cache / 'data').glob('stage-cache.key*'):
            shutil.copy2(path, data_dir / path.name)
    return env['MPLCONFIGDIR']


def main():
    args = arguments()
    if args.worker:
        return worker(args)
    if args.warm:
        return warm()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    # The desktop app keeps Matplotlib's font cache between builds (a fresh
    # cache costs about ten seconds of font scanning) and, in a source
    # checkout, the signed checkpoint source-identity cache beside its key.
    # Both are warmed untimed in a persistent folder and seeded, so the
    # measured child pays what an author's second build pays.
    font_cache = seed_caches(args, output / 'data')
    env = dict(os.environ, CARTOVOX_DATA_DIR=str(output / 'data'),
               MPLCONFIGDIR=font_cache, PYTHONUNBUFFERED='1')
    command = [sys.executable, '-m', 'scripts.benchmark_generation',
               '--output', str(output), '--tier', args.tier, '--seed', str(args.seed),
               '--world-plate', args.world_plate, '--experiment', args.experiment,
               '--implementation', args.implementation,
               '--memory-profile', args.memory_profile, '--worker']
    if args.grid:
        command.extend(['--grid', args.grid])
    if args.preset:
        command.extend(['--preset', args.preset])
    for name in ('brief', 'heightmap'):
        path = getattr(args, name)
        if path:
            command.extend([f'--{name}', str(path.resolve())])
    if getattr(args, 'climate_workers', None):
        command.extend(['--climate-workers', str(args.climate_workers)])
    if args.profile:
        command.append('--profile')
    if args.portable_reference:
        command.append('--portable-reference')
    info = {'source': provenance(), 'python': sys.version,
            'machine': {'platform': platform.platform(), 'architecture': platform.machine(),
                        'processor': platform.processor(), 'logical_cpus': os.cpu_count()},
            'measurement': 'fresh child process; OS file caches retained',
            'identity_cache': 'cold' if args.cold_identity else 'seeded',
            'peak_scope': 'child process lifetime including imports; MiB (1024**2 bytes)',
            'input_hashes': {key: hashlib.sha256(getattr(args, key).read_bytes()).hexdigest()
                             for key in ('brief', 'heightmap') if getattr(args, key)}}
    write_json(output / 'benchmark.json', info)
    started = time.perf_counter()
    with (output / 'generation.log').open('w', encoding='utf-8') as log:
        completed = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    info.update(process_wall_seconds=round(time.perf_counter() - started, 3),
                exit_code=completed.returncode)
    result_path = output / 'worker-result.json'
    if result_path.exists():
        info['result'] = json.loads(result_path.read_text(encoding='utf-8'))
    write_json(output / 'benchmark.json', info)
    print(json.dumps({'report': str(output / 'benchmark.json'),
                      'seconds': info['process_wall_seconds'], 'exit_code': completed.returncode}))
    return completed.returncode


if __name__ == '__main__':
    raise SystemExit(main())
