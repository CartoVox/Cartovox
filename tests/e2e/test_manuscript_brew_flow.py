"""Rulebook authoring preserves Markdown and uses the manuscript save boundary."""
import pytest

pytestmark = pytest.mark.e2e


def command(page, body):
    return page.evaluate('''async body => {
      const r = await fetch('/api/worlds/world_professionalization/manuscript', {
        method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
      const data = await r.json(); if (!r.ok) throw Error(data.error); return data;
    }''', body)


def open_book_menu(page):
    menu = page.locator('#write-book-menu')
    if not menu.get_attribute('open') == '':
        menu.locator('summary').click()


def open_brew(atlas_page):
    page = atlas_page.page
    book = 'Brew ' + atlas_page.viewport['name']
    command(page, {'action': 'create_book', 'title': book})
    command(page, {'action': 'create_chapter', 'book': book, 'title': 'Field guide',
                   'markdown': 'A promise made at the landing.\n'})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('.manuscript-prose').wait_for(state='visible')
    open_book_menu(page)
    page.locator('#manuscript-brew-toggle').click()
    page.locator('#manuscript-brew-preview').wait_for(state='visible')
    page.locator('#manuscript-editor').wait_for(state='visible')
    return page, book


def test_brew_snippets_maps_and_exact_markdown_survive_reload(atlas_page, tmp_path):
    page, book = open_brew(atlas_page)
    source = page.locator('#manuscript-editor')
    source.press('ControlOrMeta+End')
    page.locator('#manuscript-brew-snippet').select_option('creature')
    page.locator('#manuscript-brew-preview table').wait_for()
    source.press('ControlOrMeta+End')
    page.locator('#manuscript-brew-snippet').select_option('table')
    page.locator('#manuscript-brew-preview').get_by_text('Marsh encounters', exact=True).wait_for()
    assert source.input_value().startswith('A promise made at the landing.')
    maps = page.locator('#manuscript-brew-map option')
    path = maps.nth(1).get_attribute('value')
    source.press('ControlOrMeta+End')
    page.locator('#manuscript-brew-map').select_option(path)
    page.locator('#manuscript-brew-preview figure img').wait_for()
    page.locator('#manuscript-brew-theme').select_option('ink')
    page.locator('#manuscript-brew-preview [data-page-theme="ink"]').wait_for()
    source.press('ControlOrMeta+s')
    page.locator('#manuscript-status[data-state="saved"]').wait_for(timeout=15000)
    saved = source.input_value()
    disk = atlas_page.server.world_dir / 'codex/novels' / book / 'Field guide.md'
    assert disk.read_text() == saved
    assert '\n> | STR | DEX' in saved and '\n| d6 | Encounter |' in saved
    page.locator('#manuscript-brew-theme').select_option('parchment')
    page.locator('#manuscript-brew-preview [data-page-theme="parchment"]').wait_for()
    page.screenshot(path=str(tmp_path / 'brew-desk.png'))
    page.locator('#manuscript-brew-theme').select_option('ink')
    page.locator('#manuscript-brew-preview [data-page-theme="ink"]').wait_for()
    # Preview closes independently of source editing; no rich-editor round trip.
    page.locator('#manuscript-brew-close').click()
    assert source.is_visible()
    source.press('ControlOrMeta+End'); source.press('Enter')
    source.type('Still written as Markdown.')
    open_book_menu(page); page.locator('#manuscript-brew-toggle').click()
    page.locator('#manuscript-brew-preview').get_by_text('Still written as Markdown.', exact=True).wait_for()
    source.press('ControlOrMeta+s')
    page.locator('#manuscript-status[data-state="saved"]').wait_for(timeout=15000)
    saved = source.input_value()
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    source.wait_for(state='visible')
    page.locator('#manuscript-brew-preview table').first.wait_for()
    assert source.input_value() == saved
    assert page.locator('#manuscript-brew-theme').input_value() == 'ink'
    assert page.locator('#manuscript-brew-preview table').count() == 2
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    rect = source.bounding_box(); preview = page.locator('#manuscript-brew-preview').bounding_box()
    assert rect['width'] > 100 and rect['height'] >= 100
    assert preview['width'] > 100 and preview['height'] >= 100
    if atlas_page.viewport['name'] == 'compact':
        page.set_viewport_size({'width': 390, 'height': 480})
        source_box = source.bounding_box()
        assert source_box['height'] >= 60
        assert source_box['y'] + source_box['height'] <= 480
        page.locator('#manuscript-brew-view').click()
        preview_box = page.locator('#manuscript-brew-preview').bounding_box()
        assert preview_box['height'] >= 60
        assert preview_box['y'] + preview_box['height'] <= 480
        assert source.is_hidden()
        page.locator('#manuscript-brew-view').click()
        assert source.is_visible()
        # Short rulebook windows keep the original panel disclosure in the
        # toolbar, with all destinations directly inside the open panel.
        page.locator('#write-panel-toggle').click()
        tabs = page.locator('#manuscript-side [data-side-tab]')
        assert tabs.count() == 7
        assert all(button.is_visible() for button in tabs.all())
        tabs.filter(has_text='Style').click()
        page.locator('#manuscript-side-style').wait_for(state='visible')
        page.locator('#manuscript-side-close').click()
        page.set_viewport_size({'width': 390, 'height': 844})
        page.locator('#write-panel-bar').wait_for(state='visible')
        assert page.locator('#write-panel-bar [data-side-tab]').count() == 7
    # A regular book regains the rich editor after visiting a source book.
    prose = 'Regular prose ' + atlas_page.viewport['name']
    command(page, {'action': 'create_book', 'title': prose})
    command(page, {'action': 'create_chapter', 'book': prose, 'title': 'Opening', 'markdown': 'Plain prose.'})
    atlas_page.reload(); atlas_page.open_fixture_world(); atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    source.wait_for(state='visible')
    page.locator('#manuscript-book-select').select_option(prose)
    page.locator('#manuscript-editor-mount .manuscript-prose').wait_for(state='visible')
    assert page.locator('#manuscript-brew-preview').is_hidden()


def test_brew_immediate_print_keeps_tables_breaks_and_long_final_text(atlas_page, tmp_path):
    from pypdf import PdfReader
    page, book = open_brew(atlas_page)
    command(page, {'action': 'set_style', 'book': book, 'style': {'cover_enabled': False, 'font_size': 14}})
    # The controller reloads the book on re-entry, including external style changes.
    atlas_page.reload(); atlas_page.open_fixture_world(); atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    source = page.locator('#manuscript-editor'); source.wait_for(state='visible')
    long = ' '.join(f'Journey{i} across the marsh.' for i in range(700))
    markdown = '# Crossing\n\n| d6 | Route |\n| --- | --- |\n| 1 | North landing |\n\n<!-- atlas:pagebreak -->\n\n' + long + '\n\nFinal lantern is safely home.\n\n<script>window.__brewUnsafe = true</script>\n<img src=x onerror="window.__brewUnsafe=true">\n'
    page.evaluate('window.print = () => { window.__brewPrinted = true; }')
    source.fill(markdown)
    # No waiting for idle autosave before print: print owns the flush.
    page.locator('#manuscript-brew-print').click()
    page.wait_for_function('window.__brewPrinted === true')
    disk = atlas_page.server.world_dir / 'codex/novels' / book / 'Field guide.md'
    assert disk.read_text() == markdown
    assert page.locator('#manuscript-print-content table').count() == 1
    assert page.locator('#manuscript-print-content .manuscript-page-break').count() == 1
    assert not page.evaluate('Boolean(window.__brewUnsafe)')
    pdf = tmp_path / 'brew.pdf'
    page.pdf(path=str(pdf), prefer_css_page_size=True, print_background=True)
    texts = [p.extract_text() for p in PdfReader(pdf).pages]
    assert len(texts) >= 3
    assert 'North landing' in texts[0]
    assert 'Journey0' not in texts[0]
    assert 'Journey699' in '\n'.join(texts)
    assert 'Final lantern is safely home.' in texts[-1]
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")


def test_brew_conflict_keeps_source_and_blocks_snippets(atlas_page):
    page, book = open_brew(atlas_page)
    source = page.locator('#manuscript-editor')
    base = '/api/worlds/world_professionalization/manuscript/chapter'
    saved = page.request.get(atlas_page.server.url + base, params={'book': book, 'chapter': 'Field guide.md'}).json()
    command(page, {'action': 'save_chapter', 'book': book, 'chapter': 'Field guide.md',
                   'base_version': saved['version'], 'markdown': 'Saved in another window.'})
    source.fill('My unsaved brew has a different ending.')
    source.press('ControlOrMeta+s')
    page.locator('#manuscript-conflict').wait_for(state='visible')
    assert source.get_attribute('readonly') is not None
    assert page.locator('#manuscript-brew-snippet').is_disabled()
    assert source.input_value() == 'My unsaved brew has a different ending.'
    disk = atlas_page.server.world_dir / 'codex/novels' / book / 'Field guide.md'
    assert disk.read_text() == 'Saved in another window.'
    # A persistent global failure notice can cover the compact recovery row.
    # Dismiss the notice before choosing the saved copy in the inline prompt.
    page.get_by_role('button', name='Dismiss status message').click()
    page.locator('#manuscript-conflict-take-theirs').click()
    page.locator('#manuscript-conflict').wait_for(state='hidden')
    assert source.input_value() == 'Saved in another window.'
    assert page.locator('#manuscript-brew-snippet').is_enabled()
    source.press('ControlOrMeta+End')
    page.locator('#manuscript-brew-snippet').select_option('note')
    page.locator('#manuscript-brew-preview').get_by_text('GM note', exact=True).wait_for()

    # This journey deliberately provokes one optimistic-concurrency rejection.
    expected = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)
