"""Render Studio's sheet tools: blend modes, paper, dragging furniture on a
larger preview, and going straight back through the History."""
import pytest

from test_cartography_flow import _open_render, reach

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='dragging on the larger preview needs the room beside the panel')
def test_paper_blend_drag_and_history(atlas_page):
    page = _open_render(atlas_page)
    reach(page, '[data-render-layer="paper"]').check()
    reach(page, '[data-render-layer="compass"]').check()
    reach(page, page.locator('[data-layer-id="relief"] > details > summary')).click()
    blend = reach(page, page.locator('[data-layer-style="relief"][data-style-key="blend"]'))
    assert blend.input_value() == 'multiply', 'relief multiplies until the author picks'
    blend.select_option('soft-light')
    reach(page, '#render-layers-in-use').check()
    shown = page.evaluate("[...document.querySelectorAll('#render-layers .render-layer-row')].map(r => r.dataset.layerId)")
    assert 'paper' in shown and 'scene' not in shown

    reach(page, '#btn-render-preview').click()
    stage = page.locator('#render-preview-stage')
    # The preview can open beside the panel on its own. In that layout the
    # dock button is hidden because the picture is already on the stage.
    page.locator('#render-preview-stage:visible, #btn-render-preview-large:visible').first.wait_for()
    if stage.is_hidden():
        reach(page, '#btn-render-preview-large').click()
    stage.wait_for(state='visible')
    page.wait_for_function("""() => {
      const stage = document.querySelector('#render-preview-stage:not([hidden])');
      const image = stage?.querySelector('#render-preview-img');
      return image?.complete && image.naturalWidth > 0;
    }""")
    handle = stage.locator('.render-furniture-handle[data-furniture-handle="compass"]')
    handle.wait_for(state='visible')
    # A fresh preview also lays out the controls when its image finishes
    # loading. A focused compass must remain the same usable button.
    assert handle.evaluate("""button => {
      button.focus();
      document.getElementById('render-preview-img').dispatchEvent(new Event('load'));
      return button.isConnected && document.activeElement === button;
    }""")
    frame = stage.locator('#render-furniture-handles').bounding_box()
    box = handle.bounding_box()
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.mouse.down()
    # Dropped a whisker off the sheet's middle, it settles on the centre line.
    page.mouse.move(frame['x'] + frame['width'] * .505, frame['y'] + frame['height'] * .3, steps=6)
    page.mouse.up()
    x = page.locator('[data-layer-style="compass"][data-style-key="x"]')
    page.wait_for_function("() => document.querySelector('[data-layer-style=\"compass\"][data-style-key=\"x\"]')?.value === '50'")
    assert float(page.locator('[data-layer-style="compass"][data-style-key="y"]').input_value()) < 50
    page.keyboard.press('Escape')
    stage.wait_for(state='hidden')

    steps = reach(page, '#render-history-list')
    labels = steps.locator('button').all_text_contents()
    assert labels[0] == 'Where this session began' and len(labels) >= 4
    steps.locator('[data-history-step="0"]').click()
    page.wait_for_function("() => document.querySelector('#render-history-list [aria-current=\"step\"]')?.dataset.historyStep === '0'")
    # Back where the session began: no paper, so the in-use list leaves it out.
    assert page.locator('[data-render-layer="paper"]').count() == 0
    reach(page, '#render-layers-in-use').uncheck()
    assert not reach(page, '[data-render-layer="paper"]').is_checked()
    assert x.count() == 0 or x.input_value() != '50'
