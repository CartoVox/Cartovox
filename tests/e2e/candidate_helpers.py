"""Browser journey: twelve real candidates, one chosen, compared, varied,
carried to Choose and built as a real Quick world -- Create's steps 2 to 4
(Delta V5, tracks 2 and 3, and the whole-screen round: the spread, the side
panel's detail, the larger look, Choose's sharp map, globe and neighbours)."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import whole_search

from e2e.test_v082_flow import story_box


SEARCH_TIMEOUT = 240_000
# A Quick world takes about 1½ minutes alone; shards share the cores.
BUILD_TIMEOUT = 600_000


def _brief(atlas_page):
    atlas_page.open_workspace("create", "explorer")
    page = atlas_page.page
    if page.get_by_role("button", name="Generate a world").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    story_box(page).fill(
        "A broken archipelago of rival sea kingdoms around one inner sea.")
    return page


@pytest.fixture(scope='session')
def candidate_packet():
    """A finished twelve-card search, whole, as the browser receives it.

    A deterministic real coarse search supplies the public wire shape once.
    Journeys that use it test presentation; the real browser search and
    build stay in test_candidate_choice_flow's desktop journey and the
    seed/tier consistency suites."""
    from world.search import search_candidates, wire_result
    return {**wire_result(search_candidates(None, count=12, budget=24,
        search_seed=60613, width=60, height=30)), 'status': 'completed', 'job_id': 'ui-fixture'}


@pytest.fixture
def candidate_grid(atlas_page):
    """Answer each search whole at coarse resolution, using the submitted brief."""
    page = _brief(atlas_page)

    def completed(route):
        body = {**route.request.post_data_json, 'progressive': False, 'width': 60, 'height': 30}
        response = route.fetch(post_data=body, timeout=SEARCH_TIMEOUT)
        assert response.ok
        route.fulfill(json={**response.json(), 'status': 'completed'})

    page.route('**/api/search', completed)
    page.route('**/api/variations', completed)
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    with page.expect_response(lambda response: response.url.endswith('/api/search'),
                              timeout=SEARCH_TIMEOUT) as pending:
        page.locator('#btn-roll-batch').click()
    page.locator('#seed-grid .candidate-card').nth(11).wait_for(state='visible')
    return page, pending.value.json()


def answered_whole(atlas_page, answer, endpoint='/api/search'):
    """A routed search answers whole at once; page.request would bypass the route."""
    return answer


def choose_fourth(page):
    """Choose the fourth card as review_grid leaves it: (seed, name, names)."""
    names = page.locator('#seed-grid .candidate-name').all_text_contents()
    pick = page.locator('#seed-grid .candidate-pick').nth(3)
    pick.click()
    assert _chosen(page).get_attribute('data-seed') == pick.get_attribute('data-seed')
    return pick.get_attribute('data-seed'), pick.locator('.candidate-name').inner_text(), names


def _current(page):
    return page.locator(
        '#create-steps [aria-current="step"] .create-step-name').inner_text()


def _chosen(page):
    return page.locator('#seed-grid .candidate-pick[aria-checked="true"]')


def search_and_choose(atlas_page):
    page = _brief(atlas_page)
    # Quick searches 24 seeds; every one is drawn on the way, so twelve
    # matches cost nothing more than six did.
    page.locator("#create-step-candidates").click()
    page.locator("#candidate-search-depth").select_option("24")
    assert page.locator('#candidate-search-depth').input_value() == '24'
    assert page.locator("#candidate-search-cost").count() == 0
    assert page.locator("#candidate-search-label").inner_text().strip() == "Find 12 strong matches"
    # The search starts with one request and then polls its job.
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_json)
            if request.url.endswith("/api/search") and request.method == "POST" else None)
    # The description's words apply as they are typed; the search waits for
    # the reading and never asks (web/search-suggestions.js).
    with page.expect_response(lambda response: response.url.endswith("/api/search")
                              and response.json().get('status') == 'completed',
                              timeout=SEARCH_TIMEOUT) as pending:
        page.locator("#btn-roll-batch").click()
    data = whole_search(atlas_page, pending.value.json())
    assert data["budget"] == 24 and len(data["results"]) == 12
    # The search is drawn from the build's own structural inputs, and every
    # card says which ones (world/generation_inputs.py).
    searched = next(body for body in sent if body and "brief" in body)
    structural = ("brief", "overrides", "planet_profile", "tectonic_intent")
    assert all(field in searched for field in structural)
    assert searched["planet_profile"] == "earthlike"
    assert {row["inputs_hash"] for row in data["results"]} == {data["inputs_hash"]}
    assert {row["search_seed"] for row in data["results"]} == {data["search_seed"]}
    return page, data, searched, structural


def review_grid(atlas_page, page, data):
    page.locator("#seed-grid .candidate-card").nth(11).wait_for()
    assert _current(page) == "Choose a map"
    assert page.locator("#create-candidates-title").inner_text() == "12 matches"
    assert page.locator("#candidate-search-summary").inner_text().startswith(
        f"{data['pass_count']} of 24 passed")
    # No seed on a card: it is first shown on Choose.
    grid_text = page.locator("#seed-grid").inner_text()
    for row in data["results"]:
        assert str(row["seed"]) not in grid_text
    assert page.locator("#seed-grid .candidate-generate").count() == 0
    onward = page.locator("#btn-create-to-choose")
    assert onward.inner_text() == "Select for build" and onward.is_disabled()
    # Build is open before a world is chosen (93f0c4e4): it is also where a
    # seed is entered without searching.
    assert page.locator("#create-step-build").get_attribute("aria-disabled") != "true"
    status = page.locator('.create-actionbar-status[data-create-status="candidates"]')
    assert status.inner_text() == "Choose a world to continue"
    # Larger cards scroll inside the desktop main pane; the sheet and
    # stage stay fixed. Compact layouts let the stage scroll instead.
    page.locator('#seed-grid .candidate-card').last.scroll_into_view_if_needed()
    assert page.evaluate("""() => {
      const stage = document.querySelector('#tab-explorer .candidate-stage');
      const main = document.querySelector('.candidate-main').getBoundingClientRect();
      const last = [...document.querySelectorAll('#seed-grid .candidate-card')].pop()
        .getBoundingClientRect();
      return (innerWidth < 900 || (stage.scrollHeight <= stage.clientHeight + 1
        && last.bottom <= main.bottom + 1))
        && document.scrollingElement.scrollHeight <= document.scrollingElement.clientHeight + 1;
    }""")
    assert page.locator("#candidate-detail").get_attribute("data-detail") == "set"
    assert page.locator("#candidate-detail-name").inner_text() == "Across the 12"
    # The spread: a dot for every card, placed by two figures, and a dot
    # chooses its card.
    assert not page.locator("#candidate-spread").is_visible()
    page.locator("#compare-spread summary").click()
    dots = page.locator("#candidate-spread-plot .candidate-spread-dot")
    assert dots.count() == 12
    spread = page.locator("#candidate-spread")
    assert spread.get_attribute("data-x") != spread.get_attribute("data-y")
    first_dot = dots.first.get_attribute("data-seed")
    dots.first.click()
    assert page.locator(f'#seed-grid .candidate-pick[data-seed="{first_dot}"]').get_attribute(
        "aria-checked") == "true"
    # A card under the pointer shows a larger look beside it.
    page.locator("#seed-grid .candidate-card").nth(5).hover()
    page.locator("#candidate-peek").wait_for(state="visible")
    assert page.locator("#candidate-peek img").count() == 1
    page.mouse.move(2, 2)

    # A click chooses; arrows move the choice; the way on names it.
    cards = page.locator('#seed-grid .candidate-pick').evaluate_all("""cards => cards.map(card =>
      [Number(card.dataset.seed), card.querySelector('.candidate-name').textContent])""")
    names = [label for _, label in cards]
    assert len(names) == len(set(names)) == 12
    generated_names = {row['seed']: row['name'] for row in data['results']}
    assert {seed for seed, _ in cards} == set(generated_names)
    for seed, label in cards:
        base = generated_names[seed]
        assert label == base or re.fullmatch(re.escape(base) + r' (?:[IVX]+|[1-9]\d*)', label)
    third = page.locator("#seed-grid .candidate-pick").nth(2)
    third.click()
    name = third.locator(".candidate-name").inner_text()
    assert name == names[2]
    assert onward.inner_text() == f"Select for build · {name} →"
    assert status.inner_text() == ""
    # The side panel is the chosen world, whole.
    assert page.locator("#candidate-detail").get_attribute("data-detail") == "chosen"
    assert page.locator("#candidate-detail-name").inner_text() == name
    assert page.locator("#candidate-detail-image").is_visible()
    assert page.locator("#candidate-detail-checks li").count() >= 1
    page.keyboard.press("ArrowRight")
    chosen = _chosen(page)
    assert chosen.count() == 1
    name = chosen.locator(".candidate-name").inner_text()
    seed = chosen.get_attribute("data-seed")
    assert page.evaluate("document.activeElement.dataset.seed") == seed
    assert onward.inner_text() == f"Select for build · {name} →"

    return seed, name, names


def compare_neighbours(atlas_page, page, seed, name, names, whole=whole_search):
    onward = page.locator("#btn-create-to-choose")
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

    # True neighbours keep the parent's physical seed and vary bounded
    # structural settings. Distinct choice IDs identify cards with that
    # shared seed through selection, comparison, Build and the return path.
    assert page.locator("#candidate-variations-label").inner_text() == "Find 24 variations"
    with page.expect_response(lambda response: response.url.endswith("/api/variations")
                              and response.json().get('status') == 'completed',
                              timeout=SEARCH_TIMEOUT) as pending:
        page.locator("#btn-roll-similar").click()
    variations = whole(atlas_page, pending.value.json(), "/api/variations")
    assert variations["parent_seed"] == int(seed) and len(variations["results"]) == 24
    assert variations['variation_kind'] == 'neighbour'
    assert {row['seed'] for row in variations['results']} == {int(seed)}
    choice_ids = {row['choice_id'] for row in variations['results']}
    assert len(choice_ids) == 24 and int(seed) not in choice_ids
    assert all(row['variation_overrides'] for row in variations['results'])
    page.locator("#seed-grid .candidate-card").nth(23).wait_for()
    assert page.locator("#create-candidates-title").inner_text() == "24 variations"
    labels = page.evaluate("state.candidateVariations.map(row => row.label)")
    assert len(set(labels)) == 24 and not set(labels) & set(names)
    # Progressive ranking retains a card's first label, even when an early
    # neighbour is replaced. Final suffixes can therefore have gaps.
    assert all(re.fullmatch(rf'{re.escape(name)}·[1-9]\d*', label) for label in labels)
    first_variation = page.locator('#seed-grid .candidate-pick').nth(0)
    first_choice = first_variation.get_attribute('data-seed')
    first_name = first_variation.locator('.candidate-name').inner_text()
    first_variation.click()
    assert int(first_choice) in choice_ids
    assert _chosen(page).get_attribute('data-seed') == first_choice
    second_variation = page.locator('#seed-grid .candidate-pick').nth(1)
    second_choice = second_variation.get_attribute('data-seed')
    second_name = second_variation.locator('.candidate-name').inner_text()
    second_variation.click()
    assert first_choice != second_choice
    assert _chosen(page).get_attribute('data-seed') == second_choice
    # The two original comparisons survive, and adding two same-seed
    # neighbours must add two columns rather than merge their identities.
    for index in (0, 1):
        page.locator('#seed-grid .candidate-card').nth(index).locator('.compare-choice').click()
    assert page.locator('#compare-count').inner_text() == '4'
    page.locator('#btn-open-compare').click()
    page.locator('#candidate-compare').wait_for(state='visible')
    headings = page.locator('#compare-grid thead th[scope=col]')
    assert headings.count() == 4
    assert first_name in headings.all_text_contents() and second_name in headings.all_text_contents()
    page.locator('#btn-candidates-back').click()
    page.locator('#seed-grid').wait_for(state='visible')
    assert _chosen(page).get_attribute('data-seed') == second_choice
    # Build shows the shared physical seed; its strip still swaps unique
    # choices and their names, without losing the original match set.
    _chosen(page).focus()
    page.keyboard.press('Enter')
    page.locator('#create-stage-build').wait_for(state='visible')
    assert page.locator('#create-choose-title').inner_text() == second_name
    assert page.locator('#create-chosen-seed').inner_text() == seed
    assert page.locator('#create-choose-strip .create-choose-neighbour').count() == 24
    assert page.locator('#create-choose-strip [aria-checked="true"]').get_attribute('data-seed') == second_choice
    page.locator(f'#create-choose-strip [data-seed="{first_choice}"]').click()
    assert page.locator('#create-choose-title').inner_text() == first_name
    assert page.locator('#create-chosen-seed').inner_text() == seed
    atlas_page.open_create_step('candidates')
    assert _chosen(page).get_attribute('data-seed') == first_choice
    page.locator("#btn-candidates-back").click()
    page.locator("#seed-grid .candidate-card").nth(11).wait_for()
    assert page.locator("#seed-grid .candidate-card").count() == 12
    # Returning changes the visible set, not the chosen world. The selected
    # variation remains available to Build until an original match is chosen.
    assert page.evaluate('state.candidateSelected') == int(first_choice)
    assert onward.inner_text() == f'Select for build · {first_name} →'
    page.locator(f'#seed-grid .candidate-pick[data-seed="{seed}"]').click()
    assert _chosen(page).get_attribute("data-seed") == seed


def review_build(atlas_page, page, seed, name):
    onward = page.locator("#btn-create-to-choose")
    # Enter opens Build with the chosen preview, seed and output controls.
    _chosen(page).focus()
    page.keyboard.press("Enter")
    page.locator("#create-stage-build").wait_for(state="visible")
    assert _current(page) == "Build"
    expect(page.locator("#create-choose-title")).to_have_text(name)
    assert page.locator("#create-chosen-seed").inner_text() == seed
    assert page.locator("#header-seed-input").input_value() == seed
    assert page.locator("#create-choose-image").is_visible()
    assert page.locator("#create-choose-checks li").count() >= 1
    assert page.locator("#btn-choose-preview").is_visible()
    assert "btn-primary" in (page.locator("#btn-generate-full").get_attribute("class") or "")
    # The map is drawn sharp on arrival, in the soft image's box, with a
    # globe of the same map beside it.
    box = page.locator(".create-choose-map").bounding_box()
    with page.expect_response(lambda response: response.url.endswith("/api/preview"),
                              timeout=SEARCH_TIMEOUT) as pending:
        page.wait_for_function(
            "document.getElementById('create-choose').dataset.preview === 'sharp'",
            timeout=SEARCH_TIMEOUT)
    assert pending.value.ok
    sharp = page.locator("#create-choose-sharp")
    assert sharp.is_visible()
    assert sharp.evaluate("img => img.naturalWidth") >= 480
    assert page.locator(".create-choose-map").bounding_box() == box
    assert page.locator("#create-choose-globe").is_visible()
    # Its neighbours: the twelve, this one marked; one click swaps to
    # another without going back.
    neighbours = page.locator("#create-choose-strip .create-choose-neighbour")
    assert neighbours.count() == 12
    assert page.locator('#create-choose-strip [aria-checked="true"]').get_attribute(
        "data-seed") == seed
    other = page.locator('#create-choose-strip .create-choose-neighbour:not(.is-selected)').first
    other_seed = other.get_attribute("data-seed")
    other_name = other.locator(".create-choose-neighbour-name").inner_text()
    other.click()
    assert page.locator("#create-choose-title").inner_text() == other_name
    assert page.locator("#create-chosen-seed").inner_text() == other_seed
    page.locator(f'#create-choose-strip [data-seed="{seed}"]').click()
    assert page.locator("#create-chosen-seed").inner_text() == seed

    # Back to Describe and forward again: nothing chosen is lost.
    atlas_page.open_create_step("describe")
    atlas_page.open_create_step("candidates")
    assert _chosen(page).get_attribute("data-seed") == seed

    # A reload keeps the twelve, the choice and the step.
    atlas_page.reload()
    atlas_page.open_workspace("create", "explorer")
    page.locator("#seed-grid .candidate-card").nth(11).wait_for()
    assert _current(page) == "Choose a map"
    assert _chosen(page).get_attribute("data-seed") == seed
    assert onward.inner_text() == f"Select for build · {name} →"
    onward.click()
    page.locator("#create-stage-build").wait_for(state="visible")
    assert page.locator("#create-chosen-seed").inner_text() == seed
    assert _current(page) == "Build"
    # Build names the chosen world and seed beside its preview.
    assert page.locator("#create-build-lead").inner_text() == name
    assert page.locator("#create-chosen-seed").inner_text() == seed
    # Its checks are measured again at the grid a Quick build simulates.
    page.wait_for_function(
        "document.getElementById('create-choose').dataset.checks === 'detail'",
        timeout=SEARCH_TIMEOUT)
    assert page.locator("#create-choose-checks li").count() >= 1


def build_chosen(atlas_page, page, data, searched, structural, seed):
    # A real Quick world, end to end. What to make is one choice with its
    # own time and memory; Generate is the one brass button, at the foot.
    page.locator(".create-make-option:has(#create-make-quick)").click()
    assert page.locator("#create-make-quick").is_checked()
    page.locator('[data-make-memory="quick"]').filter(has_text="memory").wait_for()
    generate = page.get_by_role("button", name="Create Quick world", exact=True)
    assert "btn-primary" in (generate.get_attribute("class") or "")
    with page.expect_response(lambda response: response.url.endswith("/api/generate"),
                              timeout=60_000) as started:
        generate.click()
    payload = started.value.request.post_data_json
    assert payload["seed"] == int(seed)
    assert (payload["tier"], payload["atlas"]) == ("quick", False)
    # The build is given exactly the inputs the card was drawn from, and
    # carries the card's promise to keep with the world.
    assert {field: payload[field] for field in structural} == {
        field: searched[field] for field in structural}
    assert payload["candidate"]["seed"] == int(seed)
    assert payload["candidate"]["search_seed"] == data["search_seed"]
    assert payload["candidate"]["inputs_hash"] == data["inputs_hash"]
    world_id = started.value.json()["world_id"]
    # Set the progress window aside: the sheet shows the run in its place
    # of the dock, and Generate waits for it.
    page.locator("#generation-modal:not(.hidden)").wait_for()
    page.locator("#btn-close-modal").click()
    page.locator("#create-build-run").wait_for(state="visible")
    assert not page.locator("#generation-dock").is_visible()
    assert generate.is_disabled()
    page.locator("#btn-create-run-details").click()
    page.locator("#generation-modal:not(.hidden)").wait_for()
    # On finish the world opens in World, as it always has.
    page.locator("#btn-view-generated-world").wait_for(
        state="visible", timeout=BUILD_TIMEOUT)
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=60_000)
    # The folder took the world's name when its first build ended
    # (world/world_move.py); the page knows where it went.
    world_id = page.evaluate("id => window.AtlasWorldFolder.current(id)", world_id)
    page.wait_for_function("id => state.activeWorldId === id", arg=world_id,
                           timeout=60_000)
    # The first map can now be the published Sketch. Read the promise
    # from the settled Quick world and let its writer finish before the
    # journey releases the Library to the next test.
    if payload.get("progressive"):
        page.wait_for_function("""async id => {
            const reply = await fetch(`/api/worlds/${encodeURIComponent(id)}/publication`,
                                      {cache: 'no-store'});
            if (!reply.ok) return false;
            const progress = await reply.json();
            return !progress.refining && progress.state === 'complete';
        }""", arg=world_id, timeout=BUILD_TIMEOUT, polling=1000)
    # The saved world kept the card's promise and says which of it held.
    promise = page.evaluate(
        "id => fetch(`/api/worlds/${id}`).then(response => response.json())"
        ".then(world => world.candidate_promise)", world_id)
    assert promise["seed"] == int(seed) and promise["search_seed"] == data["search_seed"]
    assert promise["inputs_match"] is True
    assert promise["checks"] and all(row["saved"] is not None for row in promise["checks"])
