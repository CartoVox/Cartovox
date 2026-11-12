"""Faiths of the realms: one faith given to many realms, from a list or the map."""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world.town_services import faith_of

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def test_a_faith_the_realm_follows_comes_before_the_question_named_after_it():
    lore = {"religions": [
        {"id": "faith_q", "name": "Faith question for Amber March"},
        {"id": "faith_sun", "name": "The Sun Choir", "followers": ["Amber March"], "canon_status": "author_canon"},
    ]}
    assert faith_of(lore, {"name": "Amber March"})["id"] == "faith_sun"
    assert faith_of(lore, {"name": "Salt Coast"})["id"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_ticked_realms_follow_the_faith_and_leave_their_old_one():
    module = (ROOT / "web" / "lore-editor.js").as_posix()
    script = textwrap.dedent(f"""
        const lore = require({json.dumps(module)});
        const nodes = new Map();
        const node = id => {{
          if (!nodes.has(id)) nodes.set(id, {{id, value: '', innerHTML: '', textContent: '', style: {{}}, dataset: {{}}, options: [],
            classList: {{toggle() {{}}}}, querySelectorAll() {{ return []; }}, setAttribute(name, value) {{ this[name] = value; }},
            addEventListener() {{}}, removeEventListener() {{}}}});
          return nodes.get(id);
        }};
        const saved = [];
        const fetch = async (url, options = {{}}) => {{
          if (options.method === 'PATCH') {{
            const body = JSON.parse(options.body); saved.push(body.overrides);
            return {{ok: true, status: 200, json: async () => ({{overrides: body.overrides, revision: 'r2'}})}};
          }}
          if (url.includes('/cell')) return {{ok: true, json: async () => ({{civilization: {{realm: 'Salt Coast'}}}})}};
          if (url.endsWith('/lore_overrides')) return {{ok: true, json: async () => ({{overrides: {{}}, revision: 'r1'}})}};
          return {{ok: true, json: async () => ({{name: 'W', lore: state.activeWorldData.lore}})}};
        }};
        const state = {{activeWorldId: 'w1', activeWorldData: {{lore: {{
          timeline: [], realms: [{{name: 'Amber March'}}, {{name: 'Salt Coast'}}, {{name: 'High Fells'}}],
          religions: [{{id: 'faith_old', name: 'The Old Rite', followers: ['Salt Coast', 'High Fells']}},
                      {{id: 'faith_sun', name: 'The Sun Choir', followers: []}}],
        }}}}}};
        const announced = [];
        const editor = lore.create({{document: {{getElementById: node}}, state, fetch, elements: {{activeWorldTitle: {{}}}},
          announceInteraction: (kind, title) => announced.push(title), setTimeout: () => {{}}}});
        (async () => {{
          await editor.load();
          node('le-faith-select').value = 'faith_sun';
          editor.fillFaithTool(true);
          editor.tickFaithRealm('Amber March', true);
          await editor.pickFaithRealm({{lat: 1, lon: 2}});
          const listed = (node('le-faith-realms').innerHTML.match(/checked/g) || []).length;
          await editor.applyFaith(null);
          process.stdout.write(JSON.stringify({{religions: saved.pop()?.religions, listed, announced}}));
        }})();
    """)
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    assert result["listed"] == 2
    assert result["religions"]["faith_sun"]["followers"] == ["Amber March", "Salt Coast"]
    # Salt Coast now follows the Sun Choir only; High Fells keeps the Old Rite.
    assert result["religions"]["faith_old"]["followers"] == ["High Fells"]
    assert "Salt Coast ticked" in result["announced"]
