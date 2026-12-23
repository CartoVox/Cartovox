"""Visible guides lead to real child maps, captioned chapters and exported art."""
import json
import zipfile

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def guide(page, name, action=None):
    page.locator('#make-open').click()
    page.locator(f'[data-make-guide="{name}"]').click()
    if action:
        page.locator(f'[data-make-action="{action}"]').click()
        expect(page.locator('#make-guides')).not_to_be_visible(timeout=30000)


def test_region_guide_creates_a_child_and_exports_its_selected_ground(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.set_theme('light' if atlas_page.viewport['name'] == 'compact' else 'dark')
    if atlas_page.viewport['name'] == 'compact':
        page.evaluate("atlasAppSettings.set({appearance:{density:'compact',textScale:1.25}})")
    guide(page, 'region')
    expect(page.locator('#make-steps li')).to_have_count(3)
    expect(page.locator('#make-purpose')).to_have_text('Guides for a book, a game or a finished map.')
    expect(page.locator('#make-steps .make-step-cost').first).to_contain_text('Opens the map')
    assert page.locator('#make-guides').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path / 'make-region.png'))
    page.keyboard.press('Escape')
    expect(page.locator('#tab-make')).to_be_visible()
    expect(page.locator('#make-open')).to_have_attribute('aria-current', 'page')
    assert not page.locator('#make-open').get_attribute('aria-haspopup')
    page.locator('.workspace-btn[data-workspace="home"]').click()
    expect(page.locator('#tab-archive')).to_be_visible()
    guide(page, 'region', 'region-pick')
    expect(page.locator('#make-guide-return')).to_be_visible()
    expect(page.locator('#make-guide-return-text')).to_have_text('Step 1 of 3')
    strip = page.locator('#make-guide-return').bounding_box()
    assert strip['width'] > 200 and strip['x'] >= 60
    expect(page.locator('#btn-region-lens')).to_have_attribute('aria-pressed','true')
    page.locator('#make-guide-return-back').click()
    expect(page.locator('#tab-make')).to_be_visible()
    expect(page.locator('#make-steps .make-step-done')).to_have_text(['Step opened'])
    guide(page, 'region', 'region-pick')
    expect(page.locator('#btn-region-lens')).to_have_attribute('aria-pressed','true')
    relief = page.locator('#active-map-img'); box = relief.bounding_box()
    with page.expect_response(lambda response:'/region?' in response.url):
        relief.click(position={'x':box['width']*(140/360),'y':box['height']*.5})
    page.locator('#btn-promote-region-project').click()
    page.locator('#text-input-value').fill('Playful reach')
    page.locator('#text-input-submit').click()
    expect(page.locator('#region-project-heading')).to_have_text('Playful reach')
    page.wait_for_function("document.querySelector('#region-project-image').complete && document.querySelector('#region-project-image').naturalWidth>0")
    guide(page, 'region', 'region-edit')
    expect(page.locator('#region-project-select')).to_be_focused()
    page.get_by_role('tab',name='Notes',exact=True).click()
    page.locator('#region-project-notes').fill('A guide does not overwrite this local draft.')
    guide(page, 'region', 'region-export')
    expect(page.locator('#hexcrawl-modal')).to_be_visible()
    project = json.loads((atlas_page.server.world_dir/'regional_projects.json').read_text())['projects'][-1]
    expect(page.locator('#hexcrawl-region')).to_have_value('child:'+project['id'])
    page.locator('#hexcrawl-format').select_option('dd2vtt')
    page.locator('#hexcrawl-vtt-map').select_option('reference')
    with page.expect_download(timeout=30000) as event:
        page.locator('#btn-hexcrawl-export').click()
    target=tmp_path/'play-map.zip';event.value.save_as(str(target))
    with zipfile.ZipFile(target) as output:
        assert output.testzip() is None
        assert json.loads(output.read('grid.json'))['project_id']==project['id']
    guide(page,'region','region-edit')
    page.get_by_role('tab',name='Notes',exact=True).click()
    expect(page.locator('#region-project-notes')).to_have_value('A guide does not overwrite this local draft.')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')


def test_chapter_guide_inserts_caption_reads_and_exports_saved_book(atlas_page, tmp_path):
    from world.manuscript import create_book, create_chapter, save_chapter
    root=atlas_page.server.world_dir
    create_book(str(root),'Guide book'); create_chapter(str(root),'Guide book','First road')
    save_chapter(str(root),'Guide book','First road','# First road\n\nThe road follows the river.\n')
    page=atlas_page.page;atlas_page.open_fixture_world()
    guide(page,'chapter','chapter-open')
    expect(page.locator('#manuscript-book-select')).to_be_focused()
    page.locator('#manuscript-book-select').select_option('Guide book')
    if page.locator('#write-chapters-toggle').get_attribute('aria-expanded') == 'true':
        page.locator('#write-chapters-toggle').click()
    page.locator('.manuscript-prose').get_by_text('The road follows the river.', exact=True).click()
    guide(page,'chapter','chapter-open')
    expect(page.locator('#manuscript-book-select')).to_be_focused()
    guide(page,'chapter','chapter-map')
    expect(page.locator('#manuscript-figure')).to_be_focused()
    options=page.locator('#manuscript-figure option').evaluate_all("items=>items.filter(item=>item.value).map(item=>item.value)")
    assert options
    page.locator('#manuscript-figure').select_option(options[0])
    page.locator('#manuscript-caption').fill('The first road home')
    page.locator('#manuscript-insert-apply').click()
    guide(page,'chapter','chapter-read')
    expect(page.locator('#manuscript-read')).to_be_visible()
    expect(page.locator('#manuscript-read')).to_contain_text('The first road home')
    guide(page,'chapter','chapter-export')
    expect(page.locator('#manuscript-export')).to_be_focused()
    with page.expect_download(timeout=30000) as event:
        page.locator('#manuscript-export').select_option('markdown')
    target=tmp_path/'book.md';event.value.save_as(str(target))
    assert 'The first road home' in target.read_text()


def test_artwork_guide_reaches_look_art_and_actual_render_bundle(atlas_page, tmp_path):
    page=atlas_page.page;atlas_page.open_fixture_world()
    guide(page,'artwork','artwork-look')
    expect(page.locator('#render-task-look')).to_have_attribute('aria-selected','true')
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.locator('#render-resolution').select_option('1k')
    page.locator('#render-art-direction-cards [data-direction="engraved"]').click()
    page.locator('#btn-render-art-direction-apply').click()
    guide(page,'artwork','artwork-edit')
    expect(page.locator('#render-task-artwork')).to_have_attribute('aria-selected','true')
    page.locator('summary').filter(has_text='Titles and captions').click()
    page.locator('#btn-render-add-caption').click()
    caption = page.get_by_label('Caption 1 caption', exact=True)
    caption.fill('Roads beyond the horizon')
    caption.press('Tab')
    guide(page,'artwork','artwork-export')
    expect(page.locator('#render-task-export')).to_have_attribute('aria-selected','true')
    page.locator('#btn-render-bundle').click()
    # Finishing the bundle shows its map and closes the workbench.
    page.wait_for_function("String(state.activeLayer).startsWith('render_studio:')", timeout=60000)
    atlas_page.wait_for_map_ready()
    bundle = page.evaluate("state.activeLayer.slice('render_studio:'.length)")
    guide(page, 'artwork', 'artwork-export')
    row = page.locator('#render-list .render-list-row').filter(has=page.locator(f'[data-render-view="{bundle}"]'))
    link = row.get_by_role('link', name='Download .zip')
    expect(link).to_be_visible(timeout=60000)
    # The attachment completes as a download, aborting only its navigation.
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=30000) as event:
        link.click()
    target=tmp_path/'art.zip';event.value.save_as(str(target))
    atlas_page.failures.ignore_navigation_aborts = False
    with zipfile.ZipFile(target) as output:
        assert output.testzip() is None
        assert any(name.endswith('.png') for name in output.namelist())
    manifest = max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda path:path.stat().st_mtime)
    assert 'Roads beyond the horizon' in manifest.read_text()
    guide(page, 'artwork', 'atlas-export')
    expect(page.locator('#atlas-pdf-modal')).to_be_visible()
    expect(page.locator('#atlas-pdf-page')).to_be_focused()


def test_guides_show_missing_world_and_book_without_creating_content(atlas_page):
    page = atlas_page.page
    guide(page, 'chapter')
    expect(page.locator('#make-prerequisite')).to_be_visible()
    expect(page.locator('[data-make-action="chapter-open"]')).to_be_disabled()
    page.locator('[data-make-action="create"]').click()
    expect(page.locator('#tab-explorer')).to_be_visible()
    guide(page, 'chapter', 'library')
    expect(page.locator('#tab-archive')).to_be_visible()
    atlas_page.open_fixture_world()
    guide(page, 'chapter', 'chapter-map')
    expect(page.locator('#manuscript-new-book')).to_be_focused()
    assert not (atlas_page.server.world_dir/'codex/novels').exists()


@pytest.mark.parametrize('kind', ['table', 'rulebook'])
def test_chapter_map_guide_preserves_markdown_source(atlas_page, tmp_path, kind):
    from world.manuscript import create_book, create_chapter, save_chapter, set_book_style
    root = atlas_page.server.world_dir
    source = '# Encounters\n\n| d6 | Encounter |\n| --- | --- |\n| 1 | A lost lantern |\n'
    create_book(str(root), 'Source book')
    create_chapter(str(root), 'Source book', 'Encounters')
    save_chapter(str(root), 'Source book', 'Encounters', source)
    if kind == 'rulebook':
        set_book_style(str(root), 'Source book', {'page_layout':'rulebook'})
    page = atlas_page.page
    atlas_page.open_fixture_world()
    guide(page, 'chapter', 'chapter-open')
    page.locator('#manuscript-book-select').select_option('Source book')
    page.locator('#manuscript-editor').press('ControlOrMeta+End')
    guide(page, 'chapter', 'chapter-map')
    expect(page.locator('#manuscript-figure')).to_be_focused()
    option = page.locator('#manuscript-figure option').nth(1).get_attribute('value')
    page.locator('#manuscript-figure').select_option(option)
    expect(page.locator('#manuscript-editor')).to_be_visible()
    text = page.locator('#manuscript-editor').input_value()
    assert text.startswith(source)
    assert f'![[{option}|' in text
    guide(page, 'chapter', 'chapter-export')
    with page.expect_download() as event:
        page.locator('#manuscript-export').select_option('markdown')
    target = tmp_path/'source.md'; event.value.save_as(str(target))
    assert source.split('\n\n', 1)[1] in target.read_text()
    assert f'](../../{option})' in target.read_text()
    assert (root/'codex/novels/Source book/Encounters.md').read_text() == text


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_make_is_a_workspace_and_remembers_the_selected_guide(atlas_page, tmp_path, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    guide(page, 'artwork')
    expect(page.locator('#tab-make')).to_be_visible()
    expect(page.locator('#workspace-context-label')).to_have_text('Make')
    expect(page.locator('#make-open')).to_have_attribute('aria-current', 'page')
    assert page.locator('dialog[open]').count() == 0
    assert page.locator('.tab-view.active').count() == 1
    assert page.locator('#make-guides').evaluate('el => el.closest("main") !== null && el.scrollWidth <= el.clientWidth + 1')
    page.keyboard.press('Escape')
    expect(page.locator('#tab-make')).to_be_visible()
    page.locator('.workspace-btn[data-workspace="home"]').click()
    expect(page.locator('#tab-archive')).to_be_visible()
    page.locator('#make-open').click()
    expect(page.locator('[data-make-guide="artwork"]')).to_have_attribute('aria-pressed', 'true')
    page.screenshot(path=str(tmp_path / f'make-workspace-{theme}.png'))
    page.locator('.workspace-btn[data-workspace="home"]').focus()
    # Discover (1.0.2) sits between the Library and Make.
    page.keyboard.press('ArrowRight')
    expect(page.locator('#discover-open')).to_be_focused()
    page.keyboard.press('ArrowRight')
    expect(page.locator('#make-open')).to_be_focused()


@pytest.mark.viewports('desktop', 'minimum', reason='Make reads as the Library page does at both widths')
def test_make_wears_the_librarys_page_heading_margins_and_type(atlas_page):
    """Make looked "like I came into another app" (owner, 20 Dec): a narrow
    centred column, its own heading and 11 px notes. It now takes the
    Library page's margins, its ruled heading and its type scale."""
    page = atlas_page.page
    library = page.evaluate("""() => {
      const h1 = getComputedStyle(document.querySelector('#tab-archive .page-head h1'));
      const page = document.querySelector('#tab-archive > .page');
      return {face: h1.fontFamily, weight: h1.fontWeight,
              left: parseFloat(getComputedStyle(page).paddingLeft)};
    }""")
    page.locator('#make-open').click()
    expect(page.locator('#make-heading')).to_be_visible()
    make = page.evaluate("""() => {
      const style = node => getComputedStyle(node);
      const head = document.querySelector('#make-guides .make-head');
      const small = [...document.querySelectorAll('#make-guides p, #make-guides small, #make-guides button, #make-guides h3')]
        .filter(node => node.getClientRects().length && node.textContent.trim())
        .map(node => parseFloat(style(node).fontSize));
      return {face: style(document.getElementById('make-heading')).fontFamily,
              weight: style(document.getElementById('make-heading')).fontWeight,
              left: parseFloat(style(document.getElementById('make-guides')).paddingLeft),
              ruled: style(head).borderBottomStyle,
              smallest: Math.min(...small)};
    }""")
    assert make['face'] == library['face'] and make['weight'] == library['weight'], (make, library)
    assert abs(make['left'] - library['left']) <= 1, (make, library)
    assert make['ruled'] == 'solid'
    assert make['smallest'] >= 10.5, make


def test_the_players_view_leaves_the_guide_strip_behind(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#make-open').click()
    page.locator('[data-make-route]').last.click()
    page.locator('[data-make-action="campaign-open"]').click()
    strip = page.locator('#make-guide-return')
    expect(strip).to_be_visible()
    close = page.locator('#campaign-desk-close')
    if close.is_visible():
        close.click()
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    expect(strip).to_be_hidden()
    stage = page.locator('#tab-campaign').bounding_box()
    assert stage['y'] < 30, stage
    page.locator('#campaign-exit-present').click()
    expect(strip).to_be_visible()
