"""PW-1: lean the axis of a built world and see its climates before rebuilding.

The Climate place's "Change the planet" section starts its sliders from the
world, previews the changed planet on the world's own ground when a slider
is let go, shows the two worlds under a swipe or side by side with a few
lines on what changed, and offers the previewed planet to the rebuild only
after a review. Nothing is written by the preview.
"""
import hashlib
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _hashes(folder):
    """Every saved file of the world. The open map's own caches (tiles, the
    edit session, kept answers) are dot-folders the viewer writes as it
    draws, whatever the panel does."""
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob('*')) if path.is_file()
            and not any(part.startswith('.') for part in path.relative_to(folder).parts)}


def test_a_tilted_planet_is_previewed_and_offered_to_the_rebuild(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    atlas_page.open_fixture_world()
    before = _hashes(world)
    atlas_page.open_world_tool('#btn-climate-lab')
    section = page.locator('#planet-whatif')
    expect(section).to_be_visible(timeout=30_000)
    tilt = page.locator('#planet-whatif-tilt')
    saved = json.loads((world / 'world_config.json').read_text(encoding='utf-8'))
    expect(tilt).to_have_value(f"{float(saved.get('axial_tilt_deg', 24.5)):g}")
    expect(page.locator('#btn-planet-whatif-rebuild')).to_be_hidden()

    posts = []
    page.on('request', lambda request: posts.append((request.url.rsplit('/', 1)[-1],
                                                     json.loads(request.post_data or '{}')))
            if request.method == 'POST' and ('/planet-whatif' in request.url
                                              or '/climate-apply' in request.url) else None)
    section.scroll_into_view_if_needed()
    with page.expect_response('**/planet-whatif', timeout=180_000) as answer:
        tilt.evaluate("node => { node.value = '50'; node.dispatchEvent(new Event('input', {bubbles: true}));"
                      " node.dispatchEvent(new Event('change', {bubbles: true})); }")
    assert answer.value.ok, answer.value.text()
    payload = answer.value.json()
    assert payload['fields']['axial_tilt_deg'] == 50
    expect(page.locator('#planet-whatif-tilt-value')).to_contain_text('50')
    result = page.locator('#planet-whatif-result')
    expect(result.locator('.planet-whatif-swipe img')).to_have_count(2)
    lines = result.locator('.planet-whatif-summary li')
    expect(lines.first).to_be_visible()
    assert lines.count() == len(payload['summary'])
    expect(page.locator('#planet-whatif-status')).to_contain_text('Nothing is saved')

    # The swipe moves the clip on the what-if picture; side by side shows both.
    swipe = result.locator('#planet-whatif-swipe')
    swipe.fill('20')
    assert 'inset(0px 0px 0px 20%)' in result.locator('.planet-whatif-then').evaluate(
        'node => getComputedStyle(node).clipPath')
    result.locator('[data-whatif-mode="side"]').click()
    expect(result.locator('.planet-whatif-pair img')).to_have_count(2)
    result.locator('[data-whatif-view="temperature"]').click()
    expect(result.locator('.climate-comparison-legend')).to_be_visible()
    page.wait_for_function("""() => [...document.querySelectorAll('#planet-whatif-result img')]
      .every(image => image.complete && image.naturalWidth > 0)""")

    # The rebuild is offered for exactly what was previewed, after a review.
    rebuild = page.locator('#btn-planet-whatif-rebuild')
    expect(rebuild).to_be_visible()
    rebuild.click()
    dialog = page.locator('#text-input-modal:not(.hidden)')
    dialog.wait_for(state='visible')
    assert 'planet you previewed' in page.locator('#text-input-title').inner_text()
    assert 'axial tilt' in page.locator('#text-input-description').inner_text()
    dialog.locator('button.btn[data-cancel-text-input]').click()
    dialog.wait_for(state='hidden')
    applies = [body for name, body in posts if name == 'climate-apply']
    assert applies == [{'changes': payload['fields'], 'preview': True}]

    # Nothing the world had saved was changed or removed. (Opening a world
    # draws derived files it lacks, such as its arms, in the background;
    # those are not the preview's.)
    after = _hashes(world)
    assert {name: after.get(name) for name in before} == before
    clipped = page.evaluate("""() => [...document.querySelectorAll(
        '#planet-whatif :is(button, label, output, figcaption, li, h5)')]
      .filter(node => node.offsetParent && node.scrollWidth > node.clientWidth + 1)
      .map(node => node.id || node.textContent.trim().slice(0, 40))""")
    assert clipped == []
    assert page.locator('#climate-lab-panel').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
