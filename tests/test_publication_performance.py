"""Publication optimizations preserve random draws, artwork and author edits."""
import copy
import json

import numpy as np
import pytest

from world import names


def test_component_reuse_preserves_flood_order_and_cannot_be_poisoned(monkeypatch):
    from world import analysis
    from world.sphere import Grid
    grid = Grid(40,20,6100)
    mask = np.random.default_rng(7).random((20,40)) > .55
    expected = analysis.label_components(grid, mask)
    calls, original = [], analysis._label_components
    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(analysis, '_label_components', count)
    with analysis.component_cache():
        first = analysis.label_components(grid, mask)
        first[0][:] = 100
        with pytest.raises(ValueError):
            first[1][0]['cells'][:] = 0  # cell lists are shared, read-only
        first[1][0]['area_km2'] = -1
        second = analysis.label_components(grid, mask.copy())
        np.testing.assert_array_equal(second[0], expected[0])
        for actual, reference in zip(second[1], expected[1]):
            np.testing.assert_array_equal(actual['cells'], reference['cells'])
            assert {k:v for k,v in actual.items() if k != 'cells'} == {
                k:v for k,v in reference.items() if k != 'cells'}
        assert len(calls) == 1
        mask[0,0] = ~mask[0,0]
        analysis.label_components(grid, mask)
        analysis.label_components(Grid(40,20,6371), mask)
        assert len(calls) == 3
    analysis.label_components(grid, mask)
    assert len(calls) == 4, 'publication results must not survive into the next operation'


def test_component_reuse_obeys_memory_bound_and_cleans_up_on_failure(monkeypatch):
    from world import analysis
    from world.sphere import Grid
    grid, mask = Grid(16,8,6100), np.ones((8,16),bool)
    original, calls = analysis._label_components, []
    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(analysis, '_label_components', count)
    monkeypatch.setattr(analysis, 'COMPONENT_CACHE_BYTES', 1)
    with analysis.component_cache():
        analysis.label_components(grid,mask)
        analysis.label_components(grid,mask)
    assert len(calls) == 2
    monkeypatch.setattr(analysis, 'COMPONENT_CACHE_BYTES', 64 * 1024**2)
    with pytest.raises(RuntimeError):
        with analysis.component_cache():
            analysis.label_components(grid,mask)
            raise RuntimeError('interrupted publication')
    with analysis.component_cache():
        analysis.label_components(grid,mask)
    assert len(calls) == 4


@pytest.mark.parametrize('shape', [(31,47), (257,280), (400,720)])
def test_banded_city_paper_preserves_every_pixel(shape):
    from world.city_plans import PAPER, _paper_texture
    # The tooth is an 8-bit image resized (draw_city_plan), so its tones are
    # whole numbers; the reference works each pixel out in float32 from them.
    tooth = np.random.default_rng(17).integers(0,256,shape,dtype=np.uint8)
    original = np.empty((*shape,3), np.float32)
    original[:] = PAPER
    original *= (1.0 + (tooth.astype(np.float32) - 128.0) / 900.0)[...,None]
    expected = np.clip(original,0,255).astype(np.uint8)
    np.testing.assert_array_equal(np.asarray(_paper_texture(tooth)), expected)


class ReferenceLanguage(names.Language):
    """The original uncached morpheme selector, before the V11 optimization."""
    def _take(self, rng, slot, kind, used, narrow):
        bank = [m for m in self._bank(slot) if m['form'].lower() not in used]
        if not bank:
            bank = self._bank(slot)
        pool = names._preferred_pool(bank, kind) if narrow else bank
        broad = names.BROAD_DOMAINS.get(kind, ())
        chosen = names._pick_weighted(rng, pool, lambda m: 1 + names._overlap(m['tags'], broad) * 6)
        if chosen:
            used.add(chosen['form'].lower())
        return chosen


@pytest.mark.parametrize('family', names.family_order())
def test_prepared_morphemes_preserve_complete_names_and_rng_state(family):
    reference = ReferenceLanguage(family, 761, loan_from='motu')
    current = names.Language(family, 761, loan_from='motu')
    left, right = np.random.default_rng(821), np.random.default_rng(821)
    for _repeat in range(4):
        for kind in names.PRIMARY_DOMAINS:
            assert current.compose(right, kind) == reference.compose(left, kind)
    assert left.bit_generator.state == right.bit_generator.state


def test_indexed_market_makers_preserve_ties_and_author_supply(monkeypatch):
    from tests.test_markets import marketed
    from world import markets
    _summary, lore = marketed()
    rows = copy.deepcopy(lore['markets'])
    for row in rows:
        for specialty in row.get('specialties') or []:
            specialty.setdefault('name', markets.label(specialty['good']))
    rows[0].setdefault('added', []).append('diamond')
    rows[0]['supply']['diamond'] = 4
    before = copy.deepcopy(rows)
    expected = copy.deepcopy(rows)
    bought = markets._bought
    # Omit the prepared makers, exercising the retained original lookup path.
    with monkeypatch.context() as old:
        old.setattr(markets, '_bought', lambda *args, **kwargs: bought(*args))
        old_counts = markets.reckon(expected, 2000)
    assert markets.reckon(rows, 2000) == old_counts
    assert rows == expected
    for original, after in zip(before, rows):
        assert after['supply'] == original['supply']
        assert after.get('added') == original.get('added')


@pytest.mark.parametrize('available,allowance,limit,expected', [
    (0, 0, 4, 1), (1024**3, 0, 4, 1), (16 * 1024**3, 0, 1, 1),
    (16 * 1024**3, 0, 4, 4), (16 * 1024**3, 1024**3, 4, 1),
])
def test_artwork_workers_respect_unknown_memory_allowance_and_low_memory(
        monkeypatch, available, allowance, limit, expected):
    from world.generation_performance import artwork_workers, worker_limit
    monkeypatch.setattr('world.plate_memory.machine_memory', lambda: (available, 32 * 1024**3))
    monkeypatch.setattr('world.performance.allowance_bytes', lambda: allowance)
    monkeypatch.setattr('world.process_memory.current_rss_bytes', lambda: 1024**3)
    monkeypatch.setattr('os.cpu_count', lambda: 8)
    with worker_limit(limit):
        assert artwork_workers(12) == expected


def test_parallel_arms_match_serial_pngs_and_authored_designs(tmp_path, monkeypatch):
    from professionalization_world import build_professionalization_world
    from world import heraldry
    from world.generation_performance import worker_limit
    world = build_professionalization_world(tmp_path)
    lore_path = world / 'world_lore.json'
    lore = json.loads(lore_path.read_text())
    lore['realms'][0]['arms'] = {'shape':'kite', 'field':{'division':'plain','tinctures':['azure']},
                                'charge':{'kind':'mullet','tincture':'or','arrangement':'one'}}
    lore_path.write_text(json.dumps(lore))
    protected = lore_path.read_bytes()
    with worker_limit(1):
        serial = heraldry.write(str(world))
    folder = world / 'arms'
    expected = {p.name:p.read_bytes() for p in folder.iterdir() if p.suffix in {'.png','.svg'}}
    for p in folder.iterdir():
        if p.suffix in {'.png','.svg'}: p.unlink()
    monkeypatch.setattr('world.generation_performance.artwork_workers', lambda _count: 4)
    parallel = heraldry.write(str(world))
    assert parallel == serial
    assert {p.name:p.read_bytes() for p in folder.iterdir() if p.suffix in {'.png','.svg'}} == expected
    assert lore_path.read_bytes() == protected
