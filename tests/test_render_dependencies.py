"""Registered reads must declare pixel inputs or operational preparation reads."""
from dataclasses import replace
import builtins
import io
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from world import render_cache
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.storage import classify_path
from world.upsample import SCALED_VIEW_REGISTRY, FIELD_RESAMPLING, render_scaled_source


@pytest.fixture(scope='module')
def rendered_world(tmp_path_factory):
    from generate import build_world
    from world.config import CONFIG
    root = tmp_path_factory.mktemp('render-dependencies')
    build_world(replace(CONFIG, seed=7, width=96, height=48, out_dir=str(root),
        moisture_iterations=20, current_iterations=40, erosion_passes=1,
        n_cradles=4, n_secondary=6, n_towns=40), atlas_enabled=False)
    # Supply optional generation-era fields absent from this modern fixture,
    # so every registered view reaches its renderer, even legacy source recipes.
    archive = root / 'world_data.npz'
    with np.load(archive) as source:
        fields = {name:source[name] for name in source.files}
    for spec in SCALED_VIEW_REGISTRY.values():
        for field in spec.get('required_fields', ()):
            if field not in fields:
                dtype = np.int32 if FIELD_RESAMPLING.get(field) == 'categorical' else np.float32
                fields[field] = np.zeros((48,96), dtype=dtype)
        for name in spec.get('required_files', ()):
            path = root / name
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({}))
    np.savez_compressed(archive, **fields)
    summary = json.loads((root / 'world_summary.json').read_text())
    # Maritime views need a port that can actually reach the sea, so mark
    # the first settlement with open sea beside it rather than any capital.
    sea = ~fields['land'] & ~fields['lake']
    def coastal(row):
        # Open sea on a side, not only a corner: corner-crossing is no access.
        r, c = int(row['row']), int(row['col'])
        sides = [(r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)]
        return any(0 <= y < sea.shape[0] and sea[y, x % sea.shape[1]] for y, x in sides)
    candidates = [row for key in ('cradles', 'secondary_centres', 'towns')
                  for row in summary.get(key) or [] if coastal(row)]
    assert candidates, 'fixture world needs a coastal settlement'
    candidates[0]['port'] = True
    (root / 'world_summary.json').write_text(json.dumps(summary))
    return root


def trace_reads(monkeypatch, root):
    observed = set()
    def recording(original):
        def read(path, mode='r', *args, **kwargs):
            if isinstance(path, (str, bytes, os.PathLike)) and 'r' in str(mode):
                actual = Path(os.fsdecode(path)).resolve()
                if actual.is_relative_to(root.resolve()):
                    relative = str(actual.relative_to(root.resolve()))
                    if classify_path(relative) != 'derived_cache':
                        observed.add(relative)
            return original(path, mode, *args, **kwargs)
        return read
    monkeypatch.setattr(builtins, 'open', recording(builtins.open))
    monkeypatch.setattr(io, 'open', recording(io.open))
    return observed


@pytest.mark.parametrize('view', sorted(SCALED_VIEW_REGISTRY))
def test_registered_renderer_reads_only_declared_inputs(rendered_world, view, monkeypatch, tmp_path):
    root = tmp_path / 'world'
    root.mkdir()
    # A fresh world path defeats memoized source loaders and site indexes.
    for path in rendered_world.iterdir():
        if path.is_file() and path.suffix in {'.json', '.geojson', '.npz'}:
            shutil.copyfile(path, root / path.name)
    untraced_open = io.open
    archive_before = (root / 'world_data.npz').read_bytes()
    observed = trace_reads(monkeypatch, root)
    if SCALED_VIEW_REGISTRY[view]['renderer'] == 'dynamic':
        spec = dynamic_map_spec(str(root), view)
        assert spec is not None, f'{view} needs additional fixture inputs'
        variants = [row['key'] for row in spec.get('variants', ())] or [None]
    else:
        variants = [row["key"] for row in SCALED_VIEW_REGISTRY[view].get("variants", ())] or [None]
    choices = {}
    parameters = ({row['key']: row for row in spec.get('parameters', ())}
                  if SCALED_VIEW_REGISTRY[view]['renderer'] == 'dynamic' else {})
    if 'compare_species' in parameters:
        # A habitat comparison needs a second species (4db6f343); the
        # default, 'none', asks the reader to choose one.
        first = parameters['species'].get('default')
        choices['compare_species'] = next(
            row['key'] for row in parameters['compare_species']['options']
            if row['key'] not in ('none', first))
    render_cache.clear(str(root))
    for variant in variants:
        if SCALED_VIEW_REGISTRY[view]['renderer'] == 'dynamic':
            body = render_dynamic_map(str(root), view, variant=variant, **choices)
        else:
            path = render_scaled_source(str(root), view, 1, variant=variant)
            with untraced_open(path, 'rb') as handle:
                body = handle.read()
        assert body and body.startswith(b'\x89PNG'), view
    # Presentation participates separately through the look token.
    declared = (set(render_cache.view_files(view))
                | set(render_cache.view_preparation_files(view)) | {'presentation.json'})
    assert observed <= declared, f'{view} reads undeclared inputs: {sorted(observed - declared)}'
    assert (root / 'world_data.npz').read_bytes() == archive_before
