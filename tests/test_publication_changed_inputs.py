"""A retained publication result answers exactly the inputs read now."""
import copy
import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.publication_cache import ResultMemo


def test_results_are_detached_bounded_and_reject_corruption_or_new_code(tmp_path):
    memo = ResultMemo(tmp_path, 'results', identity='one')
    memo.put('key', {'answer': [7]})
    memo.get('key')['answer'].append(9)
    assert memo.get('key') == {'answer': [7]}
    memo.save()
    assert ResultMemo(tmp_path, 'results', identity='one').get('key') == {'answer': [7]}
    assert ResultMemo(tmp_path, 'results', identity='two').get('key') is None
    data = json.loads(memo.path.read_text())
    data['entries']['key']['value']['answer'] = [8]
    memo.path.write_text(json.dumps(data))
    assert ResultMemo(tmp_path, 'results', identity='one').get('key') is None
    memo.MAX_BYTES = 1050
    memo.put('oversize', {'answer': 'x' * 2000})
    assert memo.get('oversize') is None


@pytest.mark.parametrize('kind', ['biomes', 'soils', 'resources'])
def test_raster_tiles_agree_after_neighbour_edits_and_recover_corruption(tmp_path, monkeypatch, kind):
    from world import raster_tiles, render
    from world.config import CONFIG
    from world.sphere import Grid
    g = Grid(270, 260, 6100)
    rng = np.random.default_rng(7)
    z = rng.normal(40, 1000, (g.h, g.w))
    land = z > 0
    hyd = SimpleNamespace(lake=rng.random(z.shape) < .03)
    surface = SimpleNamespace(soil_id=np.zeros(z.shape, np.int16),
                              soil_depth_m=rng.random(z.shape), rockiness=rng.random(z.shape))
    resources = SimpleNamespace(primary_id=np.zeros(z.shape, np.int16), prospectivity=rng.random(z.shape))
    biome = np.full(z.shape, 12, np.int16)
    canopy = rng.random(z.shape)
    cfg = replace(CONFIG, draw_graticule=True, draw_titles=True)
    helper_name = {'biomes': '_biome_colours', 'soils': '_soils_pixels', 'resources': '_resources_pixels'}[kind]
    helper = getattr(render, helper_name)
    calls = []
    def counted(**fields):
        calls.append(fields['land'].shape)
        return helper(**fields)
    monkeypatch.setattr(render, helper_name, counted)
    def draw(path, title):
        if kind == 'biomes':
            render.render_biomes(g, cfg, z, land, hyd, biome, canopy, path, title, draw_rivers=False)
        else:
            getattr(render, 'render_' + kind)(g, cfg, z, land, hyd,
                surface if kind == 'soils' else resources, path, title, draw_rivers=False)
    cached = raster_tiles.pixels
    for step in range(5):
        if step == 2:
            # Both sides of a tile boundary, plus the wrapping seam/pole.
            z[127:129, 127:129] += 900
            z[0, -1] += 900
            land[:] = z > 0
        if step == 3:
            cache = tmp_path / '.stage-cache/raster-tiles/kept.png.npz'
            cache.write_bytes(b'broken cache')
        if step == 4:
            with np.load(cache, allow_pickle=False) as archive:
                held = {name: archive[name] for name in archive.files}
            held['pixels'][0, 0, 0] ^= 1
            np.savez(cache, **held)
        calls.clear()
        draw(tmp_path / 'kept.png', 'Map' if step == 0 else 'Renamed map')
        if step == 1:
            assert calls == [], 'a caption change must not repaint geographic blocks'
        if step == 2:
            assert 0 < len(calls) < 9, 'only blocks reached by the actual stencils repaint'
        if step == 4:
            assert len(calls) == 1, 'a damaged block cannot be kept by its input key alone'
        with monkeypatch.context() as fresh:
            fresh.setattr(raster_tiles, 'pixels', lambda path, fields, paint, **kw: paint(fields))
            draw(tmp_path / 'fresh.png', 'Map' if step == 0 else 'Renamed map')
        assert (tmp_path / 'kept.png').read_bytes() == (tmp_path / 'fresh.png').read_bytes()
        assert (tmp_path / 'projection_sources/kept.png').read_bytes() == (
            tmp_path / 'projection_sources/fresh.png').read_bytes()
    assert raster_tiles.pixels is cached


def test_saved_checks_reuse_only_equal_fields_and_contracts(tmp_path, monkeypatch):
    from tests.test_scientific_validation import _valid_legacy_fields
    from world import scientific_validation as checks
    fields = _valid_legacy_fields()
    path = tmp_path / 'world_data.npz'
    np.savez(path, **fields)
    original, calls = checks.array_contract, []
    def counted(name, *args, **kwargs):
        calls.append(name)
        return original(name, *args, **kwargs)
    monkeypatch.setattr(checks, 'array_contract', counted)
    expected = checks.validate_archive_fields(fields)
    assert checks.validate_saved_archive(path) == expected
    assert not (tmp_path / '.stage-cache').exists(), 'inspection must not create cache state'
    assert checks.validate_saved_archive(path, cache_results=True) == expected
    calls.clear()
    assert checks.validate_saved_archive(path, cache_results=True) == expected
    assert calls == []
    with monkeypatch.context() as changed_contract:
        changed_contract.setitem(checks.PLAUSIBILITY_BOUNDS, 'temp_annual', {'minimum': 50})
        report = checks.validate_saved_archive(path, cache_results=True)
        assert set(calls) == {'temp_annual'}
        assert report == checks.validate_archive_fields(fields) and report != expected
    calls.clear()
    fields['temp_annual'][0, 0] = np.nan
    np.savez(path, **fields)
    report = checks.validate_saved_archive(path, cache_results=True)
    assert not report['passed'] and set(calls) == {'temp_annual'}
    assert report == checks.validate_archive_fields(fields)
    fields['unknown_added'] = np.full((4, 8), np.inf)
    np.savez(path, **fields)
    assert checks.validate_saved_archive(path, cache_results=True) == checks.validate_archive_fields(fields)


def test_publication_failure_does_not_make_later_inspection_writable(tmp_path):
    from tests.test_channel_validation import save
    from world import scientific_validation as checks
    with pytest.raises(FileNotFoundError):
        checks.publication_checks(tmp_path)
    save(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    inspected = checks.validate_saved_world(tmp_path)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert checks.publication_checks(tmp_path) == inspected
    cache = tmp_path / '.stage-cache/archive-field-checks.json'
    saved = cache.read_bytes()
    assert checks.validate_saved_world(tmp_path) == inspected
    assert cache.read_bytes() == saved, 'inspection must not refresh an existing cache'


def test_saved_checks_hash_member_bytes_and_refuse_corrupt_zip_data(tmp_path, monkeypatch):
    import struct
    import zipfile
    from tests.test_scientific_validation import _valid_legacy_fields
    from world import scientific_validation as checks
    fields = _valid_legacy_fields()
    fields['unused_extension'] = np.full((4, 8), 7.0)
    path = tmp_path / 'world_data.npz'
    np.savez(path, **fields)
    expected = checks.validate_saved_archive(path, cache_results=True)
    original, reads = checks._ArchiveReads.__getitem__, []
    def read(self, key):
        reads.append(key)
        return original(self, key)
    monkeypatch.setattr(checks._ArchiveReads, '__getitem__', read)
    assert checks.validate_saved_archive(path, cache_results=True) == expected
    assert 'unused_extension' not in reads, 'unchanged validated bytes need no inflation'
    with zipfile.ZipFile(path) as archive:
        entry = archive.getinfo('unused_extension.npy')
    with path.open('r+b') as handle:
        handle.seek(entry.header_offset)
        header = struct.unpack('<4s5H3I2H', handle.read(30))
        offset = entry.header_offset + 30 + header[-2] + header[-1] + entry.compress_size - 1
        handle.seek(offset)
        value = handle.read(1)
        handle.seek(offset)
        handle.write(bytes([value[0] ^ 1]))
    # The ZIP directory and its CRC claim are unchanged; actual bytes are not.
    result = checks.validate_saved_archive(path, cache_results=True)
    assert not result['passed'] and result['checks'][0]['id'] == 'archive.readable'


def test_names_replay_the_complete_collision_state_and_readability_policy(tmp_path, monkeypatch):
    from tests.test_expanded_naming_styles import forge
    from world.names import NameForge
    from world.name_continuity import forge_hands
    original, calls = NameForge._fresh_uncached, []
    def counted(self, *args, **kwargs):
        calls.append(1)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(NameForge, '_fresh_uncached', counted)
    def run(cache, *, reserve=(), policy=False):
        f = forge()
        if policy:
            f.cfg = replace(f.cfg, name_max_syllables=2, name_apostrophe_policy='forbid')
        if reserve:
            forge_hands(f)[0](reserve)
        f.choice_memo = ResultMemo(tmp_path, 'names', identity='test') if cache else None
        records = [f._fresh(f.ancient, ('city', f'C{i}'), 'city') for i in range(20)]
        state = (f._names, f._skeletons, f._openings, f._heads,
                 f._alikes.screen.names, f._major_alikes.screen.names)
        if cache:
            f.choice_memo.save()
        return records, state
    reference = run(False)
    assert run(True) == reference
    calls.clear()
    assert run(True) == reference and calls == []
    kept = ('The Silvery Hills', 'Kharak')
    for options in ({'policy': True}, {'reserve': kept}):
        expected = run(False, **options)
        calls.clear()
        assert run(True, **options) == expected and calls
    expected = run(False, reserve=kept)
    calls.clear()
    assert run(True, reserve=kept[::-1]) == expected and calls == []


@pytest.mark.parametrize("damage", ["reordered", "malformed"])
def test_market_local_results_read_each_places_current_evidence(tmp_path, monkeypatch, damage):
    from tests.test_markets import marketed
    from world import markets
    summary, lore = marketed()
    ground = {'species_known': True, 'sea_known': True, 'deposits_known': True,
              'places': {'t1': {'species': {'wheat': .8}, 'site': {'temp': 16}}}}
    original, calls = markets.goods_at, []
    def counted(*args, **kw):
        calls.append(1)
        return original(*args, **kw)
    monkeypatch.setattr(markets, 'goods_at', counted)
    def run(root):
        text = copy.deepcopy(lore)
        rows = markets._generated(text, summary, {}, summary['names'], 2000,
            world_dir=root, ground=ground, transport=[], strict_ground=True)
        return rows, text.get('market_counts')
    expected = run(None)
    from world import scientific_validation as checks
    with monkeypatch.context() as validation:
        validation.setattr(checks, '_validate_saved_world', lambda root: run(str(root)))
        assert checks.validate_saved_world(tmp_path) == expected
        assert not (tmp_path / '.stage-cache').exists(), 'nested market checks must also be read-only'
    assert run(str(tmp_path)) == expected
    # A save/reload removes incidental aliases in strings and dictionaries.
    ground = json.loads(json.dumps(ground))
    summary = json.loads(json.dumps(summary))
    calls.clear()
    assert run(str(tmp_path)) == expected and calls == []
    path = tmp_path / '.stage-cache' / 'market-local-goods.json'
    bucket = json.loads(path.read_text())
    evidence, good = next(
        (row['value'][1], key)
        for row in bucket['entries'].values()
        for key, basis in row['value'][1].items()
        if len(basis) > 1)
    if damage == "reordered":
        evidence[good] = dict(reversed(list(evidence[good].items())))
    else:
        evidence[good]["method"] = chr(0xD800)
    path.write_text(json.dumps(bucket), encoding='utf-8')
    # A damaged town entry is recomputed and untouched entries remain hits.
    assert json.dumps(run(str(tmp_path))) == json.dumps(expected)
    assert calls == [1]

    ground['places']['t1']['species']['wheat'] = 0
    calls.clear()
    changed = run(str(tmp_path))
    assert len(calls) == 1
    assert changed == run(None)



@pytest.mark.parametrize("style", ["natural", "classic", "graphical"])
def test_fitted_relief_repaints_only_affected_blocks_with_registered_poles(tmp_path, monkeypatch, style):
    from world import render
    from world.config import CONFIG
    from world.sphere import Grid

    grid = Grid(512, 256, 6100)
    grid.gpu_backend = 'cpu'
    rng = np.random.default_rng(47)
    z = rng.normal(80, 600, (grid.h, grid.w))
    land = z > 0
    canopy = rng.random(z.shape)
    biome = rng.integers(0, len(render.BIOME_COLORS), z.shape)
    lake = land & (rng.random(z.shape) < .03)
    salt = land & ~lake & (rng.random(z.shape) < .02)
    surface = rng.integers(0, 3, z.shape)
    ice = np.maximum(0, rng.normal(-50, 80, z.shape))
    fan = np.zeros(z.shape)
    fan[10:13, 126:131] = .8
    hydro = SimpleNamespace(displayed_lakes=SimpleNamespace(lake=lake, salt_pan=salt),
                            displayed_delta_fan=fan)
    cfg = replace(CONFIG, draw_graticule=True, draw_titles=True)
    tiled = tmp_path / "01_relief.png"
    direct = tmp_path / "fresh.png"
    painter = render._relief_pixels
    calls = []
    def counted(grid, cfg, **kw):
        calls.append(kw['elev'].shape)
        return painter(grid, cfg, **kw)
    monkeypatch.setattr(render, '_relief_pixels', counted)

    def draw(path, cached):
        return render.render_relief(grid, cfg, z, land, hydro, path, 'Relief',
                                    map_style=style, biome_id=biome, canopy=canopy,
                                    draw_rivers=False, ground_surface=surface,
                                    ice_thickness=ice, reuse_blocks=cached)

    for step in range(4):
        if step == 2:
            z[12, 127] += 905
        elif step == 3:
            # Across the pole the same cell is half a circumference away.
            z[0, 10] += 1200
        calls.clear()
        image = draw(tiled, True)
        assert len(calls) == (8, 0, 2, 2)[step]
        assert image.tobytes() == draw(direct, False).tobytes()
        assert tiled.read_bytes() == direct.read_bytes()
