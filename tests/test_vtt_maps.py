"""Native hex geometry and saved regional-reference VTT packaging."""
import base64
import io
import json
from pathlib import Path
import shutil
import zipfile

import numpy as np
from PIL import Image
import pytest

from professionalization_world import build_professionalization_world
from world import vtt_maps, hexcrawl, hex_map

BOUNDS = dict(north=20, south=-20, west=-30, east=30)


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    root = build_professionalization_world(tmp_path / 'worlds')
    from world.manifest import record_revision
    record_revision(str(root), kind='generate', label='VTT fixture', resolved_config={})
    (root / 'projection_sources').mkdir()
    shutil.copyfile(root / '01_relief.png', root / 'projection_sources/01_relief.png')
    return root


def bundle(root, kind='foundry', **kwargs):
    return vtt_maps.build(root, kind, 500, BOUNDS, options=dict(long_side=2048, compass=False), **kwargs)


def test_native_hex_centres_notes_and_background_share_the_grid(saved, monkeypatch):
    monkeypatch.setattr('generate.build_world', lambda *_args, **_kwargs: pytest.fail('No simulation'))
    before = (saved / 'world_data.npz').read_bytes()
    data, meta = bundle(saved)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        prefix = next(name for name in archive.namelist() if name.endswith('/module.json')).split('/')[0]
        manifest = json.loads(archive.read(prefix + '/module.json'))
        content = json.loads(archive.read(prefix + '/content.json'))
        assert 'verified' not in manifest['compatibility']
        assert archive.testzip() is None
        scene = content['scenes'][0]['document']
        with Image.open(io.BytesIO(archive.read(prefix + '/map.png'))) as image:
            assert image.size == (scene['width'], scene['height'])
        sheet = json.loads(archive.read(prefix + '/hexes.json'))
    assert scene['grid'] == dict(type=2, size=meta['hex_width_px'], distance=500, units='km', alpha=0)
    assert scene['padding'] == 0 and 'shiftX' not in scene and not scene['walls'] and not scene['lights']
    rows = {row['hex']:row for row in sheet['hexes']}
    for note in scene['notes']:
        cell = rows[note['text']]; c, r = cell['column'] - 1, cell['row'] - 1
        assert note['x'] == pytest.approx((c + .5 * (r % 2) + .5) * scene['grid']['size'])
        assert note['y'] == pytest.approx((r * 1.5 + 1) * scene['grid']['size'] / np.sqrt(3))
        assert 0 <= note['x'] < scene['width'] and 0 <= note['y'] < scene['height']
    assert meta['first_hex_centre_px'] == [meta['hex_width_px'] / 2, meta['hex_radius_px']]
    assert len(content['journals']) == len(sheet['hexes']) + 1
    assert all(row['ownership'] == {'default':0} for row in content['journals'])
    assert (saved / 'world_data.npz').read_bytes() == before


@pytest.mark.parametrize('grid, foundry_type', [('flat', 4), ('square', 1)])
def test_a_flat_top_or_square_hexcrawl_keeps_its_grid_in_foundry(saved, grid, foundry_type):
    data, meta = vtt_maps.build(saved, 'foundry', 500, BOUNDS,
                                options=dict(long_side=2048, compass=False, grid=grid, numbering='letters'))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        prefix = next(name for name in archive.namelist() if name.endswith('/module.json')).split('/')[0]
        scene = json.loads(archive.read(prefix + '/content.json'))['scenes'][0]['document']
        sheet = json.loads(archive.read(prefix + '/hexes.json'))
    assert scene['grid']['type'] == foundry_type and scene['grid']['size'] == meta['hex_width_px']
    assert sheet['grid'] == grid and sheet['hexes'][0]['hex'] == 'A01'
    rows = {row['hex']: row for row in sheet['hexes']}
    for note in scene['notes']:
        cell = rows[note['text']]
        assert (note['x'], note['y']) == pytest.approx(
            hex_map.cell_centre(grid, cell['column'] - 1, cell['row'] - 1, meta['hex_width_px']))
    assert meta['first_hex_centre_px'] == pytest.approx(list(hex_map.cell_centre(grid, 0, 0, meta['hex_width_px'])))


def test_universal_vtt_embeds_exact_image_and_exposes_hex_calibration_limits(saved):
    data, meta = bundle(saved, 'dd2vtt')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        uvtt = json.loads(archive.read('map.dd2vtt'))
        assert base64.b64decode(uvtt['image'], validate=True) == archive.read('map.png')
        assert uvtt['resolution']['pixels_per_grid'] == meta['hex_width_px']
        with Image.open(io.BytesIO(base64.b64decode(uvtt['image']))) as image:
            assert uvtt['resolution']['map_size']['x'] * meta['hex_width_px'] == image.width
        assert uvtt['format'] == .3 and not uvtt['line_of_sight'] and not uvtt['lights']
        assert b'UVTT cannot declare hex orientation' in archive.read('README.txt')
        assert json.loads(archive.read('grid.json'))['orientation'] == 'pointy-top'


@pytest.mark.parametrize('reference', [False, True])
def test_atlas_map_collection_keeps_geographic_notes_without_inventing_walls(saved, reference):
    from world.regional_projects import save_regional_projects
    from world.atlas_vtt_import import inspect
    save_regional_projects(str(saved), dict(projects=[dict(id='east', title='Eastern reach',
        view='relief', center={'lat':0, 'lon':179}, radius_km=1800,
        pins=[dict(id='gate', title='Gate', summary='GM secret', lat=0, lon=-179)])]))
    before = (saved / 'world_data.npz').read_bytes()
    data, meta = (vtt_maps.build(saved, 'atlas', project_id='east', reference=True) if reference else bundle(saved, 'atlas'))
    report = inspect(base64.b64encode(data).decode())
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        scene = json.loads(archive.read('files/' + report['scenes'][0]['path']))['state']
        assert not scene['grid']['enabled'] and not scene['objects']['walls'] and not scene['objects']['lights']
        assert scene['objects']['pins']
        for pin in scene['objects']['pins'].values():
            assert 0 <= pin['x'] < meta['width_px'] and 0 <= pin['y'] < meta['height_px']
            assert pin['gmOnly'] and archive.read('files/' + pin['notePath'])
        with Image.open(io.BytesIO(archive.read('files/' + scene['background']))) as image:
            assert image.size == (meta['width_px'], meta['height_px'])
        assert b'gridless' in archive.read('README.txt')
    assert (saved / 'world_data.npz').read_bytes() == before


@pytest.mark.parametrize('kind', ['dd2vtt', 'foundry'])
def test_saved_child_reference_uses_exact_bounds_and_remains_gridless(saved, kind):
    from world.regional_projects import save_regional_projects
    save_regional_projects(str(saved), dict(projects=[dict(id='east', title='Eastern reach',
        view='relief', center={'lat':0, 'lon':179}, radius_km=1800,
        pins=[dict(id='gate', title='Gate', summary='GM secret', lat=0, lon=-179)])]))
    data, meta = vtt_maps.build(saved, kind, project_id='east', reference=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if kind == 'foundry':
            name = next(n for n in archive.namelist() if n.endswith('/content.json'))
            content = json.loads(archive.read(name)); scene = content['scenes'][0]['document']
            assert scene['grid']['type'] == 0 and scene['grid']['units'] == 'px'
            gate = next(row for row in scene['notes'] if row['key'] == 'region-pin:gate')
            expected = vtt_maps.point(0, -179, meta['bounds'], scene['width'], scene['height'])
            assert (gate['x'], gate['y']) == expected
        else:
            assert b'gridless mode' in archive.read('README.txt')
            content = json.loads(archive.read('pins.json'))
            assert any(row['key'] == 'region-pin:gate' for row in content['pins'])
    assert meta['bounds'][3] > 180 and meta['reference_units'] == 'degrees'


def test_changed_sources_abort_publication(saved, monkeypatch):
    original = vtt_maps._hexes
    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        (saved / 'world_hotspots.json').write_text(json.dumps(dict(version=1, revision=0, pins=[])))
        return result
    monkeypatch.setattr(vtt_maps, '_hexes', changed)
    with pytest.raises(vtt_maps.NotReady):
        vtt_maps.export(saved, 'foundry', 500, BOUNDS, options={'long_side':2048})
    assert not (saved / 'exports').exists()


def test_vtt_limits_and_incomplete_projects_are_explicit(saved):
    with pytest.raises(ValueError, match='2K, 4K or 8K'):
        vtt_maps.build(saved, 'foundry', 500, BOUNDS, options={'long_side':16384})
    with pytest.raises(ValueError, match='100,000 hexes'):
        vtt_maps.build(saved, 'foundry', 1)
    with pytest.raises(ValueError, match='Choose a saved working map'):
        vtt_maps.build(saved, 'foundry', project_id='gone', reference=True)
    manifest = json.loads((saved / 'world.json').read_text()); manifest['active_revision'] = None
    (saved / 'world.json').write_text(json.dumps(manifest))
    with pytest.raises(vtt_maps.NotReady):
        bundle(saved)


def test_each_export_has_an_independent_complete_artifact(saved):
    a, _ = vtt_maps.export(saved, 'dd2vtt', 500, BOUNDS, options={'long_side':2048})
    b, _ = vtt_maps.export(saved, 'dd2vtt', 500, BOUNDS, options={'long_side':2048})
    assert a != b
    for path in (a, b):
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
    assert not list((saved / 'exports').glob('*.tmp'))


def test_date_line_hexes_read_both_sides_and_wrap_sampling_instead_of_clamping(saved):
    bounds = dict(north=20, south=-20, west=170, east=190)
    reading = hex_map.Reading(str(saved), 500, bounds)
    longitudes = [cell['longitude'] for cell in reading.sheet['hexes']]
    assert any(lon > 170 for lon in longitudes) and any(lon < -170 for lon in longitudes)
    assert all(-180 <= lon < 180 for lon in longitudes)
    left = reading.hex_of(0, 175); right = reading.hex_of(0, -175)
    assert right[0] > left[0]
    _, columns = reading._cells_of([0,0], [-182,182])
    width = reading.grid_shape[1]
    assert columns.tolist() == [int(358 / 360 * width), int(2 / 360 * width)]
    with pytest.raises(ValueError):
        hexcrawl.plan(6371, 500, dict(north=20, south=-20, west=170, east=550))


def test_route_reports_invalid_bounds_and_missing_maps(saved):
    from studio_routes.world_exports import get_vtt_map
    assert get_vtt_map(saved.name, str(saved), {'north':['20']}, {}).status == 400
    result = get_vtt_map(saved.name, str(saved), {'reference':['1'], 'project':['gone'], 'format':['foundry']}, {})
    assert result.status == 400 and 'saved working map' in result.body['error']
    result = get_vtt_map(saved.name, str(saved), {'format':['foundry'], 'size_km':['500'], 'px':['2048'],
        'north':['20'], 'south':['-20'], 'west':['-30'], 'east':['30']}, {})
    assert result.status == 200 and result.download_name.endswith('_foundry_map.zip')


def test_child_changed_while_preparing_cache_cannot_be_labelled_as_latest(saved, monkeypatch):
    from world import regional_projects
    regional_projects.save_regional_projects(str(saved), {'projects':[dict(id='east', title='Old view',
        center={'lat':0, 'lon':179}, radius_km=1800)]})
    original = vtt_maps.region_source_path
    def preparing(*args, **kwargs):
        path = original(*args, **kwargs)
        value = regional_projects.load_regional_projects(str(saved), decorate=False)
        value['projects'][0]['title'] = 'A newer view'
        regional_projects.save_regional_projects(str(saved), value)
        return path
    monkeypatch.setattr(vtt_maps, 'region_source_path', preparing)
    with pytest.raises(vtt_maps.NotReady, match='changed while preparing'):
        vtt_maps.export(saved, 'foundry', reference=True, project_id='east')
    assert not (saved / 'exports').exists()


@pytest.mark.parametrize('view,relative', [('relief','projection_sources/01_relief.png'),
    ('biomes','projection_sources/02_biomes.png'), ('realms','styles/style_realms.png')])
def test_legacy_printable_plates_never_supply_geographic_reference_pixels(saved, monkeypatch, view, relative):
    from world import foundry_module, projection, styles
    target = saved / relative
    target.unlink(missing_ok=True)
    def redraw(root, chosen):
        assert chosen == view
        target.parent.mkdir(exist_ok=True)
        Image.new('RGB', (48,24), (19,37,83)).save(target)
        return str(target)
    monkeypatch.setattr(projection, 'render_saved_projection_source', redraw)
    monkeypatch.setattr(styles, 'render_saved_derived_style', redraw)
    path = foundry_module.region_source_path(saved, view)
    assert path == str(target)
    with Image.open(path) as image:
        assert image.getpixel((0,0)) == (19,37,83)
