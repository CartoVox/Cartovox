"""A disc has a hub; a flat sheet has a middle. Rebuild locations say so."""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

DISC = {"diameter_km": 2000, "rim_km": 1000, "globe_radius_km": 871.723, "rim_deg": 70}


def _said(extra=""):
    source = textwrap.dedent(f"""
        const fs = require('fs');
        const vm = require('vm');
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        {extra}
        function element(tag = 'div') {{
          const item = {{
            tag, children: [], textContent: '', className: '', id: '', value: '',
            open: false, hidden: false, disabled: false, dataset: {{}},
            listeners: {{}},
            append(...kids) {{
              for (const kid of kids) {{
                if (kid) {{
                  kid.parent = this;
                  kid.previousElementSibling = this.children[this.children.length - 1] || null;
                }}
                this.children.push(kid);
                if (kid && kid.tag === 'option' && this.value === '') this.value = kid.value || kid.textContent;
              }}
            }},
            replaceChildren(...kids) {{ this.children = []; this.append(...kids); }},
            setAttribute(key, value) {{ this[key] = String(value); }},
            addEventListener(type, handler) {{
              (this.listeners[type] ||= []).push(handler);
            }},
            querySelectorAll() {{ return []; }},
            querySelector() {{ return null; }},
          }};
          if (tag === 'option') {{
            let held = '';
            Object.defineProperty(item, 'value', {{
              get() {{ return held || item.textContent; }},
              set(value) {{
                held = String(value);
                if (item.parent && item.parent.children[0] === item) item.parent.value = held;
              }},
            }});
          }}
          return item;
        }}
        const document = {{
          createElement: tag => element(tag),
        }};
        const context = {{
          console, document, window: {{}},
          AtlasMapGeometry: geometry,
        }};
        context.globalThis = context;
        context.window = context;
        vm.createContext(context);
        vm.runInContext(fs.readFileSync({json.dumps((WEB / "rebuild-continuity.js").as_posix())}, 'utf8'), context);
        const host = element('div');
        context.AtlasRebuildContinuity.render(host, {{
          continuity: {{
            rows: [{{
              category: 'settlement', status: 'original_only', review_key: 's1',
              basis: 'Same site', changes: [],
              before: {{ id: 'C1', name: 'Alpha', tier: 'Capital', position: [22, -35] }},
              after: {{ id: 'C1', name: 'Alpha', tier: 'Capital', position: [22, -35] }},
            }}],
            counts: {{ original_only: 1 }},
            missing_settlement_groups: [],
            routes_available: true,
            radius_km: 6100,
            notice: 'n',
          }},
        }}, 'draft');
        const section = host.children[0];
        section.open = true;
        for (const handler of section.listeners.toggle || []) handler();
        const texts = [];
        const walk = item => {{
          if (!item) return;
          if (item.textContent) texts.push(item.textContent);
          (item.children || []).forEach(walk);
        }};
        walk(host);
        process.stdout.write(JSON.stringify(texts.join(' | ')));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_globe_rebuild_location_still_names_latitude():
    said = _said()
    assert "Location: 22°, -35°" in said


def test_a_disc_rebuild_location_names_the_hub_not_latitude():
    said = _said(f"""
        globalThis.AtlasContinentMaps = {{
          instance: {{ disc: () => ({json.dumps(DISC)}) }},
          discPlane: {{ where: () => '412 km from the hub, bearing 61°' }},
        }};
    """)
    lowered = said.lower()
    assert "hub" in lowered
    assert "latitude" not in lowered
    assert "22°" not in said


def test_a_flat_rebuild_location_names_the_middle_not_latitude():
    said = _said("globalThis.AtlasFlatSheet = { width_km: 6000, height_km: 3000, wraps: false };")
    lowered = said.lower()
    assert "middle" in lowered
    assert "latitude" not in lowered
    assert "22°" not in said
