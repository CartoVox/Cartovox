"""Visible Library browsing and recovery across collection sizes."""
from copy import deepcopy

import pytest
from playwright.sync_api import expect

from conftest import FIXTURE_ID
from world.manifest import save_world_brief

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('count', [1, 3, 4, 12])
@pytest.mark.parametrize('appearance', [('cartovox-dark', 'comfortable', 1),
                                        ('parchment-light', 'compact', 1.25)])
def test_collection_tools_and_entry_routes_stay_direct(atlas_page, tmp_path, count, appearance):
    page = atlas_page.page
    base = page.request.get(f'{atlas_page.server.url}/api/worlds').json()['worlds'][0]
    worlds = []
    for index in range(count):
        world = deepcopy(base)
        world.update(id=f'shelf-{index}', name=f'World {index:02d}', seed=700 + index,
                     updated_at=100 + index, created_at=200 - index,
                     is_favorite=index % 2 == 0, brief={'thesis': 'Rival sea ports'},
                     stats={'total_land_mkm2': 148.3, 'land_fraction_pct': 29.4,
                            'continent_count': 3, 'island_count': 1, 'listed_island_count': 13,
                            'highest_peak_m': 6120})
        world.pop('version_update', None)
        world.pop('kept_version', None)
        worlds.append(world)
    worlds[0]['name'] = 'Élan Coast'
    if count > 1:
        worlds[-1].update(project_status='failed', ready=False,
                         last_failure={'error': 'Fixture interruption'})
        worlds[1]['version_update'] = {'available': True, 'made_with': 'Earlier build'}
    page.route('**/api/worlds', lambda route: route.fulfill(json={'worlds': worlds}))
    # Population, labels, seeds and statuses are synthetic; maps use the server fixture.
    def thumbnail(route):
        suffix = route.request.url.split('/api/worlds/', 1)[1].split('/', 1)[1]
        response = route.fetch(url=f'{atlas_page.server.url}/api/worlds/{base["id"]}/{suffix}')
        route.fulfill(response=response)
    page.route('**/api/worlds/shelf-*/file/**', thumbnail)
    page.route('**/api/worlds/shelf-*/cover?*', thumbnail)
    page.route('**/api/worlds/shelf-*/card-picture?*', thumbnail)
    page.route('**/api/worlds/shelf-*/maps?part=warm', thumbnail)
    page.evaluate("""([theme,density,textScale]) => {
      localStorage.setItem('cartovox.appPreferences.v1', JSON.stringify({version:1,
        appearance:{theme,density,textScale,motion:'reduced'}}));
    }""", list(appearance))
    atlas_page.reload()
    cards = page.locator('#archive-grid .world-card')
    expect(cards).to_have_count(count)
    expect(page.locator('#tab-archive')).to_have_attribute('data-library-size', 'collection')
    # Six routes: the disc, the ringworld, the doughnut and the flat world
    # share the World shapes card's menu, as they share Create's segment.
    assert page.locator('.home-start-actions button:visible').count() == 6
    expect(page.locator('.home-start-card small')).to_have_count(0)
    assert page.locator('.home-start-card').evaluate_all(
        'rows => rows.every(el => el.getBoundingClientRect().height <= 48 && !el.title)')
    starts = page.locator('.home-start-actions button:visible').evaluate_all(
        'rows => rows.map(el => ({y:el.getBoundingClientRect().y, width:el.getBoundingClientRect().width}))')
    # The six routes share one row from 1201 px at text scale 1, each card
    # sized to its name, so a laptop's first screen reaches the author's
    # other worlds (test_library_returning_flow); even rows of three below
    # it and at larger text.
    if atlas_page.viewport['width'] >= 1100:
        lines = len({round(item['y']) for item in starts})
        one_row = atlas_page.viewport['width'] > 1200 and appearance[2] == 1
        assert lines == (1 if one_row else 2)
        if not one_row:
            rows = starts[:6]
            assert max(item['width'] for item in rows) - min(item['width'] for item in rows) <= 1
        assert page.locator('.home-start-card strong').evaluate_all(
            'labels => labels.every(el => el.scrollWidth <= el.clientWidth + 1)')
    if atlas_page.viewport['name'] == 'desktop' and count == 1:
        for width in (1440, 1920, 2560, 3282):
            page.set_viewport_size({'width': width, 'height': 1000})
            hero = page.locator('.home-hero').bounding_box()
            resume = page.locator('#library-continue').bounding_box()
            shelf = page.locator('#archive-grid').bounding_box()
            assert hero['x'] == pytest.approx(resume['x'], abs=1)
            assert hero['width'] == pytest.approx(resume['width'], abs=1)
            assert hero['x'] == pytest.approx(shelf['x'], abs=1)
            assert hero['width'] == pytest.approx(shelf['width'], abs=1)
            assert page.locator('.home-start-card').evaluate_all("""buttons => {
                const box = document.querySelector('#library-continue').getBoundingClientRect();
                return buttons.every(button => {
                    const r = button.getBoundingClientRect();
                    return r.left >= box.left - 1 && r.right <= box.right + 1;
                });
            }""")
        page.set_viewport_size({'width': atlas_page.viewport['width'], 'height': atlas_page.viewport['height']})
    if atlas_page.viewport['name'] == 'desktop' and count == 1 and appearance[0] == 'cartovox-dark':
        for width, columns in [(1024, 2), (768, 2), (620, 1), (320, 1)]:
            page.set_viewport_size({'width': width, 'height': 1000})
            rows = page.locator('.home-start-card:visible').evaluate_all(
                'items => new Set(items.map(el => Math.round(el.getBoundingClientRect().y))).size')
            assert rows == -(-len(starts) // columns)
            assert page.locator('.home-start-actions').evaluate('el => el.scrollWidth <= el.clientWidth')
        page.set_viewport_size({'width': atlas_page.viewport['width'], 'height': atlas_page.viewport['height']})
    page.locator('.home-hero').screenshot(path=str(tmp_path / 'start-options.png'))
    assert page.locator('.home-hero').bounding_box()['y'] < cards.first.bounding_box()['y']
    # The author's visual feedback puts a large world image first. Browsing
    # remains on this page, without requiring its cards above the fold.
    media = page.locator('.library-continue-media').bounding_box()
    # From laptop width the map is sized to the window's height (26vh, at
    # least 150 px) so the shelf begins in the first view (2f86c38e).
    assert media['width'] >= (300 if atlas_page.viewport['width'] >= 900 else 250)
    assert media['height'] >= (150 if atlas_page.viewport['width'] >= 900 else 120)
    # One to three worlds use the same image-first cards as a full shelf;
    # map thumbnails fill their 2:1 frame without the old row's letterbox.
    assert page.locator('#archive-grid .world-card:not(.world-card-pending)').first.evaluate('''el => {
      const media = el.querySelector('.card-media').getBoundingClientRect();
      const image = el.querySelector('.card-media img').getBoundingClientRect();
      const body = el.querySelector('.card-body').getBoundingClientRect();
      return media.bottom <= body.top + 1
        && Math.abs(media.width / media.height - 2) < .02
        && Math.abs(image.height - media.height) <= 1;
    }''')
    if count > 1:
        assert page.locator('.world-card-progress').evaluate('''el => {
          const box = el.getBoundingClientRect(), media = el.parentElement.getBoundingClientRect();
          return box.right <= media.right + 1 && box.bottom <= media.bottom + 1;
        }''')
    page.screenshot(path=str(tmp_path / 'library-collection.png'), full_page=True)
    resume = page.locator('#library-continue-name').inner_text()
    expect(page.locator('.library-continue-facts')).to_be_visible()
    # The brief is the world overview's to say whole; the band keeps to the
    # world's figures and record (owner, 2026-10-24). Search still reads it.
    expect(page.locator('#library-continue')).not_to_contain_text('Rival sea ports')
    expect(page.locator('#library-continue-details-toggle')).to_have_count(0)
    details = page.locator('#library-continue-details').bounding_box()
    resume_button = page.locator('.library-continue-actions').bounding_box()
    # The measured geography stands between the name and Resume.
    figures = page.locator('.library-continue-figures').bounding_box()
    name_box = page.locator('#library-continue-name').bounding_box()
    assert name_box['y'] + name_box['height'] <= figures['y']
    assert figures['y'] + figures['height'] <= resume_button['y']
    assert abs(figures['x'] - resume_button['x']) <= 1
    wide = atlas_page.viewport['width'] >= 900
    if wide and page.locator('#library-continue').bounding_box()['width'] >= 1000:
        # The map's column is as wide as its picture at the band's height, and
        # the dossier takes the rest: with that room the details stand beside
        # the name and Resume, still left of the picture, which also keeps the
        # band short enough for the shelf to start in the first view
        # (test_library_returning_flow.py).
        assert details['x'] >= resume_button['x'] + resume_button['width']
    else:
        assert details['y'] >= resume_button['y'] + resume_button['height']
    if wide:
        # Recomposed Continue panel: details stay in the left dossier
        # beside the world's picture on the right.
        body = page.locator('.library-continue-body').bounding_box()
        assert details['x'] + details['width'] <= media['x'] + 1
        assert media['x'] >= body['x'] + body['width'] - 1
        # The map is its own shape, level with the dossier's first line, on
        # the panel's surface however tall the dossier is.
        assert abs(media['y'] - body['y']) <= 1
        assert details['y'] < media['y'] + media['height']

    page.locator('#library-filter').select_option('favourites')
    expect(cards).to_have_count((count + 1) // 2)
    page.locator('#library-search').fill('rival sea')
    expect(cards).to_have_count((count + 1) // 2)
    page.locator('#library-search').fill('elan 700')
    expect(cards).to_have_count(1)
    expect(page.locator('#tab-archive')).to_have_attribute('data-library-size', 'collection')
    assert 'Élan Coast' in cards.first.inner_text()
    page.locator('#library-search').fill('no match here')
    expect(cards).to_have_count(0)
    expect(page.get_by_text('No worlds match this view.', exact=True)).to_be_visible()
    assert page.locator('#library-continue-name').inner_text() == resume
    page.locator('#btn-library-reset-view').click()
    expect(page.locator('#library-search')).to_be_focused()
    expect(cards).to_have_count(count)
    page.locator('#library-sort').select_option('created')
    assert 'Élan Coast' in cards.first.inner_text()
    page.locator('#library-filter').select_option('unfinished')
    expect(cards).to_have_count(1 if count > 1 else 0)
    page.locator('#library-filter').select_option('updates')
    expect(cards).to_have_count(1 if count > 1 else 0)
    if count > 1:
        expect(cards.first.get_by_role('button', name='Update', exact=True)).to_be_visible()
    page.locator('#btn-open-project-trash').click()
    expect(page.locator('#trash-section')).to_have_attribute('open', '')
    expect(page.locator('#trash-summary')).to_be_focused()
    expect(page.locator('#btn-trash-refresh')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_saved_favourites_remain_openable_and_filter_tracks_changes(atlas_page):
    page = atlas_page.page
    worlds = page.request.get(f'{atlas_page.server.url}/api/worlds').json()['worlds']
    world = next(item for item in worlds if item['name'] == 'Meridian Test World')
    card = page.locator('#archive-grid .world-card').filter(has=page.locator(
        f'[data-ui-action="open-world"][data-world-id="{world["id"]}"]'))
    if not world.get('is_favorite'):
        card.get_by_role('button', name='Add to favourites', exact=True).click()
    expect(card.get_by_role('button', name='Remove from favourites', exact=True)).to_be_visible()
    page.locator('#library-filter').select_option('favourites')
    card.get_by_role('button', name='Open', exact=True).click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    page.locator('#active-world-badge').wait_for(state='hidden')
    atlas_page.open_workspace('home', 'archive')
    expect(page.locator('#library-filter')).to_have_value('favourites')
    card.get_by_role('button', name='Remove from favourites', exact=True).click()
    expect(card).to_have_count(0)
    atlas_page.reload()
    expect(card.get_by_role('button', name='Add to favourites', exact=True)).to_be_visible()
    page.locator('#library-filter').select_option('favourites')
    expect(card).to_have_count(0)
    if world.get('is_favorite'):
        page.locator('#library-filter').select_option('all')
        card.get_by_role('button', name='Add to favourites', exact=True).click()
        expect(card.get_by_role('button', name='Remove from favourites', exact=True)).to_be_visible()


def test_the_brief_is_read_in_the_world_overview_not_on_the_library_band(atlas_page):
    """The owner (2026-10-24): the whole design brief made the Continue band
    too big. It is said whole in the world's overview, beside what the build
    made of it; the Library still finds a world by it."""
    page = atlas_page.page
    thesis = 'Two rival sea ports guard the only strait between the drowned kingdoms.'
    save_world_brief(str(atlas_page.server.data_root / 'worlds' / FIXTURE_ID), {'thesis': thesis})
    atlas_page.reload()
    hero = page.locator('#library-continue')
    expect(hero).to_be_visible()
    expect(hero).not_to_contain_text('rival sea ports', ignore_case=True)
    expect(hero.locator('.design-brief-title')).to_have_count(0)
    page.locator('#library-search').fill('drowned kingdoms')
    expect(page.locator('#archive-grid .world-card')).to_have_count(1)

    atlas_page.open_fixture_world()
    dashboard = atlas_page.open_world_panel()
    expect(dashboard.locator('.design-brief-title')).to_have_text('Design brief')
    expect(dashboard.locator('.design-brief-text')).to_have_text(thesis)


#: The Continue band's picture, its frame, the dossier beside it and a
#: Library card's picture, read for _check_whole_pictures.
_PICTURE_GEOMETRY = """() => {
  const rect = el => { const b = el.getBoundingClientRect(); return {left: b.left, right: b.right, top: b.top, bottom: b.bottom, width: b.width, height: b.height}; };
  const panel = document.querySelector('#library-continue');
  const media = panel.querySelector('.library-continue-media');
  const img = media.querySelector('img');
  const cardMedia = document.querySelector('#archive-grid .card-media');
  const cardImg = cardMedia.querySelector('img');
  return {
    panelBg: getComputedStyle(panel).backgroundColor,
    body: rect(panel.querySelector('.library-continue-body')),
    media: rect(media), mediaBg: getComputedStyle(media).backgroundColor,
    img: rect(img), nat: img.naturalWidth / img.naturalHeight, fit: getComputedStyle(img).objectFit,
    cardMedia: rect(cardMedia),
    card: rect(cardImg), cardNat: cardImg.naturalWidth / cardImg.naturalHeight,
    cardFit: getComputedStyle(cardImg).objectFit,
    overflowX: document.documentElement.scrollWidth > innerWidth + 1,
  };
}"""


def _check_whole_pictures(page, natural_width, wide):
    """The Continue band's picture and the card's are whole and stand on
    their panel's own surface: no frame stretched round them with dark bars
    above and below (1.0.1 owner report), no crop."""
    from clipped_text import format_rows, scan

    page.wait_for_function("""(natural) => {
      const a = document.querySelector('#library-continue .library-continue-media img');
      const b = document.querySelector('#archive-grid .card-media img');
      return a && a.complete && a.naturalWidth === natural && a.dataset.pictureSized === 'true'
        && b && b.complete && b.naturalWidth > 0 && b.dataset.pictureSized === 'true';
    }""", arg=natural_width)
    geom = page.evaluate(_PICTURE_GEOMETRY)
    assert not geom['overflowX'], geom
    assert geom['fit'] in {'contain', 'cover'}, geom
    # The picture is drawn at its own shape (never cropped) and its frame is
    # that shape too, so no band stands above, below or beside it.
    img, media = geom['img'], geom['media']
    assert abs(img['width'] / img['height'] - geom['nat']) < 0.03, geom
    assert abs(media['width'] / media['height'] - geom['nat']) < 0.03, geom
    for side in ('left', 'top'):
        assert abs(img[side] - media[side]) <= 1, (side, geom)
    for side in ('right', 'bottom'):
        assert abs(img[side] - media[side]) <= 1, (side, geom)
    # The Continue image stands on the panel surface.
    assert geom['mediaBg'] == 'rgba(0, 0, 0, 0)', geom
    card = geom['card']
    if geom['cardFit'] == 'cover':
        # A prepared picture has the card's shape and fills it without cropping.
        frame = geom['cardMedia']
        assert abs(frame['width'] / frame['height'] - geom['cardNat']) < 0.03, geom
        for side in ('left', 'top', 'right', 'bottom'):
            assert abs(frame[side] - card[side]) <= 1, geom
    else:
        assert geom['cardFit'] == 'contain', geom
        assert abs(card['width'] / card['height'] - geom['cardNat']) < 0.03, geom
    assert card['top'] >= geom['cardMedia']['top'] - 1, geom
    assert card['bottom'] <= geom['cardMedia']['bottom'] + 1, geom
    if wide:
        # Beside the dossier, level with its first line, however tall it is.
        assert media['left'] >= geom['body']['right'] - 1, geom
        assert abs(media['top'] - geom['body']['top']) <= 1, geom
    else:
        # Stacked cleanly without overlap on narrow widths (picture above details).
        assert media['bottom'] <= geom['body']['top'] + 1, geom
    rows = scan(page)
    assert rows == [], (page.viewport_size, format_rows(rows))


def test_disc_world_shows_whole_picture_and_full_height_continue_panel(atlas_page):
    """Disc worlds show a 2:1 card in Continue and the Library, and their
    original square picture in the Map gallery; beside the dossier on a wide screen
    and above it on a narrow one, on the panel's own surface, with nothing
    clipped."""
    import io
    from PIL import Image

    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    buf = io.BytesIO()
    Image.new("RGB", (600, 600), (42, 92, 132)).save(buf, "PNG")
    disc_png = buf.getvalue()
    # The Library uses a 2:1 card with the whole disc centered in it.
    # The gallery still shows the original square sheet.
    card = Image.new("RGB", (1200, 600), (32, 50, 64))
    card.paste(Image.open(io.BytesIO(disc_png)), (300, 0))
    card_bytes = io.BytesIO()
    card.save(card_bytes, "PNG")

    disc_world = {
        "id": "world_tesla_disc",
        "card": {"v": "disc", "ready": True},
        "name": "Tesla",
        "seed": 42,
        "ready": True,
        "project_status": "completed",
        "updated_at": 1800000000,
        "created_at": 1799990000,
        "stats": {},
        "region_world": {
            "shape": "disc",
            "built": True,
            "disc": {"diameter_km": 2000},
            "picture": "/api/worlds/world_tesla_disc/region-world/picture",
            "picture_rim_share": 0.9434,
            "facts": {"shape": "disc", "diameter_km": 2000},
        },
    }

    page.route("**/api/worlds", lambda route: route.fulfill(json={"worlds": [disc_world]}))
    page.route(
        "**/api/worlds/world_tesla_disc/card-picture*",
        lambda route: route.fulfill(body=card_bytes.getvalue(), content_type="image/png"),
    )
    page.route(
        "**/api/worlds/world_tesla_disc/region-world/picture*",
        lambda route: route.fulfill(body=disc_png, content_type="image/png"),
    )
    page.route(
        "**/api/gallery",
        lambda route: route.fulfill(json={
            "schema_version": 1,
            "counts": {"sheets": 1, "worlds": 1},
            "items": [{
                "world_id": "world_tesla_disc",
                "world_name": "Tesla",
                "world_shape": "disc",
                "seed": 42,
                "revision": "r0001",
                "kind": "world",
                "title": "Tesla Relief",
                "variant": "named",
                "file": "00-world.png",
                "drawn_at": 1800000000,
                "url": "/api/worlds/world_tesla_disc/region-world/picture",
                "preview_url": "/api/worlds/world_tesla_disc/region-world/picture",
            }],
        }),
    )

    atlas_page.set_theme("dark")
    atlas_page.reload()
    expect(page.locator("#library-continue-name")).to_have_text("Tesla")

    # Desktop, a laptop window whose dossier is taller than the band, and narrow.
    page.set_viewport_size({"width": 1440, "height": 1000})
    _check_whole_pictures(page, 1200, wide=True)
    page.set_viewport_size({"width": 1000, "height": 630})
    _check_whole_pictures(page, 1200, wide=True)
    page.set_viewport_size({"width": 390, "height": 844})
    _check_whole_pictures(page, 1200, wide=False)

    # Also verify Map gallery shelf shows the whole 1:1 disc (contain, centred).
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.locator("#btn-open-gallery").click()
    page.wait_for_function("""() => {
      const img = document.querySelector('#gallery-grid .gallery-card img');
      return img && img.complete && img.naturalWidth === 600 && img.dataset.pictureSized === 'true';
    }""")
    gal = page.evaluate("""() => {
      const card = document.querySelector('#gallery-grid .gallery-card');
      const img = card.querySelector('img');
      const r = img.getBoundingClientRect();
      return {
        shape: card.dataset.worldShape,
        fit: getComputedStyle(img).objectFit,
        aspect: r.width / r.height,
        nat: img.naturalWidth / img.naturalHeight,
      };
    }""")
    assert gal["shape"] == "disc" and gal["fit"] == "contain", gal
    assert abs(gal["aspect"] - gal["nat"]) < 0.03, gal


def test_globe_world_picture_stands_whole_on_the_panel_at_every_width(atlas_page):
    """A globe world's 2:1 picture in the Continue band is its own shape at
    every width, level with the dossier and on the panel's surface (in 1.0.1
    it stood in a taller frame with dark bars above and below), and the Map
    gallery shows a framed sheet whole rather than cropped to its card."""
    import io
    from PIL import Image

    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True

    def png(width, height):
        buf = io.BytesIO()
        Image.new("RGB", (width, height), (42, 92, 132)).save(buf, "PNG")
        return buf.getvalue()

    picture, sheet = png(800, 400), png(720, 400)
    for pattern in ("**/api/worlds/*/card-picture*", "**/api/worlds/*/cover*"):
        page.route(pattern, lambda route: route.fulfill(body=picture, content_type="image/png"))
    page.route("**/gallery-sheet.png*", lambda route: route.fulfill(body=sheet, content_type="image/png"))
    page.route("**/api/gallery", lambda route: route.fulfill(json={
        "schema_version": 1,
        "counts": {"sheets": 1, "worlds": 1},
        "items": [{
            "world_id": FIXTURE_ID, "world_name": "Meridian", "world_shape": "globe",
            "seed": 42, "revision": "r0001", "kind": "world", "title": "Meridian plate",
            "variant": "named", "file": "00-world.png", "drawn_at": 1800000000,
            "url": "/gallery-sheet.png", "preview_url": "/gallery-sheet.png",
        }],
    }))
    atlas_page.set_theme("dark")
    atlas_page.reload()
    page.locator("#library-continue .library-continue-media img").wait_for(state="attached")

    for width, height, wide in ((1000, 630, True), (1280, 720, True), (2560, 1440, True),
                                (390, 844, False)):
        page.set_viewport_size({"width": width, "height": height})
        _check_whole_pictures(page, 800, wide=wide)

    page.set_viewport_size({"width": 1440, "height": 900})
    page.locator("#btn-open-gallery").click()
    page.wait_for_function("""() => {
      const img = document.querySelector('#gallery-grid .gallery-card img');
      return img && img.complete && img.naturalWidth === 720 && img.dataset.pictureSized === 'true';
    }""")
    gal = page.evaluate("""() => {
      const open = document.querySelector('#gallery-grid .gallery-card-open');
      const img = open.querySelector('img');
      const a = open.getBoundingClientRect(), b = img.getBoundingClientRect();
      return {fit: getComputedStyle(img).objectFit, aspect: b.width / b.height,
              nat: img.naturalWidth / img.naturalHeight, bg: getComputedStyle(open).backgroundColor,
              inside: b.left >= a.left - 1 && b.right <= a.right + 1
                && b.top >= a.top - 1 && b.bottom <= a.bottom + 1};
    }""")
    assert gal["fit"] == "contain" and gal["inside"], gal
    assert abs(gal["aspect"] - gal["nat"]) < 0.03, gal
    assert gal["bg"] == "rgba(0, 0, 0, 0)", gal


def test_library_and_chronicle_headings_fit_at_largest_text(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance:{textScale:1.25}})")

    def fits(selector):
        heading = page.locator(selector)
        heading.wait_for(state="visible")
        heading.scroll_into_view_if_needed()
        page.evaluate("document.fonts.ready")
        assert heading.evaluate("""el => {
          const range = document.createRange();
          range.selectNodeContents(el);
          const box = el.getBoundingClientRect();
          return [...range.getClientRects()].every(r => r.top >= box.top - 1 && r.bottom <= box.bottom + 1);
        }"""), selector

    fits("#library-continue-name")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    atlas_page.open_tab("chronicle")
    fits("#chronicle-heading")


def test_world_shapes_menu_holds_every_shape_start(atlas_page):
    """The World shapes card opens a menu of the four shapes, each named with
    its line; the keyboard reaches and leaves it, a press elsewhere puts it
    away, and the flat world follows the depth."""
    page = atlas_page.page
    card = page.locator('#home-start-shapes')
    menu = page.locator('#home-shapes-menu')
    expect(card).to_have_attribute('aria-haspopup', 'menu')
    expect(card).to_have_attribute('aria-expanded', 'false')
    expect(menu).to_be_hidden()
    card.focus()
    page.keyboard.press('Enter')
    expect(menu).to_be_visible()
    expect(card).to_have_attribute('aria-expanded', 'true')
    rows = menu.locator('[role="menuitem"]')
    expect(rows.first).to_be_focused()
    page.keyboard.press('ArrowDown')
    expect(rows.nth(1)).to_be_focused()
    page.keyboard.press('ArrowUp')
    page.keyboard.press('ArrowUp')
    expect(rows.last).to_be_focused()
    # Each row shows its icon, name and line whole, on top of the page and
    # inside the window, and keeps the attribute that opens its start.
    assert menu.evaluate("""menu => [...menu.querySelectorAll('[role="menuitem"]')].every(row => {
      const box = row.getBoundingClientRect();
      const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      const words = [...row.querySelectorAll('strong, strong + span')];
      return row.contains(hit) && box.left >= 0 && box.right <= innerWidth
        && row.querySelector('.icon').getBoundingClientRect().width > 0
        && words.length === 2 && words.every(el => el.textContent.trim()
          && el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1);
    })""")
    for selector in ('[data-create-choice="disc"][data-open-tab="explorer"]', '[data-open-ringworld]',
                     '[data-open-torus]', '[data-open-flat-world][data-depth="advanced"]'):
        expect(menu.locator(selector)).to_have_count(1)
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(card).to_be_focused()
    expect(card).to_have_attribute('aria-expanded', 'false')
    page.keyboard.press(' ')
    expect(menu).to_be_visible()
    page.locator('#archive-grid').click(position={'x': 2, 'y': 2})
    expect(menu).to_be_hidden()
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    card.click()
    expect(rows.filter(visible=True)).to_have_count(3)
    expect(menu.locator('[data-open-flat-world]')).to_be_hidden()
    page.keyboard.press('ArrowUp')
    expect(menu.locator('[data-open-torus]')).to_be_focused()
    # A chosen row opens its start, as its own card did.
    page.keyboard.press('Enter')
    expect(menu).to_be_hidden()
    expect(page.locator('#torus-dialog')).to_be_visible()
