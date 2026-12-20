"""The living world on a region world's home map (docs/region-worlds.md).

A 50 × 50 mile region world is made as Create makes it and opens on its
region. The Weather panel's year plays over the region's own frame: each
step the slider and Play reach lands on the map, and the map is never blank
between them. The Satellite look lays the season's clouds and then the night
side over the region, its own towns and villages lit. A town's card and a
reading of the ground carry the weather year's day there.
"""
import pytest
from playwright.sync_api import expect
from test_region_travel_flow import _region_world
from tests.e2e.map_shell import tick

pytestmark = pytest.mark.e2e

BRIEF = "a cold coastal kingdom of fjords and pine forest"

#: The canvas pixel at the middle of the map: [r, g, b, a].
CENTRE = """() => {
  const canvas = document.getElementById('continent-canvas');
  const ctx = canvas.getContext('2d');
  const data = ctx.getImageData(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2), 1, 1).data;
  return [data[0], data[1], data[2], data[3]];
}"""

#: Radar is beneath labels and linework. Sample the middle of the map
#: across a grid so a realm label at the centre cannot mask the radar.
RADAR_SAMPLES = """() => {
  const canvas = document.getElementById('continent-canvas');
  const {width, height} = canvas;
  const pixels = canvas.getContext('2d').getImageData(0, 0, width, height).data;
  const samples = [];
  for (let y = 4; y <= 12; y++) {
    for (let x = 4; x <= 12; x++) {
      const at = 4 * (Math.floor(y * height / 16) * width + Math.floor(x * width / 16));
      samples.push(Array.from(pixels.subarray(at, at + 4)));
    }
  }
  return samples;
}"""


def _radar_visible(samples, ground):
    assert all(pixel[3] == 255 for pixel in samples)
    assert sum(pixel[:3] != base[:3] for pixel, base in zip(samples, ground, strict=True)) > 10


#: The canvas's mean brightness (0-765) over a grid of points across it.
BRIGHTNESS = """() => {
  const canvas = document.getElementById('continent-canvas');
  const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
  let total = 0;
  let count = 0;
  for (let y = 0; y < canvas.height; y += 37) {
    for (let x = 0; x < canvas.width; x += 37) {
      const at = (y * canvas.width + x) * 4;
      total += data[at] + data[at + 1] + data[at + 2];
      count += 1;
    }
  }
  return total / count;
}"""


@pytest.mark.viewports('desktop', reason='a real region build is the point; one viewport is enough')
def test_a_region_world_plays_its_weather_and_its_satellite_sky(atlas_page):
    _journey(atlas_page)


def _settled(page):
    page.wait_for_function(
        "() => document.getElementById('continent-stage').getAttribute('aria-busy') === 'false'",
        timeout=120_000)


def _step(page, step):
    """Move the Weather panel's slider to ``step``, as a drag ends."""
    page.locator("#weather-year-step").evaluate(
        """(slider, step) => { slider.value = String(step);
          slider.dispatchEvent(new Event('input', { bubbles: true })); }""", step)


def _journey(atlas_page):
    page = atlas_page.page
    _region_world(atlas_page, BRIEF)
    stage = page.locator("#continent-stage")
    expect(stage).to_have_attribute("data-subject", "region")
    _settled(page)
    ground = page.evaluate(RADAR_SAMPLES)

    # The Weather panel's year, played over the region's own frame.
    with page.expect_response(lambda response: "/region-weather" in response.url
                              and "kind=radar" in response.url, timeout=120_000) as first:
        atlas_page.open_world_tool("#btn-weather-year")
    assert first.value.ok and first.value.headers["content-type"] == "image/png"
    expect(stage).to_have_attribute("data-weather", "step-0", timeout=120_000)
    expect(page.locator("#continent-living")).to_contain_text("Weather year on this map")
    frames = [page.evaluate(RADAR_SAMPLES)]
    # Step by step with the slider: each frame lands, and between them the
    # last one stays on screen, never a blank map.
    for step in (3, 6, 9):
        _step(page, step)
        # While the next frame is on its way the last one stays drawn.
        page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        _radar_visible(page.evaluate(RADAR_SAMPLES), ground)
        expect(stage).to_have_attribute("data-weather", f"step-{step}", timeout=120_000)
        frames.append(page.evaluate(RADAR_SAMPLES))
    # The radar is drawn over the ground, and the year moves through it.
    for frame in frames:
        _radar_visible(frame, ground)
    assert any(frame != frames[0] for frame in frames[1:])
    # Play runs the loop on from where it stands.
    page.locator("#btn-weather-year-play").click()
    page.wait_for_function("""() => {
      const shown = document.getElementById('continent-stage').dataset.weather || '';
      return /^step-\\d+$/.test(shown) && shown !== 'step-9';
    }""", timeout=120_000)
    assert page.evaluate(CENTRE)[3] == 255
    page.locator("#btn-weather-year-play").click()
    page.locator("#btn-close-weather-year").click()
    page.wait_for_function("() => !document.getElementById('continent-stage').dataset.weather")

    # The Satellite look: the season's clouds over the region, then the night.
    page.locator("#map-view-menu > summary").click()
    with page.expect_request(lambda request: request.method == "PATCH"
                             and request.url.endswith("/presentation")):
        page.locator("#map-style-select").select_option("satellite")
    page.wait_for_function("() => state.mapPresentation?.map_style === 'satellite'")
    page.locator("#map-satellite-clouds").check()
    expect(stage).to_have_attribute("data-clouds", "ready", timeout=120_000)
    _settled(page)
    assert page.evaluate(CENTRE)[3] == 255
    page.locator("#map-satellite-clouds").uncheck()
    page.wait_for_function("() => !document.getElementById('continent-stage').dataset.clouds")
    _settled(page)
    day = page.evaluate(BRIGHTNESS)
    page.locator("#map-satellite-night").check()
    # Midnight on the region's own clock.
    page.locator("#map-satellite-hour").evaluate(
        """slider => { slider.value = '0';
          slider.dispatchEvent(new Event('input', { bubbles: true }));
          slider.dispatchEvent(new Event('change', { bubbles: true })); }""")
    expect(stage).to_have_attribute("data-night", "ready", timeout=120_000)
    expect(page.locator("#continent-living")).to_contain_text("00:00 local time", timeout=60_000)
    places = page.evaluate("""async () => {
      const current = AtlasContinentMaps.instance.current();
      const response = await fetch(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/region-maps/`
        + `${current.region}/places?level=${current.level}`);
      return (await response.json()).places || [];
    }""")
    assert places
    expect(page.locator("#continent-living")).to_contain_text(f"{len(places)} places lit")
    _settled(page)
    assert page.evaluate(CENTRE)[3] == 255
    # Midnight darkens the region's ground.
    assert page.evaluate(BRIGHTNESS) < 0.6 * day
    page.locator("#map-view-menu > summary").click()

    # A town's card and a reading of the ground carry the weather year's day.
    town = max(places, key=lambda place: place.get("population") or 0)
    page.evaluate("id => AtlasContinentMaps.instance.openCard(id)", town["id"])
    today = page.locator("#continent-dossier .continent-weather-today")
    expect(today).to_be_visible(timeout=60_000)
    expect(today).to_contain_text("Season")
    expect(today).to_contain_text("°C")
    page.locator('#continent-dossier [data-continent-close="card"]').click()
    expect(page.locator("#continent-dossier")).to_be_hidden()
    # A ruling realm's name stands over the region's middle when it is seen
    # whole (98a8e5412), and a click on a name opens its card; with the
    # names off, the same click is a reading of the ground.
    tick(page, "#continent-labels-toggle", False)
    box = page.locator("#continent-canvas").bounding_box()
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    reading = page.locator("#cell-inspector-body .continent-weather-today")
    expect(reading).to_be_visible(timeout=60_000)
    expect(reading).to_contain_text("Wind")
