"""Launch choices, recovery and shared desktop controls in a real browser."""
import json
from pathlib import Path
import shutil

import pytest
from playwright.sync_api import expect

from conftest import FIXTURE_NAME, FIXTURE_ID
from tests.e2e.test_title_screen_flow import launch, wait_until_left

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    "minimum", "desktop", reason="Desktop minimum and the review's wide launch layout")]


def _size(app, theme):
    app.page.set_viewport_size(dict(width=960, height=640) if app.viewport["name"] == "minimum"
                               else dict(width=1440, height=900))
    app.set_theme(theme)
    return app.page


def _check_text(page, selector):
    audit = Path(__file__).with_name("clipped_text.js").read_text()
    assert not page.evaluate(audit, dict(candidates=selector, userText=[]))


def test_locate_only_restores_the_remembered_world(atlas_page, atlas_server, tmp_path):
    page = _size(atlas_page, "dark")
    world_id = "world_relocated"
    moved = tmp_path / "Moved"
    shutil.copytree(atlas_server.world_dir, moved)
    manifest = moved / "world.json"
    data = json.loads(manifest.read_text())
    data.update(id=world_id, name="South Reach")
    manifest.write_text(json.dumps(data))
    page.evaluate("""id => {
        localStorage.setItem('fantasymap.activeWorldId', id);
        localStorage.setItem('cartovox.titleWorld.v1', JSON.stringify({id, name:'South Reach'}));
    }""", world_id)
    launch(atlas_page, reduced=True)
    resume = page.locator('[data-title-action="continue"]')
    expect(resume).to_contain_text("South Reach")
    resume.click()
    expect(page.locator("#title-browse")).to_be_visible()
    wrong = tmp_path / "Other"
    wrong.mkdir()
    shutil.copyfile(atlas_server.world_dir / "world.json", wrong / "world.json")
    for path in (wrong, moved):
        with page.expect_file_chooser() as choice:
            page.locator("#title-locate").click()
        choice.value.set_files(path)
        if path == wrong:
            expect(page.locator("#title-locate-status")).to_contain_text("world.json")
            expect(page.locator("#title-screen")).to_be_visible()
    page.wait_for_function("id => state.activeWorldId === id", arg=world_id, timeout=30000)
    wait_until_left(page)
    expect(page.locator("#tab-studio")).to_be_visible()
    assert json.loads(manifest.read_text()) == data
    assert (atlas_server.world_dir.parent / world_id / "world.json").is_file()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_launch_hints_help_and_setup(atlas_page, theme):
    page = _size(atlas_page, theme)
    launch(atlas_page, reduced=True)
    find = page.locator
    items = find(".title-menu .title-item:visible")
    tops = "() => Array.from(document.querySelectorAll('.title-menu .title-item'), el => el.offsetTop)"
    baseline = page.evaluate(tops)
    for action in ("new", "library", "make"):
        item = find(f'[data-title-action="{action}"]')
        item.hover()
        expect(find("#title-note-" + action)).to_be_visible()
        assert not item.get_attribute("title") and not item.get_attribute("data-tip")
        assert page.evaluate(tops) == baseline
    assert items.count() >= 7
    _check_text(page, ".title-item-label,.title-item-note,.title-foot button")
    find("#title-startup").click()
    expect(find("#title-screen-start")).to_be_focused()
    expect(find("#title-start-destination")).to_contain_text("opens on")
    find("#title-profiles summary").click()
    find('#title-profiles [data-profile-choice="starter:lightweight"]').click()
    expect(find("#profile-confirm")).to_contain_text("→")
    find("#profile-confirm [data-profile-cancel]").click()
    find("#title-settings-close").click()
    find('[data-title-action="help"]').click()
    for button in ("manual", "tutorial", "tools"):
        expect(find("#title-open-" + button)).to_be_visible()
    tour = find("#title-help [data-focus-tour]")
    expect(tour).to_be_hidden()
    find("#title-interests summary").click()
    for role in ("novelist", "gm"):
        find(f'#title-focus [value="{role}"]').check()
    expect(find("#title-focus input:disabled")).to_have_count(2)
    expect(find("#title-focus [role=status]")).to_contain_text("Write")
    expect(tour).to_be_visible()
    find("#title-report").click()
    find("#title-draft").fill("A label near the globe")
    page.keyboard.press("Escape")
    expect(find("#title-report")).to_be_focused()
    assert page.evaluate("localStorage.getItem('cartovox.issueDraft.v1')") == "A label near the globe"
    find("#title-report").click()
    page.evaluate("""() => {
        Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>window.draftCopy=s}});
        document.querySelector('[data-title-action=discord]').addEventListener('click', e => {
            e.preventDefault(); e.stopPropagation(); window.discordRequested=true;
        });
    }""")
    find("#title-send").click()
    page.wait_for_function("window.discordRequested && window.draftCopy==='A label near the globe'")
    find("#title-clear-draft").click()
    expect(find("#title-send")).to_be_disabled()
    page.keyboard.press("Escape")
    tour.click()
    expect(find("#guided-tutorial-name")).to_contain_text("novelists")
    find("#guided-tutorial-close").click()
    find("#rail-start").click()
    find('[data-title-action="help"]').click()
    find("#title-open-tutorial").click()
    expect(find("#guided-tutorial-name")).to_contain_text("first world")
    find("#guided-tutorial-close").click()
    find("#rail-start").click()
    find(".title-close").click()
    expect(find("#tab-archive")).to_be_visible()
    find("#rail-start").click()
    find('[data-title-action="make"]').click()
    expect(find("#make-purpose")).to_have_text("Guides for a book, a game or a finished map.")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_long_featured_name_and_active_write(atlas_page, theme):
    page = _size(atlas_page, theme)
    page.evaluate("atlasAppSettings.set({appearance:{textScale:1.25}})")
    page.wait_for_function("""() => {
        const prompt = document.querySelector('.ask-bar-text');
        return prompt && prompt.scrollWidth <= prompt.clientWidth + 1;
    }""")
    heading = page.locator("#library-continue-name")
    expect(heading).to_be_visible()
    long_name = "The Drowned Principalities of the Long Southern Reach"
    heading.evaluate("""(el, title) => { el.textContent=title; el.style.letterSpacing='0.075em' }""", long_name)
    page.evaluate("document.fonts.ready")
    _check_text(page, "#library-continue-name")
    atlas_page.open_fixture_world()
    page.locator("#rail-start").click()
    expect(page.locator(".title-close")).to_have_accessible_name("Open Library")
    write = page.locator('[data-title-action="write"]')
    expect(write).to_contain_text("Write in " + FIXTURE_NAME)
    write.click()
    wait_until_left(page)
    expect(page.locator("body")).to_have_attribute("data-active-workspace", "write")
    assert page.evaluate("state.activeWorldId") == FIXTURE_ID


def test_write_without_an_active_world_and_workspace_choices(atlas_page):
    page = _size(atlas_page, "light")
    launch(atlas_page, reduced=True)
    page.locator('[data-title-action="write"]').click()
    expect(page.locator(".write-welcome h1")).to_be_visible()
    page.locator("[data-app-settings-launcher]:visible").first.click()
    page.locator('[data-settings-section="workspace"]').click()
    expect(page.locator("#settings-panel-workspace")).to_contain_text("How many tools?")
    expect(page.locator('#workspace-focus input')).to_have_count(4)
    page.locator('#workspace-focus [value="cartographer"]').check()
    expect(page.locator('#workspace-focus [role=status]')).to_contain_text("World")
    page.locator('[name="surface"][value="essentials"]').check()
    page.keyboard.press("Escape")
    page.locator("[data-app-settings-launcher]:visible").first.click()
    page.locator('[data-settings-section="workspace"]').click()
    expect(page.locator('[name="surface"][value="essentials"]')).to_be_checked()
    expect(page.locator('#workspace-focus [value="cartographer"]')).to_be_checked()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_map_targets_feedback_and_density(atlas_page, theme):
    page = _size(atlas_page, theme)
    atlas_page.open_fixture_world()
    tools = page.locator("#map-tools-menu > summary")
    expect(tools).to_have_css("font-size", "14px")
    expect(tools).to_have_css("height", "36px")
    tools.focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    expect(tools).to_be_focused()
    expect(tools).to_have_css("outline-style", "solid")
    page.evaluate("atlasAppSettings.set({appearance:{density:'compact'}})")
    expect(tools).to_have_css("height", "32px")
    buttons = page.locator(".map-dock-corner button:visible,#world-planet button:visible,#app-back")
    for box in buttons.all():
        bounds = box.bounding_box()
        assert min(bounds["width"], bounds["height"]) >= 32
    # Chromium lacks the installed bridge. Load its real event handlers
    # with a no-op native transport and simulate two finished downloads.
    page.add_script_tag(url="/desktop-shell.js")
    page.evaluate("""async () => {
      const shell = CartoVoxDesktopShell.create({document, window, call:async()=>null});
      await shell.start();
      for (const name of ['first.png','second.png']) {
        window.dispatchEvent(new CustomEvent('cartovox:download-saved',{detail:{name,folder:'Pictures'}}));
      }
      shell.dispose();
    }""")
    saved = page.locator(".interaction-notice[role=status]").filter(has_text="Pictures")
    expect(saved).to_have_count(1)
    expect(saved).to_contain_text("second.png")
    saved.locator("button").click()
    page.evaluate("""() => generationJobsDomain.render({
        world_id:state.activeWorldId, kind:'generate', status:'completed', progress:1
    })""")
    expect(page.locator("#generation-dock[role=status]")).to_be_visible()
    dismiss = page.locator("#btn-dock-dismiss")
    dismiss.hover()
    expect(dismiss).to_have_attribute("data-tip", "Hide this completion message. Your world stays in the Library.")
    dismiss.click()
    expect(page.locator("#generation-dock")).to_be_hidden()
    atlas_page.open_world_tool("btn-world-facts")
    facts = page.locator("#world-facts-panel")
    facts.locator(".world-tool-pin").click()
    atlas_page.open_world_tool("btn-continents")
    expect(page.locator("#continents-panel")).to_be_visible()
    for width, height in ((1280, 720), (1440, 900), (2560, 1440), (960, 640)):
        page.set_viewport_size(dict(width=width, height=height))
        page.wait_for_function("""() => {
          const rect = id => document.getElementById(id).getBoundingClientRect();
          const a = rect('world-facts-panel'), b = rect('continents-panel');
          return a.width && b.width && Math.max(a.left-b.right,b.left-a.right) > innerWidth/5 &&
            (innerWidth<=1280 ? a.height < b.height : a.height === b.height);
        }""", timeout=6000)


def test_reading_measure_and_return_to_selection(atlas_page):
    page = atlas_page.page
    page.set_viewport_size(dict(width=2560, height=1440))
    field = page.locator("#library-search")
    field.fill("Meridian")
    field.evaluate("""e => {
        e.setSelectionRange(1, 6, 'backward');
        document.querySelector('.header-actions [data-open-manual]').click();
    }""")
    manual = page.locator("#manual-modal")
    expect(manual).to_be_visible()
    para = manual.locator(".manual-body p:visible").first
    expect(para).to_have_css("font-size", page.evaluate("getComputedStyle(document.documentElement).fontSize"))
    assert para.evaluate("e => parseFloat(getComputedStyle(e).maxInlineSize) < 900")
    field.evaluate("e => e.setSelectionRange(0,0)")
    page.keyboard.press("Escape")
    expect(field).to_be_focused()
    assert field.evaluate("e=>[e.selectionStart, e.selectionEnd, e.selectionDirection]") == [1, 6, "backward"]


@pytest.mark.viewports("minimum", reason="The shortest desktop window at maximum text scale")
def test_long_translations_leave_room_for_planet_and_startup(atlas_page):
    page = _size(atlas_page, "dark")
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance:{textScale:1.25}})")
    for language in ("de", "pl", "es", "pt", "fr", "en"):
        page.evaluate("lang => window.__atlasInterfaceLanguage.set(lang)", language)
        page.wait_for_function("""() => {
          const rect = id => document.getElementById(id).getBoundingClientRect();
          const hint = rect('untried-tools');
          return rect('world-task-rail').right <= rect('world-planet').left &&
                 (!hint.width || (rect('world-task-rail').right <= hint.left &&
                   hint.right <= rect('world-planet').left));
        }""", timeout=5000)
        page.wait_for_function("""() => {
          const rect = selector => document.querySelector(selector).getBoundingClientRect();
          return rect('.context-nav-row .nav-tabs').right <= rect('.ask-bar').left + 1;
        }""")
        _check_text(page, "#world-task-rail button, #untried-tools-toggle, #btn-unfold-planet, .ask-bar")
        page.locator("#rail-start").click()
        page.locator('[data-title-action="write"]').hover()
        page.evaluate("document.fonts.ready")
        _check_text(page, ".title-item-label, .title-item-note, .title-foot button")
        assert page.locator("#title-startup").evaluate("e => e.getBoundingClientRect().bottom <= innerHeight"), language
        page.locator('[data-title-action="continue"]').click()
        wait_until_left(page)


@pytest.mark.viewports("minimum", reason="Check touch targets with a desktop viewport")
def test_touch_map_and_same_colour_route_samples(atlas_page):
    page = _size(atlas_page, "dark")
    atlas_page.open_fixture_world()
    if page.context.browser.browser_type.name == "chromium":
        session = page.context.new_cdp_session(page)
        session.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
        for selector in ("#btn-zoom-in", "#btn-zoom-out", "#btn-close-planet", "#btn-export-dropdown", ".ask-bar"):
            target = page.locator(selector)
            expect(target).to_have_css("height", "44px")
            assert target.bounding_box()["width"] >= 44
        session.detach()
    # Use identical colours to isolate the two patterns from their hues.
    page.locator("#map-layer-legend").evaluate("""element => {
      AtlasMapLegend.create({element}).render({title:'Routes', marks:[
        {label:'Railway',symbol:'dashed',colour:'currentColor',dash:[6,2]},
        {label:'Sea lane',symbol:'dashed',colour:'currentColor',dash:[5,4]}
      ]})
    }""")
    samples = page.locator('#map-layer-legend [data-map-symbol="dashed"]')
    expect(samples).to_have_count(2)
    assert samples.first.bounding_box()["width"] >= 18
    assert samples.first.evaluate("e=>getComputedStyle(e).backgroundImage") != samples.last.evaluate(
        "e=>getComputedStyle(e).backgroundImage")
