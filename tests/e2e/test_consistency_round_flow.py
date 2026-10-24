"""Controls that stay put, a quiet Focus, a legible Campaign overview and an
Insights report that leads with the next action (hands-on review U05, U08,
U12, U13, U14, 24 October 2026)."""
import shutil

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import manuscript_command, open_manuscript_panel
from test_manuscript_split_flow import _book
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def _left(page, selector):
    return page.locator(selector).bounding_box()['x']


def test_show_hide_toggles_and_undo_keep_their_place(atlas_page):
    from world import scene_projects
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    scene = scene_projects.create('Keeper room', 'square')
    page = atlas_page.page
    wide = atlas_page.viewport['width'] > 760
    # Written while the app page (and its session) is the one open.
    book = f"Steady focus {atlas_page.viewport['name']}"
    _book(atlas_page, book)

    # Tabletop: GM controls stays where it was clicked, both ways.
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/tabletop.html?scene=' + scene['id'])
    expect(page.locator('#tabletop-sheet')).to_be_visible(timeout=30000)
    toggle = page.locator('#tabletop-controls-toggle')
    toggle.scroll_into_view_if_needed()
    before = toggle.bounding_box()
    toggle.click()
    expect(page.locator('#tabletop-inspector')).to_be_hidden()
    hidden = toggle.bounding_box()
    toggle.click()
    expect(page.locator('#tabletop-inspector')).to_be_visible()
    shown = toggle.bounding_box()
    for box in (hidden, shown):
        assert abs(box['x'] - before['x']) < 3 and abs(box['y'] - before['y']) < 3, (before, box)
    expect(page.locator('#tabletop-save-state')).to_have_text('Saved with this table · version 0')

    # Scene Studio: Undo is one word whatever it would take back, so the
    # header beside it does not move; the step is in its name and tooltip.
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html?scene=' + scene['id'])
    page.wait_for_function(
        "document.querySelector('#map-document-status')?.textContent.startsWith('Saved with')", timeout=30000)
    undo = page.locator('#btn-object-undo')
    save = page.locator('#btn-map-document-save')
    # Saved and Save now enabled was the contradiction the review found.
    expect(save).to_be_disabled()
    width, neighbour = undo.bounding_box()['width'], _left(page, '#btn-object-redo')
    # Two edits with labels of different lengths ("add artwork", "change
    # scene canvas"): the button reads Undo after each.
    page.evaluate("document.getElementById('btn-object-add').click()")
    expect(undo).to_have_attribute('aria-label', 'Undo add artwork')
    page.evaluate('''() => {
      const paper = document.getElementById('render-scene-background');
      paper.value = '#a8b8c8';
      paper.dispatchEvent(new Event('input', {bubbles: true}));
      document.getElementById('btn-scene-apply').click();
    }''')
    expect(undo).to_be_enabled()
    expect(undo).to_have_text('Undo')
    assert 'Undo ' in (undo.get_attribute('aria-label') or '')
    assert abs(undo.bounding_box()['width'] - width) < 1
    assert abs(_left(page, '#btn-object-redo') - neighbour) < 1
    page.wait_for_function(
        "document.querySelector('#map-document-status').dataset.saveState === 'saved'", timeout=30000)
    expect(save).to_be_disabled()

    # Manuscript: Focus stays under the pointer with the side panel open.
    with navigating(atlas_page):
        page.goto(atlas_page.server.url)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-editor-pane .manuscript-prose').wait_for(state='visible')
    open_manuscript_panel(page, 'plan')
    focus = page.locator('#manuscript-focus-toggle')
    before = focus.bounding_box()
    focus.click()
    expect(page.locator('#manuscript-side')).to_be_hidden()
    during = focus.bounding_box()
    focus.click()
    after = focus.bounding_box()
    if wide:
        for box in (during, after):
            assert abs(box['x'] - before['x']) < 3 and abs(box['y'] - before['y']) < 3, (before, box)


def test_focus_hides_the_panels_and_dimming_is_its_own_remembered_choice(atlas_page):
    page = atlas_page.page
    book = f"Dim choice {atlas_page.viewport['name']}"
    _book(atlas_page, book)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    prose = page.locator('#manuscript-editor-pane .manuscript-prose')
    prose.wait_for(state='visible')

    # Focus alone: the panels go, every paragraph stays readable.
    page.locator('#manuscript-focus-toggle').click()
    expect(page.locator('#manuscript-side')).to_be_hidden()
    expect(page.locator('#manuscript-editor-pane .ms-dim')).to_have_count(0)
    page.locator('#manuscript-focus-toggle').click()

    def opacity_of_others():
        return page.evaluate("""() => [...document.querySelectorAll('#manuscript-editor-pane .ms-dim')]
          .map(node => Number(getComputedStyle(node).opacity))""")

    readings = {}
    for level, target in (('soft', .62), ('strong', .32)):
        page.evaluate("document.getElementById('manuscript-lens-menu').open = true")
        page.locator(f'input[name="manuscript-dim"][value="{level}"]').check()
        page.evaluate("document.getElementById('manuscript-lens-menu').open = false")
        # Nothing is dimmed before the caret is in the page.
        expect(page.locator('#manuscript-editor-pane .ms-dim')).to_have_count(0)
        prose.locator('p').first.click()
        # Settled once every other paragraph has eased to the chosen level.
        page.wait_for_function('''(target) => {
          const dim = [...document.querySelectorAll('#manuscript-editor-pane .ms-dim')];
          return dim.length >= 1 && dim.every(node => Math.abs(Number(getComputedStyle(node).opacity) - target) < .01);
        }''', arg=target)
        readings[level] = opacity_of_others()
    assert readings['soft'] and readings['strong']
    assert max(readings['strong']) < min(readings['soft']) < 1
    assert page.evaluate("localStorage.getItem('cartovox.manuscriptDim.v1')") == 'strong'
    with navigating(atlas_page):
        atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    expect(page.locator('input[name="manuscript-dim"][value="strong"]')).to_be_checked()
    page.evaluate("document.getElementById('manuscript-lens-menu').open = true")
    page.locator('input[name="manuscript-dim"][value="off"]').check()
    assert page.evaluate("localStorage.getItem('cartovox.manuscriptDim.v1')") == 'off'


def test_campaign_overview_writes_names_without_collisions(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-map-image[src]').wait_for(state='attached')
    page.wait_for_function("(state.loreMapData?.features || []).length > 0")
    # A crowded archipelago, as the review's overview was.
    page.evaluate("""() => {
      const base = state.loreMapData.features[0];
      for (let i = 0; i < 36; i += 1) {
        state.loreMapData.features.push({...base, id: 'crowd-' + i, name: 'Harbour of the isles ' + i,
          category: i % 2 ? 'capitals' : 'story_pins', lon: base.lon + (i % 6) * 1.6, lat: base.lat + Math.floor(i / 6) * 1.1});
      }
      campaignDomain.render();
    }""")
    page.wait_for_function("document.querySelectorAll('#campaign-map-overlay .campaign-label-more').length > 0")
    collisions = page.evaluate("""() => {
      const boxes = [...document.querySelectorAll('#campaign-map-overlay .campaign-pin text')]
        .filter(node => node.textContent).map(node => node.getBoundingClientRect());
      let count = 0;
      for (let i = 0; i < boxes.length; i += 1) for (let j = i + 1; j < boxes.length; j += 1) {
        const a = boxes[i], b = boxes[j];
        if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) count += 1;
      }
      return {count, written: boxes.length};
    }""")
    assert collisions['count'] == 0, collisions
    assert collisions['written'] >= 1
    # A folded group opens its names on click, and closes again.
    more = page.locator('#campaign-map-overlay .campaign-label-more').first
    folded = int(more.locator('text').text_content().strip('+'))
    more.dispatch_event('click')
    expect(page.locator('#campaign-map-overlay .campaign-label-list text')).to_have_count(folded)
    page.locator('#campaign-map-overlay .campaign-label-more[aria-expanded="true"]').dispatch_event('click')
    expect(page.locator('#campaign-map-overlay .campaign-label-list')).to_have_count(0)


def test_continuity_report_leads_with_the_next_action(atlas_page):
    page = atlas_page.page
    book = f"Next action {atlas_page.viewport['name']}"
    manuscript_command(page, {'action': 'create_book', 'title': book})
    manuscript_command(page, {'action': 'create_chapter', 'book': book, 'title': 'Opening',
                              'markdown': 'The gates were shut. [[No such page]]\n'})
    registry = atlas_page.server.world_dir / 'name_registry.json'
    original = registry.read_bytes() if registry.exists() else None
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')
        open_manuscript_panel(page, 'insights')
        # Continuity comes before the statistics and name tables.
        assert page.evaluate("""() => {
          const checks = document.getElementById('manuscript-side-checks');
          const stats = document.getElementById('manuscript-insights-body');
          return Boolean(checks.compareDocumentPosition(stats) & Node.DOCUMENT_POSITION_FOLLOWING);
        }""")
        registry.write_text('{broken', encoding='utf-8')
        page.locator('#manuscript-checks-run').click()
        body = page.locator('#manuscript-checks-body')
        expect(body).to_contain_text('Checks are incomplete', timeout=20_000)
        summary = body.locator(':scope > .manuscript-checks-next')
        expect(summary).to_be_visible()
        assert body.evaluate("el => el.firstElementChild.classList.contains('manuscript-checks-next')")
        attention = summary.locator('[data-next="attention"]')
        expect(attention).to_contain_text('unresolved reference')
        expect(attention.locator('[data-open-chapter]')).to_be_visible()
        limits = summary.locator('[data-next="limits"]')
        expect(limits.locator('[data-check-retry]')).to_be_visible()
        # The detail stays available, folded below.
        coverage = body.locator('details.manuscript-checks-kept', has_text='Check coverage')
        assert coverage.evaluate('el => !el.open')
        assert summary.bounding_box()['y'] < coverage.bounding_box()['y']
        if original is None:
            registry.unlink()
        else:
            registry.write_bytes(original)
        limits.locator('[data-check-retry]').click()
        expect(body).to_contain_text('Checks completed', timeout=20_000)
        expect(summary.locator('[data-next="limits"]')).to_have_count(0)
    finally:
        if original is None:
            registry.unlink(missing_ok=True)
        else:
            registry.write_bytes(original)
