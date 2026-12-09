"""The ring stage on Create keeps one box per figure, with its caption below
and no drawing painted over another figure's words (UFL2).

The owner's report: the 3D preview, the orbit diagram and the cross-section
were stacked with no consistent spacing; a tilted orbit painted through the
preview's caption and through the system summary, and the 3D cutaway button
floated over the drawing. This journey measures what a person sees: every
figure's caption sits below its own drawing and touches no drawing box, the
orbit diagram keeps its rings inside its box, and every SVG label stays off
the strokes and inside its viewBox. It runs a single ring and a 3-ring
system with a tilted outer ring at every layout, in English and German (the
longest labels), and again in a docked window.
"""
import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape

pytestmark = pytest.mark.e2e

#: Report a hardware renderer, so a SwiftShader browser reaches the 3D band.
HARDWARE = """
(() => {
  const real = WebGL2RenderingContext.prototype.getParameter;
  WebGL2RenderingContext.prototype.getParameter = function (key) {
    const value = real.call(this, key);
    return typeof value === 'string' && /SwiftShader/i.test(value) ? 'ANGLE (Test GPU)' : value;
  };
})();
"""

#: A window snapped to half a full-HD screen: the stage at its narrowest
#: two-column width, where captions have the least room to wrap.
DOCKED = {"width": 1024, "height": 768}

#: Captions must sit this far clear of a drawing, in CSS pixels. Allow only
#: a hairline for rounding, never a painted overlap.
CLEARANCE = -0.5


def _stage_boxes(page):
    return page.evaluate("""() => {
      const stage = document.querySelector('#ringworld-dialog .ring-stage');
      const box = el => {
        const r = el.getBoundingClientRect();
        return {left: r.left, top: r.top, right: r.right, bottom: r.bottom,
          width: r.width, height: r.height};
      };
      const shown = el => el && el.getClientRects().length > 0 && !el.hidden;
      const figures = [...stage.querySelectorAll('figure')].filter(shown).map(figure => ({
        cls: String(figure.className.baseVal ?? figure.className),
        box: box(figure),
        drawing: [...figure.querySelectorAll(':scope > .ring-stage-canvas, :scope > svg')]
          .filter(shown).map(box),
        caption: [...figure.querySelectorAll(':scope > figcaption')].filter(shown).map(box),
        head: [...figure.querySelectorAll(':scope > .ring-section-head')].filter(shown).map(box),
      }));
      return {stage: box(stage), figures};
    }""")


def _svg_health(page):
    return page.evaluate("""() => {
      const problems = [];
      const svgs = [...document.querySelectorAll(
        '#ringworld-dialog .ring-system-svg, #ringworld-dialog .ring-section-svg')]
        .filter(svg => svg.getClientRects().length > 0);
      for (const svg of svgs) {
        const view = svg.viewBox.baseVal;
        const tint = el => {
          const style = getComputedStyle(el);
          return style.stroke && style.stroke !== 'none' && parseFloat(style.strokeWidth) > 0;
        };
        const strokes = [...svg.querySelectorAll('path,line,circle,polyline,polygon')].filter(tint);
        for (const shape of strokes) {
          const box = shape.getBBox();
          if (view && (box.x < view.x - .5 || box.y < view.y - .5
              || box.x + box.width > view.x + view.width + .5
              || box.y + box.height > view.y + view.height + .5)) {
            problems.push({kind: 'drawing outside viewBox', stroke: shape.getAttribute('class'),
              box: [box.x, box.y, box.width, box.height]});
          }
        }
        for (const text of svg.querySelectorAll('text')) {
          if (!text.getClientRects().length) continue;
          const words = text.textContent;
          const box = text.getBBox();
          if (view && (box.x < view.x - .5 || box.y < view.y - .5
              || box.x + box.width > view.x + view.width + .5
              || box.y + box.height > view.y + view.height + .5)) {
            problems.push({kind: 'outside viewBox', text: words,
              box: [box.x, box.y, box.width, box.height]});
          }
          for (const stroke of strokes) {
            const shape = stroke.getBBox();
            if (box.x < shape.x + shape.width && box.x + box.width > shape.x
                && box.y < shape.y + shape.height && box.y + box.height > shape.y) {
              problems.push({kind: 'text over stroke', text: words,
                stroke: stroke.getAttribute('class'),
                box: [box.x, box.y, box.width, box.height],
                shape: [shape.x, shape.y, shape.width, shape.height]});
            }
          }
        }
      }
      return problems;
    }""")


def _touches(a, b, clearance=CLEARANCE):
    return not (a['right'] <= b['left'] + clearance or a['left'] >= b['right'] - clearance
      or a['bottom'] <= b['top'] + clearance or a['top'] >= b['bottom'] - clearance)


def _assert_stage_layout(page, where):
    boxes = _stage_boxes(page)
    stage = boxes['stage']
    drawings = [drawing for figure in boxes['figures'] for drawing in figure['drawing']]
    captions = [caption for figure in boxes['figures'] for caption in figure['caption']]
    assert captions, f'{where}: the stage has no caption to measure'
    # Every caption sits below its own drawing and clear of every drawing
    # in the stage, including the next figure's (the reported overlap).
    for figure in boxes['figures']:
        for drawing in figure['drawing']:
            for caption in figure['caption']:
                assert caption['top'] >= drawing['bottom'] + CLEARANCE, (
                    f"{where}: a {figure['cls']} caption is painted over its drawing")
                for other in drawings:
                    assert not _touches(caption, other), (
                        f"{where}: a {figure['cls']} caption touches a drawing box")
        for head in figure['head']:
            for drawing in figure['drawing']:
                assert head['bottom'] <= drawing['top'] + 0.5, (
                    f"{where}: a {figure['cls']} header is painted over its drawing")
    for caption in captions:
        assert caption['left'] >= stage['left'] - 0.5 and caption['right'] <= stage['right'] + 0.5, (
            f'{where}: a caption is wider than the stage box')
    # One box per figure: neighbouring figures never share pixels.
    for first, second in zip(boxes['figures'], boxes['figures'][1:]):
        assert not _touches(first['box'], second['box']), (
            f"{where}: {first['cls']} and {second['cls']} boxes overlap")
    problems = _svg_health(page)
    assert not problems, f'{where}: {problems}'


def _set_language(atlas_page, code):
    page = atlas_page.page
    page.evaluate("""code => {
      const prefs = JSON.parse(localStorage.getItem('cartovox.appPreferences.v1') || '{}');
      prefs.appearance = {...(prefs.appearance || {}), language: code};
      localStorage.setItem('cartovox.appPreferences.v1', JSON.stringify(prefs));
    }""", code)
    atlas_page.reload()
    page.wait_for_function('code => document.documentElement.lang === code', arg=code)


def _open_workshop(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.wait_for(state='visible')
    page.wait_for_function("() => !document.fonts || document.fonts.status === 'loaded'")
    return dialog


def _tilted_system(dialog):
    dialog.locator('[name=ring_arrangement]').select_option('system')
    dialog.locator('.ring-system-tab').nth(2).click()
    dialog.locator('[name=ring_plane_tilt_deg]').fill('26')
    expect(dialog.locator('.ring-system-overview')).to_be_visible()


@pytest.mark.parametrize('language', ['en', 'de'])
@pytest.mark.viewports('desktop', 'laptop', 'compact')
def test_figures_and_captions_keep_their_own_boxes(atlas_page, language):
    page = atlas_page.page
    page.add_init_script(HARDWARE)
    _set_language(atlas_page, language)
    where = f"{atlas_page.viewport['name']}/{language}"
    dialog = _open_workshop(atlas_page)
    stage = dialog.locator('.ring-stage')
    expect(stage).to_have_attribute('data-mode', '3d')
    expect(dialog.locator('.ring-system-overview')).to_be_hidden()

    # A single ring: the preview's caption below its band, the section below.
    _assert_stage_layout(page, f'{where}/single')

    # Three rings round one shared star, the outer plane tilted as the owner
    # reported: the orbits stay inside their box, clear of both captions,
    # and every label stays off the strokes (the failure this journey was
    # written against).
    _tilted_system(dialog)
    _assert_stage_layout(page, f'{where}/system')
    expect(dialog.locator('.ring-system-summary')).not_to_be_empty()
    expect(dialog.locator('.ring-system-caption-active')).not_to_be_empty()

    # The 3D cutaway button lives in the cross-section's header row, above
    # its drawing, never floating over a picture, and still turns the band.
    cutaway = dialog.locator('.ring-section-head button')
    expect(cutaway).to_be_visible()
    assert cutaway.evaluate('button => button.parentElement.classList.contains("ring-section-head")')
    box = cutaway.bounding_box()
    section = dialog.locator('.ring-section-svg').bounding_box()
    assert box['y'] + box['height'] <= section['y'] + 0.5
    cutaway.click()
    expect(stage).to_have_attribute('data-view', 'cutaway')
    _assert_stage_layout(page, f'{where}/system cutaway')
    cutaway.click()

    # A docked window: the narrowest two-column stage, where captions wrap.
    page.set_viewport_size(DOCKED)
    page.wait_for_timeout(100)
    _assert_stage_layout(page, f'{where}/system docked')
    dialog.locator('[name=ring_arrangement]').select_option('single')
    _assert_stage_layout(page, f'{where}/single docked')
    dialog.locator('[data-panel-close]').click()
