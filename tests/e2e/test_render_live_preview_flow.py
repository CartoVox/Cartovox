"""A colour, opacity or blend tweak repaints the Render Studio preview at once,
from the layers already drawn, and the picture matches the server's own."""
import json
import time

import pytest

from test_cartography_flow import _open_render, reach

pytestmark = pytest.mark.e2e

#: The browser's sheet against the server's flattened preview, per channel in
#: 0..255: the same arithmetic, so only a rare one-step rounding may differ.
COMPARE = """async body => {
  const live = document.getElementById('render-preview-img');
  const started = performance.now();
  const response = await fetch(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/render-studio/preview`,
    {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const server = await createImageBitmap(await response.blob());
  const serverMs = performance.now() - started;
  const mine = await createImageBitmap(live);
  const read = picture => {
    const canvas = new OffscreenCanvas(picture.width, picture.height);
    const context = canvas.getContext('2d');
    context.drawImage(picture, 0, 0);
    return context.getImageData(0, 0, picture.width, picture.height).data;
  };
  const a = read(server), b = read(mine);
  const counts = new Uint32Array(256);
  let total = 0;
  for (let i = 0; i < a.length; i += 1) {
    const d = Math.abs(a[i] - b[i]);
    counts[d] += 1; total += d;
  }
  let seen = 0, p99 = 0;
  for (let d = 0; d < 256; d += 1) { seen += counts[d]; if (seen >= a.length * .99) { p99 = d; break; } }
  let max = 0;
  for (let d = 255; d >= 0; d -= 1) if (counts[d]) { max = d; break; }
  return {mean: total / a.length, p99, max, serverMs, size: [server.width, server.height, mine.width, mine.height]};
}"""

#: From the author's change to the first frame showing it (the canvas over
#: the preview), and on to the picture itself having loaded the new sheet.
TWEAK = """async ([label, value]) => {
  const input = [...document.querySelectorAll('[data-layer-style]')]
    .find(node => node.getAttribute('aria-label') === label);
  const image = document.getElementById('render-preview-img');
  const before = image.src;
  const started = performance.now();
  input.value = value;
  input.dispatchEvent(new Event('change', {bubbles: true}));
  const canvas = document.getElementById('render-preview-live');
  const overlaid = Boolean(canvas && !canvas.hidden);
  if (!overlaid && image.src === before) return {changed: false};
  const painted = await new Promise(done => requestAnimationFrame(() => done(performance.now() - started)));
  // The picture loads the same sheet behind the canvas, which then goes.
  while (!(canvas.hidden && image.src !== before && image.complete)) await new Promise(done => requestAnimationFrame(done));
  return {changed: true, overlaid, painted, loaded: performance.now() - started,
          compose: Number(image.dataset.livePaintMs), state: image.dataset.liveState,
          busy: document.getElementById('btn-render-preview').getAttribute('aria-busy'),
          caughtUp: canvas.hidden && image.style.visibility === ''};
}"""


@pytest.mark.solo
def test_a_colour_tweak_repaints_the_preview_without_the_server(atlas_page):
    page = _open_render(atlas_page)
    preview_home = ("#render-preview-dock" if atlas_page.viewport["name"] == "compact"
                    else "#render-preview-stage-body")
    page.locator(f"{preview_home} #render-preview-img").wait_for(state="visible", timeout=90000)
    drawn = []
    page.on("request", lambda request: drawn.append(request)
            if request.url.endswith("/render-studio/preview-layers") else None)
    report = {}
    for recipe in ("political", "physical", "blueprint"):
        reach(page, "#render-recipe").select_option(recipe)
        before = page.locator("#render-preview-img").get_attribute("src")
        started = time.perf_counter()
        with page.expect_response(lambda response: response.url.endswith("/render-studio/preview-layers")
                                  and "only" not in response.request.post_data_json,
                                  timeout=60000) as answer:
            reach(page, "#btn-render-preview").click()
        page.wait_for_function("""before => {
          const image = document.getElementById('render-preview-img');
          return image.src !== before && image.dataset.liveState === 'painted' && image.complete
            && image.naturalWidth > 0 && !document.getElementById('btn-render-preview').hasAttribute('aria-busy');
        }""", arg=before, timeout=60000)
        layers_ms = (time.perf_counter() - started) * 1000
        body = json.loads(answer.value.request.post_data)
        body.pop("encoding", None)
        assert body["width"] >= 1024
        difference = dict(page.evaluate(COMPARE, body), layersMs=layers_ms)
        assert difference["size"][:2] == difference["size"][2:]
        assert difference["size"][0] == body["width"]
        assert difference["mean"] < 2 and difference["p99"] < 12, (recipe, difference)
        report[recipe] = difference

    # The preview remains beside the desktop controls or in the compact task dock.
    if preview_home == "#render-preview-stage-body" and page.locator("#render-preview-stage").is_hidden():
        reach(page, "#btn-render-preview-large").click()
    page.locator(f"{preview_home} #render-preview-img").wait_for(state="visible")
    if preview_home == "#render-preview-stage-body":
        image = page.locator("#render-preview-img")
        latest = image.get_attribute("src")
        compare = page.locator("#render-compare")
        compare.click()
        page.wait_for_function("document.querySelector('#render-preview-before').naturalWidth > 0")
        assert page.locator("#render-preview-scale").inner_text().endswith("%")
        compare.click()
        assert page.locator("#render-preview-before").is_hidden()
        assert image.get_attribute("src") == latest
    # Colour, opacity and blend are laid on in the browser: no new layers.
    row = page.locator('[data-layer-id="coastline"]')
    reach(page, row.get_by_label("Coastline opacity", exact=True))
    count = len(drawn)
    timings = []
    for label, value in (("Coastline colour override", "#d0204a"), ("Coastline opacity", "0.35"),
                         ("Coastline blend mode", "multiply"), ("Coastline colour override", "#1060c0")):
        tweak = page.evaluate(TWEAK, [label, value])
        assert tweak["changed"] and tweak["state"] == "painted" and tweak["busy"] is None, (label, tweak)
        assert tweak["overlaid"] and tweak["caughtUp"], (label, tweak)
        timings.append(tweak)
    assert len(drawn) == count
    assert max(item["painted"] for item in timings) < 500
    # The tweaked sheet still matches the server's drawing of it.
    styles = body["appearance"]["layer_styles"]
    styles["coastline"] = {**styles.get("coastline", {}), "color": "#1060c0", "opacity": .35, "blend": "multiply"}
    difference = page.evaluate(COMPARE, body)
    assert difference["mean"] < 2 and difference["p99"] < 12, difference

    # A line width moves pixels: the server redraws once the author pauses,
    # with the button busy only while it does.
    width = page.get_by_label("Coastline line width", exact=True)
    width.fill("2")
    width.press("Tab")
    page.wait_for_function("document.getElementById('render-preview-img').dataset.liveState !== 'painted'")
    page.wait_for_function("""() => document.getElementById('render-preview-img').dataset.liveState === 'painted'
      && !document.getElementById('btn-render-preview').hasAttribute('aria-busy')""", timeout=60000)
    assert len(drawn) == count + 1
    # Only the coastline is drawn again: no other layer reads its width.
    assert json.loads(drawn[-1].post_data).get("only") == ["coastline"]

    # An opacity is painted while it is dragged or typed, before any change
    # event, and asks the server for nothing.
    count = len(drawn)
    page.evaluate("""() => {
      const input = [...document.querySelectorAll('[data-layer-style]')]
        .find(node => node.getAttribute('aria-label') === 'Coastline opacity');
      const image = document.getElementById('render-preview-img');
      image.dataset.livePaintMs = '';
      input.value = '0.6';
      input.dispatchEvent(new Event('input', {bubbles: true}));
    }""")
    page.wait_for_function("""() => {
      const image = document.getElementById('render-preview-img');
      return image.dataset.livePaintMs !== '' && image.dataset.liveState === 'painted';
    }""", timeout=5000)
    assert len(drawn) == count
    print("live preview", json.dumps({"diff": report, "after_tweak": difference,
                                      "tweaks": timings}))


@pytest.mark.viewports('desktop', reason='measure the stage on a Retina desktop and after resizing')
@pytest.mark.parametrize('pixel_ratio', [2])
def test_composition_follows_the_stage_in_device_pixels(atlas_page, pixel_ratio):
    page = _open_render(atlas_page)
    image = page.locator('#render-preview-stage-body #render-preview-img')
    image.wait_for(state='visible', timeout=90000)
    page.wait_for_function('document.querySelector("#render-preview-img").naturalWidth > 1024')
    before = image.evaluate('el => [el.naturalWidth, el.getBoundingClientRect().width]')
    assert before[0] >= before[1] * pixel_ratio - 1, before
    page.set_viewport_size({'width': 1080, 'height': 800})
    page.wait_for_function('width => { const image = document.querySelector("#render-preview-img"); '
                           'return image.complete && image.naturalWidth > 0 && image.naturalWidth < width; }',
                           arg=before[0], timeout=90000)
    after = image.evaluate('el => [el.naturalWidth, el.getBoundingClientRect().width]')
    assert after[0] >= after[1] * pixel_ratio - 1, after
    print('Render Studio raster and displayed widths at 2x:', before, after)
