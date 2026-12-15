"""Archipelago provenance is independent of the order of connected islands."""
import json
import math
import subprocess

import numpy as np
import pytest

from world import archipelago
from world.candidate_replay import replay
from world.candidate_selection import selection
from world.sphere import Grid

GRID = Grid(240, 120, 6371)
SEA = np.full((120, 240), -3000.)
SOURCE = 'a'*64


def chain(**changes):
    return dict(dict(id='family', kind='archipelago', points=[[-60000000,0],[60000000,0]],
                     count=4, seed=19, look='volcanic', follow='arc'), **changes)


def run(*records, field=SEA):
    return replay(GRID, field, selection(GRID, field > 0, SOURCE), SOURCE, list(records))


@pytest.mark.parametrize("look", archipelago.LOOKS)
def test_same_islands_as_sculpt_in_both_languages(look):
    result = run(chain(look=look))
    sculpt = dict(group_id='family', mode='archipelago', look=look, count=4, seed=19,
                  path=[dict(lat=0, lon=-60), dict(lat=0, lon=60)])
    out = SEA.copy()
    archipelago.apply(GRID, out, sculpt)
    np.testing.assert_array_equal(result.elevation, out)
    args = [sculpt, 6371, math.pi*6371/120]
    js = json.loads(subprocess.check_output(['node','-e',
        "console.log(JSON.stringify(require('./web/sculpt-engine.js').archGenerate(...JSON.parse(process.argv[1]))))",
        json.dumps(args)]))["islands"]
    for i, (a, b) in enumerate(zip(archipelago.generate(*args[:2], cell_km=args[2]), js, strict=True)):
        assert a['member_id'] == b['member_id'] == f'family:{i+1}'
        for k in ['lat','lon','radius_km','delta_m']:
            assert a[k] == pytest.approx(b[k])
    assert len(result.family.names) == 5
    np.testing.assert_array_equal(result.family.tags > 0, out > 0)
    assert run(chain(seed=57, look=look)).family.names == result.family.names
    assert run().family is None


def test_move_copy_cut_and_reroll_preserve_only_member_cells():
    start = run(chain())
    group, = start.family.groups(start.index)
    assert len(group['parts']) == 4 and not group['joined']
    targets = [p['id'] for p in group['parts']]
    move = dict(id='east', kind='move', targets=targets, pivot=[0,0], destination=[0,30000000])
    moved = run(chain(), move)
    assert moved.family.names == start.family.names
    assert not (moved.land & start.land).any()
    np.testing.assert_array_equal(moved.family.tags > 0, moved.land)
    cloned = run(chain(), dict(move,kind='duplicate'))
    assert len(cloned.family.groups(cloned.index)) == 2
    np.testing.assert_array_equal(cloned.family.tags[start.land], start.family.tags[start.land])
    rolled = run(chain(),dict(id='again',kind='reroll',group_id='family',seed=543))
    assert rolled.family.names == start.family.names
    np.testing.assert_array_equal(rolled.elevation, run(chain(seed=543)).elevation)
    with pytest.raises(ValueError):
        run(chain(),dict(id='again',kind='reroll',group_id='other',seed=543))
    added = run(chain(), dict(kind='add', id='bridge', points=[[-45000000,0],[-30000000,0]],
                              radius_m=350000, height_m=900))
    assert added.family.groups(added.index)[0]['joined']
    assert not np.any(added.family.tags[~start.land])
