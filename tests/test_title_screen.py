"""The title screen: what CartoVox opens on (web/title-screen.js).

The browser journey (tests/e2e/test_title_screen_flow.py) drives it; these
pin what a journey cannot see cheaply: the head bootstrap that decides it
before first paint, how its scripts load, and its tips' reading of the
release notes.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
NODE = shutil.which("node")


def _bootstrap():
    match = re.search(r"<script data-title-screen-bootstrap>(.*?)</script>", INDEX, re.S)
    assert match, "the title screen is decided by an inline script in the head"
    return match.group(1)


def _decide(local=None, session=None, search=""):
    """Run the head bootstrap against fake storage; what it set on <html>."""
    script = f"""
      const vm = require('vm');
      const attributes = {{}}, style = {{}};
      const store = values => ({{ getItem: key => (key in values ? values[key] : null) }});
      const context = {{
        window: {{ localStorage: store({json.dumps(local or {})}),
                   sessionStorage: store({json.dumps(session or {})}) }},
        document: {{ documentElement: {{
          setAttribute: (name, value) => {{ attributes[name] = value; }},
          style: {{ setProperty: (name, value) => {{ style[name] = value; }} }} }} }},
        location: {{ search: {json.dumps(search)} }},
        URLSearchParams, encodeURIComponent, JSON,
      }};
      vm.runInNewContext({json.dumps(_bootstrap())}, context);
      process.stdout.write(JSON.stringify({{ attributes, style }}));
    """
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="Node runs the head bootstrap")
def test_the_head_decides_the_title_screen_before_first_paint():
    shown = _decide(local={"fantasymap.activeWorldId": "skirfell-1f12a1b1"})
    assert shown["attributes"] == {"data-title-screen": "shown"}
    # The last world's map starts loading under the menu straight away.
    assert shown["style"]["--title-world"] == \
        'url("/api/worlds/skirfell-1f12a1b1/file/01_relief.png?caption=0")'
    # A first launch has no world: the starter world stands in (title-screen.css).
    assert _decide()["style"]["--title-world"] == "none"
    # Off in Settings, already shown in this window, or a return from Scenes:
    # the app opens as before.
    off = {"cartovox.appPreferences.v1": json.dumps({"workspace": {"titleScreen": False}})}
    assert _decide(local=off)["attributes"] == {}
    assert _decide(session={"cartovox.titleScreenSeen": "1"})["attributes"] == {}
    assert _decide(search="?scene_world=w1")["attributes"] == {}
    # A damaged record reads as the defaults, as app-settings.js reads it.
    damaged = _decide(local={"cartovox.appPreferences.v1": "{not json"})
    assert damaged["attributes"] == {"data-title-screen": "shown"}


def test_the_menu_loads_at_startup_and_everything_that_moves_waits():
    scripts = re.findall(r"<script src=\"([^\"]+)\"([^>]*)>", INDEX)
    order = [src for src, _ in scripts]
    attributes = dict(scripts)
    assert 'type="application/x-cartovox-workspace"' not in attributes["title-screen.js"]
    assert order.index("app-startup.js") < order.index("title-screen.js") < order.index("app.js")
    assert 'data-workspace-asset="title"' in attributes["title-backdrop.js"]
    # The planet is three.js and globe.js together, loaded with Create, the
    # World map or the title screen's backdrop -- never by the Library.
    assert 'data-workspace-asset="planet"' in attributes["globe.js"]
    assert order.index("vendor/three.min.js") < order.index("globe.js")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "loadBackdrop: () => workspaceAssets.ensure('title')" in app
    assert "ensurePlanet: () => workspaceAssets.ensure('planet')" in app


def test_every_way_on_is_on_the_menu_and_quit_waits_for_the_desktop():
    section = INDEX[INDEX.index('<section id="title-screen"'):INDEX.index('<div id="app">')]
    actions = re.findall(r'data-title-action="([a-z]+)"', section)
    assert actions == ["continue", "new", "library", "write", "make", "settings", "help",
                       "discord", "quit"]
    assert re.search(r'data-title-action="quit" hidden', section)
    assert 'href="https://discord.gg/Y5aRPkk8g2"' in section
    assert 'role="dialog" aria-modal="true"' in section
    # The wordmark is the approved lockup, painted for each theme.
    assert (WEB / "brand-wordmark.svg").read_bytes() == next(
        (ROOT / "assets/app-icon").glob("*/CartoVox-Atlas-Compass-Reverse.svg")).read_bytes()
    assert (WEB / "brand-wordmark-light.svg").read_bytes() == next(
        (ROOT / "assets/app-icon").glob("*/CartoVox-Atlas-Compass-Primary.svg")).read_bytes()
    assert (WEB / "title" / "starter-world.webp").stat().st_size < 160_000


@pytest.mark.skipif(not NODE, reason="Node loads the backdrop module")
def test_the_tips_read_this_releases_notes_as_plain_sentences():
    body = "\n".join([
        "## Create",
        "",
        "- A **bold** claim with a [link](https://example.com) and `code`, long",
        "  enough to read as a sentence when joined.",
        "- Short.",
        "- " + "x" * 200,
        "Plain paragraph text is not a bullet.",
    ])
    script = ("const b=require('./web/title-backdrop.js');"
              f"process.stdout.write(JSON.stringify(b.releaseLines({json.dumps(body)})));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        "A bold claim with a link and code, long enough to read as a sentence when joined."]


def test_every_tip_is_said_in_the_readers_language():
    script = (WEB / "title-backdrop.js").read_text(encoding="utf-8")
    block = script[script.index("const TIPS = Object.freeze(["):script.index("]);", script.index("const TIPS"))]
    tips = re.findall(r"'([^']+)'", block)
    assert len(tips) == 6
    messages = json.loads((WEB / "locales" / "de.json").read_text(encoding="utf-8"))["messages"]
    for key in [*tips, "Tip", "New in {release}"]:
        assert key in messages, key
