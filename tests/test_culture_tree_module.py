"""The culture tree lists branches that fold and answer the Compendium search."""

import json

from node_helpers import WEB, run_commonjs

TREE = {
    "cultures": {
        "nodes": [
            {"id": "culture_1", "name": "Seed People", "demonym": "Seeder",
             "archetype": "fishers", "environment": "coast", "parent": "", "depth": 0},
            {"id": "culture_2", "name": "Harbour Kin", "demonym": "Kin",
             "archetype": "traders", "environment": "port", "parent": "", "depth": 0},
            {"id": "culture_author_1", "name": "Net Menders", "authored": True,
             "parent": "culture_2", "depth": 1, "note": "They mend."},
        ],
        "hidden": [],
    },
    "languages": {
        "nodes": [{"id": "khorash", "name": "Khorash", "parent": "", "depth": 0}],
        "hidden": [],
    },
}


def _render(query=""):
    return run_commonjs(WEB / "culture-tree.js", f"""
      const tree = {json.dumps(TREE)};
      const host = {{
        innerHTML: '', setAttribute() {{}}, removeAttribute() {{}},
        querySelector() {{ return null; }},
      }};
      const state = {{ activeWorldId: 'world_1', codexSearchQuery: {json.dumps(query)} }};
      const app = api.create({{
        document: {{ getElementById: id => id === 'dossier-content' ? host : null }},
        state, host: () => host,
        fetch: async () => ({{ ok: true, json: async () => tree }}),
      }});
      await app.render();
      return host.innerHTML;
    """)


def test_each_branch_has_a_toggle_and_a_folded_body():
    html = _render()
    assert html.count('class="culture-tree-toggle"') == 4
    assert html.count('class="culture-tree-body"') == 4
    assert 'data-culture-tree-search' in html
    assert 'data-tree-fold="open"' in html and 'data-tree-fold="close"' in html
    assert "Seed People" in html and "Net Menders" in html


def test_the_compendium_search_keeps_matching_branches_and_their_parents():
    html = _render("net")
    start = html.index('data-culture-list="cultures"')
    end = html.index('data-culture-list="languages"')
    cultures = html[start:end]
    assert "Net Menders" in cultures and "Harbour Kin" in cultures
    assert "Seed People" not in cultures
    assert 'data-tree-toggle="khorash"' not in cultures
    assert 'data-tree-toggle="culture_author_1"' in cultures
