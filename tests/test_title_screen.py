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


#: An author who has seen this version's welcome: the bootstrap's own
#: decisions, without the newcomer's card.
SEEN_WELCOME = {"cartovox.tourSeenVersion.v1": "1.0.0"}


def _decide(local=None, session=None, search="", newcomer=False):
    """Run the head bootstrap against fake storage; what it set on <html>."""
    local = dict(local or {}) if newcomer else {**SEEN_WELCOME, **(local or {})}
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
    # CSS shows the bundled globe until the Library confirms an open world.
    assert shown["style"] == {}
    assert _decide()["style"] == {}
    # Off in Settings, already shown in this window, or a return from Scenes:
    # the app opens as before.
    off = {"cartovox.appPreferences.v1": json.dumps({"workspace": {"titleScreen": False}})}
    assert _decide(local=off)["attributes"] == {}
    assert _decide(session={"cartovox.titleScreenSeen": "1"})["attributes"] == {}
    assert _decide(search="?scene_world=w1")["attributes"] == {}
    # A damaged record reads as the defaults, as app-settings.js reads it.
    damaged = _decide(local={"cartovox.appPreferences.v1": "{not json"})
    assert damaged["attributes"] == {"data-title-screen": "shown"}


@pytest.mark.skipif(not NODE, reason="Node runs the head bootstrap")
def test_a_newcomer_opens_on_the_title_screen_with_its_welcome_card():
    """1.0: one first-run path. The welcome is a card on the title screen
    from the first frame, never a modal after it."""
    first = _decide(newcomer=True)
    assert first["attributes"] == {"data-title-screen": "shown", "data-title-welcome": "shown"}
    # No title screen (turned off, or seen this window): no card either.
    assert _decide(session={"cartovox.titleScreenSeen": "1"}, newcomer=True)["attributes"] == {}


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


# A start screen opened again over the running app, driven through
# title-screen.js with just enough of a page to bind it.
_RETURN_HARNESS = r"""
const api = require('./web/title-screen.js');
const listeners = {};
const on = (bag, type, fn) => { (bag[type] = bag[type] || []).push(fn); };
const element = (props = {}) => ({
  hidden: false, dataset: {}, textContent: '', listeners: {},
  classList: { set: new Set(), add(n) { this.set.add(n); }, remove(n) { this.set.delete(n); },
    contains(n) { return this.set.has(n); } },
  addEventListener(type, fn) { on(this.listeners, type, fn); },
  removeAttribute() {}, focus() { doc.activeElement = this; }, blur() { doc.activeElement = doc.body; },
  getClientRects: () => [1], closest() { return null; }, ...props,
});
const items = ['continue', 'new', 'library'].map(action => element({ dataset: { titleAction: action } }));
items[0].hidden = true;
items.forEach(item => { item.closest = selector => (selector === '.title-item' ? item : null); });
const attributes = { 'data-title-screen': 'left' };
const styles = {};
const style = { setProperty: (name, value) => { styles[name] = value; } };
const screen = element({
  style,
  querySelectorAll: () => items,
  querySelector: selector => (selector.includes('continue') ? items[0] : element()),
  contains: node => items.includes(node),
});
const ids = { 'title-screen': screen, 'title-continue-when': element(), 'title-continue-world': element(),
  'tab-archive': element({ dataset: { libraryState: 'ready' } }), 'main-content': element() };
const doc = {
  readyState: 'complete', body: element(),
  documentElement: { style, getAttribute: name => attributes[name] ?? null,
    setAttribute: (name, value) => { attributes[name] = value; } },
  getElementById: id => ids[id] || null,
  addEventListener: (type, fn) => on(listeners, type, fn),
};
doc.activeElement = doc.body;
const calls = [];
const extra = JSON.parse(process.argv[3] || '{}');
const saved = { ...(extra.stored || {}) };
const store = extra.stored ? {
  getItem: key => (key in saved ? saved[key] : null),
  setItem: (key, value) => { saved[key] = String(value); },
  removeItem: key => { delete saved[key]; },
} : null;
const winListeners = {};
const win = {
  setTimeout: fn => { fn(); return 1; }, clearTimeout() {},
  addEventListener: (type, fn) => on(winListeners, type, fn),
  requestAnimationFrame: fn => fn(), requestIdleCallback: fn => fn(), performance: {},
  MutationObserver: class { observe() {} disconnect() {} },
  screen: extra.screen, devicePixelRatio: extra.ratio,
};
let tab = 'atlas';
let open = process.argv[1] === 'open' ? 'w1' : null;
const world = { id: 'w1', name: 'Skirfell', saved: 'Last saved today', ...JSON.parse(process.argv[2] || '{}') };
const controller = api.create({
  document: doc, window: win, localStorage: store, sessionStorage: null,
  switchTab: name => { calls.push(['switchTab', name]); tab = name; },
  activeTab: () => tab,
  activeWorldId: () => open,
  continueWorld: () => world,
  openWorld: async id => { calls.push(['openWorld', id]); tab = 'studio'; },
  loadBackdrop: () => Promise.reject(new Error('no backdrop here')),
  preferences: () => null,
}).init();
const before = attributes['data-title-screen'];
// The rail's logo: any [data-open-start-screen] control.
const logo = element();
logo.closest = selector => (selector === '[data-open-start-screen]' ? logo : null);
listeners.click.forEach(fn => fn({ target: logo, preventDefault() {} }));
const shown = attributes['data-title-screen'];
const continueShown = !items[0].hidden;
const currentIsContinue = items[0].classList.contains('is-current');
const settled = screen.classList.contains('is-settled');
const shape = attributes['data-title-shape'];
const sheetStyles = { ...styles };
screen.listeners.click.forEach(fn => fn({ target: items[0], preventDefault() {} }));
// Opened from the Library: remembered for the next launch.
if (extra.opened) {
  open = extra.opened;
  delete saved['cartovox.titleWorld.v1'];
  (winListeners['cartovox:world-opened'] || []).forEach(fn => fn({ detail: { id: open } }));
}
setTimeout(() => process.stdout.write(JSON.stringify({
  before, shown, continueShown, currentIsContinue, settled, calls, shape, styles: sheetStyles,
  after: attributes['data-title-screen'], hasShow: typeof controller.show,
  stored: saved['cartovox.titleWorld.v1'] ? JSON.parse(saved['cartovox.titleWorld.v1']) : null,
})), 20);
"""


def _return_to_start(world_open, world=None, **extra):
    result = subprocess.run([NODE, "-e", _RETURN_HARNESS, "open" if world_open else "closed",
                             json.dumps(world or {}), json.dumps(extra)],
                            cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="Node drives title-screen.js")
def test_the_logo_brings_the_start_screen_back_and_continue_returns_to_the_workspace():
    # Launched without it (turned off, or a reload): the way back still works.
    seen = _return_to_start(world_open=True)
    assert seen["before"] == "left" and seen["shown"] == "shown"
    assert seen["hasShow"] == "function"
    # Already settled (no second entrance), on Continue for the open world.
    assert seen["settled"] and seen["continueShown"] and seen["currentIsContinue"]
    # Continue goes back to the workspace beneath, without reopening the
    # world (which would reset its map), and the screen leaves.
    assert seen["calls"] == [["switchTab", "atlas"]]
    assert seen["after"] == "left"
    # Nothing open any more: Continue opens the world as at launch.
    closed = _return_to_start(world_open=False)
    assert closed["calls"] == [["openWorld", "w1"]]


@pytest.mark.skipif(not NODE, reason="Node drives title-screen.js")
def test_only_the_planet_follows_the_world_and_never_wraps_a_flat_sheet():
    base = "/api/worlds/w1/file/"
    globe = _return_to_start(True, {"shape": "globe", "map": base + "01_relief.png?globe=1"})
    assert globe["shape"] == "globe"
    assert globe["styles"]["--title-world"] == f'url("{base}01_relief.png?globe=1")'
    disc = _return_to_start(True, {"shape": "disc", "sheet": "/api/worlds/w1/region-world/picture"})
    assert disc["shape"] == "disc"
    assert disc["styles"]["--title-sheet"] == 'url("/api/worlds/w1/region-world/picture")'
    assert "--title-world" not in disc["styles"]
    for shape in ("region", "flat"):
        plate = _return_to_start(True, {"shape": shape, "sheet": base + "maps/relief.png"})
        assert plate["shape"] == "plate"
    # No world to resume: the example world's globe.
    nothing = _return_to_start(True, {"shape": "region", "sheet": ""})
    assert nothing["shape"] == "globe" and nothing["styles"]["--title-world"] == "none"


TITLE_KEY = "cartovox.titleWorld.v1"


@pytest.mark.skipif(not NODE, reason="Node runs the head bootstrap")
def test_remembered_world_art_waits_for_the_library():
    for record in (
        {"id": "world_saltroads", "shape": "globe"},
        {"id": "w1", "shape": "disc", "sheet": "/api/worlds/w1/title-picture?size=2048"},
        {"id": "w1", "shape": "region", "sheet": "/api/worlds/w1/region-world/picture"},
    ):
        seen = _decide(local={"fantasymap.activeWorldId": record["id"],
                              TITLE_KEY: json.dumps(record)})
        assert seen["attributes"] == {"data-title-screen": "shown"}
        assert seen["style"] == {}


@pytest.mark.skipif(not NODE, reason="Node loads title-screen.js")
def test_the_title_picture_is_sized_for_the_screen_and_its_density():
    script = ("const s=require('./web/title-screen.js');process.stdout.write(JSON.stringify(["
              "s.pictureSize(1512,982,2),s.pictureSize(2560,1440,2),s.pictureSize(1920,1080,1),"
              "s.pictureSize(3840,2160,1),s.pictureSize(1440,900,1),s.pictureSize(0,0,2)]));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    # A MacBook's Retina screen, a 5K display, a 1080p screen (the card is
    # enough), a 4K screen at 1x, a small screen, and no screen at all.
    assert json.loads(result.stdout) == [1600, 2560, 0, 2048, 0, 0]
    from world.title_picture import SIZES
    script = (WEB / "title-screen.js").read_text(encoding="utf-8")
    assert f"PICTURE_SIZES = Object.freeze([{', '.join(str(s) for s in SIZES)}])" in script


@pytest.mark.skipif(not NODE, reason="Node drives title-screen.js")
def test_a_large_screen_asks_for_the_sharper_picture_and_remembers_the_shape():
    region = {"shape": "region", "sheet": "/api/worlds/w1/region-world/picture"}
    big = {"screen": {"width": 2560, "height": 1440}, "ratio": 2}
    # First time: the card at once (the sharp one replaces it once loaded).
    seen = _return_to_start(True, region, stored={}, **big)
    assert seen["shape"] == "plate"
    assert seen["styles"]["--title-sheet"] == 'url("/api/worlds/w1/region-world/picture")'
    # Shown sharp last time: sharp from the start.
    sharp = "/api/worlds/w1/title-picture?size=2560"
    last = json.dumps({"id": "w1", "shape": "region", "sheet": sharp, "aspect": 1.5})
    seen = _return_to_start(True, region, stored={TITLE_KEY: last}, **big)
    assert seen["styles"]["--title-sheet"] == f'url("{sharp}")'
    # A small screen keeps the card.
    seen = _return_to_start(True, region, stored={TITLE_KEY: last},
                            screen={"width": 1440, "height": 900}, ratio=1)
    assert seen["styles"]["--title-sheet"] == 'url("/api/worlds/w1/region-world/picture")'
    # A world opened from the Library is remembered by its shape.
    seen = _return_to_start(False, {"shape": "disc", "sheet": "/api/worlds/w1/region-world/picture"},
                            stored={}, opened="w1")
    assert seen["stored"] == {"id": "w1", "shape": "disc", "sheet": "/api/worlds/w1/region-world/picture"}
    seen = _return_to_start(False, {"shape": "region", "sheet": ""}, stored={}, opened="w1")
    assert seen["stored"] == {"id": "w1", "shape": "region"}
    # A globe is remembered as one; no world to resume forgets it.
    seen = _return_to_start(True, {"shape": "globe", "map": "/api/worlds/w1/file/01_relief.png?globe=1"},
                            stored={TITLE_KEY: last})
    assert seen["stored"] == {"id": "w1", "shape": "globe"}
    library = (WEB / "app-library.js").read_text(encoding="utf-8")
    assert "new CustomEvent('cartovox:world-opened'" in library


def _flat_world(folder: Path, edge="walled", rows=30, cols=60):
    import numpy as np
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "flat_world.json").write_text(json.dumps({"grid": {"width": cols, "height": rows}}))
    (folder / "world_config.json").write_text(json.dumps({"flat_edge": edge}))
    y, x = np.mgrid[0:rows, 0:cols]
    elevation = (1500.0 - 60.0 * np.hypot(x - cols / 2, y - rows / 2) ** 1.2).astype(np.float32)
    river = np.zeros((rows, cols), bool)
    river[rows // 2, cols // 2:cols // 2 + 6] = True
    np.savez_compressed(folder / "world_data.npz", elevation=elevation, land=elevation > 0,
                        lake=np.zeros((rows, cols), bool), is_river=river,
                        flat_inside=np.ones((rows, cols), bool))
    return folder


def test_a_flat_world_is_drawn_again_at_the_size_asked_for(tmp_path):
    from PIL import Image
    import io
    from world import title_picture as tp
    world = _flat_world(tmp_path / "flat")
    assert tp.shape(str(world)) == "flat"
    body = tp.picture(str(world), 2048)
    image = Image.open(io.BytesIO(body))
    assert image.format == "WEBP" and image.size == (2048, 1024)
    # Kept: the same bytes without drawing again; a rebuilt world (new
    # saved fields) is drawn again.
    assert tp.picture(str(world), 2048) == body
    assert any((world / ".render-cache").iterdir())
    _flat_world(world, rows=40, cols=60)
    assert Image.open(io.BytesIO(tp.picture(str(world), 2048))).size == (2048, 1365)
    with pytest.raises(ValueError):
        tp.picture(str(world), 4096)


def test_imported_region_title_uses_its_travelling_card_before_tiles_exist(tmp_path):
    import io
    from PIL import Image
    from world import title_picture
    from world.region_worlds import card_paths

    rid = "r1234567890"
    (tmp_path / "world.json").write_text(json.dumps({
        "region_world": {"region": rid, "level": "standard"},
    }))
    card = Path(card_paths(str(tmp_path), rid)[0])
    card.parent.mkdir(parents=True)
    Image.new("RGB", (120, 80), (82, 117, 63)).save(card)
    picture = title_picture.picture(str(tmp_path), 1600)
    with Image.open(io.BytesIO(picture)) as shown:
        assert shown.format == "WEBP" and shown.size == (1600, 1067)
        assert max(abs(a - b) for a, b in zip(shown.getpixel((800, 500)), (82, 117, 63))) <= 3


def test_a_globe_has_no_title_picture_and_a_disc_is_cut_at_its_rim(tmp_path):
    from world import title_picture as tp
    from world.disc_worlds import FRAME_PAST_RIM
    (tmp_path / "world.json").write_text(json.dumps({"name": "Globe"}))
    with pytest.raises(tp.NotPictured):
        tp.shape(str(tmp_path))
    assert tp.rim_share({"rim_deg": 40.0}) == pytest.approx(1.0 / FRAME_PAST_RIM)
    assert tp.flat_size(720, 360, 2560) == (2560, 1280)
    # The disc's sharp picture is drawn at 100 %; the card, framed past the
    # rim, keeps 106 %.
    css = (WEB / "title-screen.css").read_text(encoding="utf-8")
    assert "background-size: var(--title-disc-size, 106%)" in css
    assert round(FRAME_PAST_RIM * 100) == 106


@pytest.mark.skipif(not NODE, reason="Node loads title-backdrop.js")
def test_the_footer_says_the_version_once_and_a_globe_asks_for_a_sharper_texture():
    script = ("const b=require('./web/title-backdrop.js');process.stdout.write(JSON.stringify(["
              "b.versionLine('CartoVox 1.0','1.0.0'),b.versionLine('Delta V16.1','0.9.18'),"
              "b.versionLine('','1.0.0'),b.versionLine('CartoVox 1.0.1','1.0.1'),"
              "b.textureSize(1512,982,2,360),b.textureSize(1920,1080,1,1440),"
              "b.textureSize(1512,982,2,2560),b.textureSize(0,0,2,360),b.TEXTURE_SIZES]));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out[:4] == ["CartoVox 1.0", "Delta V16.1 · 0.9.18", "1.0.0", "CartoVox 1.0.1"]
    # A Retina laptop and a 1080p screen want more than the relief sheet; a
    # Retina laptop wants more than 2,560 too; no screen asks for nothing.
    assert out[4:8] == [4096, 2048, 4096, 0]
    from world.title_picture import GLOBE_SIZES
    assert out[8] == list(GLOBE_SIZES)
    backdrop = (WEB / "title-backdrop.js").read_text(encoding="utf-8")
    assert "/title-picture?size=" in backdrop


def test_a_globe_world_is_pictured_from_the_world_maps_relief(tmp_path):
    from world import title_picture as tp
    (tmp_path / "world.json").write_text(json.dumps({"name": "Globe"}))
    assert tp._kind(str(tmp_path)) == "globe"
    # A region world whose region is not chosen yet stays unpictured.
    from world.region_worlds import MANIFEST_KEY
    (tmp_path / "world.json").write_text(json.dumps({"name": "Host", MANIFEST_KEY: {}}))
    with pytest.raises(tp.NotPictured):
        tp._kind(str(tmp_path))
    assert tp._ink_lines("M1,2 L3,4 L5,6 M7,8 L9,10") == [[(1, 2), (3, 4), (5, 6)], [(7, 8), (9, 10)]]
    assert tp._ink_lines("M1.5,2") == []


def test_a_globe_texture_may_be_4096_round_and_a_sheet_may_not(tmp_path):
    """1.0: a Retina laptop or a 4K screen shows about 4,000 texture pixels
    round the planet's equator, so a globe's texture is drawn from the
    relief tiles a level finer; a disc, region or flat sheet keeps its sizes."""
    from world import title_picture as tp
    from world.map_tiles import TILE_SIZE
    assert tp.GLOBE_SIZES == tp.SIZES + (4096,)
    assert [tp._globe_level(size) for size in (1600, 2048, 2560, 4096)] == [1, 1, 2, 2]
    assert 2 ** (tp._globe_level(4096) + 1) * TILE_SIZE == 4096
    from world.flat_library import FLAT_FILE
    (tmp_path / FLAT_FILE).write_text("{}")
    (tmp_path / "world.json").write_text(json.dumps({"name": "Flat"}))
    assert tp._kind(str(tmp_path)) == "flat"
    with pytest.raises(ValueError):
        tp.picture(str(tmp_path), 4096)
    with pytest.raises(ValueError):
        tp.picture(str(tmp_path), 3000)


def test_title_picture_pins_raster_and_ink_to_one_relief_revision(tmp_path, monkeypatch):
    import io
    from PIL import Image
    from world import map_tiles, title_picture

    saved = tmp_path / "projection_sources" / "01_relief.png"
    saved.parent.mkdir()
    Image.new("RGB", (32, 16), "#526f75").save(saved)
    tile = tmp_path / "tile.png"
    ink = tmp_path / "tile.json"
    Image.new("RGB", (map_tiles.TILE_SIZE, map_tiles.TILE_SIZE), "#6f8950").save(tile)
    ink.write_text('{"paths": []}')
    stamp = "before"
    requests = []

    def render_tile(_world_dir, _view, _level, _x, _y, *, projection,
                    expected_revision, geography=False):
        nonlocal stamp
        assert projection == "equirectangular"
        requests.append((expected_revision, geography))
        if expected_revision != stamp:
            raise map_tiles.StaleTileRevision(stamp)
        if stamp == "before":
            stamp = "after"
        return ink if geography else tile

    monkeypatch.setattr(map_tiles, "revision", lambda *_: stamp)
    monkeypatch.setattr(map_tiles, "render_tile", render_tile)

    fallback = title_picture.picture(str(tmp_path), 1600)
    assert requests == [("before", False), ("before", True)]
    assert Image.open(io.BytesIO(fallback)).size == (32, 16)
    cache = tmp_path / ".render-cache"
    assert not cache.exists() or not list(cache.iterdir())

    sharp = title_picture.picture(str(tmp_path), 1600)
    assert Image.open(io.BytesIO(sharp)).size == (1600, 800)
    assert {revision for revision, _ in requests[2:]} == {"after"}
    assert list(cache.iterdir())


@pytest.mark.parametrize("change", ["during_tile", "after_tiles"])
def test_title_picture_does_not_cache_a_race_or_mask_other_io(tmp_path, monkeypatch, change):
    import io
    from PIL import Image
    from world import map_tiles, title_picture

    saved = tmp_path / "projection_sources" / "01_relief.png"
    saved.parent.mkdir()
    Image.new("RGB", (32, 16), "#526f75").save(saved)
    stamp = "before"
    monkeypatch.setattr(map_tiles, "revision", lambda *_: stamp)

    def racing(*_):
        nonlocal stamp
        if change == "during_tile":
            raise map_tiles.TileChangedWhileDrawing("Source revision changed")
        stamp = "after"
        return Image.new("RGB", (1600, 800))

    monkeypatch.setattr(title_picture, "_globe", racing)
    body = title_picture.picture(str(tmp_path), 1600)
    assert Image.open(io.BytesIO(body)).size == (32, 16)
    cache = tmp_path / ".render-cache"
    assert not cache.exists() or not list(cache.iterdir())

    def unreadable(*_):
        raise OSError("Unreadable relief tiles")

    monkeypatch.setattr(title_picture, "_globe", unreadable)
    with pytest.raises(OSError, match="Unreadable relief tiles"):
        title_picture.picture(str(tmp_path), 1600)


@pytest.mark.parametrize("saved_relief", ["valid", "missing", "unreadable"])
def test_cold_title_yields_only_with_a_safe_saved_relief(tmp_path, monkeypatch, saved_relief):
    from concurrent.futures import ThreadPoolExecutor
    import io
    from threading import Event

    from PIL import Image
    from studio_routes.parsers import BinaryResponse
    from studio_routes.region_world_reads import get_title_picture
    from world import folder_access, map_tiles, render_cache, title_picture

    world_folder = tmp_path / f"globe-{saved_relief}"
    world_folder.mkdir()
    (world_folder / "world.json").write_text('{"name": "Title Test Globe"}')
    world = str(world_folder)
    saved = world_folder / "projection_sources" / "01_relief.png"
    saved.parent.mkdir()
    if saved_relief == "valid":
        Image.new("RGB", (32, 16), "#526f75").save(saved)
    elif saved_relief == "unreadable":
        saved.write_bytes(b"unreadable")
    else:
        assert not saved.exists()

    tile = tmp_path / "tile.png"
    ink = tmp_path / "tile.json"
    Image.new("RGB", (map_tiles.TILE_SIZE, map_tiles.TILE_SIZE), "#6f8950").save(tile)
    ink.write_text('{"paths": []}')
    requests = []
    waiting, moved = Event(), Event()
    original_wait = folder_access._CONDITION.wait_for

    def observe_wait(condition):
        if folder_access.writer_waiting(world):
            waiting.set()
        return original_wait(condition)

    def move():
        with folder_access.moving(world):
            moved.set()

    def render_tile(*_args, geography=False, **_kwargs):
        requests.append(geography)
        if len(requests) == 1:
            future = pool.submit(move)
            assert waiting.wait(5)
            assert not future.done()
            assert not folder_access.writer_waiting(str(tmp_path / "other"))
        return ink if geography else tile

    monkeypatch.setattr(folder_access._CONDITION, "wait_for", observe_wait)
    revision = f"held-{saved_relief}"
    monkeypatch.setattr(map_tiles, "revision", lambda *_: revision)
    exact_key = render_cache.key(
        "title-picture", title_picture.VERSION, "globe", 1600, [("relief-tiles", revision)])
    assert render_cache.lookup(world, exact_key) is None
    monkeypatch.setattr(map_tiles, "render_tile", render_tile)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with folder_access.reading(world):
            response = get_title_picture("world", world, {"size": ["1600"]}, {})
            assert isinstance(response, BinaryResponse), response
            assert waiting.is_set(), "Cold title did not encounter its pending writer"
            assert not moved.is_set()
            if saved_relief == "valid":
                assert requests == [False]
                assert response.cache_control == "private, no-store"
                assert response.body_etag is False
                assert Image.open(io.BytesIO(response.body)).size == (32, 16)
                assert render_cache.lookup(world, exact_key) is None
                assert not list((world_folder / ".render-cache").glob("*"))
            else:
                assert requests == [False, True] * 8
                assert Image.open(io.BytesIO(response.body)).size == (1600, 800)
                assert response.body_etag is True
        assert moved.wait(5)
    assert not folder_access.writer_waiting(world)

    with folder_access.reading(world):
        sharp = get_title_picture("world", world, {"size": ["1600"]}, {})
        after_render = list(requests)
        assert Image.open(io.BytesIO(sharp.body)).size == (1600, 800)
        assert sharp.cache_control == "private, no-cache" and sharp.body_etag is True
        assert title_picture.picture(world, 1600) == sharp.body
        assert requests == after_render


def test_a_discs_pictures_are_natural_colour_and_clear_past_its_edge(tmp_path, monkeypatch):
    """Audit (2026-11-25): the build window's last picture of a disc was in
    natural colour (its icy hub) and round; the finished card and title
    picture were brown relief on a dark square. They are drawn as that
    last picture now: natural colour, clear past the Edge."""
    import io
    from types import SimpleNamespace
    from PIL import Image
    from world import region_generation as rg
    from world import region_views as rv
    from world import title_picture
    from world.region_worlds import CARD_VIEW, card_paths

    assert CARD_VIEW == rg.LIVE_VIEWS["biomes"] == "natural_colour"
    # The card: an RGBA picture, whole inside the rim, clear in its corners.
    frame = SimpleNamespace(x_min_km=-1060.0, y_max_km=1060.0, w=212, h=212, cell_km=10.0)
    sf = SimpleNamespace(frame=frame)
    drawn = {}
    monkeypatch.setattr(rv, "_plan", lambda *_args: ({"steps": [sf]}, {}))
    monkeypatch.setattr(rv, "picture_step", lambda *_args: sf)

    def picture(_world, _rid, _level, _plan, _sf, width, height, view):
        drawn["view"] = view
        return Image.new("RGB", (width, height), (40, 90, 50))

    monkeypatch.setattr(rv, "_picture", picture)
    monkeypatch.setattr(rv, "_disc", lambda *_args: {"rim_km": 1000.0})
    body = rv.render_picture(str(tmp_path), "r1234567890", "standard", 200, 200, view=CARD_VIEW)
    with Image.open(io.BytesIO(body)) as card:
        assert card.mode == "RGBA" and drawn["view"] == "natural_colour"
        assert card.getpixel((100, 100))[3] == 255
        assert card.getpixel((0, 0))[3] == 0 and card.getpixel((199, 199))[3] == 0

    # The title picture keeps the card's clear corners: no dark square.
    rid = "r1234567890"
    (tmp_path / "world.json").write_text(json.dumps({"region_world": {
        "region": rid, "level": "standard",
        "disc": {"rim_deg": 40.0, "rim_km": 1000.0, "diameter_km": 2000.0}}}))
    saved = Path(card_paths(str(tmp_path), rid)[0])
    saved.parent.mkdir(parents=True)
    saved.write_bytes(body)
    with Image.open(io.BytesIO(title_picture.picture(str(tmp_path), 1600))) as shown:
        assert shown.mode == "RGBA" and shown.size == (1600, 1600)
        assert shown.getpixel((800, 800))[3] == 255
        assert shown.getpixel((2, 2))[3] == 0


@pytest.mark.skipif(not NODE, reason="Node loads title-backdrop.js")
def test_parallax_moves_three_layers_by_transform_not_by_restyling_the_screen():
    """RD13 (2): each pointer move wrote two custom properties on the title
    screen, which every element under it inherited, so the whole menu was
    restyled per frame. The three layers now get their own transform, and
    a move too small to see is not written at all."""
    script = ("const b=require('./web/title-backdrop.js');process.stdout.write(JSON.stringify(["
              "b.PARALLAX,b.PARALLAX_STEP,b.parallaxTransform(0.123,-0.5,-22,-16,'-50%'),"
              "b.parallaxTransform(-0,0,-4,-3,''),b.parallaxTransform(1,1,-10,-8,'')]));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    layers, step, planet, still, edge = json.loads(result.stdout)
    # The same reach as the old custom-property rules, layer by layer.
    assert layers == [[".title-stars", -4, -3, ""], [".title-pan", -10, -8, ""],
                      [".title-planet", -22, -16, "-50%"]]
    assert 0 < step * 22 < 0.25, "a skipped move is under a quarter of a pixel on the planet"
    assert planet == "translate3d(-2.706px, calc(-50% + 8px), 0)"
    assert still == "translate3d(0px, 0px, 0)" and edge == "translate3d(-10px, -8px, 0)"
    css = (WEB / "title-screen.css").read_text(encoding="utf-8")
    backdrop = (WEB / "title-backdrop.js").read_text(encoding="utf-8")
    assert "--title-px" not in css + backdrop and "--title-py" not in css + backdrop
    # Each layer still starts where it was and eases as before.
    for selector, start in ((".title-stars", "translate3d(0, 0, 0)"), (".title-pan", "translate3d(0, 0, 0)"),
                            (".title-planet", "translate3d(0, -50%, 0)")):
        rule = re.search(re.escape(selector) + r" \{(.*?)\n\}", css, re.S).group(1)
        assert f"transform: {start};" in rule and "transition: transform" in rule
    # Drift and twinkle stay (owner, 6 Dec).
    assert "animation: title-twinkle" in css and "title-drift 90s" in css


@pytest.mark.skipif(not NODE, reason="Node loads title-backdrop.js")
def test_software_drawing_is_told_from_a_graphics_card():
    script = """
      const b = require('./web/title-backdrop.js');
      const gl = name => ({ RENDERER: 7937, getExtension: () => ({ UNMASKED_RENDERER_WEBGL: 37446 }),
                            getParameter: key => (key === 37446 ? name : 'WebKit WebGL') });
      process.stdout.write(JSON.stringify([
        'ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (LLVM 10.0.0)), SwiftShader driver)',
        'llvmpipe (LLVM 15.0.7, 256 bits)', 'ANGLE (Microsoft, Microsoft Basic Render Driver (WARP))',
        'ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)',
        'ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 Direct3D11 vs_5_0 ps_5_0, D3D11)',
      ].map(name => b.softwareRenderer(gl(name))).concat([b.softwareRenderer(null),
        b.softwareRenderer({ getExtension: () => { throw new Error('lost'); } })])));
    """
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [True, True, True, False, False, False, False]
    backdrop = (WEB / "title-backdrop.js").read_text(encoding="utf-8")
    # Decoration rests: thirty frames a second, fewer on a slow machine or
    # software drawing, and the planet waits out the gaps (1.3.1).
    assert "fps: titleFps(win)" in backdrop and "const TITLE_FPS = 30;" in backdrop
    assert "restInBackground: true" in backdrop
    assert "if (softwareRenderer(globe.renderer?.getContext?.())) {" in backdrop


def test_the_planet_shader_skips_only_work_whose_weight_is_zero():
    """RD13 (2): town lights and the sun's sharp point are skipped where they
    would add exactly 0, which kept the title planet bit-identical on Metal
    and SwiftShader in a 32-pose comparison. The sea's glint is not
    branched: on Metal a branch round it moved one pixel by one level at
    zero realism, so it stays as it was."""
    globe = (WEB / "globe.js").read_text(encoding="utf-8")
    surface = globe[globe.index("const SURFACE_FRAGMENT"):globe.index("const CLOUD_SCALE")]
    assert "if (cityLights > 0.0 && hasNight < 0.5 && sun < 0.02) {" in surface
    assert "float dark = smoothstep(0.02, -0.22, sun);" in surface  # 0 from 0.02 up: the guard's edge
    assert "if (towns > 0.0) {" in surface
    assert "(sunPoint > 0.0 ? pow(nh, 1400.0) * 1.1 * sunPoint : 0.0)" in surface
    assert "if (water > 0.0" not in surface
    # The studio light is worked out under full realism too: the last mix
    # may round through it.
    assert "if (realism < 1.0)" not in surface and "if (realism > 0.0)" not in surface
    assert "gl_FragColor = vec4(mix(studio, photo, realism), 1.0);" in surface


@pytest.mark.skipif(not NODE, reason="Node loads title-ring.js")
def test_a_ring_is_one_band_with_its_map_inside_reading_east_to_the_right():
    """RD13 (1): the title's ringworld is its own small drawing (title-ring.js),
    not a body shape of the World map's planet."""
    script = """
      const r = require('./web/title-ring.js');
      const mesh = r.bandMesh(r.bandHeight(1 / 6), 8);
      const point = i => Array.from(mesh.points.slice(i * r.STRIDE, (i + 1) * r.STRIDE));
      const points = Array.from({length: mesh.points.length / r.STRIDE}, (_, i) => point(i));
      // Every triangle faces the way its normal says.
      const faced = [];
      for (let t = 0; t < mesh.triangles.length; t += 3) {
        const [a, b, c] = [0, 1, 2].map(k => points[mesh.triangles[t + k]]);
        const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], w = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
        const n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
        faced.push(n[0] * a[3] + n[1] * a[4] + n[2] * a[5] > 0);
      }
      process.stdout.write(JSON.stringify({
        heights: [r.bandHeight(1 / 6), r.bandHeight(1 / 60), r.bandHeight(1 / 600), r.bandHeight(0), r.HEIGHT],
        count: points.length, triangles: mesh.triangles.length / 3, faced: faced.every(Boolean),
        ground: points.filter(p => p[8] === r.PART.ground),
      }));
    """
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    import math
    low, high = out["heights"][4]
    # True proportion where it reads as a band; a default ring (6:1) is a
    # short tube in truth and is drawn at the tallest band instead.
    assert out["heights"][:4] == [high, pytest.approx(2 * math.pi / 60), low, 0.42]
    # Ground, hull and two rim walls, 9 points round each edge.
    assert out["count"] == 4 * 2 * 9 and out["triangles"] == 4 * 2 * 8 and out["faced"]
    ground = out["ground"]
    # The ground faces the centre, north rim (v 0) at the top.
    assert all(abs(p[3] + p[0]) < 1e-6 and abs(p[5] + p[2]) < 1e-6 for p in ground)
    assert all((p[7] == 0) == (p[1] > 0) for p in ground)
    # Seen from outside the near side, across the centre, the far side's
    # ground (z < 0) runs east (u rising) to the right (x rising).
    far = sorted((p for p in ground if p[2] < -0.5 and p[1] > 0), key=lambda p: p[0])
    assert [p[6] for p in far] == sorted(p[6] for p in far)
    # The map wraps once round: u runs 1 -> 0 with the seam closed.
    assert {round(p[6], 6) for p in ground} == {round(1 - i / 8, 6) for i in range(9)}


@pytest.mark.skipif(not NODE, reason="Node loads title-backdrop.js")
def test_a_ring_asks_for_a_texture_twice_its_box_and_never_the_example_globe():
    script = ("const b=require('./web/title-backdrop.js');process.stdout.write(JSON.stringify(["
              "b.ringTextureSize(1440,900,1,1200),b.ringTextureSize(1512,982,2,1200),"
              "b.ringTextureSize(1440,900,1,2048),b.ringTextureSize(0,0,2,0),b.RING_SIZES]));")
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    from world.title_picture import SIZES
    assert out == [1600, 2560, 0, 0, list(SIZES)]
    backdrop = (WEB / "title-backdrop.js").read_text(encoding="utf-8")
    ring = backdrop[backdrop.index("async function showRing"):backdrop.index("function ringTexture(world")]
    # Every way the flat sheet stays: reduced motion, no WebGL2, Safe
    # graphics, a software renderer (and a context the browser calls slow).
    assert "reduced() || !Ring || typeof win.WebGL2RenderingContext !== 'function'" in ring
    assert "if (await safeGraphics()) {" in ring
    assert "software: softwareRenderer" in ring
    assert "firstImage(sheets, '')" in ring and "firstImage([sharp], '')" in ring
    # A canvas keeps its first context, lost or refused: a fresh one each time.
    assert "if (canvas) used.replaceWith(canvas);" in ring
    # What was decided is on the page: the band, or the sheet.
    assert ring.count("settleRing('sheet')") >= 3 and "settleRing('band')" in ring
    drawing = (WEB / "title-ring.js").read_text(encoding="utf-8")
    assert "failIfMajorPerformanceCaveat: true" in drawing
    assert "if (!gl || options.software?.(gl)) { lose(); return null; }" in drawing
    # It draws only while shown, and stops when the title screen goes.
    assert "() => textured && visible()" in drawing and "() => ready() && visible()" in drawing
    # ...and rests while the window is behind another (1.3.1).
    assert "win.addEventListener?.('blur', onBlur);" in drawing
    assert "visible: () => title.isShown() && !reduced()" in ring
    put_away = backdrop[backdrop.index("disposing = win.setTimeout(() => {"):]
    put_away = put_away[:put_away.index("}, 400);")]
    assert "dispose();" in put_away and "dropRing();" in put_away
    # Shown again, the planet draws on a fresh canvas: dispose() lost the
    # last one's context, and the still frame is decided afresh.
    assert "is-world-still" in put_away
    assert "used.replaceWith(used.cloneNode(false));" in backdrop[backdrop.index("async function planet"):]
    # The World map's planet has no ring body (the fork's design, not taken).
    globe = (WEB / "globe.js").read_text(encoding="utf-8")
    assert "setBodyShape" not in globe and "innerRing" not in globe
    # Loaded with the title's other living parts, before the backdrop.
    assert INDEX.index('<script src="title-ring.js"') < INDEX.index('<script src="title-backdrop.js"')
    assert '<canvas id="title-ring-canvas"></canvas>' in INDEX


@pytest.mark.skipif(not NODE, reason="Node loads the title renderer")
def test_title_spin_decay_is_independent_of_frame_rate_and_torus_closes():
    subprocess.run([NODE, "-e", """
      const assert = require('node:assert/strict');
      const {coast} = require('./web/title-backdrop.js');
      const a = coast(-0.01, 60), b = coast(-0.01, 20), c = coast(b.velocity, 40);
      assert.ok(Math.abs(a.angle - b.angle - c.angle) < 1e-12);
      assert.ok(Math.abs(a.velocity - c.velocity) < 1e-12);
      assert.ok(Math.abs(coast(0.01, 2000).velocity) < 0.00003);
      const {torusMesh, STRIDE} = require('./web/title-ring.js');
      const {points, triangles} = torusMesh(0.4, 12, 8);
      assert.equal(points.length, 13 * 9 * STRIDE);
      assert.equal(triangles.length, 12 * 8 * 6);
      for (let j = 0; j <= 8; ++j)
        for (let k = 0; k < 3; ++k)
          assert.ok(Math.abs(points[j*STRIDE+k] - points[(108+j)*STRIDE+k]) < 1e-6);
    """], check=True)
