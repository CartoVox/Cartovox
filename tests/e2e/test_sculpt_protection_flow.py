"""Real controls and authoritative protection preview on disposable worlds."""
import json
import pytest

pytestmark = pytest.mark.e2e


def raise_sculptor(page):
    """Reach the Sculptor the way the map-first World workspace offers it.

    The control is the same button it always was, but the dock's Tools menu
    now owns it, so it is only on screen once that menu is open. Journeys
    that clicked it straight out of the old toolbar were addressing a control
    no author can see.

    The button toggles the workbench, so this opens rather than clicks: a
    journey that reopens the Sculptor between steps must not close it.
    """
    if page.locator('#editor-toolbar').evaluate('el => el.open'):
        return
    button = page.locator('#btn-open-sculptor')
    if not button.is_visible():
        page.locator('#map-tools-menu > summary').click()
        button.wait_for(state='visible')
    button.click()
    page.locator('#editor-toolbar[open]').wait_for(state='visible')


def open_sculpt(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator('[data-tool="protect"]').click()
    page.locator('#editor-radius-slider').fill('800')
    assert 'Erosion' in page.locator('#sculpt-tool-description').inner_text()
    assert page.locator('[data-sculpt-control="intensity"]').is_hidden()
    return page


def place(page):
    target = page.locator('#active-map-img')
    target.scroll_into_view_if_needed()
    rect = target.bounding_box()
    x = rect['x'] + rect['width'] * .5
    y = rect['y'] + rect['height'] * .5
    # An open workbench that covers the plate swallows this click, and the
    # only symptom is a preview that never becomes ready. Say what actually
    # took the click instead, so the layout fault names itself.
    covering = page.evaluate(
        """([x, y]) => {
             const hit = document.elementFromPoint(x, y);
             if (!hit || hit.closest('#map-container')) return null;
             return hit.id || hit.className || hit.tagName;
           }""", [x, y])
    assert covering is None, (
        f'the map centre is covered by {covering!r}: '
        'the Sculptor is placed by clicking the plate')
    page.mouse.click(x, y)
    page.wait_for_function("window.mapEditor.previewStatus === 'ready'")


def test_protect_place_overlap_undo_redo_and_reload(atlas_page):
    page = open_sculpt(atlas_page)
    place(page)
    assert page.locator('#sculpt-pending-list').inner_text().count('protect') == 1
    assert page.locator('.sculpt-operation.is-protect .is-affected').count() == 0
    page.locator('[data-tool="mountain"]').click()
    place(page)
    protected = page.evaluate('window.mapEditor.cumulativePreview.summary.affected_cells')
    page.screenshot(path=f'/private/tmp/atlas-protection-{atlas_page.viewport["name"]}.png')
    assert protected > 0  # the larger brush falloff still affects surrounding cells
    page.locator('#btn-undo-edit').click()
    page.locator('#btn-undo-edit').click()
    page.locator('#btn-redo-edit').click()
    assert page.locator('#sculpt-pending-list').inner_text().count('protect') == 1
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.wait_for_function("window.mapEditor?.pendingEdits.elevation_nudges.length === 1")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges[0].mode') == 'protect'


@pytest.mark.parametrize("scope", ["sculpt", "terrain"])
def test_saved_protection_preview_and_disable(atlas_page, scope):
    p = dict(id='edit_qa_protection', mode='protect', lat=0, lon=0, radius_km=800,
             label='protected sculpt area', enabled=True, protection_scope=scope)
    (atlas_page.server.world_dir / 'overrides.json').write_text(json.dumps(
        {'elevation_nudges': [p]}))
    page = open_sculpt(atlas_page)
    page.wait_for_function("window.mapEditor.appliedEdits.some(op => op.mode === 'protect')")
    page.locator('[data-tool="mountain"]').click()
    place(page)
    assert page.locator('.sculpt-operation.is-protect.is-applied').count() == 1
    page.locator('#applied-edits-panel > summary').click()
    page.locator('[data-applied-action="toggle"][data-applied-id="edit_qa_protection"]').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'protection-draft'")
    assert page.locator('#sculpt-result-overlay').is_hidden()
    assert 'preview is paused' in page.locator('#sculpt-preview-summary').inner_text()

    page.locator('#btn-undo-edit').click()  # restore the applied protection
    page.locator('#btn-undo-edit').click()  # remove the pending peak
    page.locator('[data-applied-action="toggle"][data-applied-id="edit_qa_protection"]').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'protection-draft'")
    assert page.locator('#sculpt-preview-panel').is_visible()


def test_preserve_saved_terrain_overrides_prior_pending_brush(atlas_page):
    page = open_sculpt(atlas_page)
    page.locator('[data-tool="mountain"]').click()
    place(page)
    before = page.evaluate('window.mapEditor.cumulativePreview.summary.affected_cells')
    page.locator('[data-tool="preserve"]').click()
    assert 'glaciation and erosion' in page.locator('#sculpt-tool-description').inner_text()
    assert 'earlier pending brushes' in page.locator('#sculpt-tool-instruction').inner_text()
    place(page)
    after = page.evaluate('window.mapEditor.cumulativePreview.summary.affected_cells')
    assert 0 < after < before
    assert 'preserve saved terrain' in page.locator('#sculpt-pending-list').inner_text()
    page.locator('#btn-undo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'ready'")
    assert page.evaluate('window.mapEditor.cumulativePreview.summary.affected_cells') == before
    page.locator('#btn-redo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'ready'")
    atlas_page.reload(); atlas_page.open_fixture_world()
    page.wait_for_function("window.mapEditor?.pendingEdits.elevation_nudges.length === 2")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges[1].protection_scope') == 'terrain'
