"""A disc and a flat sheet have no parallel. The scale's name says so."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def _label(lat):
    source = f"""
      const scale = require({json.dumps((WEB / "map-scale.js").as_posix())});
      const nodes = {{}};
      const make = (id) => {{
        const item = {{
          id, hidden: true, dataset: {{}}, style: {{}}, childElementCount: 0,
          children: [], attrs: {{}}, textContent: '',
          querySelector(sel) {{
            this._kids ??= {{}};
            if (!this._kids[sel]) this._kids[sel] = make(sel);
            return this._kids[sel];
          }},
          replaceChildren(...kids) {{ this.children = kids; this.childElementCount = kids.length; }},
          setAttribute(key, value) {{ this.attrs[key] = String(value); }},
          getAttribute(key) {{ return this.attrs[key]; }},
          appendChild(kid) {{ nodes[kid.id] = kid; }},
        }};
        if (id) nodes[id] = item;
        return item;
      }};
      make('map-container');
      make('map-viewport');
      make('world-readout-line');
      const doc = {{
        getElementById: id => nodes[id] || null,
        createElement: () => make(''),
      }};
      const win = {{
        addEventListener() {{}}, removeEventListener() {{}},
        requestAnimationFrame: fn => {{ fn(); return 1; }},
      }};
      const api = scale.create(doc, win);
      api.useMeasurer(() => ({{ kmPerPixel: 10, lat: {lat} }}));
      api.refresh();
      const bar = nodes['map-distance-scale'];
      process.stdout.write(JSON.stringify(bar ? bar.getAttribute('aria-label') : null));
    """
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_globe_scale_still_names_the_parallel():
    label = _label("0")
    assert "parallel" in label
    assert "equator" in label


def test_a_scale_with_no_parallel_does_not_name_a_parallel_or_the_equator():
    label = _label("NaN")
    assert label
    lowered = label.lower()
    assert "parallel" not in lowered
    assert "equator" not in lowered
    assert "latitude" not in lowered
