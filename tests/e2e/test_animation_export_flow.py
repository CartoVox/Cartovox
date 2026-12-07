"""Export actual saved sources through all three animation disclosures."""
import hashlib
import os
from pathlib import Path
from urllib.parse import urljoin

from PIL import Image
import pytest

from axe_probe import audit

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_saved_sources_export_gif_and_mp4_with_recovery(atlas_page, tmp_path, theme):
    from environment_atlas_helpers import _environment_fields
    from world.geologic_history import CycleConfig, GeologicCycle, GeologicHistory, save_history
    _environment_fields(atlas_page.server.world_dir)
    page = atlas_page.page
    atlas_page.set_theme(theme)
    history_id = 'history_animation_' + atlas_page.viewport['name']
    directory = atlas_page.server.data_root / 'worlds/.geologic-history' / history_id
    cfg = CycleConfig(seed=7, width=96, height=48, duration_myr=300)
    cycle = GeologicCycle(cfg)
    snapshots = [cycle._snapshot()]
    for _ in range(3):
        cycle.step()
        snapshots.append(cycle._snapshot())
    save_history(GeologicHistory(cfg, snapshots), str(directory), selected_age_myr=0)
    archives = [atlas_page.server.world_dir / 'world_data.npz', directory / 'history_data.npz']
    before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in archives]
    atlas_page.open_fixture_world()
    page.evaluate("switchTab('history')")
    page.locator('#history-frame').wait_for(state='visible')
    page.wait_for_function('id=>state.activeGeologicHistory?.id===id', arg=history_id)
    for source in ['history', 'weather', 'realm']:
        if source == 'weather':
            page.evaluate("switchTab('studio')")
            atlas_page.open_world_tool('#btn-weather-year')
            page.wait_for_function("document.querySelector('#weather-year-layer option[value=rain]')")
            page.locator('#weather-year-layer').select_option('rain')
        elif source == 'realm':
            page.evaluate("""async()=>{
              const response=await fetch('/api/worlds/world_professionalization/historical-map',{
                method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({
                  action:'set_realm_growth',realm_growth:{enabled:true,start_year:-100,end_year:100}})});
              const data=await response.json();if(!response.ok)throw Error(data.error);
              await switchTab('chronicle');
            }""")
            page.locator('#tab-chronicle.active').wait_for(state='visible')
        root_id = source + '-animation-export'
        root = page.locator('#' + root_id)
        root.locator('summary').click()
        page.locator('#' + root_id + '-width').select_option('640')
        page.locator('#' + root_id + '-frames').fill('4')
        for fmt in ['gif', 'mp4']:
            page.locator('#' + root_id + '-format').select_option(fmt)
            page.locator('#' + root_id + '-start').click()
            download = page.locator('#' + root_id + '-download')
            download.wait_for(state='visible', timeout=15000)
            assert 'Ready' in root.locator('[data-animation-status]').inner_text()
            assert root.locator('[data-animation-stop]').is_hidden()
            with page.expect_download() as event:
                download.click()
            output = tmp_path / (source + '.' + fmt)
            event.value.save_as(str(output))
            if fmt == 'gif':
                with Image.open(output) as image:
                    assert image.n_frames == 4 and image.info['loop'] == 0
            else:
                import cv2
                capture = cv2.VideoCapture(str(output))
                assert capture.read()[0] and int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) == 4
                capture.release()
            info = page.request.get(urljoin(page.url, root.locator('[data-animation-info]').get_attribute('href'))).json()
            assert info['frames'] == 4 and info['format'] == fmt
        path = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', '/tmp/cartovox-animation-artifacts'))
        audit(page, path / f'{source}-{theme}-{atlas_page.viewport["name"]}' / 'axe.json')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        root.locator('summary').click()
        root.locator('summary').click()
        root.locator('[data-animation-download]').wait_for(state='visible')
        assert not root.locator('[data-animation-start]').is_disabled()
    assert [hashlib.sha256(path.read_bytes()).hexdigest() for path in archives] == before


def test_deep_time_share_is_beside_play_and_findable_by_timelapse(atlas_page, tmp_path):
    from dataclasses import replace
    from io import BytesIO
    from playwright.sync_api import expect
    from world.geologic_history import CycleConfig, GeologicCycle, save_history
    from world.manifest import atomic_write_json

    page = atlas_page.page
    history_id = 'history_shared_playback'
    directory = atlas_page.server.data_root / 'worlds/.geologic-history' / history_id
    cfg = replace(CycleConfig(), width=48, height=24, duration_myr=80,
                  snapshot_interval_myr=20, n_plates=5)
    history = GeologicCycle(cfg).run()
    manifest = save_history(history, str(directory))
    manifest['snapshots'][2]['events_since_previous_snapshot']['opened_rift'] = 0
    manifest['snapshots'][3]['events_since_previous_snapshot']['opened_rift'] = 4
    manifest_path = directory / 'history.json'
    atomic_write_json(str(manifest_path), manifest)
    before = manifest_path.read_bytes()

    atlas_page.reload()
    page.keyboard.press('ControlOrMeta+k')
    page.locator('.cmdk-input').fill('timelapse')
    page.locator('.cmdk-row', has_text='Export a Deep Time video or GIF').click()
    panel = page.locator('#history-animation-export')
    expect(panel).to_be_visible()
    expect(panel).to_have_attribute('open', '')
    assert panel.evaluate("panel => panel.previousElementSibling.id === 'history-play-toggle'")
    expect(panel.locator('[data-animation-format]')).to_have_value('mp4')
    expect(panel.locator('[data-animation-width]')).to_have_value('1280')
    expect(panel.locator('[data-animation-frames]')).to_have_value('96')
    expect(panel.locator('[data-animation-fps]')).to_have_value('8')
    panel.get_by_label('Include timeline event captions').check()
    panel.locator('[data-animation-frames]').fill('4')
    panel.locator('[data-animation-start]').click()
    video = panel.locator('[data-animation-download][href$="animation.mp4"]')
    expect(video).to_be_visible(timeout=30_000)
    response = page.request.get(urljoin(page.url, video.get_attribute('href')))
    assert response.ok
    video_file = tmp_path / 'deep-time.mp4'
    video_file.write_bytes(response.body())
    import cv2
    capture = cv2.VideoCapture(str(video_file))
    try:
        assert capture.read()[0] and int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) == 4
    finally:
        capture.release()

    panel.locator('[data-animation-format]').select_option('gif')
    panel.locator('[data-animation-start]').click()
    download = panel.locator('[data-animation-download]')
    expect(download).to_be_visible(timeout=30_000)
    response = page.request.get(urljoin(page.url, download.get_attribute('href')))
    assert response.ok
    with Image.open(BytesIO(response.body())) as image:
        assert image.n_frames == 4 and image.size == (1280, 752)
    details = page.request.get(urljoin(page.url, panel.locator('[data-animation-info]').get_attribute('href'))).json()
    sampled = details['options']['snapshots']
    assert [row['age_myr'] for row in sampled] == [0, 20, 40, 80]
    assert 'Rifts open in the continental crust.' in sampled[-1]['event_captions']
    assert manifest_path.read_bytes() == before
