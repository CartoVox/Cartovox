"""Browser journey: mountains marked in Create, before the world exists.

The Mountain guide could be painted on an import's guide page and in the
Sculptor once a world existed. Create's Shape of the land now has a folded
"Mark your mountains": a blank sheet of the planet, the land shape's sample
coast faint under it, and the Sculptor's strengths. One belt is painted,
the search ranks the cards by how much of it their land carries and every
card shows the belt with that share, the best card is chosen and built at
Quick, and the built world's own review says the belt stood up as
mountains: at least 80% of the marked land above 1,500 m, or the reason
it did not (world/mountain_guide.py review).
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from e2e.candidate_helpers import BUILD_TIMEOUT, SEARCH_TIMEOUT, whole_search
from e2e.clipped_text import format_rows, scan

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]

#: One broad belt of mountains across the middle latitudes, where most land
#: shapes put land.
BELT = [(28.0, -60.0), (30.0, -30.0), (32.0, 0.0), (30.0, 30.0)]


def _paint(page, points):
    box = page.locator("#mountain-sketch-canvas").bounding_box()
    screen = [(box["x"] + (lon + 180.0) / 360.0 * box["width"],
               box["y"] + (90.0 - lat) / 180.0 * box["height"]) for lat, lon in points]
    page.mouse.move(*screen[0])
    page.mouse.down()
    for a, b in zip(screen, screen[1:]):
        for k in range(1, 9):
            page.mouse.move(a[0] + (b[0] - a[0]) * k / 8, a[1] + (b[1] - a[1]) * k / 8)
    page.mouse.up()


def test_a_belt_marked_in_create_is_searched_shown_and_built_as_mountains(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.get_by_role("button", name="Generate a new world").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator("#create-step-candidates").click()
    page.locator("#candidate-search-depth").select_option("24")
    page.locator("#create-step-describe").click()

    # Folded and optional: one line in Shape of the land.
    page.locator("#brief-tab-land").click()
    group = page.locator("#brief-group-mountain-guide")
    group.wait_for(state="visible")
    assert group.get_attribute("open") is None
    assert page.locator("#brief-mountain-guide-summary").inner_text() == "Optional · nothing marked"
    group.locator("summary").click()
    page.screenshot(path=str(tmp_path / "mountain-fold.png"))
    page.locator("#btn-mountain-sketch-edit").click()
    sheet = page.locator("#mountain-sketch-modal")
    sheet.wait_for(state="visible")
    # The sheet never traps: its ×, Done and Escape all leave it.
    page.keyboard.press("Escape")
    sheet.wait_for(state="hidden")
    page.locator("#btn-mountain-sketch-edit").click()
    sheet.wait_for(state="visible")
    assert page.locator('[data-mountain-sketch-strength="mountains"]').get_attribute(
        "aria-pressed") == "true"
    # High peaks: a Mountains belt this wide measured 80.5% here, its painted
    # edges standing at about half its core, too close to the line to gate on.
    page.locator('[data-mountain-sketch-strength="high"]').click()
    assert page.locator('[data-mountain-sketch-strength="high"]').get_attribute(
        "aria-pressed") == "true"
    page.locator("#mountain-sketch-width").fill("600")
    assert page.locator("#mountain-sketch-width-value").inner_text() == "600 km"
    _paint(page, BELT)
    page.wait_for_function(
        "() => (state.activeBrief?.mountain_guide?.strokes || []).length === 1")
    stroke = page.evaluate("state.activeBrief.mountain_guide.strokes[0]")
    assert stroke["strength"] == "high" and stroke["width_km"] == 600
    assert len(stroke["points"]) >= 4
    assert stroke["points"][0]["lat"] == pytest.approx(BELT[0][0], abs=3)
    assert stroke["points"][0]["lon"] == pytest.approx(BELT[0][1], abs=3)
    # A second stroke, undone.
    _paint(page, BELT[1:3])
    page.wait_for_function(
        "() => (state.activeBrief?.mountain_guide?.strokes || []).length === 2")
    page.locator("#btn-mountain-sketch-undo").click()
    page.wait_for_function(
        "() => (state.activeBrief?.mountain_guide?.strokes || []).length === 1")
    assert page.locator("#mountain-sketch-count").inner_text() == "1 belt marked"
    page.screenshot(path=str(tmp_path / "mountain-sketch.png"))
    clipped = [row for row in scan(page) if "mountain-sketch" in row["selector"]]
    assert not clipped, format_rows(clipped)
    page.locator("#btn-mountain-sketch-done").click()
    sheet.wait_for(state="hidden")
    assert page.locator("#btn-mountain-sketch-edit").inner_text() == "Edit the marks"
    # The brief is saved with its marks, like any choice on the sheet.
    saved = page.evaluate(
        "JSON.parse(localStorage.getItem('fantasymap.worldBrief') || '{}').mountain_guide")
    assert len((saved or {}).get("strokes") or []) == 1

    # Candidates: every card is drawn with the belt and ranked by its cover.
    page.locator("#create-step-candidates").click()
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_json)
            if request.url.endswith("/api/search") and request.method == "POST" else None)
    with page.expect_response(lambda response: response.url.endswith("/api/search")
                              and response.json().get("status") == "completed",
                              timeout=SEARCH_TIMEOUT) as pending:
        page.locator("#btn-roll-batch").click()
        if page.locator("#search-suggestions-modal").is_visible():
            atlas_page.answer_suggestions("without")
    searched = next(body for body in sent if body and "brief" in body)
    assert len(searched["brief"]["mountain_guide"]["strokes"]) == 1
    data = whole_search(atlas_page, pending.value.json())
    assert data["results"]
    covers = [row["mountain_guide"]["land_share"] for row in data["results"]]
    assert all(0.0 <= share <= 1.0 for share in covers)
    page.locator("#seed-grid .candidate-card").first.wait_for()
    assert page.locator("#seed-grid .candidate-guide-marks").count() == len(data["results"])
    shares = page.locator("#seed-grid .candidate-guide-share")
    assert shares.count() == len(data["results"])
    assert shares.first.inner_text().endswith("% on land")
    page.screenshot(path=str(tmp_path / "mountain-cards.png"))
    clipped = [row for row in scan(page) if "candidate-guide" in row["selector"]]
    assert not clipped, format_rows(clipped)

    best = max(data["results"], key=lambda row: row["mountain_guide"]["land_share"])
    seed = str(best["seed"])
    page.locator(f'#seed-grid .candidate-pick[data-seed="{seed}"]').click()
    page.locator("#btn-create-to-choose").click()
    page.locator("#create-stage-build").wait_for(state="visible")
    page.locator(".create-make-option:has(#create-make-quick)").click()
    generate = page.get_by_role("button", name="Create Quick world", exact=True)
    with page.expect_response(lambda response: response.url.endswith("/api/generate"),
                              timeout=60_000) as started:
        generate.click()
    payload = started.value.request.post_data_json
    assert payload["brief"]["mountain_guide"] == searched["brief"]["mountain_guide"]
    assert payload["candidate"]["inputs_hash"] == data["inputs_hash"]
    world_id = started.value.json()["world_id"]
    page.locator("#btn-view-generated-world").wait_for(state="visible", timeout=BUILD_TIMEOUT)
    world_id = page.evaluate("id => window.AtlasWorldFolder.current(id)", world_id)

    # The marks are the world's own Mountain guide record, and its review
    # says the belt became mountains, or why not.
    from world.override import get_world_overrides
    from world.paths import worlds_root
    world_dir = Path(worlds_root()) / world_id
    try:
        records = [row for row in get_world_overrides(str(world_dir))["elevation_nudges"]
                   if row.get("mode") == "mountain_guide"]
        assert len(records) == 1 and records[0]["from_brief"] is True
        guide = page.evaluate(
            "id => fetch(`/api/worlds/${id}/mountain-guide`).then(r => r.json())", world_id)
        review = guide["review"]
        assert review["sources"] == ["painted"]
        share = review["mountain_share_above_1500m"]
        assert share is not None
        if share < 0.8:
            assert review["unhonoured"] and all(row["reason"] for row in review["unhonoured"]), review
        else:
            assert share >= 0.8
        # The frame the belt was drawn in held.
        world = page.evaluate("id => fetch(`/api/worlds/${id}`).then(r => r.json())", world_id)
        frame = (world.get("summary") or {}).get("frame") or {}
        if frame:
            assert frame.get("seam_shift_cells") == 0
        print(f"marked land above 1,500 m: {share:.1%} (card cover {best['mountain_guide']['land_share']:.1%})")
    finally:
        shutil.rmtree(world_dir, ignore_errors=True)
