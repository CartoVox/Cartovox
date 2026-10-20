"""Review and download the bound atlas through the visible export setup."""

from pathlib import Path

import pytest
from conftest import _remove_fixture_tree


pytestmark = pytest.mark.e2e


def test_pdf_plan_options_progress_and_download_form_one_flow(atlas_page,
                                                               tmp_path):
    from playwright.sync_api import expect

    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-export-dropdown').click()
    page.get_by_text('Bound atlas', exact=True).click()

    modal = page.locator('#atlas-pdf-modal')
    expect(modal).to_be_visible()
    expect(page.locator('#atlas-pdf-plan-summary')).to_contain_text('pages')
    expect(page.locator('#atlas-pdf-plan-sheets')).to_contain_text('world')
    expect(page.locator('#atlas-pdf-plan-density')).to_contain_text('DPI')
    expect(page.locator('#atlas-pdf-limitations')).to_contain_text('sRGB')
    expect(page.locator('#btn-atlas-pdf-export')).to_be_enabled()

    page.locator('#atlas-pdf-page').select_option('a3')
    expect(page.locator('#atlas-pdf-plan-title')).to_contain_text('A3')
    page.locator('#atlas-pdf-labels').select_option('unlabelled')
    expect(page.locator('#atlas-pdf-plan-sheets')).to_contain_text(
        'without labels')
    expect(page.locator('#btn-atlas-pdf-export')).to_be_enabled()

    with page.expect_download(timeout=30_000) as download:
        page.locator('#btn-atlas-pdf-export').click()
    target = Path(tmp_path) / download.value.suggested_filename
    download.value.save_as(target)
    assert target.name.endswith('_atlas_a3-unlabelled.pdf')
    assert target.read_bytes().startswith(b'%PDF-')
    expect(page.locator('#atlas-pdf-status')).to_contain_text('Downloaded')
    assert modal.get_attribute('data-interaction-state') == 'completed'
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

    page.locator('#btn-atlas-pdf-close').click()
    expect(modal).to_be_hidden()


def test_a_print_shop_binding_is_chosen_in_the_same_setup(atlas_page, tmp_path):
    """Full bleed is one more choice in the setup, and the file a print shop
    receives says where to cut."""
    from playwright.sync_api import expect
    from pypdf import PdfReader

    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-export-dropdown').click()
    page.get_by_text('Bound atlas', exact=True).click()
    expect(page.locator('#atlas-pdf-limitations')).to_contain_text('sRGB')

    page.locator('#atlas-pdf-edges').select_option('bleed')
    expect(page.locator('#atlas-pdf-plan-title')).to_contain_text(
        '3 mm bleed and crop marks')
    expect(page.locator('#atlas-pdf-limitations')).to_contain_text('bleed')
    expect(page.locator('#btn-atlas-pdf-export')).to_be_enabled()

    with page.expect_download(timeout=30_000) as download:
        page.locator('#btn-atlas-pdf-export').click()
    target = Path(tmp_path) / download.value.suggested_filename
    download.value.save_as(target)
    assert target.name.endswith('_atlas_a4-print.pdf')
    first = PdfReader(str(target)).pages[0]
    assert float(first.trimbox.width) < float(first.mediabox.width)
    assert float(first.bleedbox.width) > float(first.trimbox.width)
    expect(page.locator('#atlas-pdf-status')).to_contain_text('-print.pdf')


def test_rename_requires_review_for_quick_export_and_refresh_binds_current_names(atlas_page, tmp_path):
    """Both export entrances guard old labels; the author can bind or refresh explicitly."""
    import shutil
    from playwright.sync_api import expect
    from pypdf import PdfReader
    from world.manager import invalidate_search_index
    from world.gazetteer import _INDEX_CACHE
    page = atlas_page.page
    world = atlas_page.server.world_dir
    before = tmp_path / 'before'
    shutil.copytree(world, before)
    name = 'V6 Newhaven'
    requests = []
    def collect(request):
        if request.method == 'POST' and '/export/atlas_pdf' in request.url:
            requests.append(request)
    page.on('request', collect)
    try:
        atlas_page.open_fixture_world()
        # This deliberately bypasses the rename UI. Finish the initial tile
        # reads before changing their canonical revision through the API.
        page.wait_for_function('() => !state.mapDetailPending && state.mapViewportDrawing')
        response = page.evaluate("""async name => {
          const response = await fetch('/api/worlds/world_professionalization/names', {
            method:'PATCH', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({entity_id:'cities:C1',selected:name,locked:true,
                                 revision:state.activeWorldData.names_revision})});
          return {status:response.status, body:await response.json()};
        }""", name)
        assert response['status'] == 200
        page.locator('#btn-export-dropdown').click()
        page.locator('#btn-dl-atlas-pdf-quick').click()
        expect(page.locator('#atlas-pdf-freshness')).to_contain_text('older saved sheets')
        expect(page.locator('#btn-atlas-pdf-export')).to_be_disabled()
        assert requests == []
        page.locator('#atlas-pdf-older').check()
        expect(page.locator('#btn-atlas-pdf-export')).to_be_enabled()
        with page.expect_download(timeout=30_000) as download:
            page.locator('#btn-atlas-pdf-export').click()
        older = tmp_path / 'older.pdf'
        download.value.save_as(older)
        text = ' '.join(' '.join(row.extract_text().split()) for row in PdfReader(older).pages)
        assert name not in text and 'not certified current' in text
        page.locator('#atlas-pdf-older').uncheck()
        expect(page.locator('#btn-atlas-pdf-refresh')).to_be_visible()
        with page.expect_download(timeout=60_000) as download:
            page.locator('#btn-atlas-pdf-refresh').click()
        current = tmp_path / 'current.pdf'
        download.value.save_as(current)
        text = ' '.join(' '.join(row.extract_text().split()) for row in PdfReader(current).pages)
        assert name in text and 'Gazetteer' in text
        page.locator('#btn-atlas-pdf-review').click()
        expect(page.locator('#atlas-pdf-freshness')).to_contain_text('match the current drawing inputs')
        expect(page.locator('#btn-atlas-pdf-export')).to_be_enabled()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    finally:
        page.remove_listener('request', collect)
        _remove_fixture_tree(world)
        shutil.copytree(before, world)
        invalidate_search_index(str(world.parent))
        _INDEX_CACHE.pop(str(world.resolve()), None)
