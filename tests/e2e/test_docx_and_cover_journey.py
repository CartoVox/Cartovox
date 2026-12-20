"""Browser journey for B12 Beta-reader DOCX round trip and full-wrap print cover builder."""

from __future__ import annotations

import io
import zipfile
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _build_returned_docx_bytes(tmp_path, title: str) -> str:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{title}</w:t></w:r></w:p>'
        "<w:p>"
        '<w:r><w:t xml:space="preserve">Dawn broke over </w:t></w:r>'
        '<w:del w:id="1" w:author="Beta" w:date="2026-11-26T00:00:00Z"><w:r><w:delText>quiet</w:delText></w:r></w:del>'
        '<w:ins w:id="2" w:author="Beta" w:date="2026-11-26T00:00:01Z"><w:r><w:t>stormy</w:t></w:r></w:ins>'
        '<w:commentRangeStart w:id="1"/><w:r><w:t> cliffs.</w:t></w:r><w:commentRangeEnd w:id="1"/>'
        '<w:r><w:commentReference w:id="1"/></w:r>'
        "</w:p></w:body></w:document>"
    )
    comments_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:comment w:id="1" w:author="Beta" w:date="2026-11-26T00:00:02Z">'
        "<w:p><w:r><w:t>Nice tension!</w:t></w:r></w:p></w:comment></w:comments>"
    )
    path = tmp_path / "returned_beta.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/comments.xml", comments_xml)
    return str(path)


def test_beta_docx_roundtrip_and_full_wrap_cover_builder(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")

    # Seed a book and chapter cleanly via the Manuscript API.
    wid = page.evaluate("() => state.activeWorldId")
    page.evaluate("""async (worldId) => {
      const r1 = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/manuscript`, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: 'create_book', title: 'Salt Road'})
      });
      const d1 = await r1.json();
      const bid = (d1.book && d1.book.id) || (d1.books && d1.books[0] && d1.books[0].id);
      await fetch(`/api/worlds/${encodeURIComponent(worldId)}/manuscript`, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: 'create_chapter', book: bid, title: 'Opening', markdown: 'Dawn broke over quiet cliffs.'})
      });
    }""", wid)

    # Beta-reader DOCX is in the Book group's Manage menu, beside the imports
    # (UI audit 2.6), and waits for a book: read the seeded one in. On
    # compact layout the binder drawer holds that group.
    atlas_page.reload()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("[data-write-open]").click()
    page.wait_for_function("document.getElementById('tab-manuscript').dataset.writeState"
                           " && !['no-world', 'no-book'].includes(document.getElementById('tab-manuscript').dataset.writeState)")
    beta_btn = page.locator("#btn-beta-docx-roundtrip")
    if not beta_btn.is_visible():
        toggle = page.locator("#manuscript-binder-toggle, [data-manuscript-drawer='binder']").first
        if toggle.count() and toggle.is_visible():
            toggle.click()
    manage = page.locator("#write-rail-book-menu")
    if manage.count() and not beta_btn.is_visible():
        manage.locator(":scope > summary").click()

    # 1. Beta-reader DOCX round trip dialog: export .docx and import returned .docx with tracked changes.
    beta_btn.click()
    beta_dialog = page.locator("#beta-docx-dialog")
    expect(beta_dialog).to_be_visible()
    expect(page.locator("#beta-docx-chapter option")).to_have_count(1, timeout=15_000)
    page.locator("#beta-docx-preview summary").click()
    expect(page.locator("#beta-docx-preview strong")).to_have_text("Opening")
    expect(page.locator("#beta-docx-preview p")).to_have_text("Dawn broke over quiet cliffs.")

    with page.expect_download(timeout=30_000) as dl_docx:
        page.locator("#beta-docx-export").click()
    assert dl_docx.value.suggested_filename.endswith(".docx")

    docx_path = _build_returned_docx_bytes(tmp_path, "Opening")
    page.locator("#beta-docx-file").set_input_files(docx_path)
    page.locator("#beta-docx-import").click()
    expect(page.locator("#beta-docx-status")).to_contain_text("1 insertions, 1 deletions, and 1 comments", timeout=15_000)
    page.locator("#beta-docx-close").click()
    expect(beta_dialog).not_to_be_visible()

    # 2. Full-wrap cover builder dialog, from Style's Cover design (UI audit 2.6):
    # spine calculation, CMYK notice, and 300 DPI PDF export.
    cover_btn = page.locator("#btn-open-cover-builder")
    if not cover_btn.is_visible():
        page.locator('#manuscript-side-tabs [data-side-tab="style"]').click()
    cover_btn.scroll_into_view_if_needed()
    cover_btn.click()
    cover_dialog = page.locator("#cover-builder-dialog")
    expect(cover_dialog).to_be_visible()
    expect(page.locator("#cover-cmyk-notice")).to_contain_text("True CMYK", timeout=15_000)
    expect(page.locator("#cover-metrics")).to_contain_text("Spine:")

    page.locator("#cover-printer").select_option("ingramspark")
    page.locator("#cover-pages").fill("320")
    page.locator("#cover-pages").dispatch_event("change")
    page.locator("#cover-title").fill("The Salt Road")
    page.locator("#cover-author").fill("A. Cartographer")
    expect(page.locator("#cover-wrap-preview")).to_contain_text("The Salt Road")

    with page.expect_download(timeout=30_000) as dl_pdf:
        page.locator("#cover-export-pdf").click()
    assert dl_pdf.value.suggested_filename.endswith(".pdf")
    page.locator("#cover-builder-close").click()
    expect(cover_dialog).not_to_be_visible()
