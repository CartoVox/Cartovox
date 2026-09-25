"""Review and download the bound atlas through the visible export setup."""

from pathlib import Path

import pytest


pytestmark = pytest.mark.e2e


def test_pdf_plan_options_progress_and_download_form_one_flow(atlas_page,
                                                               tmp_path):
    from playwright.sync_api import expect

    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-export-dropdown').click()
    page.get_by_text('Set up bound atlas (PDF)…', exact=True).click()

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
    page.get_by_text('Set up bound atlas (PDF)…', exact=True).click()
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
