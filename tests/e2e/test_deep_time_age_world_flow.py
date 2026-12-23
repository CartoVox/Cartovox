"""Age my world: a built globe becomes a Deep Time history's first era, an
era of its future is kept, a new world is built from it, and the source
world is the same file for file at the end."""
import dataclasses
import hashlib
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _digest(folder: Path) -> dict:
    """Every saved file of a world, leaving out the viewer's own caches.

    An open world fills hidden caches (.geosites-cache, .deposits-cache,
    .map-tiles ...) as panels draw; they are not the world, and the unit
    test (tests/test_deep_time_age_world.py) hashes the whole folder
    around the job itself.
    """
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob('*'))
            if path.is_file() and not path.relative_to(folder).parts[0].startswith('.')}


def _built_world(viewport):
    from e2e.prebuilt import build_world
    from world.config import CONFIG
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    world_id = 'world_age_journey_' + viewport
    directory = Path(worlds_root()) / world_id
    cfg = dataclasses.replace(CONFIG, seed=7, width=192, height=96,
        out_dir=str(directory), moisture_iterations=40, current_iterations=60,
        erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=24)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    ensure_manifest(str(directory), world_id=world_id, seed=7,
                    name='Age Journey', project_status='completed')
    record_revision(str(directory), kind='generate', label='Age journey',
                    resolved_config=read_json(str(directory / 'world_config.json'), {}))
    rebuild_index()
    return world_id, directory


@pytest.mark.viewports('desktop', reason='one real history and one real build are the point')
def test_age_my_world_keeps_an_era_builds_a_new_world_and_leaves_the_source(atlas_page):
    page = atlas_page.page
    world_id, directory = _built_world(atlas_page.viewport['name'])
    atlas_page.reload()
    card = page.locator(f'#archive-grid [data-world-id="{world_id}"].card-media-open')
    card.wait_for()
    card.click()
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()
    before = _digest(directory)

    # "Age my world" from the command search opens Deep Time on this world.
    page.keyboard.press('ControlOrMeta+k')
    page.locator('.cmdk-input').fill('age my world')
    page.locator('.cmdk-row').filter(has_text='Age my world').first.click()
    panel = page.locator('#history-age-world')
    expect(panel).to_have_attribute('open', '')
    expect(page.locator('#history-age-world-select')).to_have_value(world_id)
    expect(page.locator('#history-age-world-note')).to_contain_text('as built is the first era')
    page.locator('#history-age-100').click()
    expect(page.locator('#history-age-100')).to_have_attribute('aria-checked', 'true')
    with page.expect_response('**/api/geologic-history/from-world') as pending:
        page.locator('#btn-age-world').click()
    assert pending.value.status == 202, pending.value.json()
    history_id = pending.value.json()['history_id']

    # The timeline shows the world's future, era 0 being the world itself.
    page.wait_for_function('(id) => state.activeGeologicHistory?.id === id', arg=history_id,
                           timeout=180_000)
    expect(page.locator('#history-run-status')).to_contain_text('Recorded', timeout=60_000)
    expect(page.locator('#history-run-status')).to_contain_text('as built')
    # The panel is ready to age it again, and no longer says it is running.
    expect(page.locator('#history-age-world-note')).to_contain_text('as built is the first era')
    expect(page.locator('#btn-age-world')).to_be_enabled()
    history = page.evaluate('state.activeGeologicHistory')
    assert [row['age_myr'] for row in history['snapshots']] == [float(age) for age in range(0, 101, 10)]
    assert history['aged_from']['world_id'] == world_id
    assert history['aged_from']['fidelity']['era0_land_iou'] == 1.0
    timeline = page.locator('#history-timeline')
    timeline.evaluate("el => {el.value='0'; el.dispatchEvent(new Event('input'));}")
    expect(page.locator('#history-age')).to_have_text('0 million years')
    expect(page.locator('#history-relative')).to_have_text('Age Journey as built')

    # Keep an era of its future and build a new world from it.
    timeline.evaluate("el => {el.value='5'; el.dispatchEvent(new Event('input'));}")
    expect(page.locator('#history-age')).to_have_text('50 million years')
    with page.expect_response(f'**/api/geologic-history/{history_id}/select') as kept:
        page.locator('#btn-select-era').click()
    assert kept.value.status == 200
    expect(page.locator('#btn-promote-era')).to_be_enabled()
    page.evaluate("""() => {
      const tier = document.querySelector('input[name="header-tier"][value="sketch"]');
      tier.checked = true; tier.dispatchEvent(new Event('change', {bubbles: true}));
      const atlas = document.getElementById('header-atlas');
      atlas.checked = false; atlas.dispatchEvent(new Event('change', {bubbles: true}));
    }""")
    page.locator('#btn-promote-era').click()
    page.locator('#history-world-name').fill('Age Journey Future')
    with page.expect_response('**/api/generate') as started:
        page.locator('#text-input-submit').click()
    assert started.value.status < 300, started.value.json()
    new_id = started.value.json()['world_id']
    assert new_id != world_id
    page.locator('#btn-view-generated-world').wait_for(state='visible', timeout=300_000)

    from world.manifest import read_json
    from world.paths import worlds_root
    built = Path(worlds_root()) / new_id
    if not built.exists():
        # The first build names the folder (world/world_move.py).
        built = next(path for path in Path(worlds_root()).iterdir()
                     if (read_json(str(path / 'world.json'), {}) or {}).get('id') == new_id)
    assert (built / 'world_data.npz').is_file()
    config = read_json(str(built / 'world_config.json'), {})
    assert config['geologic_foundation_path'] == 'geologic_foundation.json'
    foundation = read_json(str(built / 'geologic_foundation.json'), {})
    assert foundation['selected_age_myr'] == 50.0
    # The source world is exactly as it was: no saved file changed or went
    # missing.  The Maps panel may still write continent records, which are
    # a pure function of the saved world (world/continents.py), as it lists
    # the continents of the open world.
    after = _digest(directory)
    assert {name: after.get(name) for name in before} == before
    assert all(name.startswith('continents/') and name.endswith('/continent.json')
               for name in set(after) - set(before)), sorted(set(after) - set(before))
