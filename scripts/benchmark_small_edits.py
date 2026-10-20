"""Serial paired small-edit measurements in a new disposable library.

Each tier builds one normal committed world with one Draft world plate, then
restores those exact inputs at the same path for each implementation and edit.
Reference disables only publication reuse; simulation and plate checkpoints
remain in both paths. Cold-process and repeated warm calls are recorded
separately. OS caches are retained; no cache purge or concurrent runs are used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import traceback

from scripts.benchmark_generation import provenance, write_json

ROOT = Path(__file__).resolve().parents[1]
CASES = ('rename', 'road', 'rail', 'realm', 'terrain', 'noop')


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tiers', nargs='+', choices=('sketch','quick','full'), default=['sketch','quick','full'])
    parser.add_argument('--cases', nargs='+', choices=CASES, default=list(CASES))
    parser.add_argument('--seed', type=int, default=822666382)
    parser.add_argument('--resume', action='store_true', help='continue this packet with identical world source hashes')
    parser.add_argument('--profile', action='store_true', help='profile edit calls in their worker thread; adds timing overhead')
    parser.add_argument('--reference', choices=('publication', 'ridge', 'current'), default='publication',
                        help='compare publication reuse or the exact original ridge-symbol search')
    parser.add_argument('--source-world', type=Path,
                        help='copy an existing benchmark world; requires exactly one tier')
    parser.add_argument('--source-data-root', type=Path,
                        help='isolated benchmark installation that signed the source checkpoints')
    parser.add_argument('--local-terrain', action='store_true',
                        help='use the Studio local-rebuild path for the terrain case')
    parser.add_argument('--terrain-site', choices=('cradle','interior'), default='cradle',
                        help='retain the historical coastal case or measure an inland small edit')
    parser.add_argument('--worker', choices=('generate', *CASES), help=argparse.SUPPRESS)
    parser.add_argument('--tier', choices=('sketch','quick','full'), help=argparse.SUPPRESS)
    parser.add_argument('--implementation', choices=('reference','reuse'), default='reuse', help=argparse.SUPPRESS)
    return parser.parse_args()


def files(root):
    """Disk writes, independent of content equality (times plus sizes)."""
    return {path.relative_to(root).as_posix():(path.stat().st_mtime_ns, path.stat().st_size)
            for path in root.rglob('*') if path.is_file()
            and path.relative_to(root).parts[0] not in {'.stage-cache','snapshots','revisions'}}


def stable(value, path=()):
    """Content with only known run bookkeeping removed, including local solves."""
    if isinstance(value, dict):
        ignored = {'build_timings','updated_at','created_at','saved_at','checked_at','written_at',
                   'rendered_at','build_seconds','elapsed_seconds','total_seconds'}
        if 'label_audit' in path: ignored |= {'seconds','peak_rss_mb','stage_total_seconds'}
        if path[:2] == ('atlas_render','memory'): ignored |= {'available_bytes','budget_bytes','budget_gb','lines'}
        if (path in {('coastal_forms',),('coastal_erosion',),('coastal_deposits',)}
                or path[:2] in {('local_rebuild','solves'),('moisture_provenance','local_solves')}):
            ignored.add('seconds')
        return {key:stable(item,(*path,key)) for key,item in value.items() if key not in ignored}
    if isinstance(value, list): return [stable(item,path) for item in value]
    return value


def outputs(root):
    """Exact numeric/pixel outputs and stable names/geometry/reference data."""
    import numpy as np
    from PIL import Image
    result = {}
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.relative_to(root).parts[0] in {'.stage-cache','snapshots','revisions'}: continue
        name = path.relative_to(root).as_posix()
        if path.suffix == '.npz':
            with np.load(path, allow_pickle=False) as archive:
                for key in sorted(archive.files):
                    array = archive[key]
                    result[f'{name}:{key}'] = hashlib.sha256(str((array.shape,array.dtype.str)).encode()+array.tobytes()).hexdigest()
        elif path.suffix.lower() in {'.png', '.webp'}:
            with Image.open(path) as picture:
                result[name] = hashlib.sha256(str((picture.mode,picture.size)).encode()+picture.tobytes()).hexdigest()
        elif name in {'world_summary.json','world_lore.json','atlas_source.json','city_plans/city_plans.json','divisions.json'} or path.suffix == '.geojson':
            result[name] = hashlib.sha256(json.dumps(stable(json.loads(path.read_text(encoding='utf-8'))), sort_keys=True).encode()).hexdigest()
        elif path.suffix == '.md' and '/novels/' not in name:
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def edit(summary, case):
    first, second = summary['cradles'][:2]
    lat, lon = float(first['lat']), float(first['lon'])
    middle = [(lon + float(second['lon']))/2 + 1.5, (lat + float(second['lat']))/2]
    if case in {'road','rail'}:
        return {'feature_removals':[{'id':'edit_v6_transport', 'domain':'settlement', 'action':'draw',
            'feature_type':'railway' if case == 'rail' else 'road',
            'name':'V6 measured route', 'road_class':'mainline' if case == 'rail' else 'royal',
            'points':[[lon,lat],middle,[float(second['lon']),float(second['lat'])]],
            'lat':middle[1], 'lon':middle[0]}]}
    if case == 'realm':
        return {'feature_removals':[{'id':'edit_v6_realm','domain':'settlement','feature_type':'realm','action':'remove','lat':lat,'lon':lon}]}
    if case == 'terrain':
        return {'elevation_nudges':[{'id':'edit_v6_ground','mode':'delta','lat':lat,'lon':lon,'radius_km':300,'delta_m':400}]}
    return {}


def interior_edit(world_dir):
    """A deterministic inland edit, selected outside the measured call."""
    import numpy as np
    with np.load(world_dir / 'world_data.npz', allow_pickle=False) as saved:
        land = saved['land'].astype(bool)
        elevation = saved['elevation']
        ice = saved['ice_fraction'] > 0
    height, width = land.shape
    depth, inner = np.zeros(land.shape), land.copy()
    for step in range(1, min(height, width) // 2 + 1):
        if not inner.any():
            break
        depth[inner] = step
        inner = inner & np.roll(inner, 1, 0) & np.roll(inner, -1, 0) \
            & np.roll(inner, 1, 1) & np.roll(inner, -1, 1)
    latitude = (90 - (np.arange(height) + .5) * 180 / height)[:, None]
    eligible = land & ~ice & (np.abs(latitude) < 55) & (elevation > 100) & (elevation < 1200)
    if not eligible.any():
        raise ValueError('This benchmark world has no eligible interior lowland')
    row, col = np.unravel_index(np.argmax(np.where(eligible, depth, -1)), land.shape)
    return {'elevation_nudges':[{'id':'v11_interior_ground','mode':'delta',
        'lat':float(latitude[row,0]), 'lon':-180 + (float(col) + .5) * 360 / width,
        'radius_km':150, 'delta_m':400}]}


def validate_outputs(root, stats, *, require_atlas=True):
    from world.styles import STYLE_RENDERERS
    state = stats.get('style_render') or {}
    deferred = {row['key'] for row in state.get('styles', []) if row.get('state') == 'deferred'} \
        if state.get('policy') == 'draw_on_first_use' else set()
    expected = [f'styles/style_{key}.png' for key in STYLE_RENDERERS if key not in deferred]
    expected += ['world_data.npz','01_relief.png','03_globes.png','12_civilisation.png','20_landmarks_routes.png','vectors_bundle.zip']
    missing = [name for name in expected if not (root / name).is_file()]
    if missing: raise RuntimeError('Incomplete publication outputs: ' + ', '.join(missing))
    if require_atlas and not (stats.get('atlas_render') or {}).get('complete'):
        raise RuntimeError('Rebuilt atlas is incomplete')


def worker(args):
    # The desktop executes generation/rebuild on a job thread.
    from concurrent.futures import ThreadPoolExecutor
    from world.process_memory import peak_rss_mb
    from world.publication_reuse import PublicationReuse
    tier_dir = args.output.resolve() / args.tier
    live = tier_dir / 'live'
    if args.implementation == 'reference':
        if args.reference == 'publication':
            PublicationReuse.can_keep = lambda *_args, **_kwargs: False
        else:
            from scripts.ridge_selection_reference import install
            install()
    result = {'status':'failed','case':args.worker,'tier':args.tier,'implementation':args.implementation,'calls':[]}
    try:
        if args.worker == 'generate':
            import dataclasses
            from world.brief import compile_brief, starter_brief
            from world.generation_quality import enforce_studio_quality, apply_atlas_finish
            from generate import build_world
            live.mkdir(parents=True)
            cfg, brief, _ = compile_brief(starter_brief(), seed=args.seed)
            cfg, _ = enforce_studio_quality(cfg, tier=args.tier)
            cfg = apply_atlas_finish(dataclasses.replace(cfg,out_dir=str(live)), 'draft')
            write_json(live / 'world_brief.json', brief)
            with ThreadPoolExecutor(max_workers=1) as pool:
                stats = pool.submit(build_world, cfg, atlas_enabled=True,
                    atlas_plan={'include_world':True,'include_continents':False,'include_regions':False,
                                'quality':'draft','label_output':'named'}).result()
            validate_outputs(live,stats)
            result.update(grid=[cfg.width,cfg.height], build_timings=stats['build_timings'])
        else:
            from world.override import resimulate_with_overrides, get_world_overrides, _merge_overrides
            from world.deferred_atlas import render_saved_atlas_variants
            summary = json.loads((live / 'world_summary.json').read_text(encoding='utf-8'))
            change = (interior_edit(live) if args.worker == 'terrain' and args.terrain_site == 'interior'
                      else edit(summary,args.worker))
            result['submitted_edit'] = change
            incoming = _merge_overrides(get_world_overrides(str(live)), change)
            for repeat in range(2):
                before = files(live)
                logs = []
                def run():
                    if args.worker == 'rename':
                        from studio_routes.world_mutations import lock_names
                        lock_names(str(live), [{'entity_id':'cities:C1','selected':'V6 Newhaven'}])
                        if (summary.get('atlas_render') or {}).get('requested'):
                            refresh = render_saved_atlas_variants(str(live), label_output='named', log_callback=logs.append)
                            if refresh.get('stopped'): raise RuntimeError('Label refresh stopped')
                        # Publication rebuild under the retained locked name,
                        # with ordinary checkpoint logic in both paired paths.
                    return resimulate_with_overrides('benchmark',args.seed,'balanced',incoming,
                        output_dir=str(live),register=False,merge_existing=False,
                        name_continuity=True,log_callback=logs.append,
                        local=args.local_terrain and args.worker == 'terrain')
                started = time.perf_counter()
                if args.profile:
                    import cProfile
                    profiler = cProfile.Profile()
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        stats = pool.submit(profiler.runcall, run).result()
                    profiler.dump_stats(str(tier_dir / f'{args.worker}-{args.implementation}-{repeat}.prof'))
                else:
                    with ThreadPoolExecutor(max_workers=1) as pool: stats = pool.submit(run).result()
                seconds = time.perf_counter() - started
                after = files(live)
                rewritten = sorted(name for name,row in after.items() if before.get(name) != row)
                result['calls'].append({'temperature':'cold-process' if not repeat else 'warm-repeat',
                    'seconds':round(seconds,3),'build_timings':stats.get('build_timings'),
                    'peak_process_rss_mib':round(peak_rss_mb(),2),
                    'rewritten_files':rewritten,'rewritten_bytes':sum(after[name][1] for name in rewritten),
                    'removed_files':sorted(set(before)-set(after)),
                    'scope':('local' if any('solves that area again' in line for line in logs)
                             and not any('simulating the whole world' in line for line in logs)
                             else 'checkpoint' if any('starts at the names' in line for line in logs)
                             else 'whole'),
                    'reuse_and_fallback': [line for line in logs if any(word in line for word in ('kept','starts at','simulating','drawing','unchanged'))]})
                write_json(tier_dir / f'{args.worker}-{args.implementation}-outputs-{repeat}.json', outputs(live))
                validate_outputs(live,stats,require_atlas=bool((summary.get('atlas_render') or {}).get('requested')))
        result['status'] = 'complete'
    except BaseException as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        traceback.print_exc()
    finally:
        result['peak_process_rss_mib'] = round(peak_rss_mb(),2)
        write_json(tier_dir / f'{args.worker}-{args.implementation}.json', result)
    return 0 if result['status'] == 'complete' else 1


def main():
    args = arguments()
    if args.worker: return worker(args)
    root = args.output.resolve()
    if not args.resume: root.mkdir(parents=True, exist_ok=False)
    report = {'source':provenance(), 'python':sys.version, 'platform':platform.platform(),
        'seed':args.seed,'tiers':args.tiers,'cases':args.cases,
        'measurement':'serial fresh process per edit and implementation; repeated call within it; OS caches retained',
        'peak_scope':'process lifetime high-water including imports and prior calls; not a per-call delta',
        'reference':{'publication':'same simulation/plate checkpoints with only publication-product reuse disabled',
                     'ridge':'exact original last-300 ridge-symbol search; publication reuse enabled in both paths',
                     'current':'current production path; no implementation substitution'}[args.reference],
        'comparison':args.reference,
        'local_terrain':args.local_terrain,
        'terrain_site':args.terrain_site,
        'source_world':str(args.source_world.resolve()) if args.source_world else None,
        'source_data_root':str(args.source_data_root.resolve()) if args.source_data_root else None,
        'profiled':args.profile,
        'profile_note':'Profiled wall times include cProfile overhead and are not latency measurements.' if args.profile else None,
        'results':[]}
    report['source']['small_edit_script_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report['source']['ridge_reference_sha256'] = hashlib.sha256((ROOT / 'scripts/ridge_selection_reference.py').read_bytes()).hexdigest()
    snapshot = ROOT / 'benchmark-source-snapshot.json'
    if snapshot.is_file():
        report['source']['snapshot'] = json.loads(snapshot.read_text(encoding='utf-8'))
    if args.resume:
        previous = json.loads((root / 'benchmark.json').read_text(encoding='utf-8'))
        if previous['source']['source_hashes'] != report['source']['source_hashes']:
            raise ValueError('World source changed; start a new packet for comparable checkpoints')
        if (any(previous.get(key, False) != report[key] for key in ('seed','tiers','cases','profiled','local_terrain'))
                or any(previous.get(key) != report[key] for key in ('source_world','source_data_root'))
                or previous.get('terrain_site','cradle') != args.terrain_site
                or previous.get('comparison', 'publication') != args.reference):
            raise ValueError('Packet settings changed; start a new packet')
        report['results'] = [row for row in previous['results'] if not any(row['output_differences'].values())]
    write_json(root / 'benchmark.json', report)
    def child(tier, case, implementation):
        tier_dir = root / tier
        env = dict(os.environ, CARTOVOX_DATA_DIR=str(args.source_data_root.resolve() if args.source_data_root else root / 'data'), MPLCONFIGDIR=str(root / 'matplotlib'), PYTHONUNBUFFERED='1', PYTHONUTF8='1')
        command = [sys.executable,'-m','scripts.benchmark_small_edits','--output',str(root),
                   '--tier',tier,'--worker',case,'--implementation',implementation,'--seed',str(args.seed),
                   '--reference', args.reference]
        if args.profile:
            command.append('--profile')
        if args.local_terrain:
            command.append('--local-terrain')
        command.extend(['--terrain-site',args.terrain_site])
        started = time.perf_counter()
        with (tier_dir / f'{case}-{implementation}.log').open('w',encoding='utf-8') as log:
            code = subprocess.run(command, cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
        print(json.dumps({'tier':tier,'case':case,'implementation':implementation,
                          'process_seconds':round(time.perf_counter()-started,3),'exit_code':code}),flush=True)
        if code: raise RuntimeError(f'{tier}/{case}/{implementation} failed; inspect its saved log')
        return json.loads((tier_dir / f'{case}-{implementation}.json').read_text(encoding='utf-8'))
    try:
        if args.source_world and len(args.tiers) != 1:
            raise ValueError('--source-world requires exactly one tier')
        if bool(args.source_world) != bool(args.source_data_root):
            raise ValueError('--source-world requires its explicit isolated --source-data-root')
        if args.source_world and not args.source_world.resolve().is_relative_to(
                args.source_data_root.resolve() / 'worlds'):
            raise ValueError('Source world must be inside the benchmark installation worlds folder')
        for tier in args.tiers:
            tier_dir = root / tier; tier_dir.mkdir(exist_ok=args.resume)
            live, template = tier_dir / 'live', tier_dir / 'template'
            if not (args.resume and template.is_dir()):
                if args.source_world:
                    from world.manifest import read_json
                    from world.generation_quality import tier_for_grid
                    source = args.source_world.resolve()
                    if root.is_relative_to(source) or source.is_relative_to(root):
                        raise ValueError('Source world and benchmark output must be separate')
                    cfg = read_json(str(source / 'world_config.json'), {})
                    if tier_for_grid(cfg.get('width')) != tier or cfg.get('seed') != args.seed:
                        raise ValueError('Source world seed/tier does not match the benchmark')
                    shutil.copytree(source, live)
                else:
                    child(tier, 'generate', 'reuse')
                shutil.copytree(live, template)
            for case in args.cases:
                if any(row['tier'] == tier and row['case'] == case for row in report['results']): continue
                pair = []
                implementations = ('reuse',) if args.reference == 'current' else ('reference','reuse')
                for implementation in implementations:
                    shutil.rmtree(live); shutil.copytree(template, live)
                    pair.append(child(tier,case,implementation))
                differences = {}
                for repeat in range(2) if len(pair) == 2 else ():
                    a,b = (json.loads((tier_dir / f'{case}-{implementation}-outputs-{repeat}.json').read_text(encoding='utf-8'))
                           for implementation in ('reference','reuse'))
                    differences[str(repeat)] = sorted(key for key in set(a)|set(b) if a.get(key)!=b.get(key))
                report['results'].append({'tier':tier,'case':case,'pair':pair,'output_differences':differences})
                write_json(root / 'benchmark.json', report)
                if any(differences.values()): raise RuntimeError(f'{tier}/{case}: paired outputs differ; inspect benchmark.json')
        report['status'] = 'complete'
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        traceback.print_exc()
    finally:
        write_json(root / 'benchmark.json',report)
    return 0 if report['status'] == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(main())
