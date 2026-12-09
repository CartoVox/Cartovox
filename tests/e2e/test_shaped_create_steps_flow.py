"""The shaped worlds' Create doors at Ring Create's depth
(docs/design/shaped-create-audit-2026-12-07.md).

The flat world and the doughnut planet walk the same five steps as the
ringworld (web/planar-steps.js): Next checks a step's own fields, Build
sums up every step with the way back to it, and each control says what it
does in a line under it. Beside every step the shape is drawn as it is set
(web/shape-previews.js): the flat sheet with its edge, the sun's path and
the reach of its light; the doughnut to scale from above and side on. The
disc's sheet draws its climate rings hub to rim from the plan's own rings.

Nothing here builds a world: the builds are the flat and doughnut journeys'
(test_flat_workshop.py, test_torus_flow.py)."""
import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def _current(dialog):
    return dialog.locator('.ring-steps-bar [data-step-state="current"]').get_attribute('data-ring-step')


def _fits(page, selector):
    """The sheet does not scroll sideways and every step's way on is on screen."""
    assert page.evaluate("""selector => {
      const sheet = document.querySelector(selector);
      return sheet.scrollWidth <= sheet.clientWidth + 1;
    }""", selector)
    rows = scan(page)
    assert not rows, format_rows(rows)


def test_the_flat_world_walks_steps_beside_its_sheet(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'flat')
    dialog = page.locator('#flat-world-dialog')
    expect(dialog.locator('.ring-steps-bar li')).to_have_count(5)
    assert _current(dialog) == 'sheet'
    # The app-wide Back (#app-back) rides over open dialogs; the step Back is in the form.
    expect(dialog.locator('form').get_by_role('button', name='Back', exact=True)).to_be_hidden()
    expect(dialog.get_by_role('button', name='Next: Sun & climate →')).to_be_visible()
    sheet = dialog.locator('.shape-preview svg.shape-preview-svg')
    expect(sheet).to_be_visible()
    expect(sheet.locator('rect.shape-preview-night')).to_have_count(1)
    expect(sheet.locator('circle.shape-preview-sun')).to_have_count(1)
    # Every control explains itself under it.
    hints = dialog.locator('.planar-hint')
    assert hints.count() >= 15
    expect(dialog.locator('label:has([name=flat_outline]) .planar-hint')).to_be_visible()
    _fits(page, '#flat-world-dialog')

    # A preset redraws the sheet: an ellipse under two suns. Each preset is
    # a small picture under the menu too, and choosing one chooses it there.
    pictures = dialog.locator('.shape-preset-pictures button')
    expect(pictures).to_have_count(5)
    twins = pictures.filter(has_text='Twin-sun basin')
    expect(twins.locator('ellipse.shape-preview-night')).to_have_count(1)
    expect(twins.locator('circle.shape-preview-sun')).to_have_count(2)
    expect(pictures.filter(has_text='Continental')).to_have_attribute('aria-pressed', 'true')
    twins.click()
    expect(dialog.get_by_role('combobox', name='Preset', exact=True)).to_have_value('twins')
    expect(twins).to_have_attribute('aria-pressed', 'true')
    expect(sheet.locator('ellipse.shape-preview-night')).to_have_count(1)
    expect(sheet.locator('circle.shape-preview-sun')).to_have_count(2)
    # Next checks this step's own fields and stays on it.
    width = dialog.locator('[name=flat_width_km]')
    width.fill('10')
    dialog.get_by_role('button', name='Next: Sun & climate →').click()
    assert _current(dialog) == 'sheet'
    assert not width.evaluate('field => field.validity.valid')
    width.fill('9000')
    dialog.get_by_role('button', name='Next: Sun & climate →').click()
    assert _current(dialog) == 'light'
    # A sun standing still has no season swing and no path; the reading says so.
    dialog.locator('[name=flat_sun]').select_option('fixed')
    expect(dialog.locator('label:has([name=flat_season_swing])')).to_be_hidden()
    expect(sheet.locator('circle.shape-preview-sun')).to_have_count(1)
    expect(sheet.locator('circle.shape-preview-path')).to_have_count(0)
    expect(dialog.locator('.shape-preview .ring-stage-reading')).to_contain_text('The sun stands over the middle')

    # Build sums up every step, each with the way back to it.
    ring_step(dialog, 'build')
    summary = dialog.locator('.ring-summary')
    expect(summary.locator('dt')).to_have_count(4)
    expect(summary).to_contain_text('9,000 × 4,000 km')
    expect(dialog.locator('#flat-world-build')).to_be_visible()
    _fits(page, '#flat-world-dialog')
    summary.get_by_role('button', name='Change Shape & edge').click()
    assert _current(dialog) == 'sheet'
    assert width.input_value() == '9000'
    dialog.get_by_role('button', name='Close Flat world').click()


def test_the_doughnut_walks_steps_beside_its_shape(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'torus')
    dialog = page.locator('#torus-dialog')
    expect(dialog.locator('.ring-steps-bar li')).to_have_count(5)
    assert _current(dialog) == 'shape'
    shape = dialog.locator('.shape-preview svg.shape-preview-svg')
    expect(shape).to_be_visible()
    # Side on, the Earthlike torus's tube is 141% wider than tall.
    tube = shape.locator('ellipse').first

    def wide_by():
        return float(tube.get_attribute('rx')) / float(tube.get_attribute('ry'))
    assert wide_by() == pytest.approx(2.41, abs=0.02)
    hole = shape.locator('circle.shape-preview-hole')
    earthlike_hole = float(hole.get_attribute('r'))
    _fits(page, '#torus-dialog')
    # The thin ring: a big hole, a round tube, chosen from its picture.
    pictures = dialog.locator('.shape-preset-pictures button')
    expect(pictures).to_have_count(4)
    pictures.filter(has_text='Thin ring').click()
    expect(dialog.locator('[name=torus_preset]')).to_have_value('thin')
    assert float(hole.get_attribute('r')) > 3 * earthlike_hole
    assert wide_by() == pytest.approx(1.06, abs=0.02)
    # An Advanced field that is wrong is brought back to be shown.
    ring_step(dialog, 'terrain')
    dialog.locator('[name=controls]').select_option('advanced')
    dialog.locator('[name=max_orogeny_m]').fill('20')
    dialog.locator('[name=controls]').select_option('simple')
    ring_step(dialog, 'shape')
    ring_step(dialog, 'build')
    dialog.locator('[type=submit]').click()
    assert _current(dialog) == 'terrain'
    expect(dialog.locator('[name=max_orogeny_m]')).to_be_visible()
    dialog.locator('[name=max_orogeny_m]').fill('6100')
    ring_step(dialog, 'build')
    summary = dialog.locator('.ring-summary')
    expect(summary.locator('dt')).to_have_count(4)
    expect(summary).to_contain_text('Thin ring')
    expect(summary).to_contain_text('R / r 8')
    _fits(page, '#torus-dialog')
    dialog.get_by_role('button', name='Close Doughnut planet workshop').click()



@pytest.mark.parametrize("shape,selector,story,settings", [
    ("flat", "#flat-world-dialog", "a flat world with a wall of ice at the edge",
     {"flat_edge": "walled"}),
    ("torus", "#torus-dialog", "a doughnut with fast spin and long seasons",
     {"torus_spin_hours": "2", "torus_year_earth_days": "900"}),
    ("ringworld", "#ringworld-dialog", "a cold ring with a dim sun and several moons",
     {"brightness": "400", "stellar_irradiance_wm2": "400"}),
])
def test_workshop_reads_words_and_keeps_authored_choices(atlas_page, shape, selector, story, settings):
    page = atlas_page.page
    open_library_shape(page, shape)
    dialog = page.locator(selector)
    first_step = _current(dialog)
    box = dialog.locator(".workshop-story")
    box.locator("summary").click()
    use = box.get_by_role("button", name="Use description")
    expect(use).to_be_disabled()
    box.get_by_role("textbox").fill(story)
    use.click()
    expect(box.get_by_role("status")).to_contain_text("Settings from your words")
    for name, value in settings.items():
        expect(dialog.locator(f"[name={name}]")).to_have_value(value)
    if shape == "flat":
        expect(box.get_by_role("status")).to_contain_text("No workshop setting for: ice")
        dialog.locator(".shape-preset-pictures button").filter(has_text="Continental").click()
        use.click()
        expect(box.get_by_role("status")).to_contain_text("Kept your settings")
        expect(dialog.locator("[name=flat_edge]")).to_have_value("sea")
    elif shape == "ringworld":
        expect(box.get_by_role("status")).to_contain_text("No workshop setting for: several moons")
        ring_step(dialog, "light")
        expect(box).to_be_hidden()
        dialog.locator("[name=brightness]").select_option("1000")
        ring_step(dialog, first_step)
        use.click()
        expect(box.get_by_role("status")).to_contain_text("Kept your settings")
        expect(dialog.locator("[name=stellar_irradiance_wm2]")).to_have_value("1000")
    else:
        ring_step(dialog, "sun")
        dialog.locator("[name=torus_year_earth_days]").fill("600")
        ring_step(dialog, first_step)
        use.click()
        expect(box.get_by_role("status")).to_contain_text("Kept your settings for: long seasons")
        expect(dialog.locator("[name=torus_year_earth_days]")).to_have_value("600")
    box.get_by_role("textbox").fill(" ")
    expect(use).to_be_disabled()
    expect(box.get_by_role("status")).to_have_text("")


def test_the_disc_draws_its_climate_rings(atlas_page):
    page = atlas_page.page
    open_library_shape(page, 'disc')
    preview = page.locator('#disc-preview')
    rings = preview.locator('svg.shape-preview-svg')
    expect(rings).to_be_visible(timeout=30000)
    # The default disc: polar at the hub, warm toward the rim, the sun on
    # its path over the warmest ring.
    key = page.locator('#disc-preview-key li')
    expect(key.first).to_have_text('Polar')
    innermost = rings.locator('circle[class^="shape-preview-zone-"]').last
    expect(innermost).to_have_class('shape-preview-zone-polar')
    expect(rings.locator('circle.shape-preview-path')).to_have_count(1)
    # A sun over the hub warms the hub and stands there.
    page.locator('label:has(#disc-sun-hub)').click()
    expect(innermost).to_have_class('shape-preview-zone-tropical', timeout=15000)
    expect(rings.locator('circle.shape-preview-path')).to_have_count(0)
    expect(rings.locator('circle.shape-preview-edge-band')).to_have_count(1)
    page.locator('#disc-edge').select_option('ice')
    expect(rings.locator('circle.shape-preview-edge-ice')).to_have_count(1, timeout=15000)
    # Two faces: each its own light, said in the key.
    page.locator('#disc-face-count').select_option('two')
    expect(page.locator('#disc-preview-key')).to_contain_text('Two faces', timeout=15000)
    rows = scan(page)
    assert not rows, format_rows(rows)


def test_the_disc_takes_a_land_share_and_a_seed(atlas_page):
    """Blank, the disc is asked for as it always was; a land share and a
    seed go with Make the disc, and one out of range is shown, not sent."""
    page = atlas_page.page
    sent = []

    def grab(route):
        sent.append(route.request.post_data_json)
        route.fulfill(status=400, json={'error': 'Held by the journey'})
    page.route('**/api/region-world/host', grab)
    open_library_shape(page, 'disc')
    make = page.locator('#btn-region-find')
    make.wait_for(state='visible')
    land = page.get_by_role('spinbutton', name='Land share')
    seed = page.get_by_role('spinbutton', name='Seed')
    expect(land).to_have_value('')
    expect(seed).to_have_value('')
    expect(page.locator('#disc-land-note')).to_be_visible()
    # The plan is read first (a plan read later clears the line's error).
    expect(page.locator('#disc-preview svg.shape-preview-svg')).to_be_visible(timeout=30000)
    with page.expect_response('**/api/region-world/host'):
        make.click()
    expect(page.locator('#region-describe-status')).to_have_text('Held by the journey')
    assert 'seed' not in sent[-1] and 'target_land_fraction' not in sent[-1]['disc']
    land.fill('0.95')
    make.click()
    assert not land.evaluate('field => field.validity.valid')
    assert len(sent) == 1
    land.fill('0.45')
    seed.fill('4242')
    with page.expect_response('**/api/region-world/host'):
        make.click()
    assert len(sent) == 2
    assert sent[-1]['seed'] == 4242 and sent[-1]['disc']['target_land_fraction'] == 0.45
    # Each held request is reported in the console once, the last a moment
    # after its response.
    message = 'Failed to load resource: the server responded with a status of 400 (Bad Request)'
    errors = atlas_page.failures.console_errors
    for _ in range(100):
        if errors.count(message) >= len(sent):
            break
        page.wait_for_timeout(50)
    assert errors.count(message) == len(sent)
    for _ in sent:
        errors.remove(message)
    rows = scan(page)
    assert not rows, format_rows(rows)
