"""Downloaded sheets and VTT facts agree with the selected picture paths."""
from tests.e2e.map_shell import open_world_export_formats
import hashlib
import json
import os
from pathlib import Path
import zipfile

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('mode', ['world', 'unrefined', 'refined'])
def test_downloaded_river_notes_follow_drawn_paths(atlas_page, tmp_path, mode):
    from world import hex_map
    from world.regional_projects import save_regional_projects, update_regional_projects
    root = atlas_page.server.world_dir
    if mode != 'world':
        save_regional_projects(str(root), {'projects': [dict(
            id='west', title='Western reach', center={'lat':0, 'lon':-40}, radius_km=1800, pins=[])]})
        if mode == 'refined':
            update_regional_projects(str(root), {'action':'refine', 'project_id':'west', 'factor':4})
    source_files = ('world_data.npz', 'hydrology_graph.json', 'regional_projects.json')
    before = {name: hashlib.sha256((root/name).read_bytes()).hexdigest()
              for name in source_files if (root/name).is_file()}
    page = atlas_page.page
    atlas_page.open_fixture_world()
    downloaded = {}
    for kind in ('sheet', 'dd2vtt'):
        open_world_export_formats(page)
        page.locator('#btn-dl-hexcrawl').click()
        expect(page.locator('#hexcrawl-modal')).to_be_visible()
        page.locator('#hexcrawl-region').select_option('world' if mode == 'world' else 'child:west')
        page.locator('#hexcrawl-size').fill('1800' if mode == 'world' else '300')
        page.locator('#hexcrawl-format').select_option(kind)
        if kind != 'sheet':
            page.locator('#hexcrawl-pixels').select_option('2048')
        expect(page.locator('#btn-hexcrawl-export')).to_be_enabled()
        with page.expect_download(timeout=120_000) as download:
            page.locator('#btn-hexcrawl-export').click()
        target = tmp_path / (kind+'.zip')
        download.value.save_as(str(target))
        expect(page.locator('#hexcrawl-modal')).to_be_hidden()
        with zipfile.ZipFile(target) as bundle:
            downloaded[kind] = json.loads(bundle.read('hexes.json'))
    sheet = downloaded['sheet']
    read = hex_map.Reading(str(root), sheet['size_km'], sheet['region'],
                           project_id='' if mode == 'world' else 'west')
    wanted = {key for river in read.rivers() for key in river['hexes']}
    for sheet in downloaded.values():
        assert {(c['column']-1, c['row']-1) for c in sheet['hexes'] if c['river']} == wanted
    assert {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in before} == before
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    if os.environ.get('ATLAS_HEX_RIVER_EVIDENCE_DIR'):
        evidence = Path(os.environ['ATLAS_HEX_RIVER_EVIDENCE_DIR'])
        evidence.mkdir(parents=True, exist_ok=True)
        name = atlas_page.viewport['name'] + '-' + mode
        page.screenshot(path=str(evidence / (name + '.png')))
        (evidence / (name + '.json')).write_text(json.dumps(dict(
            source_sha256=before, selected_paths=read.rivers(), river_hexes=sorted(wanted),
            downloads={kind: hashlib.sha256((tmp_path/(kind+'.zip')).read_bytes()).hexdigest()
                       for kind in downloaded},
            source_unchanged=True, sheet_vtt_paths_equal=True), indent=2))
