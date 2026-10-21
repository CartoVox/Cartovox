"""One real search/variation/Quick-build path; layout interaction runs separately."""
import pytest
from e2e.candidate_helpers import (search_and_choose, review_grid,
    compare_neighbours, review_build, build_chosen)

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop',
    reason='Real generation once; candidate UI is covered at all three layouts')]


def test_twelve_candidates_one_choice_compare_variations_choose_and_build(atlas_page):
    page, data, searched, structural = search_and_choose(atlas_page)
    seed, name, names = review_grid(atlas_page, page, data)
    compare_neighbours(atlas_page, page, seed, name, names)
    review_build(atlas_page, page, seed, name)
    build_chosen(atlas_page, page, data, searched, structural, seed)
