"""How much of CartoVox to show at once.

A tester, twice, in different words: "There are LOTS of features ... I am VERY
overwhelmed and don't know how to use most stuff", and then "I personally
would want a simpler world option, the current fantasy world I'm working on is
not actually a planet and so I don't need all the bells and whistles offered,
so being able to turn them off might be useful."

So there are two depths, and the whole design rests on three promises that
these tests exist to hold: `everything` stays the default and stays exactly as
it was; `essentials` changes nothing about how a world is simulated or saved;
and nothing it hides is ever simply gone -- each surface says how many it is
holding and gives them back in one click.
"""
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

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def _run(script):
    source = textwrap.dedent(f"""
        const depth = require({json.dumps((WEB / 'surface-depth.js').as_posix())});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_everything_is_the_default_and_hides_nothing():
    """Nobody who has not asked for a smaller app gets one, and an
    unrecognised value fails open rather than hiding the app."""
    result = _run("""
      const views = ['relief', 'koppen', 'tides'].map(id => ({id}));
      return {
        fallback: depth.normalize(undefined),
        nonsense: depth.normalize('advanced-mode'),
        shown: depth.visibleViews(views, 'everything').length,
        hidesNothing: ['map', 'tool', 'codex'].map(
          kind => depth.hides(kind, 'btn-climate-lab', 'everything')),
        // A stored value from a future version must not empty the app.
        futureValue: depth.visibleViews(views, 'expert').length,
      };
    """)
    assert result["fallback"] == "everything"
    assert result["nonsense"] == "everything"
    assert result["shown"] == 3 and result["futureValue"] == 3
    assert result["hidesNothing"] == [False, False, False]


def test_essentials_keeps_the_maps_a_world_is_read_from():
    """Relief, biomes, realms, who lives there and how you get about. The
    analytical maps answer a question a reader has to know to ask."""
    result = _run("""
      const views = ['relief', 'biomes', 'realms', 'civilization',
                     'crust_history', 'moisture_provenance', 'koppen',
                     'maritime_accessibility'].map(id => ({id}));
      const kept = depth.visibleViews(views, 'essentials').map(v => v.id);
      return {kept, hidden: depth.hiddenCount(views, 'essentials')};
    """)
    assert result["kept"] == ["relief", "biomes", "realms", "civilization"]
    assert result["hidden"] == 4


def test_the_instruments_that_read_the_map_stay_and_the_laboratories_wait():
    """Measure, the lore overlay, the regional lens, turn and zoom are how
    you read a map. The climate lab and Planet Advisor interrogate the planet
    behind it, which is exactly what a world that is not a planet does not
    need."""
    result = _run("""
      const ask = id => depth.hides('tool', id, 'essentials');
      return {
        kept: ['btn-map-measure', 'btn-lore-overlay', 'btn-region-lens',
               'btn-turn-world', 'btn-zoom-in', 'btn-report-map'].map(ask),
        held: ['btn-climate-explain', 'btn-climate-lab', 'btn-weather-year',
               'btn-director-audit', 'btn-erosion-lab', 'btn-coast-lab',
               'btn-planet-advisor', 'btn-cataclysm-lab'].map(ask),
      };
    """)
    assert result["kept"] == [False] * 6, "reading the map is not a bell or a whistle"
    assert result["held"] == [True] * 8


def test_what_an_author_writes_with_survives_essentials():
    """The codex sections it holds back are the ones about how CartoVox
    arrived at the world. Losing the realms, cultures or the sheets for
    renaming and describing would make Essentials useless to the author who
    asked for it."""
    result = _run("""
      const ask = id => depth.hides('codex', id, 'essentials');
      return {
        kept: ['overview', 'realms', 'cultures', 'timeline', 'lands',
               'gazetteer', 'places_of_power', 'religions', 'story_hooks',
               'renames', 'descriptions'].map(ask),
        held: depth.ADVANCED_CODEX_VIEWS.slice(),
      };
    """)
    assert result["kept"] == [False] * 11
    assert "renames" not in result["held"] and "descriptions" not in result["held"]
    assert "raw_dossier" in result["held"]


def test_the_planet_panel_and_its_toggle_go_together():
    """The most literal answer to "my world is not actually a planet". Hiding
    the card but leaving its toggle would be a button that does nothing."""
    result = _run("""
      return {
        held: depth.ADVANCED_PANELS.slice(),
        panel: depth.hides('panel', 'world-planet', 'essentials'),
        kept: depth.hides('panel', 'world-planet', 'everything'),
      };
    """)
    assert set(result["held"]) == {"world-planet", "btn-toggle-planet"}
    assert result["panel"] is True and result["kept"] is False
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    for element in result["held"]:
        assert f'id="{element}"' in markup, f"{element} is not a real control"


def test_every_surface_can_say_how_many_it_is_holding():
    """A feature you cannot find is worse than one you were never shown, so
    nothing is allowed to be quietly absent."""
    result = _run("""
      const views = Array.from({length: 45}, (_, n) => ({id: `view_${n}`}));
      views[0].id = 'relief'; views[1].id = 'biomes';
      return {
        hidden: depth.hiddenCount(views, 'essentials'),
        none: depth.hiddenCount(views, 'everything'),
      };
    """)
    assert result["hidden"] == 43
    assert result["none"] == 0


def test_the_map_library_shows_the_count_and_gives_them_back_in_place():
    """The catalogue is the surface where most is hidden, so it is the one
    that has to offer the way back -- from where they are missed, not from a
    settings panel the reader would have to know to look in. Its entry is
    "More maps · N", and pressing it shows them there; it never moves the
    author to Everything (design audit 2026-10-01: "do not silently graduate
    people into expert mode")."""
    catalog = (WEB / "map-catalog.js").read_text(encoding="utf-8")
    assert 'data-depth-more="maps"' in catalog
    assert "depth.isRevealed?.('maps')" in catalog
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "surfaceDepthDomain.set('everything')" not in app
    assert "data-show-all-maps" not in app + catalog
    labels = _run("""
      return [depth.moreLabel('maps', 35, false), depth.moreLabel('maps', 35, true),
              depth.moreLabel('tools', 6, false), depth.moreLabel('codex', 6, false),
              depth.moreLabel('view', 1, true)];
    """)
    assert labels == ["More maps · 35", "Fewer maps", "More tools · 6",
                      "More sections · 6", "Fewer view controls"]


def test_nothing_but_the_author_changes_the_depth():
    """The only writers of `everything` are the author's own choices: the
    controller's `set`, called by Layout, App settings and the welcome. A
    "More" entry reveals; it never sets."""
    source = (WEB / "surface-depth.js").read_text(encoding="utf-8")
    on_more = source[source.index("function onMore(event)"):]
    on_more = on_more[:on_more.index("\n      }\n")]
    assert "reveal(scope)" in on_more and "set(" not in on_more
    reveal = source[source.index("function reveal(scope"):]
    reveal = reveal[:reveal.index("\n      }\n")]
    assert "store" not in reveal and "persist" not in reveal and "set(" not in reveal


def test_the_depth_is_a_saved_preference_beside_the_others():
    """Not a new storage key with its own rules: the preferences record
    already has a schema, a whitelist and a reset, and a depth that lived
    outside it would be the one setting that does not come back."""
    settings = (WEB / "app-settings.js").read_text(encoding="utf-8")
    assert "'workspace.surface': SURFACES" in settings
    assert "surface: 'everything'" in settings, "the default must be everything"
    # Reset has to own it, or "restore workspace defaults" leaves it behind.
    owned = settings[settings.index("workspace: { workspace: ["):]
    assert "'surface'" in owned[:owned.index("] }")]
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    # App settings mounts its markup on first open (49e3d7bc).
    settings_markup = (WEB / "app-settings.html").read_text(encoding="utf-8")
    assert 'name="surface" value="essentials"' in settings_markup
    assert 'name="surface" value="everything"' in settings_markup
    assert "surface-depth.js" in markup


def test_it_does_not_reach_anywhere_near_the_simulation():
    """The promise that makes this safe: Essentials is a view of the app, not
    a kind of world. Nothing under world/ should know it exists."""
    offenders = sorted(
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "world").rglob("*.py")
        if "essentials" in path.read_text(encoding="utf-8").lower())
    assert offenders == [], (
        "a depth that reached the simulation would make two authors' worlds "
        f"differ by a display preference: {offenders}")
