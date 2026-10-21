"""Real controls and authoritative protection preview on disposable worlds."""
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e


def raise_sculptor(page):
    """Open the Sculptor from wherever the World workspace keeps its door.

    The map-first workspace moved the workbench toggles into the map dock's
    Tools menu, so clicking the button straight off the page waits forever on
    a control that is not on screen yet.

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
    page.get_by_label('Sculpt tool', exact=True).select_option('protect')
    page.locator('#editor-radius-slider').fill('800')
    assert 'Erosion' in page.locator('#sculpt-tool-description').inner_text()
    assert page.locator('[data-sculpt-control="intensity"]').is_hidden()
    return page


def place(page, *, restore_controls=True):
    target = page.locator('#active-map-img')
    target.scroll_into_view_if_needed()
    rect = target.bounding_box()
    x = rect['x'] + rect['width'] * .5
    y = rect['y'] + rect['height'] * .5
    # The floating Sculpt desk can cover the world centre. Use its existing
    # Hide controls action to paint there without changing the map camera.
    covering = page.evaluate(
        """([x, y]) => {
             const hit = document.elementFromPoint(x, y);
             if (!hit || hit.closest('#map-container')) return null;
             return hit.id || hit.className || hit.tagName;
           }""", [x, y])
    reveal_controls = covering is not None and not page.locator(
        '#editor-toolbar').evaluate("el => el.classList.contains('is-minimized')")
    if reveal_controls:
        page.locator('#btn-minimize-sculptor').click()
        covering = page.evaluate("""([x,y]) => {
          const hit = document.elementFromPoint(x,y);
          return hit?.closest('#map-container') ? null : hit?.id || hit?.className;
        }""", [x, y])
    assert covering is None, (
        f'the map centre is covered by {covering!r}: '
        'the Sculptor is placed by clicking the plate')
    page.mouse.click(x, y)
    page.wait_for_function("window.mapEditor.previewStatus === 'ready'")
    if reveal_controls and restore_controls:
        page.locator('#btn-minimize-sculptor').click()


def test_protect_place_overlap_undo_redo_and_reload(atlas_page):
    page = open_sculpt(atlas_page)
    place(page)
    assert page.locator('#sculpt-pending-list').inner_text().count('protect') == 1
    assert page.locator('.sculpt-operation.is-protect .is-affected').count() == 0
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    place(page)
    protected = page.evaluate('window.mapEditor.live.summary().affected_cells')
    artifact = Path('out/test-artifacts/protection')
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / f'protection-{atlas_page.viewport["name"]}.png'))
    assert protected > 0  # the larger brush falloff still affects surrounding cells
    page.locator('#btn-undo-edit').click()
    # A loaded shard can spend longer than the 260 ms preview debounce between
    # clicks.  Complete each history state so the next click does not cancel a
    # request that has already reached the server.
    page.wait_for_function(
        "window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")
    page.locator('#btn-undo-edit').click()
    page.wait_for_function(
        "window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    page.locator('#btn-redo-edit').click()
    assert page.locator('#sculpt-pending-list').inner_text().count('protect') == 1
    # Redo schedules an authoritative preview after the debounce.  Let it
    # finish before reloading; otherwise navigation intentionally aborts the
    # request and the browser failure collector reports that cancellation as
    # an unrelated network error.
    page.wait_for_function(
        "window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.wait_for_function("window.mapEditor?.pendingEdits.elevation_nudges.length === 1")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges[0].mode') == 'protect'
    # World activation restores the local draft immediately, then loads the
    # saved applied-edit baseline.  That second read can reschedule the exact
    # preview, so wait for its revision before declaring the restored preview
    # settled.
    page.wait_for_function("""() =>
      window.mapEditor?.appliedRevision === String(
        window.AtlasEditorBridge?.state?.activeWorldData?.active_revision || '')
    """)
    page.wait_for_function(
        "window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")


@pytest.mark.parametrize("scope", ["sculpt", "terrain"])
def test_saved_protection_preview_and_disable(atlas_page, scope):
    p = dict(id='edit_qa_protection', mode='protect', lat=0, lon=0, radius_km=800,
             label='protected sculpt area', enabled=True, protection_scope=scope)
    (atlas_page.server.world_dir / 'overrides.json').write_text(json.dumps(
        {'elevation_nudges': [p]}))
    page = open_sculpt(atlas_page)
    page.wait_for_function("window.mapEditor.appliedEdits.some(op => op.mode === 'protect')")
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    place(page)
    assert page.locator('.sculpt-operation.is-protect.is-applied').count() == 1
    page.locator('#sculpt-open-edits').click()
    page.locator('#applied-edits-panel > summary').click()
    page.locator('[data-applied-action="toggle"][data-applied-id="edit_qa_protection"]').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'protection-draft'")
    assert page.locator('#sculpt-result-overlay').is_hidden()
    assert 'Applied protection changed' in page.locator(
        '#sculpt-preview-summary').inner_text()

    page.locator('#btn-undo-edit').click()  # restore the applied protection
    # Let the restored state finish its authoritative preview before the next
    # history step supersedes it.  Otherwise a loaded release-gate shard can
    # start the debounced request between clicks and teardown sees the app's
    # intentional AbortController cancellation as a network failure.
    page.wait_for_function("window.mapEditor.previewStatus === 'ready'")
    page.locator('#btn-undo-edit').click()  # remove the pending peak
    page.locator('[data-applied-action="toggle"][data-applied-id="edit_qa_protection"]').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'protection-draft'")
    page.locator('#sculpt-open-preview').click()
    assert page.locator('#sculpt-preview-panel').is_visible()


def test_preserve_saved_terrain_overrides_prior_pending_brush(atlas_page):
    page = open_sculpt(atlas_page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    # A peak wider than the preserve that follows, so preserve takes back
    # part of it and not all of it.
    page.evaluate('window.mapEditor.setBrushRadiusKm(1400)')
    place(page)
    before = page.evaluate('window.mapEditor.live.summary().affected_cells')
    page.get_by_label('Sculpt tool', exact=True).select_option('preserve')
    # Every brush keeps its own size, and the size slider is logarithmic
    # (its positions are not kilometres). Give preserve 800 km so it covers
    # the peak's footprint on this coarse fixture.
    page.evaluate('window.mapEditor.setBrushRadiusKm(800)')
    assert 'glaciation and erosion' in page.locator('#sculpt-tool-description').inner_text()
    assert 'earlier pending brushes' in page.locator('#sculpt-tool-instruction').inner_text()
    place(page)
    after = page.evaluate('window.mapEditor.live.summary().affected_cells')
    assert 0 < after < before
    assert 'preserve saved terrain' in page.locator('#sculpt-pending-list').inner_text()
    page.locator('#btn-undo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'ready'")
    assert page.evaluate('window.mapEditor.live.summary().affected_cells') == before
    page.locator('#btn-redo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'ready'")
    atlas_page.reload(); atlas_page.open_fixture_world()
    page.wait_for_function("window.mapEditor?.pendingEdits.elevation_nudges.length === 2")
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges[1].protection_scope') == 'terrain'


def test_closing_the_sculptor_puts_the_brush_down(atlas_page):
    """Leaving the Sculptor must be leaving the Sculptor.

    Prepare repair, on a simulation-health finding, arms a terrain brush and
    opens this panel. Closing the panel from its header used to leave the
    brush armed with a crosshair over the map — so every later click sculpted
    the world — while the one control that disarms it, Explore map, was
    inside the panel that had just been closed.
    """
    page = open_sculpt(atlas_page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    assert page.evaluate('() => window.mapEditor.activeTool') == 'mountain'
    assert page.evaluate(
        '() => document.getElementById("map-container").style.cursor') == 'crosshair'

    page.locator('#btn-close-sculptor').click()
    page.locator('#editor-toolbar').wait_for(state='hidden')
    assert page.evaluate('() => window.mapEditor.activeTool') == 'view'
    assert page.evaluate(
        '() => document.getElementById("map-container").style.cursor') == 'grab'

    # Reopening shows the tool it actually holds, not the one it was armed with.
    raise_sculptor(page)
    assert page.locator('#editor-toolbar .editor-tool-btn.active').get_attribute(
        'data-tool') == 'view'


def test_a_preserved_area_can_have_a_soft_edge(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('preserve')
    page.locator('#editor-radius-slider').fill('800')
    blend = page.locator('#editor-blend-slider')
    blend.wait_for(state='visible')
    assert page.locator('#editor-blend-val').inner_text() == 'Hard edge'
    blend.fill('700')
    assert 'km' in page.locator('#editor-blend-val').inner_text()
    place(page)
    page.wait_for_function('window.mapEditor.pendingEdits.elevation_nudges.length === 1')
    edit = page.evaluate('window.mapEditor.pendingEdits.elevation_nudges[0]')
    assert edit['mode'] == 'protect' and edit['protection_scope'] == 'terrain'
    assert 10 <= edit['blend_km'] <= 500
    assert 'soft edge' in page.locator('#sculpt-pending-list').text_content()
    # The band's outer ring is drawn beside the preserved disc.
    page.locator('.sculpt-operation .sculpt-footprint.is-affected').first.wait_for(state='attached')
