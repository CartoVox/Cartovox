"""A guide card must not sit on top of the thing it is pointing at.

The capability tour was pinned to the bottom-right corner, which is where the
map dock lives. A tester found it in their first minutes: "the tutorial is
statically covering the bottom right, where some of the tools are located and
it blocks them."

Pinning it somewhere else only moves the problem, because the tour points at
controls all over the app. So it picks its corner from where the highlighted
control actually is, and keeps the dock clear on every step whether the step
mentions it or not. That decision is arithmetic, and this is the arithmetic.
"""
from __future__ import annotations

from app_composition_probe import run_app_section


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

VIEWPORT = {"width": 1440, "height": 950}
CARD = {"width": 360, "height": 220}


def _rect(left, top, width, height):
    return {"left": left, "top": top, "width": width, "height": height,
            "right": left + width, "bottom": top + height}


def _run(script):
    source = textwrap.dedent(f"""
        const place = require({json.dumps((WEB / 'guide-placement.js').as_posix())});
        const viewport = {json.dumps(VIEWPORT)};
        const card = {json.dumps(CARD)};
        const rect = (l, t, w, h) => ({{left: l, top: t, width: w, height: h,
                                        right: l + w, bottom: t + h}});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_the_card_leaves_the_corner_the_control_is_in():
    """The bug, held directly: a control in the bottom right must not have a
    card parked on it."""
    # The map dock: bottom-right, roughly 520 x 120.
    result = _run("""
      const dock = rect(viewport.width - 540, viewport.height - 140, 520, 120);
      const chosen = place.bestCorner(card, dock, viewport);
      return {corner: chosen.corner, clear: chosen.clear,
              overlap: place.overlap(
                place.rectFor(chosen.corner, card, viewport), dock)};
    """)
    assert result["corner"] != "bottom-right"
    assert result["clear"] is True and result["overlap"] == 0


def test_every_corner_is_reachable_by_putting_something_in_the_others():
    """Not a card that has simply swapped one fixed corner for another."""
    for corner, obstacle in (
        ("bottom-right", "rect(0, 0, 900, 900)"),
        ("bottom-left", "rect(viewport.width - 500, 0, 500, viewport.height)"),
        ("top-right", "rect(0, viewport.height - 300, viewport.width, 300)"),
    ):
        got = _run(f"return place.bestCorner(card, {obstacle}, viewport).corner;")
        assert got == corner, f"expected {corner} with obstacle {obstacle}"


def test_the_map_dock_is_kept_clear_on_every_step_not_only_its_own():
    """Being told about a tool is no use if the card telling you is sitting
    on the tool. The dock is passed on every step, alongside whatever the
    step points at."""
    result = _run("""
      const dock = rect(viewport.width - 540, viewport.height - 140, 520, 120);
      // A step pointing at something in the top right: the obvious corner is
      // now bottom-right, which is exactly where the dock is.
      const target = rect(viewport.width - 420, 60, 400, 300);
      const alone = place.bestCorner(card, target, viewport);
      const withDock = place.bestCorner(card, [target, dock], viewport);
      return {
        alone: alone.corner,
        withDock: withDock.corner,
        dockCovered: place.overlap(
          place.rectFor(withDock.corner, card, viewport), dock),
        targetCovered: place.overlap(
          place.rectFor(withDock.corner, card, viewport), target),
      };
    """)
    assert result["alone"] == "bottom-right"
    assert result["withDock"] != "bottom-right"
    assert result["dockCovered"] == 0 and result["targetCovered"] == 0


def test_a_target_too_big_to_dodge_says_so_rather_than_pretending():
    """Some steps point at the map itself, or a panel filling the workspace.
    No corner is clear of those, and a card that claimed otherwise would just
    be sitting on the content with a clean conscience."""
    result = _run("""
      const whole = rect(0, 0, viewport.width, viewport.height);
      const chosen = place.bestCorner(card, whole, viewport);
      return {clear: chosen.clear, covered: chosen.covered};
    """)
    assert result["clear"] is False
    assert result["covered"] > 0


def test_nothing_to_avoid_leaves_the_card_where_it_has_always_been():
    """A step with no live control on screen should not make the card wander."""
    for targets in ("null", "[]", "[null, undefined]",
                    "rect(0, 0, 0, 0)"):
        got = _run(f"return place.bestCorner(card, {targets}, viewport).corner;")
        assert got == "bottom-right"


def test_the_card_clears_the_header_and_the_rail():
    """A card tucked under the app's own chrome is as hidden as one behind a
    menu."""
    result = _run("""
      return {
        topLeft: place.rectFor('top-left', card, viewport),
        bottomRight: place.rectFor('bottom-right', card, viewport),
        inset: place.DEFAULT_INSET,
      };
    """)
    assert result["topLeft"]["top"] >= result["inset"]["top"] > 0
    assert result["topLeft"]["left"] == result["inset"]["left"]
    assert result["bottomRight"]["bottom"] == VIEWPORT["height"] - result["inset"]["bottom"]


def test_a_card_wider_than_the_window_is_narrowed_rather_than_pushed_off():
    """On a narrow window a fixed 360px card hung off the left edge, where
    its Back button could not be reached at all."""
    placed = _run("""
      return place.rectFor('bottom-right', card, {width: 320, height: 600});
    """)
    assert placed["left"] >= 0
    assert placed["width"] < CARD["width"]


def test_the_panel_is_wired_to_the_tour():
    result = run_app_section('help', """
      const calls=[],panel={dataset:{},getBoundingClientRect:()=>({width:300,height:180}),
        classList:{contains:()=>false,toggle:(...args)=>calls.push(['class',...args]),remove:(...args)=>calls.push(['remove',...args])}};
      const target={left:20,top:30,width:80,height:44},dock={left:900,top:700,width:300,height:100};
      document.getElementById=id=>id==='capability-tour'?panel:id==='chosen'?{getBoundingClientRect:()=>target}:null;
      document.querySelector=selector=>{calls.push(['selector',selector]);return {getBoundingClientRect:()=>dock};};
      // The open Tools grid: kept clear as the dock is.
      const menu={left:600,top:100,width:600,height:500};
      document.querySelectorAll=selector=>selector.includes('#map-tools-menu[open]')?[{getBoundingClientRect:()=>menu}]:[];
      window.innerWidth=1440;window.innerHeight=900;
      window.AtlasGuidePlacement={bestCorner:(...args)=>{calls.push(['place',...args]);return {corner:'top-left',clear:false};},
        insetFor:()=>({top:56,right:18,bottom:18,left:94})};
      panel.style={setProperty:(name,value)=>calls.push(['style',name,value])};
      section.placeCapabilityTour('chosen');const chosen=panel.dataset.corner;
      section.placeCapabilityTour('missing');return {calls,chosen,fallback:panel.dataset.corner};
    """)
    # A left corner stands beside the workspace rail (insetFor); a step that
    # points at nothing still keeps the map dock clear.
    inset = {'top': 56, 'right': 18, 'bottom': 18, 'left': 94}
    dock = {'left': 900, 'top': 700, 'width': 300, 'height': 100}
    menu = {'left': 600, 'top': 100, 'width': 600, 'height': 500}
    assert result == {'calls': [['style', '--guide-left', '94px'], ['selector', '.map-hud'],
                               ['place', {'width': 300, 'height': 180},
                               [{'left': 20, 'top': 30, 'width': 80, 'height': 44}, dock, menu],
                               {'width': 1440, 'height': 900}, inset], ['class', 'is-stood-aside', True],
                               ['style', '--guide-left', '94px'], ['selector', '.map-hud'],
                               ['place', {'width': 300, 'height': 180}, [dock, menu], {'width': 1440, 'height': 900}, inset],
                               ['remove', 'is-stood-aside']], 'chosen': 'top-left', 'fallback': 'top-left'}
    css = (WEB / 'dashboard-shell.css').read_text(encoding='utf-8')
    for corner in ('bottom-right', 'bottom-left', 'top-right', 'top-left'):
        assert f'.capability-tour[data-corner="{corner}"]' in css
    assert 'guide-placement.js' in (WEB / 'index.html').read_text(encoding='utf-8')


def test_a_left_corner_stands_beside_the_workspace_rail():
    """At 1440x900 the tutorial's bottom-left card sat over the rail's
    lower buttons (Layout, Review, Settings, Help): on a desktop width a
    left corner starts where the rail ends."""
    result = _run("""
      const doc = rail => ({ querySelector: () => (rail ? { getBoundingClientRect: () => rail } : null) });
      return {
        column: place.insetFor(doc({ left: 0, top: 0, right: 72, bottom: 900, width: 72, height: 900 })).left,
        phone: place.insetFor(doc({ left: 0, top: 740, right: 390, bottom: 812, width: 390, height: 72 })).left,
        none: place.insetFor(doc(null)).left,
      };
    """)
    assert result == {"column": 90, "phone": 18, "none": 18}
