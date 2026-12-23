"""Small shared browser operations; assertions stay in the owning journeys."""
import json
import shutil
from pathlib import Path
import time
from urllib.parse import parse_qs, urlsplit


def open_map_classes(legend):
    key = legend.locator('#btn-map-legend[aria-expanded="false"]')
    if key.is_visible():
        key.click()
    show = legend.get_by_role("button", name="Show classes", exact=True)
    if show.is_visible():
        show.click()


def open_world_shape(page, shape):
    """Open a world shape from Create's World shapes menu (disc, ringworld,
    torus or flat), the one segment every world that is not a globe shares."""
    menu = page.locator('#create-shapes-menu')
    if not menu.is_visible():
        segment = page.locator('.create-route-segment[data-create-segment="shapes"]:visible')
        # A workshop opened from the Library closes back to the Library
        # (Back stays inside the workshop's origin), so go to Create first.
        if not segment.count():
            page.locator('.workspace-btn[data-workspace="create"]').click()
        # Before a start is chosen Create asks for one (af7b564d1): its
        # cards hold the same shapes, and its segment strip waits hidden.
        card = page.locator(
            '#create-start [data-route-choice="disc"]:visible' if shape == 'disc'
            else f'#create-start [data-route-door="{shape}"]:visible')
        card.or_(segment).first.wait_for(state="visible")
        if not segment.count():
            card.click()
            return
        segment.click()
    menu.locator(f'[data-create-shape="{shape}"]').click()


# The Library's World shapes rows, by the attribute each one opens its start with.
LIBRARY_SHAPES = {
    'disc': '[data-create-choice="disc"]',
    'ringworld': '[data-open-ringworld]',
    'planet_ring': '[data-open-planet-ring]',
    'torus': '[data-open-torus]',
    'flat': '[data-open-flat-world]',
}


def open_library_shape(page, shape):
    """Open a world shape (disc, ringworld, torus or flat) from the Library's
    World shapes card, the one start card the worlds that are not a globe share."""
    menu = page.locator('#home-shapes-menu')
    if not menu.is_visible():
        if not page.locator('#home-start-shapes').is_visible():
            page.locator('#library-new-world').click()
        page.locator('#home-start-shapes').click()
    menu.locator(LIBRARY_SHAPES[shape]).click()


def ring_step(dialog, step):
    """Open one step of a stepped workshop from its step bar: the ringworld's
    (ringworld-create.js: size, light, terrain, candidates, build), the
    doughnut's (shape, sun, ...) or the flat world's (sheet, light, ...),
    the last two walked by planar-steps.js."""
    dialog.locator(f'.ring-steps-bar [data-ring-step="{step}"] button').click()
    dialog.locator(f'.ring-steps-bar [data-ring-step="{step}"][data-step-state="current"]').wait_for()


def show_flat_world_card(page):
    """Bring back a just-opened ringworld's, flat world's or doughnut's card.

    On a phone (the compact layout) the card starts put away so it does not
    cover the map (flat-world-map.js COMPACT_QUERY); Map appearance → the
    shape's own switch brings it back, as an author does."""
    page.wait_for_function("() => document.body.classList.contains('flat-world-open')")
    # app-library sets flat-world-open before switching to the map. A card
    # in the inactive workspace is invisible even when already switched on.
    page.locator('#tab-studio.active').wait_for(state='visible')
    # A ring system opens on its 3D System view (44ad68f5a), which parks the
    # map dock (b4802df36): leave it for the active ring's own map first.
    system_toggle = page.locator('#btn-ring-system-view')
    if system_toggle.count() and system_toggle.get_attribute('aria-pressed') == 'true':
        system_toggle.click()
        page.locator('#ring-system-view').wait_for(state='hidden')
    card = page.locator('#flat-world-card')
    if card.is_visible():
        return
    menu = page.locator('#map-view-menu')
    if menu.get_attribute('open') is None:
        menu.locator(':scope > summary').click()
    page.locator('#btn-toggle-flat-world').click()
    card.wait_for(state='visible')
    if menu.get_attribute('open') is not None:
        menu.locator(':scope > summary').click()


def open_species_details(legend):
    show = legend.get_by_role("button", name="Show what it needs and the plain colours", exact=True)
    if show.is_visible():
        show.click()


def wait_for_tiled_choice(page, view, key, value, old_group=None):
    """Wait for the selected filter and its decoded map, even on a cache hit."""
    page.wait_for_function("""([oldGroup, view, key, value]) => {
      const group = document.querySelector('.map-sharp-layer .map-sharp-group');
      const legend = document.querySelector('#map-layer-legend');
      const selected = key === 'variant'
        ? legend?.querySelector('[data-map-variant]:checked')?.dataset.mapVariant
        : legend?.querySelector(`[data-map-parameter="${key}"]`)?.value;
      return group && group !== oldGroup && group.querySelector('[data-map-tile-picture]')
        && state.activeLayer === view && state.mapViewportDrawing?.view === view
        && selected === value && !state.mapDetailPending && !state.mapDetailDebounceTimer;
    }""", arg=[old_group, view, key, value])


def select_tiled_choice(page, view, key, value, choose):
    """Choose a fresh map setting and witness its successful raster and decoded tiles."""
    def chosen_raster(response):
        url = urlsplit(response.url)
        if not response.ok or response.request.method != 'GET' or not url.path.endswith('/map-tile'):
            return False
        query = parse_qs(url.query)
        return query.get('view') == [view] and query.get(key) == [value] and 'kind' not in query

    old_group = page.evaluate_handle("document.querySelector('.map-sharp-group')")
    try:
        with page.expect_response(chosen_raster):
            choose()
        wait_for_tiled_choice(page, view, key, value, old_group)
    finally:
        old_group.dispose()


def select_tiled_variant(page, view, variant):
    select_tiled_choice(page, view, 'variant', variant,
                        lambda: page.locator(f'#map-layer-legend [data-map-variant="{variant}"]').check())


def manuscript_command(page, body, *, world_id='world_professionalization'):
    return page.evaluate('''async ({url, body}) => {
      const response = await fetch(url, {method:'PATCH',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
      const value = await response.json();
      if (!response.ok) throw new Error(value.error);
      return value;
    }''', {'url': f'/api/worlds/{world_id}/manuscript', 'body': body})


def wait_until(condition, what, *, timeout, ignore=(), interval=0.05):
    """Check ``condition`` until it gives something truthy, and return that.

    The one place a journey waits on state the page cannot announce -- a
    saved file, the job registry, a server's status. It waits on the state,
    never for a fixed time (tests/test_source_and_documentation_hygiene.py
    allows no other sleep in tests/e2e). ``ignore`` names the errors that
    mean "not yet", such as a file a publisher is still writing; ``what``
    may be a callable, read only when the wait fails, to say what it saw.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            value = condition()
        except ignore:
            value = None
        if value:
            return value
        if time.monotonic() >= deadline:
            said = what() if callable(what) else what
            raise AssertionError(f'{said} did not happen in {timeout} s')
        time.sleep(interval)


def wait_for_answer(page, script, arg=None, *, timeout=30, what='the page to answer yes'):
    """Ask an async page function until it answers something truthy.

    ``page.wait_for_function`` takes the promise itself for a yes and goes on
    at once, so a question that must wait for a fetch or a frame is asked
    here (tests/test_source_and_documentation_hygiene.py keeps it so).
    """
    return wait_until(lambda: page.evaluate(script, arg), what, timeout=timeout, interval=0.1)


def wait_for_saved(predicate, what, timeout=300):
    # A publisher may not have completed its atomic write yet.
    wait_until(predicate, what, timeout=timeout,
               ignore=(OSError, ValueError, KeyError), interval=0.5)


def whole_search(atlas_page, answer, endpoint='/api/search'):
    """Read the whole result, rather than one incremental poll's changes."""
    page = atlas_page.page
    token = page.locator('meta[name="atlas-session-token"]').get_attribute('content')
    response = page.request.post(atlas_page.server.url.rstrip('/') + endpoint,
        headers={'X-Atlas-Session': token}, data={'job_id': answer['job_id']})
    assert response.ok, response.text()
    return response.json()


def open_manuscript_panel(page, tab):
    side = page.locator('#manuscript-side')
    if side.evaluate("el => el.classList.contains('hidden')"):
        page.locator('#write-panel-toggle').click()
        side.wait_for(state='visible')
    page.locator(f'#manuscript-side-tabs [data-side-tab="{tab}"]').click()
    return page


def open_more_menu(page):
    """Reach a writing tool: the rarer marks live in the strip's Format menu."""
    if page.locator("#write-more").count():
        page.evaluate("document.getElementById('write-more').open = true")
    return page


def open_chapter_menu(page):
    """Reach a chapter action: they live in the strip's Chapter menu."""
    menu = page.locator("#write-chapter-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-chapter-menu').open = true")
    return page


def open_book_menu(page):
    """Reach a book-level control: they live in the strip's Book tools menu."""
    menu = page.locator("#write-book-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-book-menu').open = true")
    return page


def open_manage_books(page):
    """Reach New book, Import book, Import Scrivener, Rename or Trash book.

    With a book open they live in the column's Book group, behind Manage;
    with no book they already stand open, and opening it again is harmless.
    """
    menu = page.locator("#write-rail-book-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-rail-book-menu').open = true")
    return page


def _submit_text(page, label: str, value: str) -> None:
    modal = page.locator("#text-input-modal")
    modal.wait_for(state="visible")
    field = modal.locator("#text-input-value")
    field.fill(value)
    modal.get_by_role("button", name=label, exact=True).click()
    modal.wait_for(state="hidden")


def _remove_manuscript_fixture(atlas_page, book: str, import_name: str = "") -> None:
    """Keep the shared disposable world identical across viewport runs."""
    novels = atlas_page.server.world_dir / "codex" / "novels"
    shutil.rmtree(novels / book, ignore_errors=True)
    trash = novels / ".trash"
    if trash.is_dir():
        for item in trash.iterdir():
            meta_path = item / "trash.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if meta.get("book") == book:
                shutil.rmtree(item, ignore_errors=True)
    if not import_name:
        return
    stem = Path(import_name).stem
    for path in (
        atlas_page.server.world_dir / "codex" / "Author imports" / f"{stem}.md",
        atlas_page.server.world_dir / "writing_imports" / "originals" / import_name,
    ):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    manifest_path = atlas_page.server.world_dir / "writing_imports" / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    manifest["imports"] = [row for row in manifest.get("imports", [])
                           if row.get("original_name") != import_name]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def decline_campaign_clock(page):
    """Saving a journey to a campaign offers to move the campaign's clock on
    by the journey's days (b204b70d2); a journey about the saved track says
    not now, so the clock and the track stay as the journey left them."""
    from playwright.sync_api import expect
    modal = page.locator('#text-input-modal')
    expect(page.locator('#text-input-title')).to_contain_text('Move the clock on')
    modal.locator('.btn[data-cancel-text-input]').click()
    expect(modal).to_be_hidden()


def sculpt_map_geometry(page):
    """Measure the Sculpt workbench and a usable point on its map."""
    return page.evaluate("""() => {
      const panel = document.getElementById('editor-toolbar').getBoundingClientRect();
      const stage = document.getElementById('map-viewport').getBoundingClientRect();
      const container = document.getElementById('map-container');
      const canvas = container.getBoundingClientRect();
      const map = document.getElementById('active-map-img').getBoundingClientRect();
      const box = rect => [rect.left, rect.top, rect.width, rect.height];
      const left = Math.max(panel.right, stage.left, map.left);
      const right = Math.min(stage.right, map.right);
      const top = Math.max(stage.top, map.top);
      const bottom = Math.min(stage.bottom, map.bottom);
      const hit = right > left && bottom > top
        && document.elementFromPoint((left + right) / 2, (top + bottom) / 2);
      return {
        panel: [panel.left, panel.width],
        canvas: box(canvas), map: box(map),
        stage: [stage.left, stage.right], canvasEdges: [canvas.left, canvas.right],
        panelOverMap: panel.right > canvas.left && panel.left < canvas.right,
        usableMap: Boolean(hit && hit.closest('#map-container') === container),
      };
    }""")


def search_entry(page):
    """The visible way into search: the section bar's ask bar on wider
    screens, the rail's Search button where the ask bar is hidden (≤820px)."""
    ask = page.locator('#ask-bar')
    if ask.count() and ask.is_visible():
        return ask
    return page.locator('#rail-search')


def map_layer_search(page):
    """The Map layers window's search field. It waits behind the search
    button in the window's header (owner, 20 Dec), which opens it."""
    field = page.locator('#map-layer-search')
    if not field.is_visible():
        page.locator('#btn-map-search').click()
        field.wait_for(state='visible')
    return field
