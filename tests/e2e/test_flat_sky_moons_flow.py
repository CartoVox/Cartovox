"""A flat world's Sky & planet setup takes moons and companion planets, saves
them, and maps them (web/sky-observatory.js, web/body-maps.js)."""
import shutil
import time

import pytest

pytestmark = pytest.mark.e2e


def _wait_until_built(page, world_id, timeout=300):
    """Ask until the Library lists the world as finished. Asked from here:
    `wait_for_function` takes an async function's promise for a yes at once,
    so the journey reloaded over a world still being built."""
    deadline = time.monotonic() + timeout
    while True:
        world = page.evaluate("""async id => (await (await fetch('/api/worlds')).json())
          .worlds.find(world => world.id === id) || null""", world_id)
        if world and world['ready']:
            return
        assert not world or world['project_status'] != 'failed', world
        assert time.monotonic() < deadline, world
        page.wait_for_timeout(500)


@pytest.mark.viewports('desktop')
def test_a_flat_world_gets_a_moon_and_maps_it(atlas_page, atlas_server):
    page = atlas_page.page
    started = page.evaluate("""async () => {
      const response = await fetch('/api/flat-world/build', {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name: 'Moonlit sheet', seed: 5, detail: 'sketch',
                              civilisation: 'none', generated_languages: 'no'})});
      return [response.status, await response.json()];
    }""")
    assert started[0] == 200, started
    world_id = started[1]['world_id']
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        _wait_until_built(page, world_id)
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
        page.wait_for_function("id => state.activeWorldId === id", arg=world_id)
        facts = page.locator('#flat-world-card-facts')
        toggle = page.locator('#btn-toggle-flat-world')
        if toggle.get_attribute('aria-pressed') == 'false':
            toggle.click()
        assert facts.locator('dt').filter(has_text="Moons in Sky setup").count() == 0
        atlas_page.open_world_tool("#btn-day-night")
        setup = page.locator('#sky-setup')
        setup.locator('fieldset').first.wait_for(state='attached', timeout=60000)
        # No orbit and no moon of its own: the seed, the moons, the planets.
        assert setup.locator('legend').all_text_contents() == ['Moons', 'Companion planets']
        assert setup.locator('[data-sky-setting]').evaluate_all(
            "inputs => inputs.map(input => input.dataset.skySetting)") == ['star_seed']
        assert page.locator('#sky-body-maps').is_hidden()
        add = setup.locator('[data-sky-add="moons"]')
        add.evaluate("button => button.click()")
        add.evaluate("button => button.click()")
        names = setup.locator('[data-sky-kind="moons"] [data-sky-body="name"]')
        assert [names.nth(i).input_value() for i in range(2)] == ['Moon', 'Moon 2']
        with page.expect_response(lambda r: '/observatory' in r.url and r.request.method == 'PATCH') as saved:
            page.locator('#sky-save').evaluate("button => button.click()")
        assert saved.value.ok, saved.value.text()
        assert [row['name'] for row in saved.value.json()['setup']['moons']] == ['Moon', 'Moon 2']
        count = facts.locator('dt:text-is("Moons in Sky setup") + dd')
        count.wait_for(state='attached')
        assert count.text_content() == '2'
        maps = page.locator('#sky-body-maps')
        maps.wait_for(state='visible')
        maps.click()
        pick = page.locator('#sky-bm-body')
        page.wait_for_function("() => document.querySelectorAll('#sky-bm-body option').length >= 2")
        assert pick.locator('option').all_text_contents()[:2] == ['Moon', 'Moon 2']
        page.wait_for_function("""() => { const canvas = document.getElementById('sky-bm-canvas');
          return canvas && canvas.width > 0 && canvas.checkVisibility(); }""", timeout=120000)
    finally:
        # Close the world first: the maps it drew may still be writing
        # into its folder, and a straggler must not fail the journey.
        atlas_page.leave()
        if (world_dir / 'flat_world.json').exists():
            shutil.rmtree(world_dir, ignore_errors=True)
