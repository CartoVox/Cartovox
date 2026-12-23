"""The keyboard's focus through work and redraws: a busy button keeps it and
cannot be pressed twice, a control a module disables while it works gets it
back, and a panel drawn afresh hands it to the same control in its new copy."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='focus does not change with the layout')
def test_busy_buttons_and_redrawn_panels_keep_the_keyboard_focus(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    export = page.locator('#btn-export-dropdown')
    menu = page.locator('#export-dropdown-menu')
    expect(menu).to_be_hidden()

    # 1. A tracked button that has the focus is busy, not disabled: it keeps
    #    the focus, swallows Enter while it works and answers it afterwards.
    export.focus()
    page.evaluate("""() => {
      window.__presses = 0;
      document.getElementById('btn-export-dropdown').addEventListener('click', () => { window.__presses += 1; });
      const other = document.querySelector('#export-dropdown-menu button[id]');
      window.__other = other;
      window.__work = new Promise(resolve => { window.__finish = resolve; });
      AtlasInteractionState.track(document, window.__work,
        { control: [document.getElementById('btn-export-dropdown'), other], working: 'Working…' });
    }""")
    expect(export).to_have_attribute('aria-busy', 'true')
    expect(export).to_have_attribute('aria-disabled', 'true')
    expect(export).to_be_disabled()
    expect(export).to_be_focused()
    assert export.evaluate('el => el.disabled') is False
    # A busy control without the focus is disabled natively, as before.
    assert page.evaluate('() => window.__other.disabled') is True
    page.keyboard.press('Enter')
    page.keyboard.press('Space')
    expect(export).to_be_focused()
    assert page.evaluate('() => window.__presses') == 0
    expect(menu).to_be_hidden()
    page.evaluate('() => window.__finish()')
    expect(export).not_to_have_attribute('aria-busy', 'true')
    expect(export).to_have_attribute('aria-disabled', 'false')
    expect(export).to_be_focused()
    assert page.evaluate('() => window.__other.disabled') is False
    page.keyboard.press('Enter')
    page.wait_for_function('() => window.__presses === 1')
    expect(menu).to_be_visible()
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    # Held by its ARIA state or disabled natively, a busy button looks the same
    # but for the focus ring and its inner band.
    page.mouse.move(1, 1)
    looks = page.evaluate("""async () => {
      const button = document.getElementById('btn-export-dropdown');
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      const look = async focused => {
        if (focused) button.focus(); else button.blur();
        let finish;
        const work = new Promise(resolve => { finish = resolve; });
        AtlasInteractionState.track(document, work, { control: button });
        await frame();
        while (button.getAnimations().some(row => row.playState === 'running')) await frame();
        const style = getComputedStyle(button);
        const read = [style.opacity, style.color, style.backgroundColor, style.borderTopColor,
          style.cursor, button.disabled].join(' | ');
        finish();
        await work;
        return read;
      };
      return [await look(true), await look(false)];
    }""")
    assert looks[0].rsplit(' | ', 1)[0] == looks[1].rsplit(' | ', 1)[0], looks
    assert looks[0].endswith('false') and looks[1].endswith('true'), looks

    # 2. A control a module disables while it works (the button itself, not
    #    the shared tracker) gets the focus back when it is usable again.
    export.focus()
    export.evaluate('el => { el.disabled = true; }')
    page.wait_for_function('() => document.activeElement === document.body')
    export.evaluate('el => { el.disabled = false; }')
    expect(export).to_be_focused()

    # 3. The map list is drawn afresh on every change; the control that had
    #    the focus (here a map's Key, not the map shown) has it in the copy.
    atlas_page.open_map_library()
    atlas_page.select_map_group('life_society')
    layer = 'biomes'
    key = page.locator(f'#layer-bar [data-map-key="{layer}"]')
    key.focus()
    expect(key).to_be_focused()
    key.evaluate('el => { el.dataset.oldCopy = "yes"; }')
    page.evaluate('() => mapCatalogDomain.renderMapCatalog({reveal: false})')
    again = page.locator(f'#layer-bar [data-map-key="{layer}"]')
    expect(again).to_be_focused()
    assert again.get_attribute('data-old-copy') is None, 'the list was not drawn afresh'
