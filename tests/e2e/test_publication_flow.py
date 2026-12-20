"""The author can explore the map while the library is still being written."""
import threading

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", "laptop", "minimum", reason="the publication controls must fit beside the map")
def test_write_library_while_map_is_open(atlas_page, monkeypatch):
    from world import publication_work

    # Keep the tail open across the test, exercising the real head, polling,
    # pause and resume routes without holding a simulation in memory.
    progress = {'state': 'writing', 'pending': ['goods', 'cities', 'vault']}

    def status(_directory, action=None):
        if action:
            progress['state'] = {'pause': 'paused', 'resume': 'writing'}[action]
        return dict(progress)

    ready = threading.Event()
    waiting = threading.Event()

    def wait(_directory):
        waiting.set()
        return ready.wait(30)

    monkeypatch.setattr(publication_work, 'wait', wait)
    monkeypatch.setattr(publication_work, 'status', status)
    page = atlas_page.page
    german = atlas_page.viewport["name"] == "minimum"
    if german:
        atlas_page.set_theme("light")
        page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    try:
        atlas_page.open_fixture_world()
        strip = page.locator('#publication-strip')
        toggle = strip.get_by_role('button')
        expect(strip).to_contain_text('Kompendium' if german else 'Compendium')
        assert strip.evaluate('el => el.scrollWidth <= el.clientWidth')
        toggle.click()
        expect(strip).to_contain_text('Das Speichern pausiert' if german else 'Writing is paused')
        toggle.click()
        expect(strip).to_contain_text('Noch in Arbeit' if german else 'Still writing')
        # Opening the map needs no library lease. Reading the Gazetteer
        # does, and resumes when its inputs have been written.
        page.evaluate("""() => {
          window.testGazetteer = fetch('/api/worlds/' + state.activeWorldId + '/gazetteer')
            .then(response => response.status);
        }""")
        assert waiting.wait(5)
    finally:
        ready.set()
    assert page.evaluate('() => window.testGazetteer') == 200
    progress['state'] = 'complete'
    expect(strip).to_be_hidden(timeout=15000)
    atlas_page.wait_for_map_ready()


@pytest.mark.viewports("desktop", "minimum", reason="single sheet controls in the wide and stacked readers")
def test_only_the_requested_plate_is_drawn(atlas_page):
    import json
    import re

    page, world = atlas_page.page, atlas_page.server.world_dir
    fields = (world/'world_data.npz').read_bytes()
    config_path = world/'world_config.json'
    config = json.loads(config_path.read_text())
    config.update(plate_width_world=480, atlas_supersample=1, atlas_memory_guard=False)
    config_path.write_text(json.dumps(config))
    summary_path = world/'world_summary.json'
    summary = json.loads(summary_path.read_text())
    summary['atlas_render'] = dict(on_demand=True, available_later=True,
                                   selection={'label_output': 'named'}, deferred=[
        dict(file=key, title=title, kind='world', mode='world', region=None, width_px=480)
        for key, title in [('one', 'First view'), ('two', 'Second view')]])
    summary_path.write_text(json.dumps(summary))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    page.locator('#deferred-atlas-plate').select_option('two')
    assert not list((world/'plates').glob('two.*'))
    with page.expect_response('**/atlas/render-deferred') as response:
        page.locator('#btn-open-deferred-plate').click()
    assert response.value.request.post_data_json["only_plate"] == 'two'
    page.wait_for_function("""() =>
      document.getElementById('generation-modal').dataset.interactionState === 'completed'
      && !state.isGenerating
    """, timeout=60_000)
    page.locator('#btn-close-modal').click()
    expect(page.locator('#atlas-plate-img')).to_have_attribute('src', re.compile(r'/two\.'))
    later = json.loads(summary_path.read_text())['atlas_render']['deferred']
    assert [plate['file'] for plate in later] == ['one']
    assert not list((world/'plates').glob('one.*'))
    assert (world/'world_data.npz').read_bytes() == fields
