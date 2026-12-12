"""Zoomed in far enough, a town's generated plan is drawn at its true size.

Zoomed out, a settlement is its marker as it always was. Zoomed in until the
town is about eighty pixels across, its city plan fades in at its own place,
as large as the scale bar says its kilometres are; zoomed back out it goes.
A town without a plan offers to plan it in Settlement Studio instead. The
saved world is only read.
"""
import hashlib
import json

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

READY = """() => state.mapViewportDrawing?.view === state.activeLayer
  && !state.mapDetailPending && !state.mapDetailDebounceTimer
  && document.querySelector('.map-sharp-layer .map-sharp-tile')"""

# Put a place at the middle of the map at a zoom, as a settled camera.
CENTRE = """([lat, lon, zoom]) => {
  const image = document.getElementById('active-map-img');
  const stage = document.getElementById('map-container');
  const plate = AtlasMapGeometry.geoRectInLayout(image, null);
  const f = AtlasMapGeometry.latLonToFraction(lat, lon);
  const x = plate.left + f.x * plate.width, y = plate.top + f.y * plate.height;
  state.mapZoom = zoom;
  state.mapPan = { x: -(x - stage.clientWidth / 2) * zoom, y: -(y - stage.clientHeight / 2) * zoom };
  updateMapTransform();
}"""

# The town plans have settled at this zoom: read and drawn what it shows.
SETTLED = "zoom => AtlasTownPlans.instance.debug().settledZoom === zoom"

# The zoom at which `metres` on the ground span `pixels` on screen here,
# from the map's own scale (as the scale bar measures it, along the parallel).
ZOOM_FOR = """([lat, lon, metres, pixels]) => {
  const image = document.getElementById('active-map-img');
  const plate = AtlasMapGeometry.geoRectInLayout(image, null);
  const radius = state.activeWorldData.planet_radius_km
    || state.activeWorldData.manifest?.resolved_config?.radius_km || 6100;
  const frame = AtlasTownPlans.localFrame(AtlasMapGeometry, plate, lat, lon, radius);
  return pixels / (metres * frame.scale);
}"""

# Where the plan is on screen, read back from its canvas: its anchor (the
# town's site) and its pixels per metre, beside what the scale bar and the
# geometry say they should be.
MEASURED = """([id, lat, lon]) => {
  const node = document.querySelector(`.map-town-plan[data-town-plan="${id}"]`);
  const canvas = node?.querySelector('canvas');
  if (!node?.classList.contains('is-shown') || !canvas) return null;
  const rect = canvas.getBoundingClientRect();
  const width = parseFloat(canvas.style.width), height = parseFloat(canvas.style.height);
  const image = document.getElementById('active-map-img');
  const view = state.mapCatalog.find(row => row.id === state.activeLayer);
  const site = AtlasMapGeometry.latLonToPoint(AtlasMapGeometry.geoRectForImage(image, view.geo_frame), lat, lon);
  const scale = document.getElementById('map-distance-scale');
  const bar = scale.querySelector('.map-distance-bar').getBoundingClientRect().width;
  return { rect: [rect.left, rect.top, rect.width, rect.height], box: [width, height],
           site: [site.x, site.y], barKm: Number(scale.dataset.km), barPixels: bar };
}"""


def _hashes(folder):
    from world.edit_session import FILENAME
    from world.storage import classify_path
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob('*')) if path.is_file()
            and path.name != FILENAME
            and classify_path(str(path.relative_to(folder))) != 'derived_cache'}


def _plans(world_dir):
    """The fixture's capital keeps its city plan; its seat loses its sheet, so
    it is a town the map can only offer to plan."""
    from world import city_plans
    city_plans.render_saved_city_plans(str(world_dir), width_px=360)
    path = world_dir / 'city_plans' / 'city_plans.json'
    saved = json.loads(path.read_text(encoding='utf-8'))
    kept = [row for row in saved['plans'] if row['key'] == 'C1']
    path.write_text(json.dumps({**saved, 'plans': kept}), encoding='utf-8')
    return kept[0]


def _drawn(page, plan_id):
    return page.evaluate("""id => AtlasTownPlans.instance.debug().plans.find(p => p.id === id)""", plan_id)


def test_a_town_plan_fades_in_at_its_true_size_and_place_and_out_again(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    world_dir = atlas_page.server.world_dir
    capital = _plans(world_dir)
    atlas_page.open_fixture_world()
    # The fixture saves Equal Earth; a flat sheet keeps the plan's box square
    # to the screen, so its corners can be read back exactly.
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'equirectangular'
      && !document.querySelector('#map-projection-select').disabled""", timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function(READY, timeout=90_000)
    before = _hashes(world_dir)
    page.wait_for_function('() => AtlasTownPlans.instance.debug().indexed', timeout=30_000)
    lat, lon = capital['lat'], capital['lon']
    footprint = capital['radius_km'] * 2000
    plans = page.locator('.map-town-plan.is-shown')

    # Zoomed out, the town is its marker: no plan, and the honesty line is
    # the grid's, as it always was.
    page.evaluate(CENTRE, [lat, lon, 16])
    page.wait_for_function(READY, timeout=90_000)
    expect(plans).to_have_count(0)
    expect(page.locator('#map-resolution-summary')).not_to_contain_text('town plans')
    # The map now zooms on past its old 16x, to street scale.
    assert page.evaluate('AtlasTownPlans.instance.debug().streetZoom') > 1000

    # Just short of the line: still the marker.
    zoom = page.evaluate(ZOOM_FOR, [lat, lon, footprint, 50])
    page.evaluate(CENTRE, [lat, lon, zoom])
    page.wait_for_function(SETTLED, arg=page.evaluate("state.mapZoom"), timeout=10_000)
    expect(plans).to_have_count(0)

    # Well past it: the plan, at the place the geometry puts the town, as
    # many pixels to the metre as the scale bar says.
    zoom = page.evaluate(ZOOM_FOR, [lat, lon, footprint, 260])
    page.evaluate(CENTRE, [lat, lon, zoom])
    page.wait_for_function("""() => document.querySelector('.map-town-plan[data-town-plan="C1"].is-shown canvas')""",
                           timeout=30_000)
    drawn = _drawn(page, 'C1')
    measured = page.evaluate(MEASURED, ['C1', lat, lon])
    drawing = page.evaluate("""async () => (await (await fetch(
      `/api/worlds/${state.activeWorldId}/town-plans/drawing?plan=C1`)).json())""")
    extent = drawing['extent']
    left, top, width, height = measured['rect']
    per_metre = width / extent['width']
    # The scale bar's kilometres, in the plan's own pixels per metre.
    bar_per_metre = measured['barPixels'] / (measured['barKm'] * 1000)
    assert per_metre == pytest.approx(bar_per_metre, rel=0.02)
    assert height / extent['height'] == pytest.approx(per_metre, rel=0.01)
    # The plan's anchor -- its town's recorded site -- is where the map has it.
    anchor = [left - extent['x'] * per_metre, top - extent['y'] * per_metre]
    assert anchor == pytest.approx(measured['site'], abs=2.0)
    assert drawn['pixels'] == pytest.approx(drawing['footprint_m'] * per_metre, rel=0.02)
    # The honesty line says what the plan is.
    expect(page.locator('#map-resolution-summary')).to_contain_text('town plans generated, not simulated')
    clipped = [row for row in scan(page) if 'map-town' in row['selector']
               or 'map-resolution' in row['selector']]
    assert not clipped, format_rows(clipped)
    page.locator('#map-viewport').screenshot(path=str(tmp_path / 'town-plan.png'))

    # Zoomed back out below the line, the plan goes and the marker stays.
    zoom = page.evaluate(ZOOM_FOR, [lat, lon, drawing['footprint_m'], 55])
    page.evaluate(CENTRE, [lat, lon, zoom])
    expect(plans).to_have_count(0)
    page.wait_for_function("() => !document.getElementById('map-resolution-summary').textContent.includes('town plans')",
                           timeout=10_000)

    # The seat has no plan: close in, it is offered to Settlement Studio.
    index = page.evaluate("""async () => (await (await fetch(`/api/worlds/${state.activeWorldId}/town-plans`)).json())""")
    seat = next(row for row in index['unplanned'] if row[0] == 's1')
    zoom = page.evaluate(ZOOM_FOR, [seat[2], seat[3], 1000, 60])
    page.evaluate(CENTRE, [seat[2], seat[3], zoom])
    offer = page.locator('.map-town-offer')
    expect(offer.locator('.map-town-offer-card')).to_be_visible(timeout=10_000)
    expect(offer.locator('.map-town-offer-name')).to_have_text(seat[1])
    link = offer.get_by_role('link', name='Open city')
    expect(link).to_be_visible()
    href = link.get_attribute('href')
    assert href.startswith('/city-builder.html?') and 'place=s1' in href
    clipped = [row for row in scan(page) if 'map-town' in row['selector']]
    assert not clipped, format_rows(clipped)
    # Far out again, no offer.
    page.evaluate(CENTRE, [seat[2], seat[3], 4])
    page.wait_for_function(SETTLED, arg=page.evaluate("state.mapZoom"), timeout=10_000)
    expect(offer.locator('.map-town-offer-card')).to_be_hidden()

    # Nothing was written: the plans are read from the saved world.
    after = _hashes(world_dir)
    changed = {name for name in before if after.get(name) != before[name]} | (after.keys() - before.keys())
    assert all(name == 'presentation.json' or name.startswith('projection_sources/') for name in changed), changed


# Screen pixels from a screen point to the nearest river the map's own tiles
# draw (their SVG ink), searched along each path and refined by halving.
TO_MAP_RIVER = """([x, y]) => {
  let best = Infinity;
  for (const path of document.querySelectorAll('.map-sharp-layer path[data-geography="rivers"]')) {
    const ctm = path.getScreenCTM();
    if (!ctm) continue;
    const local = new DOMPoint(x, y).matrixTransform(ctm.inverse());
    const length = path.getTotalLength();
    const away = at => { const q = path.getPointAtLength(Math.max(0, Math.min(length, at)));
      return Math.hypot(q.x - local.x, q.y - local.y); };
    let along = 0;
    for (let i = 0; i <= 400; i++) if (away(length * i / 400) < away(along)) along = length * i / 400;
    for (let span = length / 400; span > 1e-6; span /= 2) {
      for (const at of [along - span, along + span]) if (away(at) < away(along)) along = at;
    }
    const q = path.getPointAtLength(along).matrixTransform(ctm);
    best = Math.min(best, Math.hypot(q.x - x, q.y - y));
  }
  return best;
}"""


def test_a_town_plans_river_is_the_maps_river_and_joins_it_at_the_towns_edge(atlas_page, tmp_path):
    """A town plan drew a river of its own beside the World map's coarser
    river line. The plan's river now follows the map's course through the
    town and ends on that line at the edge of its drawing, where the map's
    own line goes on."""
    from professionalization_world import add_river_through_capital
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    world_dir = atlas_page.server.world_dir
    add_river_through_capital(world_dir)
    capital = _plans(world_dir)
    assert capital['river'] is True
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'equirectangular'
      && !document.querySelector('#map-projection-select').disabled""", timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function(READY, timeout=90_000)
    page.wait_for_function('() => AtlasTownPlans.instance.debug().indexed', timeout=30_000)
    lat, lon = capital['lat'], capital['lon']
    drawing = page.evaluate("""async () => (await (await fetch(
      `/api/worlds/${state.activeWorldId}/town-plans/drawing?plan=C1`)).json())""")
    zoom = page.evaluate(ZOOM_FOR, [lat, lon, drawing['footprint_m'], 300])
    page.evaluate(CENTRE, [lat, lon, zoom])
    page.wait_for_function("""() => document.querySelector('.map-town-plan[data-town-plan="C1"].is-shown canvas')""",
                           timeout=30_000)
    page.wait_for_function(READY, timeout=90_000)
    page.wait_for_function("() => document.querySelector('.map-sharp-layer path[data-geography=\"rivers\"]')",
                           timeout=30_000)
    measured = page.evaluate(MEASURED, ['C1', lat, lon])
    left, top, width, _height = measured['rect']
    extent = drawing['extent']
    per_metre = width / extent['width']
    line = drawing['layers']['river'][0]['line']
    on_screen = [(left + (x - extent['x']) * per_metre, top + (y - extent['y']) * per_metre)
                 for x, y in zip(line[0::2], line[1::2])]
    # Both ends of the plan's river, at the edge of its drawing, lie on the
    # map's river line: under a couple of metres, the precision the tiles
    # write their ink to at this world's size.
    ends = [page.evaluate(TO_MAP_RIVER, list(point)) / per_metre for point in (on_screen[0], on_screen[-1])]
    assert max(ends) < 4.0, ends
    # Inside the walls it bends about that line, as a river through a town does.
    middle = max(page.evaluate(TO_MAP_RIVER, list(point)) / per_metre for point in on_screen[1:-1])
    assert 5.0 < middle < drawing['footprint_m'] / 4, middle
    shot = tmp_path / f"town-plan-river-{atlas_page.viewport['name']}.png"
    page.locator('#map-viewport').screenshot(path=str(shot))
    print(f"town plan river: ends {ends[0]:.2f} m and {ends[1]:.2f} m from the map's river line; "
          f"widest bend {middle:.0f} m; screenshot {shot}")


@pytest.mark.viewports('desktop', 'laptop', 'minimum', reason='the era picker on the map at each desktop size')
def test_a_saved_town_draws_its_dated_stages_and_returns_to_today(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    row, drawing = page.evaluate("""async () => {
      const city = await import('./cartovox-city.js'), doc = await import('./cartovox-city-doc.js');
      const world_id = state.activeWorldId, place_id = 'C1';
      const recipe = {version:1, engine:'auto', seed:1,
        settlement:{name:'Testford', population:5000, temple:true, plaza:true},
        worldContext:{version:1, design:{forest_fraction:.2, farm_fraction:.5},
          chronicle:{founded:812, present:1460, basis:'chronicle', events:[]}}};
      const town = await city.generateCity({version:1, recipe, name:'Testford',
        site:{world_id, place_id, region_id:null, level:'world', lonlat:[0,0], north_rad:0, source_cell_m:null}});
      const saved = await fetch('/api/cities', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...await doc.packForSave(town), world_id, place_id})});
      if (!saved.ok) throw Error(await saved.text());
      const path = '/api/worlds/' + world_id + '/town-plans';
      const index = await (await fetch(path)).json();
      const first = await (await fetch(path + '/drawing?plan=city:C1&era=e1-hamlet')).json();
      AtlasTownPlans.instance.refresh();
      return [index.plans.find(p => p.id === place_id), first];
    }""")
    assert drawing['growth']['stage'] == 0
    stages = drawing['growth']['stages']
    assert stages[0]['year'] == 812
    page.wait_for_function('() => AtlasTownPlans.instance.debug().indexed')
    zoom = page.evaluate(ZOOM_FOR, [row['lat'], row['lon'], drawing['footprint_m'], 980])
    page.evaluate(CENTRE, [row['lat'], row['lon'], zoom])
    picker = page.locator('.map-town-era select')
    expect(picker).to_be_visible(timeout=30_000)
    expect(picker).to_have_value(stages[-1]['id'])
    expect(picker.locator('option').first).to_contain_text('812')
    assert picker.locator("..").evaluate("e => {const r=e.getBoundingClientRect(); return e.contains("
                                        "document.elementFromPoint(r.left+2,r.y+r.height/2))}")
    assert picker.evaluate('e => {const r=e.getBoundingClientRect(); return document.elementFromPoint('
                           'r.x+r.width/2,r.y+r.height/2)===e}')

    def painting(k):
        canvas = page.locator(f'.map-town-plan[data-town-plan="C1"] canvas[data-growth-stage="{k}"]')
        canvas.wait_for()
        return canvas.evaluate("""c => {
          const data = c.getContext('2d').getImageData(0,0,c.width,c.height).data;
          let ink = 0, hash = 0;
          for (let i=0;i<data.length;i++) {
            hash = Math.imul(31,hash) + data[i] | 0;
            if (i%4===3 && data[i]) ink++;
          }
          return [ink,hash];
        }""")

    progress = page.locator('#map-tile-progress')
    assert picker.evaluate("""el => {
      const message = document.getElementById('map-tile-progress');
      return !message || message.hidden
        || message.getBoundingClientRect().top >= el.parentElement.getBoundingClientRect().bottom;
    }""")
    today = painting(len(stages) - 1)
    ink = []
    for k, stage in enumerate(stages):
        picker.select_option(stage['id'])
        ink.append(painting(k)[0])
        expect(progress).to_be_hidden(timeout=60_000)
        # The original place name cannot show through gaps in the streets.
        expect(page.locator('g.map-name[data-name="place:C1"]')).to_be_hidden()
        page.screenshot(path=tmp_path / f"town-{stage['id']}.png")
    assert 0 < ink[0] < ink[1] < today[0]
    assert painting(len(stages) - 1) == today
    page.evaluate(CENTRE, [row['lat'], row['lon'], 1])
    expect(picker).to_have_count(0)
