"""Search effort and variety preserve required-check separation and replay."""
from unittest.mock import patch

import pytest

from world.search import _Shortlist, _quality, search_candidates
from tests.test_neighbour_variations import fake_preview
from tests.test_search_seed_plan import search


def test_extended_search_is_bounded_and_streaming_preserves_the_final_order():
    with patch('world.search._cached_preview', side_effect=fake_preview):
        result = search({},count=6,budget=9999,diversity_weight=0)
    assert result['budget']==512 and result['result_count']==6
    assert result['diversity_weight']==0


@pytest.mark.parametrize('weight', [True,-1,97,float('nan'),'strong'])
def test_invalid_diversity_cannot_reach_a_preview(weight):
    with patch('world.search._cached_preview') as preview:
        with pytest.raises(ValueError): search_candidates({},diversity_weight=weight)
        preview.assert_not_called()


def test_zero_diversity_orders_only_by_fit_and_other_weights_retain_incremental_equivalence():
    rows = [dict(seed=i,contract={'score':100-i,'build_margin':0,'checks':[]},
                 metrics={'shape_signature':[i%3]*288}) for i in range(12)]
    selected = _Shortlist(6,0).extend(rows).rows()
    assert [row['seed'] for row in selected]==list(range(6))
    for weight in (0,24,48,96):
        growing = _Shortlist(6,weight)
        for row in rows: growing.add(row)
        assert growing.rows()==_Shortlist(6,weight).extend(rows).rows()
