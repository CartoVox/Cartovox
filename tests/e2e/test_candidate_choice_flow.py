"""Browser journey: twelve real candidates, one chosen, compared, varied and
carried to Choose -- Create's steps 2 and 3 (Delta V5, track 2)."""
from __future__ import annotations

import re

import pytest

pytestmark = pytest.mark.e2e

SEARCH_TIMEOUT = 240_000


def _brief(atlas_page):
    atlas_page.open_workspace("create", "explorer")
    page = atlas_page.page
    if page.get_by_role("button", name="Generate a new world").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator("#brief-thesis").fill(
        "A broken archipelago of rival sea kingdoms around one inner sea.")
    return page


def _current(page):
    return page.locator(
        '#create-steps [aria-current="step"] .create-step-name').inner_text()


def _chosen(page):
    return page.locator('#seed-grid .candidate-pick[aria-checked="true"]')


def test_twelve_candidates_one_choice_compare_variations_and_choose(atlas_page):
    page = _brief(atlas_page)
    # Quick searches 24 seeds; every one is drawn on the way, so twelve
    # matches cost nothing more than six did.
    page.locator("#brief-budget").select_option("24")
    assert page.locator("#candidate-search-cost").inner_text() == "about 20 s"
    assert page.locator("#btn-roll-batch").inner_text().strip() == "Find 12 strong matches"
    with page.expect_response(lambda response: response.url.endswith("/api/search"),
                              timeout=SEARCH_TIMEOUT) as pending:
        page.locator("#btn-roll-batch").click()
    data = pending.value.json()
    assert data["budget"] == 24 and len(data["results"]) == 12
    page.locator("#seed-grid .candidate-card").nth(11).wait_for()
    assert _current(page) == "Candidates"
    assert page.locator("#create-candidates-title").inner_text() == "12 matches"
    assert page.locator("#candidate-search-summary").inner_text().startswith(
        f"{data['pass_count']} of 24 passed")
    # No seed on a card: it is first shown on Choose.
    grid_text = page.locator("#seed-grid").inner_text()
    for row in data["results"]:
        assert str(row["seed"]) not in grid_text
    assert page.locator("#seed-grid .candidate-generate").count() == 0
    onward = page.locator("#btn-create-to-choose")
    assert onward.inner_text() == "Continue →" and onward.is_disabled()
    assert page.locator("#create-step-choose").get_attribute("aria-disabled") == "true"

    # A click chooses; arrows move the choice; the way on names it.
    third = page.locator("#seed-grid .candidate-pick").nth(2)
    third.click()
    name = third.locator(".candidate-name").inner_text()
    assert re.fullmatch(r"World [A-L]", name)
    assert onward.inner_text() == f"Continue with {name} →"
    page.keyboard.press("ArrowRight")
    chosen = _chosen(page)
    assert chosen.count() == 1
    name = chosen.locator(".candidate-name").inner_text()
    seed = chosen.get_attribute("data-seed")
    assert page.evaluate("document.activeElement.dataset.seed") == seed
    assert onward.inner_text() == f"Continue with {name} →"

    # Compare two side by side, over the grid, and come back.
    for index in (0, 5):
        page.locator("#seed-grid .candidate-card").nth(index).locator(".compare-choice").click()
    assert page.locator("#compare-count").inner_text() == "2"
    assert page.locator('.tab-btn[data-tab="compare"]').count() == 0
    page.locator("#btn-open-compare").click()
    page.locator("#candidate-compare").wait_for(state="visible")
    assert page.locator("#create-candidates-title").inner_text() == "Compare 2"
    assert page.locator("#compare-grid thead th[scope=col]").count() == 2
    assert page.locator("#compare-grid tbody th[scope=row]").first.inner_text() == "Fit"
    page.locator("#btn-candidates-back").click()
    page.locator("#seed-grid").wait_for(state="visible")
    assert _chosen(page).get_attribute("data-seed") == seed

    # 24 variations of the chosen one fill the same grid; back to the 12.
    with page.expect_response(lambda response: response.url.endswith("/api/variations"),
                              timeout=SEARCH_TIMEOUT) as pending:
        page.locator("#btn-roll-similar").click()
    variations = pending.value.json()
    assert variations["parent_seed"] == int(seed) and len(variations["results"]) == 24
    page.locator("#seed-grid .candidate-card").nth(23).wait_for()
    assert page.locator("#create-candidates-title").inner_text() == f"24 variations of {name}"
    page.locator("#btn-candidates-back").click()
    page.locator("#seed-grid .candidate-card").nth(11).wait_for()
    assert page.locator("#seed-grid .candidate-card").count() == 12
    assert _chosen(page).get_attribute("data-seed") == seed

    # Enter goes on: Choose shows the chosen world and its seed, first here.
    _chosen(page).focus()
    page.keyboard.press("Enter")
    page.locator("#create-stage-choose").wait_for(state="visible")
    assert _current(page) == "Choose"
    assert page.locator("#create-choose-title").inner_text() == name
    assert page.locator("#create-chosen-seed").inner_text() == seed
    assert page.locator("#header-seed-input").input_value() == seed
    assert page.locator("#create-choose-image").is_visible()
    assert page.locator("#create-choose-checks li").count() >= 1
    assert page.locator("#btn-choose-preview").is_visible()
    assert "btn-primary" in (page.locator("#btn-create-to-build").get_attribute("class") or "")

    # Back to Describe and forward again: nothing chosen is lost.
    atlas_page.open_create_step("describe")
    atlas_page.open_create_step("candidates")
    assert _chosen(page).get_attribute("data-seed") == seed

    # A reload keeps the twelve, the choice and the step.
    atlas_page.reload()
    atlas_page.open_workspace("create", "explorer")
    page.locator("#seed-grid .candidate-card").nth(11).wait_for()
    assert _current(page) == "Candidates"
    assert _chosen(page).get_attribute("data-seed") == seed
    assert onward.inner_text() == f"Continue with {name} →"
    onward.click()
    page.locator("#create-stage-choose").wait_for(state="visible")
    assert page.locator("#create-chosen-seed").inner_text() == seed
    page.locator("#btn-create-to-build").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    assert seed in page.locator("#create-build-lead").inner_text()
