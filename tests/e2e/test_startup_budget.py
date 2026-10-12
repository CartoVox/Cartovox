"""Deterministic Library payload budget; wall-clock timings are evidence only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

import pytest

pytestmark = pytest.mark.e2e


def test_library_script_budget_and_deferred_workspaces(atlas_page, request):
    page = atlas_page.page
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    report = page.evaluate("""() => {
      const scripts = performance.getEntriesByType('resource')
        .filter(r=>new URL(r.name).pathname.endsWith('.js'))
        .map(r=>({path:new URL(r.name).pathname, bytes:r.decodedBodySize}));
      return {scripts, bytes:scripts.reduce((n,r)=>n+r.bytes,0),
        paint_ms:performance.getEntriesByName('cartovox.library.paint')[0].startTime,
        viewport:{width:innerWidth,height:innerHeight}};
    }""")
    directory = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts/e2e'))
    name = re.sub(r'[^a-zA-Z0-9_.-]+', '-', request.node.nodeid)
    target = directory / name / 'startup.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + '\n')
    assert report['scripts'], 'The resource inventory must measure actual requests'
    assert all(row['bytes'] > 0 for row in report['scripts']), report
    # Raised from 3.0 MB on 2026-10-11, as in test_workspace_loading_browser.py: deliberate Delta V7 features grew it to 3.01 MB.
    assert report['bytes'] < 3_200_000, f"Library JavaScript exceeds 3.2 MB: {target}"
    paths = {row['path'] for row in report['scripts']}
    for asset in ('manuscript.js', 'vendor/atlas-editor.min.js', 'chronicle.js',
                  'render-studio.js', 'world-canvas.js', 'editor.js', 'voxels.js',
                  'vendor/three.min.js', 'travel.js', 'campaign.js', 'lore-import.js',
                  'geologic-history.js', 'import-viewer.js', 'import-mosaic.js'):
        assert '/' + asset not in paths, f"Library eagerly loaded {asset}: {target}"
