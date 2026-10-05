"""Rename where you read: one durable rename path from every Codex heading."""
from __future__ import annotations

from app_composition_probe import run_app_sections


import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = textwrap.dedent(f"""
        const rename = require({json.dumps((WEB / 'codex-rename.js').as_posix())});
        const codex = require({json.dumps((WEB / 'codex-browser.js').as_posix())});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_index_maps_every_named_thing_to_its_rename_bucket():
    result = _run("""
      const world = {
        lore: {
          realms: [{id: 'realm_1', name: 'Westmark', capital: 'Anchor'}, {name: 'Silver Run', capital: 'Hold'}],
          cultures: [{name: 'The Westfolk'}], religions: [{name: 'The Tide Faith'}],
          places_of_power: [{name: 'The Gyre', id: 'poi_2'}],
        },
        summary: {names: {
          cities: {C1: 'Anchor', C2: 'Hold', s1: 'Ford'},
          rivers: {R1: 'Silver Run'}, ranges: {M1: 'The Spine'}, oceans: {O1: 'Wide Sea'},
        }},
      };
      const regions = [{id: 'phys_0001', name: 'The Ash Barrens'}];
      const index = rename.buildIndex(world, regions);
      const pick = name => index.get(rename.normalise(name));
      return {
        realm: pick('Westmark'), capital: pick('  anchor '), town: pick('Ford'),
        culture: pick('The Westfolk'), faith: pick('The Tide Faith'), power: pick('The Gyre'),
        range: pick('The Spine'), ocean: pick('Wide Sea'), region: pick('The Ash Barrens'),
        clash: pick('Silver Run'), size: index.size,
      };
    """)
    # The generated identity is the override key, so a renamed realm can be
    # renamed again; a realm without one falls back to its name.
    assert result["realm"] == {"name": "Westmark", "bucket": "realms", "target": "realm_1", "kind": "realm"}
    assert result["capital"]["bucket"] == "cities" and result["capital"]["target"] == "C1"
    assert result["town"] == {"name": "Ford", "bucket": "cities", "target": "s1", "kind": "settlement"}
    assert result["culture"]["bucket"] == "cultures"
    assert result["faith"]["bucket"] == "religions"
    assert result["power"] == {"name": "The Gyre", "bucket": "powers", "target": "poi_2", "kind": "place of power"}
    assert result["range"]["target"] == "M1" and result["ocean"]["bucket"] == "oceans"
    assert result["region"] == {"name": "The Ash Barrens", "bucket": "regions", "target": "phys_0001", "kind": "natural region"}
    # A realm named like a river keeps the realm's path: the lore comes first.
    assert result["clash"]["bucket"] == "realms"
    assert result["size"] == 11


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_codex_images_only_come_from_this_studios_world_files():
    result = _run("""
      return {
        plan: codex.isSafeImageSrc('/api/worlds/world_ab12/file/city_plans/C1-anchor.png'),
        preview: codex.isSafeImageSrc('/api/worlds/world_ab12/plate-preview/plates/00-world.png'),
        style: codex.isSafeImageSrc('/api/worlds/world_ab12/styles/ink'),
        remote: codex.isSafeImageSrc('https://example.test/a.png'),
        data: codex.isSafeImageSrc('data:image/png;base64,AAAA'),
        traversal: codex.isSafeImageSrc('/api/worlds/../secret/file/x.png'),
        control: codex.isSafeImageSrc('/api/worlds/w\\u0001/file/x.png'),
      };
    """)
    assert result == {"plan": True, "preview": True, "style": True, "remote": False,
                      "data": False, "traversal": False, "control": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_rename_lifecycle_owns_one_delegated_listener():
    result = _run("""
      const changes = [];
      const host = {
        addEventListener(type, handler) { changes.push(['add', type]); this.handler = handler; },
        removeEventListener(type, handler) { changes.push(['remove', type, handler === this.handler]); },
        contains() { return true; },
      };
      const controller = rename.create({document: {}, state: {}, renameEntity: async () => true});
      const first = controller.init(host), second = controller.init(host);
      controller.dispose(); controller.dispose();
      return {same: first === controller && second === controller, changes,
        decorated: controller.decorate(null)};
    """)
    assert result == {"same": True, "changes": [["add", "click"], ["remove", "click", True]],
                      "decorated": 0}


def test_the_codex_wires_renames_and_capital_plans_into_its_pages():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index('src="codex-rename.js"') < index.index('src="codex-browser.js"')
    result = run_app_sections({'editing': 'compendium-editing', 'content': 'compendium-content'}, """
      window.AtlasWorldCharts=webModule('world-charts.js');
      const calls=[];let rename,browser;const host={id:'dossier'};
      window.AtlasCodexRename={create:options=>{rename=options;return {decorate:node=>calls.push(['decorate',node.id])};}};
      services.loreEditorDomain={rename:(...args)=>{calls.push(['rename',...args]);return 'saved';}};
      services.codexRenameDomain=editing.composeCodexRenameDomain();
      services.codexContentDomain={};window.AtlasCodexBrowser={create:options=>{browser=options;return {};}};
      content.composeCodexBrowserDomain();browser.decorateRenames(host);
      const saved=await rename.renameEntity('regions','r1','New Coast','Old Coast');
      return {calls,saved,shared:rename.state===state && browser.state===state};
    """)
    assert result == {'calls': [['decorate', 'dossier'], ['rename', 'regions', 'r1', 'New Coast', 'Old Coast']],
                      'saved': 'saved', 'shared': True}
    # The adjacent trusted-figure behavior tests cover sanitizer restoration.
    content = (WEB / "codex-content.js").read_text(encoding="utf-8")
    assert "function cityPlanFigure(world, capital, figures)" in content
    assert "${cityPlanFigure(world, r.capital, figures)}" in content


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_figures_are_restored_only_from_this_renders_records():
    result = _run("""
      const made = [];
      const element = tag => ({ tag, attrs: {}, children: [], className: '',
        setAttribute(k, v) { this.attrs[k] = v; }, append(...nodes) { this.children.push(...nodes); },
        replaceWith(node) { this.replaced = node; }, get textContent() { return this.text; },
        set textContent(v) { this.text = v; }, parentElement: null, tagName: tag.toUpperCase(),
        childNodes: [] });
      const doc = { createElement: tag => { const n = element(tag); made.push(n); return n; } };
      const links = [];
      const link = (href) => { const n = element('a'); n.attrs.href = href;
        n.getAttribute = k => n.attrs[k]; n.removeAttribute = k => { delete n.attrs[k]; }; links.push(n); return n; };
      const fragment = { querySelectorAll: () => links };
      const controller = codex.create({ document: doc, state: {}, escapeHtml: v => v });
      link('#atlas-figure-0'); link('#atlas-figure-1'); link('#atlas-figure-7');
      controller.restoreFigures(fragment, [
        { src: '/api/worlds/w1/plate-preview/city_plans/C1.png?w=720', alt: 'Plan', caption: 'A plan' },
        { src: 'https://evil.test/x.png', alt: 'Remote' },
      ]);
      return {
        first: links[0].replaced ? { tag: links[0].replaced.tag, img: links[0].replaced.children[0].attrs,
          caption: links[0].replaced.children[1]?.text } : null,
        remote: links[1].attrs.href === undefined && !links[1].replaced,
        unknown: links[2].attrs.href === undefined && !links[2].replaced,
      };
    """)
    assert result["first"]["tag"] == "figure"
    assert result["first"]["img"] == {"src": "/api/worlds/w1/plate-preview/city_plans/C1.png?w=720",
                                      "alt": "Plan", "loading": "lazy"}
    assert result["first"]["caption"] == "A plan"
    assert result["remote"] is True and result["unknown"] is True
