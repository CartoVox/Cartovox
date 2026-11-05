"""The city shape suite through the real engine (docs/design/city-builder-v15.md §4, §8).

Each fixture in tests/fixtures/city-shapes/ is generated at its own populations (50,000
and 300,000 people) by generateCity on the fixture's ground and drawn edits, and held to
its `checks.engine` rules and the invariants every city keeps
(tests/fixtures/city-shapes/engine.mjs). The million-person runs are a bench:
``node tools/city_shapes_bench.mjs 1000000``.
"""
import json

import pytest

from city_node import ROOT, run

SHAPES = sorted(p.stem for p in (ROOT / 'tests' / 'fixtures' / 'city-shapes').glob('*.json'))


@pytest.fixture(scope='module')
def results():
    """Every shape at every population it names, in one Node run."""
    rows = run("""
const engine=await import('./tests/fixtures/city-shapes/engine.mjs');
const shapes=await import('./tests/fixtures/city-shapes/shapes.mjs');
const rows=[];
for(const name of shapes.names())for(const population of shapes.load(name).populations){
 const r=await engine.runShape(name,population);
 rows.push({shape:name,population,failures:r.failures,metrics:r.metrics});
}
out(rows);
""", timeout=600)
    return {(row['shape'], row['population']): row for row in rows}


def test_the_suite_covers_every_shape(results):
    assert SHAPES == ['cliff-harbour', 'confluence', 'crescent-bay', 'delta', 'island', 'lake-causeway', 'peninsula', 'valley']
    assert {shape for shape, _ in results} == set(SHAPES)
    assert {population for _, population in results} == {50000, 300000}


@pytest.mark.parametrize('shape', SHAPES)
@pytest.mark.parametrize('population', [50000, 300000])
def test_every_shape_passes_its_engine_rules(results, shape, population):
    row = results[(shape, population)]
    assert row['failures'] == [], json.dumps(row['metrics'])
    metrics = row['metrics']
    # No trial collapses; nothing in the water; nothing unterraced past the slope limit.
    assert metrics['buildings'] > 1000
    assert metrics['wet_buildings'] == metrics['wet_blocks'] == metrics['steep_buildings'] == 0


def test_the_shapes_use_the_ground_as_drawn(results):
    """The particular joins: a causeway, stairs to the shelf, bridges to every island."""
    lake = results[('lake-causeway', 300000)]['metrics']
    assert lake['causeways'] >= 1 and lake['centre_on_island'] and lake['island_filled_share'] >= .9
    cliff = results[('cliff-harbour', 300000)]['metrics']
    assert cliff['below_cliff'] > 0 and cliff['stairs'] >= 1 and cliff['streets_up_the_cliff'] == 0 and cliff['harbours'] >= 1
    delta = results[('delta', 300000)]['metrics']
    assert delta['landmasses_in_footprint'] >= 2 and delta['landmasses_bridged'] == delta['landmasses_in_footprint']
    bay = results[('crescent-bay', 50000)]['metrics']
    assert bay['bay_shore_fronted_share'] >= .6 and bay['harbours'] >= 1
    assert results[('island', 50000)]['metrics']['quay_m'] > 0
    assert results[('peninsula', 50000)]['metrics']['on_spit_share'] >= .9
    assert 'hilltop' not in results[('valley', 300000)]['metrics']['patterns']
