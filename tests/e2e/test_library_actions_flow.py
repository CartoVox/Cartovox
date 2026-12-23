"""Library actions wrap only when needed in both library arrangements."""
import pytest
from playwright.sync_api import expect

from test_standalone_scene_flow import navigating, studio_frame

pytestmark = pytest.mark.e2e


def check_row(atlas_page):
    page = atlas_page.page
    row = page.locator('#library-actions')
    buttons = row.locator(':scope > .btn')
    # The studios have one way in, the Studios menu (owner, 20 Dec: the bar
    # had them twice), and every action wears the bar's one face: no accent.
    labels = ['Studios ▾', 'Saved work ▾']
    if page.locator('#library-continue').is_visible():
        labels.append('Import project backup')
    expect(buttons).to_have_count(len(labels))
    assert [text.strip() for text in buttons.all_text_contents()] == labels
    geometry = row.evaluate("""el => ({
      width: el.clientWidth, scrollWidth: el.scrollWidth,
      gap: parseFloat(getComputedStyle(el).columnGap),
      padding: parseFloat(getComputedStyle(el).paddingInlineStart) + parseFloat(getComputedStyle(el).paddingInlineEnd),
      buttons: [...el.querySelectorAll(':scope > .btn')].map(button => {
        const box = button.getBoundingClientRect();
        const icon = button.querySelector('svg');
        return {top: box.top, width: box.width, height: box.height, icon: !!icon && icon.getBBox().width > 0};
      }),
      pageWidth: document.documentElement.scrollWidth,
      viewport: innerWidth,
    })""")
    boxes = geometry['buttons']
    # Actions wrap when they would otherwise be clipped (6100f848c).
    # The navigation rail can leave too little room even at desktop minimum.
    needed = sum(box['width'] for box in boxes) + geometry['gap'] * (len(boxes) - 1)
    rows = {round(box['top']) for box in boxes}
    if needed + geometry['padding'] <= geometry['width']:
        assert len(rows) == 1
    else:
        assert len(rows) == 2
    assert geometry['scrollWidth'] <= geometry['width'] + 1
    assert max(box['height'] for box in boxes) - min(box['height'] for box in boxes) < 1
    assert all(box['icon'] for box in boxes)
    colours = buttons.evaluate_all('els => els.map(el => getComputedStyle(el).color)')
    assert len(set(colours)) == 1, colours
    assert geometry['pageWidth'] <= geometry['viewport']

    # Keyboard focus scrolls the same row to reveal each full action.
    buttons.first.focus()
    for index in range(len(labels)):
        if index:
            page.keyboard.press('Tab')
        expect(buttons.nth(index)).to_be_focused()
        assert buttons.nth(index).evaluate("""button => {
          const box = button.getBoundingClientRect();
          const row = button.parentElement.getBoundingClientRect();
          return box.left >= row.left - 1 && box.right <= row.right + 1;
        }""")


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_library_actions_have_icons_and_one_row_in_saved_and_empty_libraries(atlas_page, tmp_path, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    expect(page.locator('#library-continue-more > #library-actions')).to_be_visible()
    check_row(atlas_page)
    page.locator('#library-actions').evaluate('el => el.scrollLeft = 0')
    page.screenshot(path=str(tmp_path / 'saved-library-actions.png'), full_page=True)
    window_count = len(page.context.pages)
    page.locator('#library-show-studios').click()
    expect(page.locator('#library-show-studios')).to_have_attribute('aria-expanded', 'true')
    for href in ('/scene-studio.html', '/city-builder.html'):
        expect(page.locator(f'#library-studios [data-studio-href="{href}"]')).to_be_visible()
    assert page.locator('#library-open-tabletop use').get_attribute('href') == '#i-dice'
    page.locator('#library-open-tabletop').click()
    gm = studio_frame(atlas_page, 'tabletop')
    expect(gm.locator('#tabletop-empty')).to_be_visible()
    assert len(page.context.pages) == window_count
    # Returning Home re-reads the shelf, then update jobs, then the trash, one
    # after another. Let that finish: reloading mid-read aborts the fetch and
    # the Library rightly reports it ("Failed to load archive").
    with page.expect_response('**/api/trash'):
        page.locator('.workspace-btn[data-workspace="home"]').click()
    expect(page.locator('#tab-archive.active')).to_be_visible()

    # An empty Library puts the same controls under its heading; no user data
    # is deleted to exercise that arrangement.
    page.route('**/api/worlds', lambda route: route.fulfill(json={'worlds': []}))
    with navigating(atlas_page):
        page.reload(wait_until='domcontentloaded')
    expect(page.locator('#tab-archive[data-library-state="ready"] .page-head > #library-actions')).to_be_visible()
    check_row(atlas_page)
    page.locator('#library-actions').evaluate('el => el.scrollLeft = 0')
    # The row's own check scrolled down to it; the welcome is above it.
    page.locator('#library-welcome-actions').scroll_into_view_if_needed()
    welcome = page.locator('#library-welcome-actions')
    expect(welcome.locator('#library-new-world')).to_be_in_viewport()
    expect(page.get_by_text('Restore a CartoVox project backup', exact=False)).to_be_visible()
    with page.expect_file_chooser():
        welcome.locator('#btn-import-project').click()
    page.screenshot(path=str(tmp_path / 'empty-library-actions.png'), full_page=True)
    page.locator('#library-show-studios').click()
    page.locator('#library-open-tabletop').click()
    gm = studio_frame(atlas_page, 'tabletop')
    expect(gm.locator('#tabletop-empty')).to_be_visible()
    assert len(page.context.pages) == window_count


def test_a_cards_actions_stay_inside_the_card_however_narrow(atlas_page):
    """Open, Update, Rename, Folder and Delete did not fit one row of a narrow
    card (Delta V13), and Delete hung past the card's clipped edge. The row
    wraps instead, so every action stays whole inside its card."""
    page = atlas_page.page
    page.locator('[data-library-layout=list]').click()
    expect(page.locator('.world-card .card-actions').first).to_be_visible()
    outside = page.evaluate("""() => {
      const bad = [];
      for (const card of document.querySelectorAll('.world-card')) {
        // A narrow column, text a size up, and an Update button.
        card.style.width = card.style.maxWidth = '620px';
        card.style.fontSize = '19px';
        const row = card.querySelector('.card-actions');
        if (!row.querySelector('[data-ui-action="update-world-version"]')) {
          const extra = document.createElement('button');
          extra.className = 'btn btn-ghost';
          extra.textContent = 'Update';
          row.insertBefore(extra, row.children[1] || null);
        }
        const box = card.getBoundingClientRect();
        for (const button of row.children) {
          const own = button.getBoundingClientRect();
          if (own.left < box.left - 1 || own.right > box.right + 1
              || button.scrollWidth > button.clientWidth + 1) {
            bad.push(button.textContent.trim() || button.dataset.uiAction);
          }
        }
      }
      return bad;
    }""")
    assert outside == []


def test_the_continue_band_reads_whole_in_a_narrow_library_column(atlas_page):
    """With a world open beside the Library, its column narrowed and the
    Continue band squeezed the name and its record into a sliver beside a
    full-size map, so the record's words ran down the page a letter at a
    time (owner report, Delta V14). The band now lays itself out by its own
    width: the map goes under the words, then the record under the name."""
    page = atlas_page.page
    hero = page.locator('#library-continue')
    expect(hero).to_be_visible()
    for width in (1400, 1100, 900, 700, 520):
        sizes = hero.evaluate("""(el, width) => {
          el.style.width = width + 'px';
          const box = s => el.querySelector(s)?.getBoundingClientRect();
          const lead = box('.library-continue-lead');
          const details = box('.library-continue-details');
          const squeezed = [...el.querySelectorAll('h2, h3, dt, dd, .eyebrow')]
            .filter(node => {
              if (node.scrollWidth > node.clientWidth + 1) return true;
              if (node.clientWidth >= 40 || node.textContent.trim().length <= 3) return false;
              // Short labels such as "Seed" fit in a narrow column on one line.
              const text = document.createRange();
              text.selectNodeContents(node);
              return new Set([...text.getClientRects()].map(rect => rect.top)).size > 1;
            })
            .map(node => node.textContent.trim().slice(0, 24));
          return {lead: lead.width, details: details ? details.width : null, squeezed};
        }""", width)
        assert sizes['lead'] >= 160, (width, sizes)
        assert sizes['details'] is None or sizes['details'] >= 160, (width, sizes)
        assert sizes['squeezed'] == [], (width, sizes)


@pytest.mark.viewports('minimum', 'desktop', reason='Studio menus must fit on short and tall desktops')
def test_studios_and_saved_work_identify_their_contents(atlas_page):
    import re
    from conftest import FIXTURE_ID, FIXTURE_NAME
    from world import scene_projects, tabletop

    page = atlas_page.page
    scene = scene_projects.create('Winter Hall', link={'world_id': FIXTURE_ID, 'world_name': FIXTURE_NAME})
    initial = tabletop.read(scene['id'])
    tabletop.save(scene['id'], {key: initial[key] for key in ('revision', 'document', 'map_revision', 'floor')}
                  | dict(action='token', token=dict(name='Guardian')))
    scene_projects.create('Hillside')
    page.locator('[popovertarget=library-saved]').click()
    saved = page.locator('#library-saved')
    for group in ('gallery', 'drawings', 'series', 'collection'):
        expect(saved.locator(f'#library-{group}-count')).to_have_text(re.compile(r'\s*\(\d+\)'))
    expect(saved).to_contain_text('A series connects worlds with routes.')
    page.keyboard.press('Escape')
    trigger = page.locator('[popovertarget=library-studios]')
    trigger.click()
    menu = page.locator('#library-studios')
    expect(menu.locator('[data-recent=scene]')).to_contain_text('Hillside')
    expect(menu.locator('[data-recent=scene]')).to_contain_text('Standalone')
    expect(menu.locator('[data-recent=table]')).to_contain_text(f'Linked to {FIXTURE_NAME}')
    expect(menu.locator('[data-recent=city]')).to_have_text('No recent work')
    menu.locator('[data-recent=table] button').first.click()
    table = studio_frame(atlas_page, 'tabletop')
    expect(table.locator('#tabletop-scene')).to_have_value(scene['id'])
    home = page.locator('.workspace-btn[data-workspace=home]')
    starts = [('scenes', '#scene-name'), ('settlement', '#city-name'), ('tabletop', '#tabletop-scene')]
    for index, (kind, selector) in enumerate(starts):
        with page.expect_response('**/api/trash'):
            home.click()
        trigger.click()
        menu.locator('[data-studio-href$="start=new"]').nth(index).click()
        frame = studio_frame(atlas_page, kind)
        frame.wait_for_url('**?start=new', wait_until='domcontentloaded')
        expect(frame.locator(selector)).to_be_attached()
        if kind == 'tabletop':
            expect(frame.locator(selector)).to_have_value('')


@pytest.mark.viewports('desktop', reason='Sweeps the window widths itself')
def test_the_shelf_holds_small_cards_three_to_five_across(atlas_page):
    """The map-filled cards were "way big" (owner, 20 Dec): three across at
    every width, each a third of the shelf. The shelf now holds three cards
    at the 960 px minimum, four at laptop widths and five on wide windows,
    every card the same 3:2 plate, its name and save time on the shade and
    no title larger than a card title."""
    page = atlas_page.page
    expect(page.locator('#archive-grid .world-card').first).to_be_visible()
    for (width, height), columns in (((960, 640), 3), ((1280, 800), 4), ((1440, 900), 4), ((1920, 1080), 5)):
        page.set_viewport_size({'width': width, 'height': height})
        page.wait_for_function('n => getComputedStyle(document.getElementById("archive-grid"))'
                               '.gridTemplateColumns.split(" ").length === n', arg=columns)
        cards = page.evaluate("""() => [...document.querySelectorAll('#archive-grid .world-card:not(.world-card-pending)')]
          .map(card => {
            const box = card.getBoundingClientRect();
            const title = card.querySelector('.card-title');
            const time = card.querySelector('.card-activity');
            return {ratio: box.width / box.height, size: parseFloat(getComputedStyle(title).fontSize),
                    cut: title.scrollWidth > title.clientWidth + 1 || time.scrollWidth > time.clientWidth + 1,
                    inside: time.getBoundingClientRect().bottom <= box.bottom + 1};
          })""")
        assert cards, width
        for card in cards:
            assert abs(card['ratio'] - 1.5) < 0.12, (width, card)
            assert card['size'] <= 18 and not card['cut'] and card['inside'], (width, card)
        band = page.locator('#library-continue')
        if band.is_visible():
            assert band.bounding_box()['height'] <= height * 0.4, width


def test_every_item_in_a_cards_more_menu_has_an_icon(atlas_page):
    page = atlas_page.page
    card = page.locator('#archive-grid .world-card').first
    card.locator('[data-card-more]').click()
    items = card.locator('.card-more-menu [role="menuitem"]')
    expect(items.first).to_be_visible()
    lefts = items.evaluate_all("""els => els.map(el => {
      const icon = el.querySelector(':scope > svg.icon');
      return icon ? Math.round(icon.getBoundingClientRect().left) : null;
    })""")
    assert None not in lefts and len(set(lefts)) == 1, lefts
