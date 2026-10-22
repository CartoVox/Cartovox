"""Create's candidate journey: one real search, variation and Quick build at
desktop, and the compare/neighbour and Build-review steps at every layout
against a fixed search answer."""
import pytest
from e2e.candidate_helpers import (answered_whole, build_chosen, candidate_grid,  # noqa: F401
    candidate_packet, choose_fourth, compare_neighbours, review_build, review_grid,
    search_and_choose, variation_packets)

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop',
    reason='Real generation once; the steps it walks run at every layout below')
def test_twelve_candidates_one_choice_compare_variations_choose_and_build(atlas_page):
    page, data, searched, structural = search_and_choose(atlas_page)
    seed, name, names = review_grid(atlas_page, page, data)
    compare_neighbours(atlas_page, page, seed, name, names)
    review_build(atlas_page, page, seed, name)
    build_chosen(atlas_page, page, data, searched, structural, seed)


def test_compare_and_neighbours_keep_the_choice(atlas_page, candidate_grid):
    seed, name, names = choose_fourth(candidate_grid)
    compare_neighbours(atlas_page, candidate_grid, seed, name, names, whole=answered_whole)


def test_build_review_keeps_the_choice_through_a_reload(atlas_page, candidate_grid):
    seed, name, _ = choose_fourth(candidate_grid)
    review_build(atlas_page, candidate_grid, seed, name)
