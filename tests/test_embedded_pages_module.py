"""Scenes and Settlement Studio as tabs of the app window (web/embedded-pages.js).

They used to be separate pages that replaced the app, so returning from a
scene reloaded the open world from nothing. These pin the window's half of
the arrangement: links open the studio in its tab, a frame showing what is
asked for is left alone, a frame with unsaved work keeps its page, the
world's own return addresses are followed in place, and a frame left alone
long enough is written and unloaded, then reopens where it was.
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


def _run(script):
    module = (WEB / "embedded-pages.js").as_posix()
    source = textwrap.dedent(f"""
        const embedded = require({json.dumps(module)});
        const ORIGIN = 'http://127.0.0.1:9';
        function frame(id) {{
          const attrs = new Map();
          const element = {{ id, loads: 0, replaced: 0, flushResult: true, flushes: 0,
            getAttribute: name => attrs.has(name) ? attrs.get(name) : null,
            setAttribute(name, value) {{
              attrs.set(name, String(value));
              if (name === 'src') {{ element.loads += 1; show(String(value)); }}
            }},
            contentWindow: null }};
          function show(address) {{
            if (address === 'about:blank') {{
              element.contentWindow = {{ location: {{ pathname: 'blank', search: '', hash: '' }} }};
              return;
            }}
            const url = new URL(address, ORIGIN);
            element.contentWindow = {{
              location: {{ pathname: url.pathname, search: url.search, hash: url.hash,
                replace(next) {{ element.replaced += 1; show(next); }} }},
              CartoVoxPage: {{ flush: async () => {{ element.flushes += 1; return element.flushResult; }} }},
            }};
          }}
          return element;
        }}
        const frames = {{ 'scenes-frame': frame('scenes-frame'), 'settlement-frame': frame('settlement-frame'), 'tabletop-frame': frame('tabletop-frame') }};
        const document = {{ getElementById: id => frames[id] || null }};
        const log = {{ tabs: [], notices: [], followed: [], assigned: [] }};
        let world = 'world_a';
        const timers = [];
        function make(extra = {{}}) {{
          const window = {{ location: {{ origin: ORIGIN, assign: url => log.assigned.push(url) }} }};
          let controller;
          controller = embedded.create({{ document, window, origin: ORIGIN,
            switchTab: tab => {{ log.tabs.push(tab); controller.tabShown(tab); }},
            activeWorldId: () => world,
            followWorldLink: async params => {{ log.followed.push(Object.fromEntries(params)); return true; }},
            notify: notice => log.notices.push(notice.title),
            setTimeout: (fn, ms) => {{ timers.push(fn); return timers.length; }},
            clearTimeout: id => {{ timers[id - 1] = null; }},
            ...extra }}).init();
          return {{ controller, window }};
        }}
        const address = id => {{
          const location = frames[id].contentWindow?.location;
          return location ? location.pathname + location.search + location.hash : null;
        }};
        (async () => {{
          {script}
        }})().catch(error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def test_the_scenes_tab_opens_this_worlds_scenes_and_keeps_them_open():
    result = _run("""
      const { controller, window } = make();
      const host = typeof window.CartoVoxHost.navigate;
      controller.tabShown('scenes');
      const first = address('scenes-frame');
      controller.tabShown('studio');
      controller.tabShown('scenes');
      process.stdout.write(JSON.stringify({ host, first,
        loads: frames['scenes-frame'].loads, replaced: frames['scenes-frame'].replaced,
        settlementLoads: frames['settlement-frame'].loads }));
    """)
    assert result == {"host": "function", "first": "/scene-studio.html?world_id=world_a",
                      "loads": 1, "replaced": 0, "settlementLoads": 0}


def test_another_world_shows_its_own_scenes_but_a_scene_link_is_kept():
    result = _run("""
      const { controller } = make();
      controller.tabShown('scenes');
      world = 'world_b';
      controller.tabShown('studio'); controller.tabShown('scenes');
      await new Promise(resolve => setTimeout(resolve, 0));
      const followed = address('scenes-frame');
      await controller.open('/scene-studio.html?scene=s1');
      controller.tabShown('studio'); controller.tabShown('scenes');
      process.stdout.write(JSON.stringify({ followed, kept: address('scenes-frame'),
        tabs: log.tabs }));
    """)
    assert result["followed"] == "/scene-studio.html?world_id=world_b"
    assert result["kept"] == "/scene-studio.html?scene=s1"
    assert result["tabs"] == ["scenes"]


def test_links_open_the_right_studio_and_the_world_is_followed_in_place():
    result = _run("""
      const { controller } = make();
      const opened = await controller.navigate(ORIGIN + '/city-builder.html?world_id=world_a&place=C1');
      const settlement = address('settlement-frame');
      await controller.navigate('/?scene_world=world_a&scene_feature=C1');
      await controller.navigate('/');
      await controller.navigate('/settlement-import.html');
      process.stdout.write(JSON.stringify({ opened, settlement, ...log }));
    """)
    assert result["opened"] is True
    assert result["settlement"] == "/city-builder.html?world_id=world_a&place=C1"
    assert result["tabs"] == ["settlement", "archive"]
    assert result["followed"] == [{"scene_world": "world_a", "scene_feature": "C1"}]
    # The retired Settlement Studio address is no studio of the window any more.
    assert result["assigned"] == ["http://127.0.0.1:9/settlement-import.html"]


def test_a_frame_that_cannot_save_keeps_its_page_and_says_why():
    result = _run("""
      const { controller } = make();
      await controller.open('/scene-studio.html?scene=s1');
      frames['scenes-frame'].flushResult = false;
      const moved = await controller.open('/scene-studio.html?scene=s2');
      const same = await controller.open('/scene-studio.html?scene=s1');
      process.stdout.write(JSON.stringify({ moved, same, shown: address('scenes-frame'),
        notices: log.notices, flushes: frames['scenes-frame'].flushes }));
    """)
    assert result["moved"] is False
    assert result["shown"] == "/scene-studio.html?scene=s1"
    assert result["notices"] == ["The open scene is still saving"]
    # The address already shown needs no save at all.
    assert result["same"] is True and result["flushes"] == 1


def test_leaving_saves_and_a_long_absence_unloads_then_reopens_where_it_was():
    result = _run("""
      const { controller } = make();
      await controller.open('/scene-studio.html?scene=s1');
      controller.tabShown('studio');
      const flushedOnLeave = frames['scenes-frame'].flushes;
      const pending = timers.filter(Boolean).length;
      await timers.find(Boolean)();
      const unloaded = frames['scenes-frame'].getAttribute('src');
      controller.tabShown('scenes');
      process.stdout.write(JSON.stringify({ flushedOnLeave, pending, unloaded,
        reopened: address('scenes-frame') }));
    """)
    assert result["flushedOnLeave"] == 1
    assert result["pending"] == 1
    assert result["unloaded"] == "about:blank"
    assert result["reopened"] == "/scene-studio.html?scene=s1"


def test_embedded_pages_load_the_frame_helper_and_leave_through_it():
    for page in ("scene-studio.html", "city-builder.html", "tabletop.html"):
        assert 'src="embedded-page.js"' in (WEB / page).read_text(encoding="utf-8")
    studio = (WEB / "scene-studio.js").read_text(encoding="utf-8")
    assert "location.href =" not in studio
    assert "CartoVoxPage.onFlush(" in studio
    assert "globalThis.CartoVoxPage?.onFlush(" in (WEB / "city-builder.js").read_text(encoding="utf-8")
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="scenes-frame"' in index and 'id="settlement-frame"' in index
    assert 'data-tab="scenes"' in index


def test_tabletop_stays_in_app_resumes_and_protects_unsaved_forms():
    result = _run("""
      const { controller } = make();
      await controller.open('/tabletop.html?scene=s1');
      controller.tabShown('archive');
      const timersWhilePlaying = timers.filter(Boolean).length;
      await controller.open('/tabletop.html?scene=');
      const resumed = address('tabletop-frame');
      frames['tabletop-frame'].flushResult = false;
      const saved = await controller.flush();
      const moved = await controller.open('/tabletop.html?scene=s2');
      process.stdout.write(JSON.stringify({resumed, saved, moved, timersWhilePlaying,
        tabs: log.tabs, notices: log.notices, assigned: log.assigned}));
    """)
    assert result == {"resumed": "/tabletop.html?scene=s1", "saved": False,
                      "moved": False, "timersWhilePlaying": 0,
                      "tabs": ["tabletop", "tabletop"],
                      "notices": ["The tabletop has unsaved edits"], "assigned": []}
