"""Real CSSOM precedence, packaged parsing and shared feature geometry."""
import re
from pathlib import Path

import pytest

from desktop.build.web_minify import minify_asset
from test_stylesheet_cascade import LAYERS

WEB = Path(__file__).resolve().parents[1] / 'web'
SHEETS = re.findall(r'<link rel="stylesheet" href="/?([^"]+)"', (WEB / 'index.html').read_text())


@pytest.fixture(params=[False, True], ids=['source', 'packaged'])
def page(playwright_browser, request):
    page = playwright_browser.new_page(viewport={'width': 1440, 'height': 900})
    page.route('**/*', lambda route: route.abort())
    page.set_content('''<main id="app"><section id="tab-atlas" class="tab-view active">
      <div class="atlas-collections"><button>Maps</button><button>Styles</button><button>Reference</button></div>
      <div id="canvas-proof" class="campaign-map" data-map-surface>
        <div class="campaign-map-canvas"><img src="about:blank"><svg></svg></div>
        <div class="map-view-controls"><button>Zoom</button><span class="map-view-scale">Fit</span></div>
      </div>
      <aside class="side-panel collapsible-side" data-collapse-icon-only="true">
        <div class="panel-collapse-bar"><button class="panel-collapse-toggle" aria-expanded="true"><span>Panel</span></button></div>
        <div class="side-head">Panel content</div>
      </aside>
      <button id="layer-proof" class="layer-proof">Layer precedence</button>
    </section></main>''')
    page.evaluate("document.documentElement.dataset.motion = 'reduced'")
    for name in SHEETS:
        source = (WEB / name).read_bytes()
        if request.param:
            source = minify_asset(name, source)
        page.add_style_tag(content=source.decode())
    # This fixture exercises canvases without the real app's workspace rail.
    page.add_style_tag(content='@layer overrides { #app { display: block; } }')
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    yield page
    page.close()


def test_every_parsed_rule_is_layered_and_the_declared_order_is_shared(page):
    report = page.evaluate('''() => {
      const unlayered = [], orders = [], layers = new Set(); let declarations = 0;
      function scan(rules, layered, owner) {
        for (const rule of rules) {
          if (rule.constructor.name === 'CSSLayerStatementRule') orders.push(rule.nameList);
          if (rule.constructor.name === 'CSSLayerBlockRule') layers.add(rule.name);
          if (rule.type === CSSRule.STYLE_RULE) {
            declarations += rule.style.length;
            if (!layered) unlayered.push({owner,selector:rule.selectorText});
          }
          if (rule.cssRules) scan(rule.cssRules, layered || rule.constructor.name === 'CSSLayerBlockRule', owner);
        }
      }
      [...document.styleSheets].forEach((sheet, owner) => scan(sheet.cssRules,false,owner));
      return {unlayered,orders,layers:[...layers].sort(),declarations};
    }''')
    assert report['unlayered'] == []
    assert report['layers'] == sorted(LAYERS)
    assert report['declarations'] > 20_000
    expected = list(LAYERS)
    assert report['orders'] and all(order == expected for order in report['orders'])


def test_workspace_layer_beats_a_later_component_with_more_specificity(page):
    page.add_style_tag(content='''
      @layer workspaces { .layer-proof { margin-left: 7px; } }
      @layer components { #app #tab-atlas #layer-proof.layer-proof { margin-left: 41px; } }
    ''')
    assert page.locator('#layer-proof').evaluate('el => getComputedStyle(el).marginLeft') == '7px'


@pytest.mark.parametrize('theme', ['cartovox-dark', 'parchment-light'])
def test_feature_canvases_controls_and_collapsed_panels_keep_their_geometry(page, theme):
    page.evaluate('theme => document.documentElement.dataset.appTheme = theme', theme)
    canvas = page.locator('.campaign-map-canvas').bounding_box()
    controls = page.locator('.map-view-controls').bounding_box()
    assert abs(canvas['width'] / canvas['height'] - 2) < .01
    assert canvas['y'] <= controls['y']
    assert controls['y'] + controls['height'] <= canvas['y'] + canvas['height']
    assert controls['width'] < canvas['width']
    assert controls['height'] >= 34
    side = page.locator('.collapsible-side')
    side.evaluate("el => el.classList.add('is-panel-collapsed')")
    assert side.locator('.side-head').is_hidden()
    assert side.locator('.panel-collapse-toggle').is_visible()
    assert side.bounding_box()['width'] == 48
    assert side.locator('.panel-collapse-toggle').bounding_box()['height'] == 32
    side.evaluate("el => el.classList.remove('is-panel-collapsed')")
    assert side.locator('.side-head').is_visible()


def test_fullscreen_fallback_keeps_inline_zoom_inside_the_surface(page):
    page.locator('.campaign-map-canvas img').evaluate("el => {el.style.width='2300px';el.style.height='1100px';}")
    page.locator('#canvas-proof').evaluate("el => el.classList.add('map-surface-fallback')")
    box = page.locator('#canvas-proof').bounding_box()
    assert box == pytest.approx({'x': 0, 'y': 0, 'width': 1440, 'height': 900}, abs=.02)
    canvas = page.locator('.campaign-map-canvas').bounding_box()
    controls = page.locator('.map-view-controls').bounding_box()
    assert canvas['y'] >= 0 and canvas['y'] + canvas['height'] <= 900
    assert controls['y'] + controls['height'] <= 900


@pytest.mark.parametrize('theme', ['cartovox-dark', 'parchment-light'])
@pytest.mark.parametrize('scale,density', [(1, 'comfortable'), (1.25, 'compact')])
def test_readable_type_and_disabled_warning_states_keep_their_contrast(page, theme, scale, density):
    """Measure final CSS paint, including the opacity token-pair checks miss."""
    page.evaluate('''({theme,scale,density}) => {
      Object.assign(document.documentElement.dataset, {
        appTheme: theme, textScale: String(scale), uiDensity: density
      });
      const host = document.createElement('section');
      host.id = 'readability-proof';
      host.innerHTML = `<p class="side-note">A secondary explanation remains readable.</p>
        <p class="side-note is-warning">Review this choice before continuing.</p>
        <p class="side-note is-error">The saved file could not be opened. Retry.</p>
        <button class="btn btn-primary" disabled>Review & re-simulate</button>
        <button class="btn btn-ghost" disabled>Undo</button>
        <button class="layer-btn" disabled>An unavailable map</button>
        <a class="btn disabled" aria-disabled="true">Original drawing</a>
        <input disabled value="An unavailable setting">
        <select disabled><option>A retained choice</option></select>`;
      document.querySelector('#tab-atlas').append(host);
    }''', dict(theme=theme, scale=scale, density=density))
    report = page.locator('#readability-proof').evaluate('''async host => {
      await Promise.all([...host.querySelectorAll('*')].flatMap(el => el.getAnimations()
        .map(animation => animation.finished.catch(() => {}))));
      // color-mix() computes to color(srgb r g b / a), channels 0..1.
      const rgb = text => {
        const values = text.match(/[\\d.]+/g).map(Number);
        return text.startsWith('color(') ? values.map((v, i) => i < 3 ? v * 255 : v) : values;
      };
      const mix = (over, under) => under.map((v,i) => over[i]*(over[3]??1)+v*(1-(over[3]??1)));
      const luminance = rgb => rgb.map(v => {v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;})
        .reduce((sum,v,i) => sum+v*[.2126,.7152,.0722][i],0);
      return [...host.children].map(el => {
        const style = getComputedStyle(el), layers = []; let opacity = 1;
        for (let node=el;node;node=node.parentElement) {
          const css = getComputedStyle(node); opacity *= Number(css.opacity);
          layers.push(rgb(css.backgroundColor));
        }
        const background = layers.reverse().reduce((under,over) => mix(over,under), [255,255,255]);
        const foreground = rgb(style.color); foreground[3] = (foreground[3]??1)*opacity;
        const a = luminance(mix(foreground,background)), b = luminance(background);
        return {text:el.textContent||el.value,font:parseFloat(style.fontSize),opacity,
          colour:style.color,edge:style.borderLeftColor,border:style.borderLeftStyle,
          width:style.borderLeftWidth,contrast:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)};
      });
    }''')
    assert all(row['font'] >= 11 * scale for row in report), report
    assert all(row['opacity'] == 1 and row['contrast'] >= 4.5 for row in report), [(r['text'], round(r['contrast'], 2)) for r in report]
    for note in report[1:3]:
        assert note['colour'] != report[0]['colour'], report
        assert note['edge'] == note['colour'] and note['width'] == '2px', report
    # Disabled never wears a dashed edge: a dashed outline means a drop zone or an
    # empty state, never an action.
    assert all(row['border'] != 'dashed' for row in report[3:]), report


def test_form_controls_take_the_apps_typeface():
    # Browsers give buttons and fields their own face (Arial, 13.33px); a
    # button whose class set only a size drew its words in it.
    from pathlib import Path
    sheet = (Path(__file__).resolve().parents[1] / 'web' / 'styles.css').read_text(encoding='utf-8')
    reset = sheet[sheet.index('@layer reset {'):]
    reset = reset[:reset.index('\n}\n')]
    assert ':where(button, input, select, textarea) { font-family: inherit; }' in reset
