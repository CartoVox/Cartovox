"""The place-action row and the World tools' scope line, run in Node.

One row of place actions -- Inspect, Journey from here, Journey to here,
Write lore, Write a scene here, Plan this settlement -- appears on the lore card, in the cell
inspector and on a settlement's dossier (web/place-actions.js). Every tool
panel says what it operates on (web/world-workspace.js scopeState).
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def _run(script):
    source = textwrap.dedent(f"""
      const places = require({json.dumps((WEB / "place-actions.js").as_posix())});
      const shell = require({json.dumps((WEB / "world-workspace.js").as_posix())});
      const out = (() => {{ {script} }})();
      process.stdout.write(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_settlement_offers_the_whole_row_in_one_order():
    result = _run("""
      const town = { id: 'C1', name: 'Westhaven', lat: 4.5, lon: -12.25 };
      return {
        all: places.available(town),
        inspector: places.available(town, { omit: ['inspect'] }),
        dossier: places.available({ ...town, id: 'cities:C1' }, { omit: ['write'] }),
        unplaced: places.available({ id: 's3', name: 'Eastmere' }),
        labels: places.ACTIONS.map(action => action.label),
      };
    """)
    assert result["all"] == ["inspect", "journey-from", "journey-to", "edit", "write", "write-scene", "services", "city"]
    assert result["inspector"] == ["journey-from", "journey-to", "edit", "write", "write-scene", "services", "city"]
    assert result["dossier"] == ["inspect", "journey-from", "journey-to", "edit", "write-scene", "services", "city"]
    # Without a location there is nothing to inspect.
    assert result["unplaced"] == ["journey-from", "journey-to", "edit", "write", "write-scene", "services", "city"]
    assert result["labels"] == ["Inspect", "Journey from here", "Journey to here",
                                "Edit all fields", "Write lore", "Write a scene here", "Services and townsfolk", "Open city"]


def test_a_place_that_is_not_a_settlement_is_only_inspected_or_written_about():
    result = _run("""
      const peak = { id: 'wonder:3', name: 'The Spire', lat: 10, lon: 20 };
      return {
        bare: places.available(peak),
        canon: places.available(peak, { can: { write: true } }),
        held: places.available({ id: 'C1', name: 'X', lat: 0, lon: 0 },
          { can: { plan: false, 'journey-from': false, 'journey-to': false } }),
      };
    """)
    assert result["bare"] == ["inspect"]
    assert result["canon"] == ["inspect", "write"]
    assert result["held"] == ["inspect", "edit", "write", "write-scene", "services", "city"]


def test_the_row_escapes_names_and_keeps_the_plan_a_link():
    result = _run("""
      const html = places.rowHtml(
        { id: 'cities:t7', name: 'Ash <"&> Vale', lat: -3.25, lon: 170 },
        { worldId: 'world a' });
      return {
        html,
        city: places.cityHref({ id: 'cities:t7', name: 'Ash Vale' }, 'world a'),
        region: places.cityHref({ id: 't7', name: 'Ash Vale' }, 'world a', 'r1:ultra'),
        empty: places.rowHtml({ id: 'x', name: 'Nowhere' }),
      };
    """)
    html = result["html"]
    assert 'data-place-id="t7"' in html
    assert 'data-place-name="Ash &lt;&quot;&amp;&gt; Vale"' in html
    assert 'data-place-lat="-3.25"' in html and 'data-place-lon="170"' in html
    assert 'aria-label="What to do with Ash &lt;&quot;&amp;&gt; Vale"' in html
    # One door to a settlement's plan: the city builder, for every population.
    assert '<a class="btn btn-ghost btn-sm place-action" data-place-action="city" href="/city-builder.html?world_id=world+a&amp;place=t7"' in html
    assert 'data-place-action="plan"' not in html
    assert html.count('<button type="button"') == 7
    assert result["city"] == "/city-builder.html?world_id=world+a&place=t7"
    assert result["region"] == "/city-builder.html?world_id=world+a&place=t7&region=r1%3Aultra"
    assert result["empty"] == ""


def test_one_listener_carries_every_action_to_its_handler():
    result = _run("""
      const calls = [];
      let listener = null;
      const doc = { addEventListener: (type, fn) => { listener = fn; },
                    removeEventListener: () => { listener = null; } };
      const remove = places.install(doc, {
        inspect: place => calls.push(['inspect', place]),
        journey: (place, end) => calls.push(['journey', end, place.id]),
        write: place => calls.push(['write', place.name]),
        scene: place => calls.push(['scene', place.gazetteerId]),
      });
      const host = { dataset: { placeId: 'C1', placeGazetteer: 'cities:C1', placeName: 'Westhaven',
                                placeLat: '4.5', placeLon: '-12.25' } };
      const control = (action, tag = 'BUTTON') => ({ tagName: tag,
        dataset: { placeAction: action },
        closest: selector => selector === '.place-actions' ? host : control(action, tag) });
      let prevented = 0;
      for (const action of ['inspect', 'journey-from', 'journey-to', 'write', 'write-scene']) {
        const target = control(action);
        listener({ target: { closest: () => target }, preventDefault: () => { prevented += 1; } });
      }
      // The plan is a link the page already handles.
      const link = control('plan', 'A');
      listener({ target: { closest: () => link }, preventDefault: () => { prevented += 1; } });
      remove();
      return { calls, prevented, removed: listener === null };
    """)
    assert result["calls"] == [
        ["inspect", {"id": "C1", "name": "Westhaven", "gazetteerId": "cities:C1", "lat": 4.5, "lon": -12.25}],
        ["journey", "from", "C1"],
        ["journey", "to", "C1"],
        ["write", "Westhaven"],
        ["scene", "cities:C1"],
    ]
    assert result["prevented"] == 5
    assert result["removed"] is True


def test_every_tool_says_what_it_operates_on():
    result = _run("""
      const ids = Object.keys(shell.TOOL_SCOPES);
      return {
        kinds: Object.fromEntries(ids.map(id => [id, shell.scopeState(id, null).kind])),
        names: shell.SCOPE_NAMES,
        // The count as data, whatever language the badge's words are in.
        sculpt: [shell.sculptScopeState(''), shell.sculptScopeState('1 Pending Change'),
                 shell.sculptScopeState('Zmiany: 12', '12'), shell.sculptScopeState('', '0')],
        // The save line's state as data (map-documents.js status()), never its words.
        drawing: [
          {saveState: 'saved'}, {saveState: 'saved', saveVersion: '4'}, {saveState: 'pending'},
          {saveState: 'pending'}, {saveState: 'error'}, {},
        ].map(shell.drawingScopeState),
        unknown: shell.scopeState('generated-map-library', ''),
        tools: shell.ACTIONS.tools.length,
        grouped: [...shell.TOOL_GROUPS.flatMap(group => group.ids), ...shell.TOOL_FOOTER],
        toolIds: shell.ACTIONS.tools,
        groups: shell.TOOL_GROUPS.map(group => group.title),
      };
    """)
    kinds = result["kinds"]
    assert kinds.pop("editor-toolbar") == "world"
    assert kinds.pop("render-studio") == "drawing"
    # The Nations panel's waiting edits are the Sculptor's pending list.
    assert kinds.pop("nations-panel") == "world"
    # Applying a change in the Climate place rebuilds the world (UF21 merged the
    # old Rain and warmth panel into the Climate Lab's one place).
    assert kinds.pop("climate-lab-panel") == "world"
    # Regions of your own save at once and change what the world's regions are (1.0).
    assert kinds.pop("regions-panel") == "world"
    # Applying the slope detail curve rebuilds the saved world map.
    assert kinds.pop("slope-detail-panel") == "world"
    assert set(kinds.values()) == {"view"}
    # A view says nothing: that it changes nothing is plain (cut pass).
    assert result["names"] == {"world": "Edits the world",
                               "drawing": "Edits the drawing",
                               "view": ""}
    assert result["sculpt"] == [
        {"state": "clean", "text": "nothing pending"},
        {"state": "pending", "text": "1 change pending"},
        {"state": "pending", "text": "12 changes pending"},
        {"state": "clean", "text": "nothing pending"},
    ]
    assert [row["state"] for row in result["drawing"]] == [
        "saved", "saved", "pending", "pending", "error", ""]
    assert result["drawing"][1]["text"] == "saved · version 4"
    assert result["drawing"][2:4] == [
        {"state": "pending", "text": "saving changes"},
        {"state": "pending", "text": "saving changes"},
    ]
    assert result["unknown"] is None
    # Every tool the dock adopts sits in exactly one task group.
    # Includes saved child maps, the Nations panel and World facts, and
    # Political hierarchy, which joined Peoples when it left Map appearance
    # (0ded011b, the owner on 16 October 2026), Day & night, which joined
    # Inspect on the owner's word on 24 October 2026, and Continents, in
    # Geography since continent maps (62e2a09b); its panel is a view; and
    # Climate, in Simulation since the Climate panel (Delta V15); and the
    # Name forge and Trade flows, in Peoples (Delta V16). Inspect had grown
    # to eleven, so the tools that open a closer map and the ones that turn
    # or light the sheet have headings of their own (Delta V16). Report
    # stands in the menu's foot, under every group (UI audit 2.4).
    assert result["grouped"] == result["toolIds"]
    # 1.0 adds the Regions panel and the personal map sketch tool.
    assert "world-sketch-toggle" in result["grouped"]
    # 1.0.2 adds Edit vectors (in Geography since UI audit 2.4); it opens its
    # own dialog, which says what it saves, so it has no panel scope.
    assert "btn-vector-editor" in result["grouped"]
    # 1.0.2 adds the Cataclysm Lab to Simulation; it plays an event and
    # writes nothing until it is kept.
    assert "btn-cataclysm-lab" in result["grouped"]
    # Deposits left Map aids for Inspect (UI audit 2.3).
    assert "btn-deposits" in result["grouped"]
    # 1.0.2 adds the Contagion map to Simulation; it plays a spread over the
    # map and writes nothing until the run is logged to the Chronicle.
    assert "btn-contagion-map" in result["grouped"]
    # 1.1.2 adds Explore in 3D for flat worlds and the ringworld arch view.
    assert "btn-flat-explore3d" in result["grouped"]
    assert "btn-ringworld-arch" in result["grouped"]
    # UF21 merged the old Climate tile into the Climate Lab's one place.
    # 1.2 adds Ruined home to Simulation.
    assert "btn-ruin-home" in result["grouped"]
    assert "btn-slope-detail" in result["grouped"]
    # Compare and the aids that study the map are back in Tools (owner,
    # 20 Dec), each tile pressing its aid in Map appearance.
    # One to a column, so the three columns stay even.
    for tile in ("btn-tool-compare", "btn-tool-time-strip", "btn-tool-detail-preview"):
        assert tile in result["grouped"]
    assert len(set(result["grouped"])) == result["tools"] == 37
    # Closer maps after Inspect and Artwork after Viewing, so the three
    # columns hold the same number of tiles (owner, 27 Nov).
    assert result["groups"] == ["Inspect", "Closer maps", "Viewing", "Artwork",
                                "Geography", "Peoples", "Simulation"]
