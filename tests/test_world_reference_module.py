"""The one World reference page (UF20): the three old names point at its
sections, and the page mounts the real charts, facts and dossier owners."""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from app_composition_probe import run_app_section

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = textwrap.dedent(f"""
        const reference = require({json.dumps((WEB / 'world-reference.js').as_posix())});
        const codex = require({json.dumps((WEB / 'codex-browser.js').as_posix())});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_sections_are_the_three_merged_pages_in_order():
    result = _run("""
      return {
        sections: reference.SECTIONS,
        old: ['charts', 'world_facts', 'raw_dossier'].map(reference.sectionFor),
        other: reference.sectionFor('overview'),
      };
    """)
    assert result["sections"] == [
        {"key": "charts", "label": "World charts"},
        {"key": "facts", "label": "World facts"},
        {"key": "dossier", "label": "Physical dossier"},
    ]
    assert result["old"] == ["charts", "facts", "dossier"]
    assert result["other"] == ""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_old_door_opens_the_merged_page_at_its_section():
    result = _run("""
      const calls = [];
      const make = () => {
        const state = {};
        const controller = codex.create({
          document: {querySelectorAll: () => []},
          state, elements: {},
          switchTab: tab => { calls.push(['tab', tab]); return 'shown'; },
          renderWorldReference: options => calls.push(['world', options]),
          primeGazetteer: () => {},
          fetch: undefined,
        });
        return {state, controller};
      };
      const out = {};
      for (const view of ['charts', 'world_facts', 'raw_dossier']) {
        const {state, controller} = make();
        controller.openView(view);
        out[view] = [state.activeCodexView, state.codexWorldSection];
      }
      // A Back entry or a link restored after the merge may set the state
      // directly and draw; the page still normalises to the merged one.
      const {state, controller} = make();
      state.activeWorldId = 'w1';
      state.activeWorldData = {dossier_markdown: '# The Test World'};
      state.activeCodexView = 'raw_dossier';
      controller.render();
      out.direct = [state.activeCodexView, state.codexWorldSection,
                    calls.filter(row => row[0] === 'world').at(-1)?.[1]];
      // The dossier's own text search still narrows the dossier section.
      state.activeCodexView = 'world';
      state.codexWorldSection = 'dossier';
      state.codexSearchQuery = 'harbour';
      controller.render();
      out.search = calls.filter(row => row[0] === 'world').at(-1)?.[1];
      return out;
    """)
    assert result["charts"] == ["world", "charts"]
    assert result["world_facts"] == ["world", "facts"]
    assert result["raw_dossier"] == ["world", "dossier"]
    assert result["direct"][:2] == ["world", "dossier"]
    assert result["direct"][2] == {"dossierMarkdown": "# The Test World"}
    assert result["search"]["dossierMarkdown"].startswith(
        '# Search results for "harbour"')


def test_the_compendium_mounts_the_three_owners_in_their_sections():
    result = run_app_section("compendium-content", """
      const calls = [];
      let options = null;
      window.AtlasWorldReference = {create: given => {
        options = given;
        return {render: (section, shown) => calls.push(['render', section,
          shown.dossierMarkdown])};
      }};
      window.AtlasWorldCharts = {create: given => {
        calls.push(['charts', given.headingLevel]);
        return {render: () => calls.push(['charts-render'])};
      }};
      window.AtlasWorldFacts = {instance: {renderCompendium: (host, given) => {
        calls.push(['facts', given.headingLevel]); return 'pending';
      }}};
      services.codexBrowserDomain = {renderMarkdown: (host, markdown) =>
        calls.push(['markdown', markdown])};
      services.codexRenameDomain = {decorate: () => calls.push(['decorate'])};
      elements.dossierContent = {id: 'dossier-content'};
      state.codexWorldSection = 'dossier';
      section.renderWorldReference({section: 'facts', dossierMarkdown: '# Dossier'});
      options.renderCharts({id: 'charts'});
      options.renderFacts({id: 'facts'});
      options.renderDossier({id: 'dossier'}, '# Dossier');
      return calls;
    """)
    assert result == [
        ["render", "facts", "# Dossier"],
        ["charts", 2], ["charts-render"],
        ["facts", 2],
        ["markdown", "# Dossier"], ["decorate"],
    ]
