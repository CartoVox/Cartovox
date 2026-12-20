"""Create's candidate journey: one real search, variation and Quick build at
desktop, and the compare/neighbour and Build-review steps at every layout
against a fixed search answer."""
import pytest
from e2e.candidate_helpers import (answered_whole, build_chosen, candidate_grid,  # noqa: F401
    choose_fourth, compare_neighbours, review_build, review_grid,
    search_and_choose)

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
    from playwright.sync_api import expect

    page, _ = candidate_grid
    pictures = page.locator("#seed-grid .candidate-pick img")
    for i in range(6):
        expect(pictures.nth(i)).to_be_in_viewport(ratio=0.99)
    seed, name, names = choose_fourth(page)
    compare_neighbours(atlas_page, page, seed, name, names, whole=answered_whole)


def test_build_review_keeps_the_choice_through_a_reload(atlas_page, candidate_grid):
    page, _ = candidate_grid
    seed, name, _ = choose_fourth(page)
    review_build(atlas_page, page, seed, name)


@pytest.mark.viewports('minimum', reason='Taller type wraps the rail actions at 960 × 640.')
def test_candidate_actions_scroll_clear_of_the_footer(atlas_page, candidate_grid):
    page, _ = candidate_grid
    choose_fourth(page)
    for index in (0, 5):
        page.locator('#seed-grid .candidate-card').nth(index).locator('.compare-choice').click()
    page.evaluate("atlasAppSettings.set({appearance:{textScale:1.25}})")
    page.evaluate("document.fonts.ready")
    footer = page.locator('.candidate-stage > .create-stage-foot')
    actions = page.locator('.candidate-rail-actions button:visible')
    assert actions.count() >= 2
    for button in actions.all():
        button.scroll_into_view_if_needed()
        box = button.bounding_box()
        assert box['y'] + box['height'] <= footer.bounding_box()['y'], button.inner_text()
        assert button.evaluate("""el => {
            const r = el.getBoundingClientRect();
            return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
        }"""), button.inner_text()
    page.locator('#btn-open-compare').click()
    page.locator('#candidate-compare').wait_for(state='visible')
