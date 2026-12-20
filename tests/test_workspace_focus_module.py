"""The workspace focus: what to put first, never what to hide.

Owner idea #15 (1.0.2): a Novelist, Game master, Cartographer or Worldbuilder
focus surfaces that work's tools first and tucks the rest behind "Other
tools" without removing anything. These tests hold its promises: Everything
is the default and changes nothing; a focus only reorders (nothing is
dropped or added); every id a focus names is a real tool, export, section,
guide or map, so the data cannot quietly point at nothing; and the focus is
one field of the preferences record, beside Tools shown, not a second store.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world.map_catalog import MAP_EVIDENCE_CLASS_BY_ID

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is required")


def _node(script: str):
    source = textwrap.dedent(f"""
        const focus = require({json.dumps((WEB / 'workspace-focus.js').as_posix())});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _plans():
    return _node("process.stdout.write(JSON.stringify({foci: focus.FOCI, "
                 "fallback: focus.DEFAULT_FOCUS, plans: focus.PLANS}));")


def test_everything_is_the_default_and_unknown_values_fall_back_to_it():
    result = _node("""
        process.stdout.write(JSON.stringify([
          focus.DEFAULT_FOCUS, focus.normalize(undefined), focus.normalize('bard'),
          focus.normalize('gm'), focus.plan('everything'), focus.lead('everything', 'tools'),
        ]));
    """)
    assert result == ["everything", "everything", "everything", "gm", None, []]


def test_the_five_choices_are_the_owners_and_each_named_focus_has_a_plan():
    data = _plans()
    assert data["foci"] == ["everything", "novelist", "gm", "cartographer", "worldbuilder"]
    assert set(data["plans"]) == set(data["foci"]) - {"everything"}
    for name, plan in data["plans"].items():
        assert {"heading", "tools", "exports", "rail", "codex", "guides", "maps"} <= set(plan), name
        assert plan["tools"] and plan["exports"] and plan["rail"] and plan["codex"], name
        # "The relevant 20%": a focus leads with a handful, not the whole grid.
        assert len(plan["tools"]) <= 9, name


def test_ordering_only_moves_things_never_drops_or_adds_them():
    result = _node("""
        const ids = ['btn-map-measure', 'btn-lore-overlay', 'btn-open-render', 'btn-name-forge', 'x'];
        process.stdout.write(JSON.stringify({
          everything: focus.order(ids, 'everything', 'tools'),
          novelist: focus.order(ids, 'novelist', 'tools'),
          cartographer: focus.order(ids, 'cartographer', 'tools'),
        }));
    """)
    ids = ["btn-map-measure", "btn-lore-overlay", "btn-open-render", "btn-name-forge", "x"]
    assert result["everything"] == ids
    for name in ("novelist", "cartographer"):
        assert sorted(result[name]) == sorted(ids)
    # The focus's own order leads; the rest keep theirs.
    assert result["novelist"] == ["btn-lore-overlay", "btn-name-forge", "btn-map-measure",
                                  "btn-open-render", "x"]
    assert result["cartographer"][:2] == ["btn-open-render", "btn-map-measure"]
    assert result["cartographer"][2:] == ["btn-lore-overlay", "btn-name-forge", "x"]


def test_a_focus_chooses_where_write_opens_but_never_create_or_the_library():
    result = _node("""
        const tabs = { write: ['chronicle', 'dossier', 'manuscript'],
                       world: ['studio', 'atlas', 'travel', 'campaign', 'scenes'] };
        const exists = (tab, workspace) => (tabs[workspace] || []).includes(tab);
        process.stdout.write(JSON.stringify([
          focus.landing('novelist', 'write', exists), focus.landing('novelist', 'world', exists),
          focus.landing('gm', 'write', exists), focus.landing('gm', 'world', exists),
          focus.landing('novelist', 'create', exists), focus.landing('everything', 'write', exists),
        ]));
    """)
    assert result == ["manuscript", "studio", "dossier", "studio", "", ""]


def test_the_palette_favours_only_the_focus_own_commands():
    result = _node("""
        process.stdout.write(JSON.stringify([
          focus.favours('novelist', 'go:manuscript'), focus.favours('novelist', 'go:campaign'),
          focus.favours('gm', 'tool:btn-add-hotspot'), focus.favours('gm', 'menu:btn-add-hotspot'),
          focus.favours('gm', 'export:btn-dl-foundry-module'), focus.favours('novelist', 'compendium:view:lore'),
          focus.favours('worldbuilder', 'view:koppen'), focus.favours('everything', 'go:manuscript'),
          focus.favours('cartographer', 'pref:workspace.focus=gm'),
        ]));
    """)
    assert result == [True, False, True, True, True, True, True, False, False]


def _tool_ids():
    return set(_node(f"""
        const shell = require({json.dumps((WEB / 'world-workspace.js').as_posix())});
        process.stdout.write(JSON.stringify(shell.ACTIONS.tools));
    """))


def _guide_ids():
    return set(_node(f"""
        const guides = require({json.dumps((WEB / 'make-guides.js').as_posix())});
        process.stdout.write(JSON.stringify(guides.GUIDES.map(row => row.id)));
    """))


def test_every_id_a_focus_names_is_a_real_place_in_the_app():
    plans = _plans()["plans"]
    tools = _tool_ids()
    guides = _guide_ids()
    formats = set(re.findall(r'id="(btn-dl-[^"]+)"', INDEX))
    tabs = set(re.findall(r'class="tab-btn[^"]*"[^>]*data-tab="([^"]+)"', INDEX))
    views = set(re.findall(r'class="codex-nav-link[^"]*" data-view="([^"]+)"', INDEX))
    for name, plan in plans.items():
        assert set(plan["tools"]) <= tools, (name, set(plan["tools"]) - tools)
        assert set(plan["exports"]) <= formats, (name, set(plan["exports"]) - formats)
        assert set(plan["rail"]) <= tabs, (name, set(plan["rail"]) - tabs)
        assert set(plan["codex"]) <= views, (name, set(plan["codex"]) - views)
        assert set(plan["guides"]) <= guides, (name, set(plan["guides"]) - guides)
        assert set(plan["maps"]) <= set(MAP_EVIDENCE_CLASS_BY_ID), name
        # The map stays first in World whatever leads the rest.
        world = [tab for tab in plan["rail"] if tab in {"studio", "atlas", "travel", "campaign", "scenes"}]
        assert world[0] == "studio", name


def test_the_focus_is_a_field_of_the_preferences_record_beside_tools_shown():
    settings = (WEB / "app-settings.js").read_text(encoding="utf-8")
    assert "const FOCI = Object.freeze(['everything', 'novelist', 'gm', 'cartographer', 'worldbuilder']);" in settings
    assert "WORKSPACE_FOCUS_PAIRS" in settings
    assert "focus: 'everything'," in settings
    # The module's choices and the record's are the same list.
    assert _plans()["foci"] == ["everything", "novelist", "gm", "cartographer", "worldbuilder"]
    result = subprocess.run([NODE, "-e", textwrap.dedent(f"""
        const settings = require({json.dumps((WEB / 'app-settings.js').as_posix())});
        process.stdout.write(JSON.stringify([
          settings.defaults().workspace.focus,
          settings.normalize({{ workspace: {{ focus: 'novelist' }} }}).workspace.focus,
          settings.normalize({{ workspace: {{ focus: 'bard' }} }}).workspace.focus,
        ]));
    """)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["everything", "novelist", "everything"]


def test_the_focus_is_offered_in_settings_the_welcome_and_the_palette():
    markup = (WEB / "app-settings.html").read_text(encoding="utf-8")
    for value in ("novelist", "gm", "cartographer", "worldbuilder"):
        assert f'name="workspace-focus" value="{value}"' in markup
        assert f'name="tour-focus" value="{value}"' in INDEX
        assert f'name="title-focus" value="{value}"' in INDEX
    assert 'id="tour-focus-row"' in INDEX
    actions = (WEB / "command-actions.js").read_text(encoding="utf-8")
    for value in ("everything", "novelist", "gm", "cartographer", "worldbuilder"):
        assert f"'workspace', 'focus', '{value}'" in actions
    # Loaded with the Library, after Tools shown, so every place can read it.
    assert INDEX.index('src="surface-depth.js"') < INDEX.index('src="workspace-focus.js"')
    tag = re.search(r'<script src="workspace-focus.js"[^>]*>', INDEX).group(0)
    assert "x-cartovox-workspace" not in tag


def test_paired_focus_interleaves_both_plans_without_duplicate_tools():
    result = _node("""
      const settings = require('./web/app-settings.js');
      const all = Object.keys(settings.WORKSPACE_FOCUS_PAIRS);
      const choices = all.map(id => settings.normalize({workspace:{focus:id}}).workspace.focus);
      const tools = focus.lead('novelist+gm', 'tools');
      console.log(JSON.stringify({all, choices, tools, unique: new Set(tools).size,
        panels:focus.lead('novelist+gm', 'panels')}));
    """)
    assert len(result["all"]) == 6 and result["choices"] == result["all"]
    assert result["tools"][:2] == ["btn-lore-overlay", "btn-add-hotspot"]
    assert result["unique"] == len(result["tools"])
    assert result["panels"][:2] == ["characters", "table"]
