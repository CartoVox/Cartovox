"""Separate reviewed plate geometry enters the real kinematic terrain solver."""
import base64
from dataclasses import replace
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import pytest

from world.config import CONFIG
from world import import_workshop as iw
from world import tectonic_guide as tg
from world.sphere import Grid
from world.tectonics import Tectonics


def png(array):
    stream = io.BytesIO(); Image.fromarray(array).save(stream, format='PNG'); return stream.getvalue()


def boundary_map():
    image = Image.new('L', (96, 48), 255)
    ImageDraw.Draw(image).rectangle((25, 12, 69, 35), outline=0, width=2)
    return png(np.asarray(image))


def colours():
    picture = np.full((48, 96, 3), (65, 125, 195), np.uint8)
    picture[12:36, 25:70] = (210, 140, 80)
    return png(picture)


def coast():
    yy, xx = np.mgrid[:48, :96]
    land = ((xx-48)/32)**2 + ((yy-24)/18)**2 < 1
    return land, png(np.where(land, 255, 0).astype(np.uint8))


def painted_map():
    """Thick red strokes over a coloured map, as an author paints them."""
    image = Image.new('RGB', (96, 48), (70, 120, 180))
    draw = ImageDraw.Draw(image)
    draw.ellipse((10, 6, 86, 42), fill=(150, 180, 110))
    draw.rectangle((25, 12, 69, 35), outline=(225, 30, 35), width=3)
    return png(np.asarray(image))


def guide_input(format='boundary-lines', data=None):
    default = {'boundary-lines': boundary_map, 'plate-colors': colours, 'painted-lines': painted_map}[format]
    return {'tectonic': {'data': data or default(), 'filename': 'plates.png', 'format': format}}


@pytest.mark.parametrize('format', tg.FORMATS)
def test_reviewed_modes_define_two_connected_regions_and_alignment(format):
    land, main = coast()
    review = iw.inspect(main, 'coast.png', kind='land-water', guides=guide_input(format))
    assert not review['guides']['errors']
    report = review['guides']['layers']['tectonic']
    assert report['plate_count'] == 2 and report['format'] == format
    assert report['preview_data_url'].startswith('data:image/png;base64,')
    assert 'simulated' in report['summary']
    prepared = iw.prepare_generation(main, 'coast.png', kind='land-water', guides=guide_input(format))
    np.testing.assert_array_equal(prepared['tectonic_guide']['authored_land'], land)
    assert not prepared['tectonic_guide']['report']['supplied_height_priority']


def test_geometric_edits_keep_tectonic_guide_registered_without_repeating_tone_edits():
    land, main = coast()
    source = iw.read_source(main, 'main.png')
    first = tg.read(colours(), 'plates.png', source, format='plate-colors')['plate_id']
    operations = [{'op': 'crop', 'top': 5, 'left': 10, 'bottom': 43, 'right': 86},
                  {'op': 'rotate'}, {'op': 'flip', 'axis': 'horizontal'}, {'op': 'roll', 'columns': 3},
                  {'op': 'invert'}]
    actual = tg.read(colours(), 'plates.png', source, operations, format='plate-colors')['plate_id']
    expected = np.roll(np.flip(np.rot90(first[5:43, 10:86]), 1), 3, axis=1)
    np.testing.assert_array_equal(actual, expected)


def test_black_network_may_close_through_the_longitude_seam():
    image = np.full((48, 96), 255, np.uint8)
    image[10:12] = image[35:37] = 0  # two wrapping closed latitude lines
    result = tg.read(png(image), 'lines.png', {'field': image})
    assert len(np.unique(result['plate_id'])) == 3
    np.testing.assert_array_equal(result['plate_id'][:, 0], result['plate_id'][:, -1])


@pytest.mark.parametrize('case', ['open', 'closed-with-branch', 'single', 'gradient', 'tiny', 'disconnected', 'alpha'])
def test_ambiguous_or_unreadable_guide_is_reported_and_generation_refuses(case):
    image = Image.new('RGB', (96, 48), 'white')
    draw = ImageDraw.Draw(image)
    format = 'boundary-lines'
    if case == 'open': draw.line((20, 20, 60, 20), fill='black', width=2)
    if case == 'closed-with-branch':
        draw.rectangle((25, 12, 69, 35), outline='black', width=2)
        draw.line((69, 24, 85, 24), fill='black', width=2)
    if case == 'gradient':
        image = Image.fromarray(np.broadcast_to(np.arange(96, dtype=np.uint8), (48, 96)))
        format = 'plate-colors'
    if case == 'tiny': draw.rectangle((20, 20, 22, 22), fill='black'); format = 'plate-colors'
    if case == 'disconnected':
        draw.rectangle((10, 10, 30, 30), fill='red'); draw.rectangle((60, 10, 80, 30), fill='red')
        format = 'plate-colors'
    if case == 'alpha': image = Image.new('RGBA', (96, 48), (255, 255, 255, 0))
    raw = png(np.asarray(image))
    _, main = coast()
    inputs = guide_input(format, raw)
    review = iw.inspect(main, 'coast.png', kind='land-water', guides=inputs)
    assert review['guides']['errors']['tectonic']
    with pytest.raises(ValueError):
        iw.prepare_generation(main, 'coast.png', kind='land-water', guides=inputs)


@pytest.mark.parametrize('regional', [False, True])
def test_plate_geometry_changes_real_solver_motions_boundaries_and_relief_without_coast_loss(tmp_path, regional):
    land, main = coast()
    prepared = iw.prepare_generation(main, 'coast.png', kind='land-water', guides=guide_input(),
                                     complete_world=regional, coverage_fraction=.5)
    path = tmp_path / ('foundation' + prepared['extension'])
    path.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(path), prepared['tectonic_guide'])
    guide = tg.load_sidecar(path, 96, 48)
    cfg = replace(CONFIG, seed=7, width=96, height=48, out_dir=str(tmp_path / 'world'),
                  terrain_heightmap_path=str(path), terrain_complete_world=regional,
                  terrain_image_mode=prepared['terrain_image_mode'])
    grid = Grid(96, 48, cfg.radius_km)
    baseline = Tectonics(grid, cfg, np.random.default_rng(7)); baseline.run()
    guided = Tectonics(grid, cfg, np.random.default_rng(7), plate_guide=guide); generated = guided.run()
    covered = guide['plate_id'] >= 0
    np.testing.assert_array_equal(guided.plate_id[covered], guide['plate_id'][covered])
    assert np.any(guided.is_boundary != baseline.is_boundary)
    assert np.any(generated != baseline.elevation)
    assert np.isfinite(guided.vel_vec).all() and guided.vel_mag.max() > 0
    for plate in guided.plates:
        mask = guided.plate_id == plate.id
        np.testing.assert_allclose(guided.vel_vec[mask], plate.velocity(grid.xyz)[mask])
    from world.terrain_import import import_heightfield
    result = import_heightfield(cfg, grid, reference_elevation=generated)
    np.testing.assert_array_equal(result.land[covered], guide['authored_land'][covered])
    assert Path(tg.sidecar_path(tmp_path / 'world' / result.local_source)).is_file()


def test_height_guide_keeps_priority_and_originals_recipe_format_and_reseed_survive(tmp_path):
    from world.reseed import _terrain_from_world
    from world.world_recipe import _guides_from_world, _normalise_guides
    land, main = coast()
    field = np.where(land, 200., -500.).astype(np.float32)
    height = io.BytesIO(); np.save(height, field)
    guides = {**guide_input('plate-colors'), 'height': {'data': height.getvalue(), 'filename': 'height.npy'}}
    prepared = iw.prepare_generation(main, 'main.png', kind='land-water', guides=guides, outcome='as_supplied')
    assert prepared['tectonic_guide']['report']['supplied_height_priority']
    np.testing.assert_array_equal(prepared['tectonic_guide']['authored_land'], land)
    foundation = tmp_path / 'source_heightfield.npz'; foundation.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(foundation), prepared['tectonic_guide'])
    for name, data in prepared['guide_files']: (tmp_path / name).write_bytes(data)
    (tmp_path / 'source_map_original.png').write_bytes(main)
    (tmp_path / 'terrain_import_recipe.json').write_text(json.dumps(prepared['report']))
    cfg = replace(CONFIG, width=96, height=48, out_dir=str(tmp_path), terrain_heightmap_path=str(foundation),
                  terrain_ground='as_supplied')
    from world.terrain_import import import_heightfield
    result = import_heightfield(cfg, Grid(96, 48, cfg.radius_km))
    np.testing.assert_array_equal(result.elevation, field)
    np.testing.assert_array_equal(result.land, land)
    saved = {'terrain_heightmap_path': str(foundation), 'terrain_image_mode': 'auto'}
    reseed = _terrain_from_world(str(tmp_path), saved)
    np.testing.assert_array_equal(reseed['preparation']['tectonic_guide']['plate_id'], prepared['tectonic_guide']['plate_id'])
    recipe = _guides_from_world(str(tmp_path), prepared['report'], [], embed=True, room=100000)
    assert recipe['tectonic']['format'] == 'plate-colors'
    problems = []
    normal = _normalise_guides(recipe, problems, 100000)
    assert not problems and normal['tectonic']['format'] == 'plate-colors'
    restored_guides = {kind: {'data': base64.b64decode(normal[kind]['data_url'].split(',', 1)[1]),
                             'filename': normal[kind]['name'],
                             **({'format': normal[kind]['format']} if kind == 'tectonic' else {})}
                       for kind in ('height', 'tectonic')}
    assert restored_guides['tectonic']['data'] == guides['tectonic']['data']
    assert restored_guides['height']['data'] == height.getvalue()
    restored = iw.prepare_generation(main, 'main.png', kind='land-water', guides=restored_guides, outcome='as_supplied')
    np.testing.assert_array_equal(restored['tectonic_guide']['plate_id'], prepared['tectonic_guide']['plate_id'])
    np.testing.assert_array_equal(restored['tectonic_guide']['authored_land'], land)
    assert restored['tectonic_guide']['report']['supplied_height_priority']
    Path(tg.sidecar_path(foundation)).unlink()
    with pytest.raises(ValueError, match='missing'):
        _terrain_from_world(str(tmp_path), saved)


def test_no_guide_does_not_change_default_motion_or_terrain():
    cfg = replace(CONFIG, seed=13, width=64, height=32)
    grid = Grid(64, 32, cfg.radius_km)
    first = Tectonics(grid, cfg, np.random.default_rng(13)); first.run()
    second = Tectonics(grid, cfg, np.random.default_rng(13), plate_guide=None); second.run()
    for key in ('plate_id', 'vel_vec', 'btype', 'elevation'):
        np.testing.assert_array_equal(getattr(first, key), getattr(second, key))


def test_checkpoint_reference_digest_changes_when_guide_is_added_changed_or_deleted(tmp_path):
    from world.stage_checkpoint import _referenced_files
    source = tmp_path / 'source.png'; source.write_bytes(coast()[1])
    cfg = replace(CONFIG, out_dir=str(tmp_path), terrain_heightmap_path='source.png')
    missing = _referenced_files(cfg)
    assert missing['terrain_heightmap_path:tectonic_guide'] is None
    plate_path = Path(tg.sidecar_path(source)); plate_path.write_bytes(b'first')
    first = _referenced_files(cfg)
    plate_path.write_bytes(b'changed')
    changed = _referenced_files(cfg)
    assert first != missing and changed != first
    plate_path.unlink()
    assert _referenced_files(cfg) == missing


def test_final_sampling_keeps_a_plate_joined_by_a_narrow_connection(tmp_path):
    """A neck narrower than a simulation cell used to pass review and then
    fail the build with "Each plate must be one connected region"."""
    ids = np.zeros((48, 96), np.int16)
    ids[8:20, 10:30] = ids[28:40, 50:70] = 1
    ids[19:30, 29] = 1; ids[29, 29:51] = 1
    assert tg.validate_regions(ids) == 2
    source = tmp_path / 'source.png'; source.write_bytes(coast()[1])
    guide = {'plate_id': ids, 'authored_land': coast()[0], 'report': {'schema_version': 1}}
    tg.write_sidecar(tg.sidecar_path(source), guide)
    loaded = tg.load_sidecar(source, 24, 12)['plate_id']
    assert tg.validate_regions(loaded) == 2
    assert loaded[3, 5] == loaded[8, 15] == 1, 'both ends of the plate are kept'
    # Plain nearest sampling still cuts it, which is what the build used.
    assert tg.components(tg.resize(ids, 24, 12) == 1)[1] > 1


@pytest.mark.parametrize('size', [(1440, 720), (720, 360), (360, 180)])
def test_a_one_pixel_neck_survives_every_simulation_grid(size):
    ids = np.zeros((512, 1024), np.int16)
    ids[:, 512:] = 1
    ids[50:150, 50:200] = ids[50:150, 300:450] = 2
    ids[100, 200:300] = 2  # a neck one guide pixel wide
    assert tg.validate_regions(ids) == 3
    resized = tg.resize(ids, *size, whole_plates=True)
    assert tg.validate_regions(resized) == 3
    unchanged = tg.resize(ids, *size)
    assert (resized != unchanged).sum() <= 2 * size[0] / 1024 * 100 + 4, 'only the neck is touched'


@pytest.mark.parametrize('width', [1, 2, 3, 5, 12, 'antialiased'])
def test_boundary_lines_of_any_pen_width_may_run_to_the_polar_edges(width):
    """Thinning a line two or more pixels wide shortened its end back from
    the top and bottom edges, which then read as an open end."""
    image = Image.new('L', (1600, 800), 255)
    draw = ImageDraw.Draw(image)
    pen = 3 if width == 'antialiased' else width
    for x in (400, 800, 1200):
        draw.line([(x, 0), (x, 800)], fill=0, width=pen)
    draw.line([(0, 400), (1600, 400)], fill=0, width=pen)
    if width == 'antialiased':
        image = image.resize((3200, 1600)).resize((1600, 800), Image.Resampling.LANCZOS)
    result = tg.read(png(np.asarray(image)), 'lines.png', {'field': np.zeros((400, 800))})
    assert result['report']['plate_count'] == 6


def test_a_line_that_stops_short_of_the_polar_edge_is_still_an_open_end():
    image = Image.new('L', (800, 400), 255)
    draw = ImageDraw.Draw(image)
    draw.line([(0, 200), (800, 200)], fill=0, width=3)
    draw.line([(400, 12), (400, 400)], fill=0, width=3)
    with pytest.raises(ValueError, match='open ends'):
        tg.read(png(np.asarray(image)), 'lines.png', {'field': np.zeros((400, 800))})


@pytest.mark.parametrize('broken', ['missing', 'corrupt'])
def test_actual_pipeline_refuses_broken_guide_before_running_tectonics(tmp_path, monkeypatch, broken):
    from types import SimpleNamespace
    from world import override
    _, main = coast()
    source = tmp_path / 'source.png'; source.write_bytes(main)
    if broken == 'corrupt': Path(tg.sidecar_path(source)).write_bytes(b'not-npz')
    (tmp_path / 'terrain_import_recipe.json').write_text(json.dumps({'guides': {'layers': {'tectonic': {}}}}))
    cfg = replace(CONFIG, width=96, height=48, out_dir=str(tmp_path), terrain_heightmap_path=str(source))
    monkeypatch.setattr(override, 'Tectonics', lambda *args, **kw: pytest.fail('tectonics must not start'))
    ctx = SimpleNamespace(cfg=cfg, grid=Grid(96,48,cfg.radius_km), out_dir=str(tmp_path), seed=7,
                          step=lambda *a, **kw: None, prog=SimpleNamespace(subfn=lambda: None),
                          overrides_data={}, terrain_protection=None, previous_summary={})
    with pytest.raises(ValueError, match='missing|could not be read'):
        override._simulate_terrain(ctx)


def test_actual_pipeline_keeps_guided_boundaries_instead_of_refitting_to_land(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from world import override
    _, main = coast()
    prepared = iw.prepare_generation(main, 'main.png', kind='land-water', guides=guide_input())
    source = tmp_path / 'source.png'; source.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(source), prepared['tectonic_guide'])
    cfg = replace(CONFIG, seed=7, width=96, height=48, out_dir=str(tmp_path),
                  terrain_heightmap_path=str(source), terrain_image_mode='land-water')
    seen = []
    class StopAfterImport(Exception): pass
    class Spy(Tectonics):
        def __init__(self, *args, **kw): super().__init__(*args, **kw); seen.append(self)
        def refit_plates_to_land(self, *args, **kw): pytest.fail('authored plate geometry must not be refitted')
    monkeypatch.setattr(override, 'Tectonics', Spy)
    import world.flat_land
    monkeypatch.setattr(world.flat_land, 'apply_land_relief', lambda *a: (_ for _ in ()).throw(StopAfterImport()))
    ctx = SimpleNamespace(cfg=cfg, grid=Grid(96,48,cfg.radius_km), out_dir=str(tmp_path), seed=7,
                          step=lambda *a, **kw: None, prog=SimpleNamespace(subfn=lambda: None),
                          overrides_data={}, terrain_protection=None, previous_summary={}, generation=True,
                          local_paths={})
    with pytest.raises(StopAfterImport): override._simulate_terrain(ctx)
    np.testing.assert_array_equal(seen[0].plate_id, prepared['tectonic_guide']['plate_id'])
    report = json.loads((tmp_path / 'terrain_import.json').read_text())
    assert report['tectonic_guide']['constrained_cells'] == 96*48


def test_saved_provenance_and_director_distinguish_authored_geometry_from_motion(tmp_path):
    from world.tectonic_provenance import build_tectonic_provenance
    from world.tectonic_director import saved_tectonics
    _, main = coast()
    guide = iw.prepare_generation(main, 'coast.png', kind='land-water', guides=guide_input())['tectonic_guide']
    cfg = replace(CONFIG, seed=7, width=96, height=48)
    grid = Grid(96,48,cfg.radius_km)
    tec = Tectonics(grid,cfg,np.random.default_rng(7),plate_guide=guide); tec.run()
    report = build_tectonic_provenance(grid, tec, tec.elevation)
    assert 'Author-supplied plate geometry' in report['model_scope']['boundary_basis']
    assert 'simulated' in report['model_scope']['boundary_basis']
    (tmp_path / 'tectonic_provenance.json').write_text(json.dumps(report))
    evidence = saved_tectonics(str(tmp_path))
    assert evidence['tectonic_guide']['plate_count'] == 2


def test_project_backup_round_trip_retains_original_and_prepared_guide(tmp_path, monkeypatch):
    from world.project_backup import export_project_backup, import_project_backup
    from world.manifest import ensure_manifest, record_revision
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    source_world = tmp_path / 'data' / 'worlds' / 'world_source'; source_world.mkdir(parents=True)
    _, main = coast()
    prepared = iw.prepare_generation(main, 'main.png', kind='land-water', guides=guide_input())
    source = source_world / 'source_heightfield.png'; source.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(source), prepared['tectonic_guide'])
    original = source_world / 'source_guide_tectonic.png'; original.write_bytes(boundary_map())
    ensure_manifest(str(source_world), world_id='world_source', seed=7, preset='balanced', name='Guide fixture')
    record_revision(str(source_world), kind='generation', label='Fixture')
    (source_world / 'world_summary.json').write_text('{}')
    np.savez_compressed(source_world / 'world_data.npz', land=coast()[0])
    archive = export_project_backup(str(source_world))
    (tmp_path / 'restored').mkdir()
    imported = import_project_backup(archive, str(tmp_path / 'restored'))
    restored = tmp_path / 'restored' / imported['world_id']
    assert (restored / original.name).read_bytes() == original.read_bytes()
    np.testing.assert_array_equal(tg.load_sidecar(restored / source.name)['plate_id'], prepared['tectonic_guide']['plate_id'])


def test_png_dimensions_and_source_byte_limits_are_checked_before_decoding(tmp_path):
    source = {'field': np.zeros((48,96))}
    with pytest.raises(ValueError, match='source-file limit'):
        tg.read(boundary_map(), 'plates.png', source, max_source_bytes=8)
    oversized = png(np.zeros((2050,2050), np.uint8))
    with pytest.raises(ValueError, match='4 megapixels'):
        tg.read(oversized, 'plates.png', source)


def test_regional_nested_plates_do_not_gain_detached_exterior_fragments(tmp_path):
    picture = np.full((48,96,3),25,np.uint8)
    picture[6:42,12:84]=75; picture[12:36,24:72]=125; picture[18:30,36:60]=175
    _, main = coast()
    prepared = iw.prepare_generation(main,'coast.png',kind='land-water',guides=guide_input('plate-colors',png(picture)),
                                     complete_world=True,coverage_fraction=.5)
    source = tmp_path/'source.png'; source.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(source),prepared['tectonic_guide'])
    guide = tg.load_sidecar(source,96,48)
    cfg = replace(CONFIG,seed=7,width=96,height=48,n_plates=4)
    tec = Tectonics(Grid(96,48,cfg.radius_km),cfg,np.random.default_rng(7),plate_guide=guide);tec.run()
    covered = guide['plate_id']>=0
    np.testing.assert_array_equal(tec.plate_id[covered],guide['plate_id'][covered])
    assert all(tg.components(tec.plate_id==identity)[1]==1 for identity in np.unique(tec.plate_id))
    # The three fully enclosed plates cannot jump through the outer plate.
    assert not np.isin(tec.plate_id[~covered],(1,2,3)).any()


def test_replacing_guided_foundation_with_unguided_source_removes_stale_archived_mask(tmp_path):
    from world.terrain_import import import_heightfield
    land, main = coast()
    prepared = iw.prepare_generation(main,'main.png',kind='land-water',guides=guide_input())
    source = tmp_path/'guided.png'; source.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(source),prepared['tectonic_guide'])
    cfg = replace(CONFIG,width=96,height=48,terrain_heightmap_path=str(source),terrain_image_mode='land-water',
                  out_dir=str(tmp_path/'world'))
    grid = Grid(96,48,cfg.radius_km); reference = np.where(land,800.,-1200.)
    first = import_heightfield(cfg,grid,reference_elevation=reference)
    canonical = tmp_path/'world'/first.local_source
    assert Path(tg.sidecar_path(canonical)).is_file()
    replacement = tmp_path/'replacement.png'
    replacement.write_bytes(png(np.where(np.roll(land,15,axis=1),255,0).astype(np.uint8)))
    second = import_heightfield(replace(cfg,terrain_heightmap_path=str(replacement)),grid,reference_elevation=reference)
    assert not Path(tg.sidecar_path(canonical)).exists()
    rebuilt = import_heightfield(replace(cfg,terrain_heightmap_path=str(canonical)),grid,reference_elevation=reference)
    np.testing.assert_array_equal(rebuilt.land,second.land)
    np.testing.assert_array_equal(rebuilt.elevation,second.elevation)


def test_checkpoint_cuts_keep_large_authored_geometry_and_provenance():
    from world import stage_checkpoint as checkpoint
    stage = object.__new__(Tectonics)
    stage.plate_guide = {'plate_id': np.zeros((96,192), np.int16),
                         'authored_land': np.ones((96,192), bool)}
    stage.tectonic_guide_report = {'motion_source': 'simulated', 'plate_count': 2}
    for reads in (checkpoint.READ, checkpoint.TERRAIN_READ):
        kept, dropped = checkpoint._cut(stage,set(),reads=reads)
        assert 'plate_guide' not in dropped and 'tectonic_guide_report' not in dropped
        restored = checkpoint._restore_stage(Tectonics,dropped)
        restored.__dict__.update(kept)
        np.testing.assert_array_equal(restored.plate_guide['plate_id'],stage.plate_guide['plate_id'])
        assert restored.tectonic_guide_report['motion_source']=='simulated'


def test_recipe_refuses_to_refit_original_guide_to_already_placed_foundation_if_main_original_is_missing(tmp_path):
    from world.world_recipe import _terrain_from_world as recipe_terrain
    from world.reseed import _terrain_from_world as reseed_terrain
    _, main = coast()
    prepared = iw.prepare_generation(main,'main.png',kind='land-water',guides=guide_input(),
                                     complete_world=True,coverage_fraction=.5)
    foundation = tmp_path/'source_heightfield.png'; foundation.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(foundation),prepared['tectonic_guide'])
    (tmp_path/'source_guide_tectonic.png').write_bytes(boundary_map())
    (tmp_path/'terrain_import_recipe.json').write_text(json.dumps(prepared['report']))
    with pytest.raises(ValueError,match='original main map is missing'):
        recipe_terrain(str(tmp_path),{},[],embed=True)
    notes=[]
    metadata = recipe_terrain(str(tmp_path),{},notes,embed=False)
    assert not metadata['available'] and not metadata['data_url'] and 'guides' not in metadata
    assert 'project backup' in notes[0]
    # Reseed uses the exact prepared guide and does not need to reinterpret it.
    plan = reseed_terrain(str(tmp_path),{'terrain_heightmap_path':str(foundation)})
    np.testing.assert_array_equal(plan['preparation']['tectonic_guide']['plate_id'],prepared['tectonic_guide']['plate_id'])


@pytest.mark.parametrize('failure',['missing','changed','too-large'])
def test_embedded_recipe_does_not_drop_or_reinterpret_a_required_tectonic_original(tmp_path,monkeypatch,failure):
    from world import world_recipe
    _, main = coast()
    prepared = iw.prepare_generation(main,'main.png',kind='land-water',guides=guide_input())
    (tmp_path/'source_map_original.png').write_bytes(main)
    foundation = tmp_path/'source_heightfield.png'; foundation.write_bytes(prepared['data'])
    tg.write_sidecar(tg.sidecar_path(foundation),prepared['tectonic_guide'])
    (tmp_path/'terrain_import_recipe.json').write_text(json.dumps(prepared['report']))
    if failure != 'missing':
        (tmp_path/'source_guide_tectonic.png').write_bytes(colours() if failure=='changed' else boundary_map())
    if failure=='too-large': monkeypatch.setattr(world_recipe,'MAX_EMBEDDED_TERRAIN_BYTES',len(main)+1)
    with pytest.raises(ValueError,match='tectonic guide'):
        world_recipe._terrain_from_world(str(tmp_path),{},[],embed=True)


@pytest.mark.parametrize('with_guide',[False,True])
def test_generation_job_writes_or_removes_prepared_guide_before_model_starts(tmp_path,monkeypatch,with_guide):
    from dataclasses import asdict
    from types import SimpleNamespace
    from world.job_runners import GenerationSpec, run_generation
    import generate
    import world.manager
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path/'data'))
    monkeypatch.setattr(world.manager,'rebuild_index',lambda:None)
    _, main = coast()
    prepared = iw.prepare_generation(main,'main.png',kind='land-water',guides=guide_input() if with_guide else {})
    destination = tmp_path/'world';destination.mkdir()
    foundation = destination/'source_heightfield.png'
    Path(tg.sidecar_path(foundation)).write_bytes(b'obsolete guide')
    class StopBeforeModel(BaseException):pass
    def inspect_sources(cfg,**kwargs):
        assert cfg.terrain_image_mode=='land-water'
        loaded=tg.load_sidecar(foundation)
        if with_guide:
            np.testing.assert_array_equal(loaded['plate_id'],prepared['tectonic_guide']['plate_id'])
            assert (destination/'source_guide_tectonic.png').read_bytes()==boundary_map()
        else: assert loaded is None
        raise StopBeforeModel()
    monkeypatch.setattr(generate,'build_world',inspect_sources)
    cfg=replace(CONFIG,width=96,height=48,seed=7)
    spec=GenerationSpec(world_id='world_fixture',out_dir=str(destination),seed=7,preset='balanced',atlas=False,
        atlas_options={'lake_profile':'balanced','quality':'draft','projection':'equal-earth'},
        tier='quick',world_name='',user_overrides={},world_brief=None,foundation_history_id='',
        foundation_path='',terrain_bytes=prepared['data'],terrain_filename=foundation.name,
        terrain_source_bytes=main,terrain_source_filename='source_map_original.png',terrain_preparation=prepared,
        nation_brief=None,tectonic_intent=None,resolved_config=asdict(cfg))
    handle=SimpleNamespace(log=lambda*a,**kw:None,progress=lambda*a,**kw:None,cancel=lambda:False,
                           checkpoint=SimpleNamespace(world_dir=''),update=lambda**kw:None,
                           skip_atlas_requested=lambda:False)
    with pytest.raises(StopBeforeModel):run_generation(handle,spec)


@pytest.mark.parametrize('format',tg.FORMATS)
def test_confirmed_browser_upload_decoder_preserves_tectonic_mode_and_geometry(tmp_path,format):
    from studio_routes.jobs import _terrain_upload
    _, main = coast()
    raw = guide_input(format)['tectonic']['data']
    as_url=lambda data:'data:image/png;base64,'+base64.b64encode(data).decode()
    uploaded=_terrain_upload({'name':'main.png','data_url':as_url(main),
        'interpretation':{'kind':'land-water','confirmed':True,'complete_world':False,'operations':[]},
        'guides':{'tectonic':{'name':'plates.png','data_url':as_url(raw),'format':format}}},str(tmp_path))
    guide=uploaded['preparation']['tectonic_guide']
    assert guide['report']['format']==format and guide['report']['plate_count']==2


def test_orphan_original_cannot_introduce_an_unrecorded_tectonic_constraint_in_recipe(tmp_path):
    from world.world_recipe import _guides_from_world
    (tmp_path/'source_guide_tectonic.png').write_bytes(boundary_map())
    assert _guides_from_world(str(tmp_path),{'guides':None},[],embed=True,room=100000) is None
