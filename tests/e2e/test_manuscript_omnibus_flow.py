"""Real omnibus download immediately after typing, in explicit book order."""
import pytest
from test_write_flow import _submit_text, open_book_menu

pytestmark = pytest.mark.e2e


def test_manuscript_omnibus_ordered_download(atlas_page, tmp_path):
    page = atlas_page.page
    base = atlas_page.server.url.rstrip('/') + '/api/worlds/world_professionalization'
    first = 'Omnibus A ' + atlas_page.viewport['name']
    second = 'Omnibus B ' + atlas_page.viewport['name']
    def command(body):
        return page.evaluate("""async ({url, body}) => {
            const response = await fetch(url, {method: 'PATCH',
                headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            return result;
        }""", {'url': base + '/manuscript', 'body': body})
    for title, prose in [(first, 'First book ending'), (second, 'Second book ending')]:
        command({'action': 'create_book', 'title': title})
        command({'action': 'create_chapter', 'book': title, 'title': 'Arrival', 'markdown': prose})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(first)
    editor = page.locator('.manuscript-prose')
    editor.wait_for(state='visible')
    options = page.locator('#manuscript-book-select option').evaluate_all('els => els.map(el => el.value)')
    order = f'{options.index(second) + 1}, {options.index(first) + 1}'
    editor.fill('Latest typed ending in first book')
    open_book_menu(page)
    page.locator('#manuscript-export').select_option('omnibus-markdown')
    modal = page.locator('#text-input-modal')
    modal.wait_for(state='visible')
    modal.locator('#text-input-value').fill(order)
    modal.get_by_role('button', name='Choose books', exact=True).click()
    modal.get_by_role('button', name='Export', exact=True).wait_for(state='visible')
    with page.expect_download() as download:
        _submit_text(page, 'Export', 'Collected test books')
    target = tmp_path / 'omnibus.md'
    download.value.save_as(target)
    text = target.read_text()
    assert text.index('Second book ending') < text.index('Latest typed ending in first book')
    assert '# Collected test books' in text
    assert 'cartovox-omnibus-metadata-base64' in text
