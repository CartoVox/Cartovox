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
    from test_environment_atlas_flow import _environment_fields
    from world.geologic_history import CycleConfig, GeologicCycle, GeologicHistory, save_history
    _environment_fields(atlas_page.server.world_dir)
    page = atlas_page.page
    page.evaluate('theme=>atlasAppSettings.set({appearance:{theme}})', theme)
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
