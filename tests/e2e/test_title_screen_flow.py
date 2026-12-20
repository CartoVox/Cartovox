"""The title screen: what CartoVox opens on (web/title-screen.js).

Every other journey starts at the Library, as a reload in the same window
does (conftest.py marks the title screen seen). These clear that mark and
reload, which is a launch: the menu over the last world, Continue, New
world, Esc to the Library, its own off switch, reduced motion, and the
first-run welcome on top of it with all three of its ways out.
"""
from __future__ import annotations

import re

import pytest

from conftest import FIXTURE_ID, FIXTURE_NAME

pytestmark = pytest.mark.e2e

SEEN = "cartovox.titleScreenSeen"


def launch(atlas_page, *, reduced: bool = False, first_run: bool = False):
    """Reload as a new launch of the app would open."""
    page = atlas_page.page
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    # The first run is a newcomer's: no worlds saved and no welcome seen
    # (with worlds saved, the welcome steps aside).
    if first_run:
        atlas_page.as_newcomer()
    page.evaluate("seen => sessionStorage.removeItem(seen)", SEEN)
    atlas_page.reload()
    page.locator("#title-screen").wait_for(state="visible")
    page.wait_for_function(
        "performance.getEntriesByName('cartovox.title.interactive').length === 1")
    return page


def focused(page) -> str:
    return page.evaluate("document.activeElement?.dataset.titleAction || ''")


def wait_until_left(page) -> None:
    page.wait_for_function("document.documentElement.dataset.titleScreen === 'left'")
    page.locator("#title-screen").wait_for(state="hidden")


def test_the_menu_is_driven_from_the_keyboard_and_esc_goes_to_the_library(atlas_page):
    from playwright.sync_api import expect

    requests = []
    endpoints = ("/api/worlds", "/api/collection", "/api/trash")
    atlas_page.page.on("request", lambda request: requests.append(request.url.split("?")[0]))
    page = launch(atlas_page)
    # The Library's list names the world Continue resumes, and Continue
    # takes the highlight before anything is touched.
    page.wait_for_function("document.activeElement?.dataset.titleAction === 'continue'")
    expect(page.locator("#title-continue-world")).to_have_text(FIXTURE_NAME)
    expect(page.locator("#title-continue-when")).to_contain_text("Last saved")
    # A browser has no window to quit.
    expect(page.locator('[data-title-action="quit"]')).to_be_hidden()

    page.keyboard.press("ArrowDown")
    assert focused(page) == "new"
    # A key finishes the entrance at once.
    expect(page.locator("#title-screen")).to_have_class(re.compile(r"\bis-settled\b"))
    # The highlighted item says what it opens; the others keep quiet.
    expect(page.locator('#title-note-new')).to_be_visible()
    expect(page.locator('#title-note-library')).to_be_hidden()
    page.keyboard.press("ArrowDown")
    assert focused(page) == "library"
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    assert focused(page) == "continue"
    page.keyboard.press("ArrowUp")
    assert focused(page) == "help", "the menu wraps round"
    page.keyboard.press("Home")
    assert focused(page) == "continue"
    page.keyboard.press("End")
    assert focused(page) == "help"

    # The backdrop arrives after the menu works: tips, and the planet
    # wherever this browser can draw WebGL 2.
    page.wait_for_function("!document.getElementById('title-tip').hidden")
    page.wait_for_function("""() => document.getElementById('title-screen').classList.contains('has-globe')
      || !document.createElement('canvas').getContext('webgl2')""", timeout=20_000)

    page.keyboard.press("Escape")
    wait_until_left(page)
    expect(page.locator("#tab-archive")).to_have_class(re.compile(r"\bactive\b"))
    assert page.evaluate("key => sessionStorage.getItem(key)", SEEN) == "1"
    for endpoint in endpoints:
        assert sum(url.endswith(endpoint) for url in requests) == 1, endpoint
    # Once per launch: a reload in the same window opens on the app.
    atlas_page.reload()
    assert page.evaluate("document.documentElement.dataset.titleScreen") is None
    expect(page.locator("#title-screen")).to_be_hidden()
    atlas_page.open_fixture_world()


def test_continue_opens_the_last_world(atlas_page):
    page = launch(atlas_page)
    page.wait_for_function("document.activeElement?.dataset.titleAction === 'continue'")
    page.keyboard.press("Enter")
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("id => state.activeWorldId === id", arg=FIXTURE_ID)
    wait_until_left(page)
    atlas_page.wait_for_map_ready()


@pytest.mark.viewports('desktop', reason='the spherical title hands off from its saved map to WebGL')
def test_title_keeps_the_still_until_a_textured_frame_is_drawn(atlas_page):
    page = atlas_page.page

    def delay_textured_draw(route):
        response = route.fetch()
        script = response.text() + """
          const updateTitleTexture = PlanetGlobe.prototype.updateTexture;
          PlanetGlobe.prototype.updateTexture = function(...args) {
            if (this.canvas.id === 'title-globe-canvas' && !window.titleDrawHeld) {
              window.titleDrawHeld = true;
              const draw = this.renderer.render.bind(this.renderer);
              this.renderer.render = (...values) => {
                if (window.releaseTitleDraw || !this.material.map) draw(...values);
              };
            }
            return updateTitleTexture.apply(this, args);
          };
        """
        route.fulfill(response=response, body=script)

    page.route('**/globe.js*', delay_textured_draw)
    launch(atlas_page)
    page.wait_for_function('window.titleDrawHeld')
    assert not page.locator('#title-screen.has-globe').count()
    page.evaluate('window.releaseTitleDraw = true')
    page.locator('#title-screen.has-globe').wait_for()


@pytest.mark.viewports('desktop', 'compact', reason='globe fade and context restoration on the two title layouts')
def test_the_globe_still_pauses_after_the_fade_and_returns_on_context_loss(atlas_page):
    page = atlas_page.page
    page.add_init_script("""
      document.addEventListener('transitionstart', event => {
        if (event.propertyName === 'opacity' && event.target.matches('.title-planet-still')) {
          window.titleStillDuringFade = getComputedStyle(event.target, '::before').animationPlayState;
        }
      });
    """)
    launch(atlas_page)
    page.wait_for_function("""() => {
      const still = document.querySelector('.title-planet-still');
      return getComputedStyle(still).opacity === '0'
        && getComputedStyle(still, '::before').animationPlayState === 'paused';
    }""")
    assert page.evaluate('window.titleStillDuringFade') == 'running'

    canvas = page.locator('#title-globe-canvas')
    canvas.evaluate("""canvas => {
      window.titleContext = canvas.getContext('webgl2');
      window.titleContextLoss = window.titleContext.getExtension('WEBGL_lose_context');
      window.titleContextLoss.loseContext();
    }""")
    page.wait_for_function("""() => {
      const still = document.querySelector('.title-planet-still');
      return window.titleContext.isContextLost() && getComputedStyle(still).opacity === '1'
        && getComputedStyle(still, '::before').animationPlayState === 'running';
    }""")
    assert page.locator('#title-postcard').is_hidden()

    page.evaluate('window.titleContextLoss.restoreContext()')
    page.wait_for_function("""() => !window.titleContext.isContextLost()
      && document.getElementById('title-screen').classList.contains('is-globe-still-covered')""")
    button = page.locator('#title-postcard')
    assert button.is_visible()
    page.mouse.move(0, 0)
    page.wait_for_function("getComputedStyle(document.querySelector('#title-postcard')).opacity === '0'")
    page.locator('#title-planet').hover()
    button.click(trial=True)
    page.mouse.move(0, 0)
    button.focus()
    page.wait_for_function("getComputedStyle(document.querySelector('#title-postcard')).opacity === '1'")


@pytest.mark.parametrize("path", ["generate", "region", "draw"])
@pytest.mark.parametrize("entry", ["title", "library"])
def test_new_world_opens_the_first_step_of_its_path(atlas_page, path, entry):
    """New world offers every path. Library's explicit Generate goes directly to the brief."""
    from playwright.sync_api import expect

    page = atlas_page.page
    page.evaluate("""(path) => {
      localStorage.setItem('cartovox.createRoute', JSON.stringify({path, purpose: 'campaign'}));
      localStorage.setItem('cartovox.createStep.v1', JSON.stringify({search: 'candidates', own: 'review'}));
      localStorage.setItem('cartovox.createBriefSection.v1', 'story');
    }""", path)
    if entry == "title":
        page = launch(atlas_page)
        page.locator('[data-title-action="new"]').click()
        wait_until_left(page)
        expect(page.locator("#create-start-resume")).to_be_visible()
        assert page.evaluate("JSON.parse(localStorage.getItem('cartovox.createRoute')).path") == path
        page.locator('[data-route-choice="generate"]').click()
        page.locator('[data-route-choice="campaign"]').click()
    else:
        atlas_page.reload()
        page.locator('#library-new-world').click()
        page.locator('#tab-archive [data-create-choice="generate"]').click()
    page.locator("#tab-explorer.active").wait_for(state="visible")
    page.wait_for_function("""() => {
      const tab = document.getElementById('tab-explorer');
      return tab.dataset.createPath === 'generate' && tab.dataset.createRouteState === 'resolved';
    }""")
    page.wait_for_function("""() =>
      AtlasCreateWorkspaceController.currentStep() === 'describe'
      && !document.querySelector('#create-foundry [data-create-stage="describe"]').hidden""")
    section = "story" if entry == "title" else "planet"
    expect(page.locator("#brief-tab-" + section)).to_have_attribute("aria-selected", "true")
    # The purpose given before is kept; only the way in changed.
    assert page.evaluate(
        "JSON.parse(localStorage.getItem('cartovox.createRoute'))") == {
            "path": "generate", "purpose": "campaign"}
    assert not page.locator("#create-region").is_visible()


def test_start_with_the_title_screen_is_a_setting(atlas_page):
    from playwright.sync_api import expect

    page = launch(atlas_page)
    page.locator('[data-title-action="settings"]').click()
    start = page.locator("#title-screen-start")
    expect(start).to_be_checked()
    start.uncheck()
    assert page.evaluate("atlasAppSettings.get().workspace.titleScreen") is False
    # Settings opens over the menu and closes back to it.
    page.locator('#title-settings [data-open-app-settings-section="appearance"]').click()
    page.locator('[data-settings-section="workspace"]').click()
    expect(page.locator('input[name="startup"][value="library"]')).to_be_checked()
    page.keyboard.press("Escape")
    page.locator("#app-settings").wait_for(state="hidden")
    expect(page.locator("#title-screen")).to_be_visible()

    page.evaluate("key => sessionStorage.removeItem(key)", SEEN)
    atlas_page.reload()
    assert page.evaluate("document.documentElement.dataset.titleScreen") is None
    expect(page.locator("#title-screen")).to_be_hidden()

    page.evaluate("window.atlasAppSettingsSurface.open('workspace')")
    page.locator('input[name="startup"][value="start"]').check()
    assert page.evaluate("atlasAppSettings.get().workspace.titleScreen") is True
    page.keyboard.press("Escape")
    launch(atlas_page)
    expect(page.locator("#title-screen-start")).to_be_checked()


@pytest.mark.viewports('desktop', reason='a controller and the sound do not depend on the window')
def test_a_game_controller_moves_and_opens_and_sounds_play_only_when_asked_for(atlas_page):
    page = atlas_page.page
    # A stand-in controller and audio device: the browser has neither.
    page.add_init_script("""
      window.testPad = {buttons: Array.from({length: 16}, () => ({pressed: false})), axes: [0, 0]};
      navigator.getGamepads = () => [window.testPad];
      window.testTones = 0;
      window.AudioContext = class {
        constructor() { this.currentTime = 0; this.state = 'running'; this.destination = {}; }
        createOscillator() { window.testTones += 1;
          return {frequency: {}, connect: node => node, start() {}, stop() {}}; }
        createGain() { const ramp = () => {};
          return {gain: {setValueAtTime: ramp, exponentialRampToValueAtTime: ramp}, connect: node => node}; }
      };
    """)
    page = launch(atlas_page)
    page.wait_for_function("document.activeElement?.dataset.titleAction === 'continue'")
    page.wait_for_function("!document.getElementById('title-tip').hidden")
    press = """([index, down]) => { window.testPad.buttons[index].pressed = down; }"""
    # Down on the d-pad moves the highlight once, however long it is held
    # before its repeat; released, it can move again. Off by default, the
    # sound stays silent.
    page.evaluate(press, [13, True])
    page.wait_for_function("document.activeElement?.dataset.titleAction === 'new'")
    page.evaluate(press, [13, False])
    assert page.evaluate("window.testTones") == 0
    page.evaluate("atlasAppSettings.set({workspace: {titleSounds: true}})")
    page.evaluate(press, [13, True])
    page.wait_for_function("document.activeElement?.dataset.titleAction === 'library'")
    page.evaluate(press, [13, False])
    page.wait_for_function("window.testTones > 0")
    # B is the Library, as Esc is.
    page.evaluate(press, [1, True])
    wait_until_left(page)


def test_a_first_launch_leads_with_new_and_keeps_the_climate_card_in_help(atlas_page):
    from playwright.sync_api import expect

    page = launch(atlas_page, first_run=True)
    welcome = page.locator("#title-welcome")
    expect(welcome).to_be_hidden()
    expect(page.locator('[data-title-action="new"]')).to_be_focused()
    expect(page.locator('[data-title-action="example"],[data-example-world-action]')).to_have_count(0)
    expect(page.locator("#app-back")).to_be_hidden()
    page.locator('[data-title-action="help"]').click()
    page.locator('[data-title-welcome-open]').click()
    expect(welcome).to_be_visible()
    for way in ("#tour-example", "#tour-own", '#title-welcome [data-start-tutorial="first-world"]',
                "#title-welcome-close"):
        expect(page.locator(way)).to_be_visible()
    # Esc closes the card first and gives the keys back to the menu.
    page.keyboard.press("Escape")
    expect(welcome).to_be_hidden()
    expect(page.locator("#title-screen")).to_be_visible()
    page.wait_for_function(
        "document.getElementById('title-screen').contains(document.activeElement)")

    # Its own path, Start my own world, goes on from the title screen.
    page.locator('[data-title-action="help"]').click()
    page.locator('[data-title-welcome-open]').click()
    expect(welcome).to_be_visible()
    page.locator("#tour-own").click()
    page.locator("#tab-explorer.active").wait_for(state="visible")
    wait_until_left(page)
    expect(page.locator("#title-welcome")).to_be_hidden()


@pytest.mark.viewports('desktop', reason='which picture stands for a ring does not depend on the window')
def test_a_ringworld_keeps_its_flat_sheet_where_its_band_is_not_drawn(atlas_page, atlas_server):
    """RD13 (1): the last world a ring, the title screen turns its band
    (web/title-ring.js) on a graphics card. This browser draws WebGL in
    software, as Safe graphics leaves a window, and reduced motion is the
    other way the band is never drawn: both keep the tilted sheet."""
    import shutil

    page = atlas_page.page
    started = page.evaluate("""async () => {
      const response = await fetch('/api/flat-world/build', {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({kind: 'ringworld', seed: 18, detail: 'sketch',
                              settings: {generated_lore: 'none', civilisation: 'authored',
                                         realm_source: 'authored', generated_languages: false}})});
      return [response.status, await response.json()];
    }""")
    assert started[0] == 200, started
    world_id = started[1]["world_id"]
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        # Built: polled from here (an async predicate is a promise, which
        # wait_for_function takes as already true).
        from browser_helpers import wait_until
        wait_until(lambda: page.evaluate("""async id => (await (await fetch('/api/worlds')).json())
          .worlds.some(world => world.id === id && world.ready)""", world_id),
                   lambda: f"The ringworld {world_id} to finish building", timeout=300)
        page.evaluate("id => localStorage.setItem('fantasymap.activeWorldId', id)", world_id)
        for reduced in (False, True):
            page = launch(atlas_page, reduced=reduced)
            # Continue names the ring (by its generated name) and shows its sheet.
            page.wait_for_function("""id => document.documentElement.dataset.titleShape === 'plate'
              && getComputedStyle(document.documentElement).getPropertyValue('--title-sheet').includes(id)""",
                                   arg=world_id)
            # Owner 9 Dec: a ring that may turn as a band holds its flat strip back
            # until the band decides; reduced motion shows the strip at once.
            early = page.evaluate("""() => { const screen = document.getElementById('title-screen');
              return {pending: screen.classList.contains('is-ring-pending'), settled: 'titleRing' in screen.dataset}; }""")
            assert early["pending"] is (not reduced and not early["settled"]), early
            # The backdrop (and the ring's code) has arrived, and decided.
            page.locator("#title-screen[data-title-ring]").wait_for(state="attached", timeout=30000)
            assert not page.locator("#title-screen.is-ring-pending").count()
            seen = page.evaluate("""() => ({
              shown: document.getElementById('title-screen').dataset.titleRing,
              ring: document.getElementById('title-screen').classList.contains('has-ring'),
              canvas: getComputedStyle(document.getElementById('title-ring-canvas')).opacity,
              sheet: getComputedStyle(document.querySelector('#title-screen .title-sheet')).opacity,
            })""")
            software = page.evaluate("""() => CartoVoxTitleBackdrop.softwareRenderer(
              document.createElement('canvas').getContext('webgl2'))""")
            if reduced or software:
                assert seen == {"shown": "sheet", "ring": False, "canvas": "0", "sheet": "1"}, seen
            else:
                # A graphics card (a local run with one): the band over the sheet.
                assert seen["shown"] == "band" and seen["ring"] is True, seen
    finally:
        page.evaluate("() => localStorage.removeItem('fantasymap.activeWorldId')")
        atlas_page.leave()
        if (world_dir / "flat_world.json").exists():
            shutil.rmtree(world_dir, ignore_errors=True)


def drag_title_globe_and_observe_release(page):
    # Observe the existing arcball at its normal pointer entry point.
    page.evaluate("""() => {
      const read = PlanetGlobe.prototype._arcballVector;
      PlanetGlobe.prototype._arcballVector = function(...args) {
        window.draggedTitleGlobe = this;
        return read.apply(this, args);
      };
    }""")
    box = page.locator('#title-globe-canvas').bounding_box()
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 80, y + 25, steps=3)
    assert page.evaluate("window.draggedTitleGlobe?.isDragging && draggedTitleGlobe.pointerMoved")
    page.mouse.move(x + 100, y + 30)
    page.mouse.up()
    page.wait_for_function("!draggedTitleGlobe.isDragging && draggedTitleGlobe.isRotating")
    before = page.evaluate("draggedTitleGlobe.sphere.quaternion.toArray()")
    page.wait_for_function("q => draggedTitleGlobe.sphere.quaternion.toArray().some((v,i)=>v !== q[i])", arg=before)


@pytest.mark.viewports('desktop', 'compact', reason='title preview input and angular momentum')
def test_dragging_the_title_preview_turns_it_and_releases_with_inertia(atlas_page):
    page = launch(atlas_page)
    page.wait_for_selector('#title-screen.has-globe')
    drag_title_globe_and_observe_release(page)
    page.keyboard.press('Escape')
    wait_until_left(page)


# The title planet's own turn over about a second, in radians: the globe
# (globe.js) caught at its next frame, after its spin has gathered
# (spinEase, 3.2 s from its first map), with nothing pressed or moved.
TITLE_PLANET_TURN = """async () => {
  window.titleGlobe = null;
  const animate = PlanetGlobe.prototype.animate;
  PlanetGlobe.prototype.animate = function (...args) {
    if (this.canvas?.id === 'title-globe-canvas' && !this.disposed) window.titleGlobe = this;
    return animate.apply(this, args);
  };
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  for (let tries = 0; !window.titleGlobe?.spinFrom && tries < 100; tries += 1) await wait(100);
  const globe = window.titleGlobe;
  PlanetGlobe.prototype.animate = animate;
  if (!globe?.spinFrom) return null;
  await wait(Math.max(0, 3300 - (performance.now() - globe.spinFrom)));
  const before = globe.sphere.quaternion.clone();
  await wait(1000);
  return before.angleTo(globe.sphere.quaternion);
}"""


@pytest.mark.viewports('desktop', reason='the title planet turns the same at any window size')
def test_the_title_planet_turns_by_itself_and_again_when_the_title_returns(atlas_page):
    """Owner 11 Dec: the zoom went, the turn stays. With no input the title's
    planet turns slowly, at launch and when the title opens again over the
    running app (Back, the rail's logo), whose globe drew on the lost canvas
    of the one put away and stood still."""
    page = launch(atlas_page)
    page.locator("#title-screen.has-globe").wait_for(timeout=20_000)
    turn = page.evaluate(TITLE_PLANET_TURN)
    # spinSpeed 0.0011 a 60th of a second: about 0.066 radians a second.
    assert turn is not None and 0.02 < turn < 0.2, turn

    page.keyboard.press("Escape")
    wait_until_left(page)
    # Put away for good (title-backdrop.js disposes 400 ms after leaving).
    page.wait_for_timeout(600)
    page.evaluate("titleScreenDomain.show()")
    page.wait_for_function("""() => document.getElementById('title-screen')
      .matches('.has-globe, .is-world-still')""", timeout=20_000)
    shown = page.evaluate("document.getElementById('title-screen').className")
    assert "has-globe" in shown and "is-world-still" not in shown, shown
    turn = page.evaluate(TITLE_PLANET_TURN)
    assert turn is not None and 0.02 < turn < 0.2, turn
    page.keyboard.press("Escape")
    wait_until_left(page)


@pytest.mark.viewports('desktop', reason='reduced motion keeps the same still frame at any window size')
def test_reduced_motion_keeps_the_title_planet_still(atlas_page):
    page = launch(atlas_page, reduced=True)
    moving = """() => ({
      globe: document.getElementById('title-screen').classList.contains('has-globe'),
      running: document.getAnimations().filter(a => a.playState === 'running'
        && document.getElementById('title-planet').contains(a.effect?.target)).map(a => a.animationName),
      still: getComputedStyle(document.querySelector('.title-planet-still'), '::before').animationName,
    })"""
    for again in (False, True):
        if again:
            page.keyboard.press("Escape")
            wait_until_left(page)
            page.evaluate("titleScreenDomain.show()")
            page.locator("#title-screen").wait_for(state="visible")
        page.wait_for_timeout(1500)
        assert page.evaluate(moving) == {"globe": False, "running": [], "still": "none"}
    page.keyboard.press("Escape")
    wait_until_left(page)


@pytest.mark.viewports('desktop', reason='the menu, its subdialogs and the return targets')
def test_start_options_remain_reachable_from_keyboard_and_back(atlas_page):
    from playwright.sync_api import expect

    page = launch(atlas_page, reduced=True)
    help_button = page.locator('[data-title-action="help"]')
    help_button.click()
    expect(page.locator('#title-open-tutorial')).to_be_visible()
    expect(page.locator('#title-open-tools')).to_be_visible()
    expect(page.locator('#title-help a[target="_blank"]')).to_have_attribute('href', re.compile('https://discord.gg/'))
    page.locator('#title-tip-toggle').click()
    tip = page.locator('#title-tip-text')
    expect(tip).not_to_be_empty()
    first = tip.inner_text()
    page.locator('#title-tip-next').click()
    expect(tip).not_to_have_text(first)
    page.locator('#title-tip-hide').click()
    page.locator('#title-help #app-back').click()
    expect(help_button).to_be_focused()
    page.keyboard.press('Enter')
    page.locator('#title-open-manual').click()
    expect(page.locator('#manual-modal')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#manual-modal')).to_be_hidden()
    page.locator('[data-title-action="settings"]').click()
    sound = page.locator('#title-screen-sounds')
    sound.check()
    assert page.evaluate("atlasAppSettings.get().workspace.titleSounds")
    sound.uncheck()
    page.locator('#title-import-settings').click()
    expect(page.locator('#app-settings [data-profile-action="import"]')).to_be_in_viewport()
    page.keyboard.press('Escape')
    expect(page.locator('#app-settings')).to_be_hidden()
    page.locator('[data-title-action="help"]').click()
    page.locator('#title-open-tools').click()
    expect(page.locator('#capability-tour')).to_be_visible()
