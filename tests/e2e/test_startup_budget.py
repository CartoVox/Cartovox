"""Deterministic Library payload budget; wall-clock timings are evidence only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

import pytest

from scripts.startup_payload_policy import assert_library_budget

pytestmark = pytest.mark.e2e


def test_library_script_budget_and_deferred_workspaces(atlas_page, request):
    page = atlas_page.page
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    report = page.evaluate("""() => {
      // What the Library asked for before it painted: Create's sheet is
      // fetched once it has, while the page is idle.
      const paint = performance.getEntriesByName('cartovox.library.paint')[0].startTime;
      const scripts = performance.getEntriesByType('resource')
        .filter(r=>new URL(r.name).pathname.endsWith('.js') && r.startTime < paint)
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
    assert_library_budget(report["bytes"], f"runtime decoded ({target})")
    from scripts.startup_payload_policy import LIBRARY_SCRIPT_BUDGET_BYTES
    assert LIBRARY_SCRIPT_BUDGET_BYTES - report["bytes"] >= 25_000
    paths = {row['path'] for row in report['scripts']}
    for asset in ('manuscript.js', 'vendor/atlas-editor.min.js', 'chronicle.js',
                  'render-studio.js', 'world-canvas.js', 'editor.js', 'voxels.js',
                  'vendor/three.min.js', 'travel.js', 'campaign.js', 'lore-import.js',
                  'geologic-history.js', 'import-viewer.js', 'import-mosaic.js',
                  'map-exports.js', 'map-view-picture.js', 'map-dock.js', 'world-brief.js',
                  'advanced-settings.js', 'candidate-results.js', 'tectonic-director.js'):
        assert '/' + asset not in paths, f"Library eagerly loaded {asset}: {target}"
