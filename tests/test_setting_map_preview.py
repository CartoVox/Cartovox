"""Two quick maps of one seed for an Advanced setting: now, and changed."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from studio_routes.registry import dispatch_exact_route
from world.config import LIMITS, SETTING_CHOICES
from world.setting_preview import MAP_FIELDS, MAP_GRID, changed_value, map_pair

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def test_twenty_settings_each_with_a_clear_change():
    assert len(MAP_FIELDS) == len(set(MAP_FIELDS)) == 20
    assert MAP_GRID == (60, 30)
    for name in MAP_FIELDS:
        assert name in LIMITS or name in SETTING_CHOICES or name == "center_continents", name
    assert changed_value("center_continents", True) is False
    assert changed_value("n_plates", 15) == 64
    assert changed_value("target_land_fraction", 0.9) < 0.9
    assert changed_value("land_relief", "generated") != "generated"


def test_the_pair_is_now_and_changed_and_an_authored_change_is_shown_against_the_preset():
    pair = map_pair("n_plates", {"overrides": {}})
    assert pair["grid"] == [60, 30] and pair["kind"] == "step"
    assert (pair["now"]["value"], pair["changed"]["value"]) == (15, 64)
    assert pair["now"]["thumbnail"] and pair["now"]["thumbnail"] != pair["changed"]["thumbnail"]
    authored = map_pair("n_plates", {"overrides": {"n_plates": 30}})
    assert authored["kind"] == "preset"
    assert (authored["now"]["value"], authored["changed"]["value"]) == (30, 15)
    # Asked again, the pair comes from the cache.
    again = map_pair("n_plates", {"overrides": {"n_plates": 30}})
    assert again["now"]["thumbnail"] == authored["now"]["thumbnail"]


def test_the_route_reads_the_build_inputs_and_refuses_what_it_cannot_draw():
    answer = dispatch_exact_route("POST", "/api/setting-preview/map",
                                  body={"field": "center_continents", "seed": 7, "overrides": {}})
    assert answer.status == 200 and answer.body["seed"] == 7
    assert answer.body["now"]["value"] is True and answer.body["changed"]["value"] is False
    assert dispatch_exact_route("POST", "/api/setting-preview/map",
                                body={"field": "rainfall_scale"}).status == 404
    assert dispatch_exact_route("POST", "/api/setting-preview/map",
                                body={"field": "n_plates", "seed": True}).status == 400
    help_meta = dispatch_exact_route("GET", "/api/settings-help", query={}).body
    assert help_meta["map_previewable"] == list(MAP_FIELDS)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_open_explanation_gains_preview_and_draws_the_pair_once():
    module = (ROOT / "web" / "setting-map-preview.js").as_posix()
    script = textwrap.dedent(f"""
      const preview = require({json.dumps(module)});
      const made = [];
      const element = cls => {{
        const node = {{ className: cls, innerHTML: '', children: [], dataset: {{}},
          append(child) {{ this.children.push(child); }},
          querySelector(selector) {{
            if (selector === '.setting-map-preview') return this.children[0] || null;
            if (selector === '.setting-help-body') return body;
            if (selector === '.setting-map-result') return result;
            return null;
          }} }};
        made.push(node);
        return node;
      }};
      const result = {{ innerHTML: '' }};
      const body = element('setting-help-body');
      const details = {{ dataset: {{ help: 'n_plates' }}, querySelector: () => body,
        ownerDocument: {{ createElement: () => element('') }} }};
      const state = {{ settingsHelpMeta: {{ map_previewable: ['n_plates'] }}, settingsPreset: 'balanced',
        settingsSchema: [{{ fields: [{{ name: 'land_relief', choices: [{{ value: 'flat', label: 'Flat' }}] }}] }}] }};
      preview.offer(details, state);
      preview.offer(details, state);
      const offered = body.children.length;
      const button = body.children[0].innerHTML.includes('data-setting-map-preview="n_plates"');
      let calls = 0;
      const fetch = async (url, options) => {{
        calls += 1;
        const sent = JSON.parse(options.body);
        return {{ ok: true, json: async () => ({{ available: true, kind: 'step', seed: sent.seed,
          now: {{ value: 15, thumbnail: 'data:image/jpeg;base64,QQ==', land_pct: 30, continents: 3, islands: 9 }},
          changed: {{ value: 64, thumbnail: 'data:image/jpeg;base64,Qg==', land_pct: 30, continents: 5, islands: 12 }} }}) }};
      }};
      const slot = {{ querySelector: () => result }};
      const context = {{ state, fetch, inputs: {{ overrides: {{}} }},
        document: {{ getElementById: () => ({{ value: '42' }}) }} }};
      (async () => {{
        const first = await preview.show(slot, 'n_plates', context);
        await preview.show(slot, 'n_plates', context);
        process.stdout.write(JSON.stringify({{ offered, button, calls, seed: first.seed,
          html: result.innerHTML, choice: preview.valueText(state, 'land_relief', 'flat') }}));
      }})();
    """)
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    assert data["offered"] == 1 and data["button"] and data["calls"] == 1 and data["seed"] == 42
    assert "Now" in data["html"] and "Changed" in data["html"] and "base64,QQ==" in data["html"]
    assert data["choice"] == "Flat"
