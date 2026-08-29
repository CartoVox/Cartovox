"""Late capability must join the routing layer when it joins the product."""

from __future__ import annotations

import re
from pathlib import Path

from world import workflows
from world.map_catalog import (DASHBOARD_RESOLUTION_NOTICE, STATIC_MAP_VIEWS,
                               STYLE_TITLES)

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
SHELL_CSS = (ROOT / "web" / "dashboard-shell.css").read_text(
    encoding="utf-8")


def test_every_finite_catalogued_map_view_has_a_route():
    catalogued = {row["id"] for row in STATIC_MAP_VIEWS}
    assert set(workflows.MAP_VIEW_ROUTES) == catalogued
    assert all(workflows.MAP_VIEW_ROUTES.values())


def test_the_seven_late_map_views_are_routed_by_the_live_tour_task():
    expected = {
        "natural_regions", "domestication", "groundwater", "koppen",
        "sea_ice", "soil_properties", "crust_history",
    }
    assert set(workflows.LATE_MAP_VIEWS) == expected
    task = next(row for row in workflows.CAPABILITY_TOUR
                if row["id"] == "scientific_maps")
    assert set(task["map_views"]) == expected
    assert task["element"] == "layer-bar"
    assert task["prepare"] == "map_views"
    assert all(workflows.MAP_VIEW_ROUTES[view]
               == "capability_tour:scientific_maps" for view in expected)


def test_runtime_catalogue_families_are_classified_too():
    routes = workflows.RUNTIME_MAP_VIEW_ROUTES
    assert set(routes) == {
        "style_*", "vector_sheet", "atlas_*", "projection_*",
    }
    style_views = {f"style_{name}" for name in STYLE_TITLES}
    assert style_views
    assert all(view.startswith("style_") for view in style_views)
    assert routes["style_*"] == "map_library:cartography"
    assert routes["vector_sheet"] == "capability_tour:vector_export"
    assert routes["atlas_*"] == "purpose:atlas"
    assert routes["projection_*"] == "map_library:projections"


def test_every_reachable_workspace_has_a_route():
    present = set(re.findall(
        r'<section id="tab-([a-z-]+)" class="tab-view', INDEX))
    assert present == set(workflows.TABS)
    assert present == set(workflows.WORKSPACE_ROUTES)
    assert all(workflows.WORKSPACE_ROUTES.values())
    assert (workflows.WORKSPACE_ROUTES["region-project"]
            == "capability_tour:regional_project")


def test_recipes_and_regional_projects_end_on_live_controls():
    tasks = {row["id"]: row for row in workflows.CAPABILITY_TOUR}
    assert tasks["saved_recipes"]["element"] == "btn-settings-save-recipe"
    assert tasks["regional_project"]["element"] == "region-project-select"
    for task_id in ("saved_recipes", "regional_project"):
        assert f'id="{tasks[task_id]["element"]}"' in INDEX


def test_the_tour_heading_cannot_keep_a_stale_task_count():
    assert '<span class="eyebrow">Useful tasks</span>' in INDEX
    assert "Five useful tasks" not in INDEX


def test_the_client_prepares_the_first_available_late_map():
    start = APP.index("function prepareCapabilityTask")
    block = APP[start:APP.index("function goToCapabilityPrerequisite", start)]
    assert "task.prepare === 'map_views'" in block
    assert "task.map_views || []" in block
    assert "view.id === id && view.available" in block
    assert "selectMapView(viewId)" in block


def test_the_three_regional_concepts_are_distinguished_where_chosen():
    start = INDEX.index('class="capability-crosslink capability-crosslink-world')
    block = INDEX[start:INDEX.index('id="map-layer-legend"', start)]
    for label, meaning in (
            ("Natural region", "a measured landscape the simulation found"),
            ("Regional Lens", "a temporary close view centred where you choose"),
            ("Regional Project", "a saved child map for your notes, pins, and routes")):
        assert label in block
        assert meaning in block
    assert 'data-ui-action="open-codex-view" data-view="lands"' in block
    assert 'data-capability-task="regional_lens"' in block
    assert 'data-capability-task="regional_project"' in block
    assert ".regional-concept-key" in SHELL_CSS


def test_resolution_honesty_is_an_early_promise_and_a_world_measurement():
    promise = workflows.RESOLUTION_PROMISE
    assert "never invents geography below one saved simulation cell" in promise
    assert "kilometres per cell" in promise
    assert "do not claim extra simulation detail" in promise
    assert workflows.catalog()["resolution_promise"] == promise

    promise_at = INDEX.index('id="create-resolution-promise"')
    question_at = INDEX.index('id="create-start"')
    assert promise_at < question_at
    assert 'id="create-resolution-promise-text"' in INDEX
    assert "createRoute.catalog.resolution_promise" in APP
    assert "resolutionPromise.textContent" in APP

    # The pre-run promise becomes a number on a saved world; it is not a
    # substitute for the measured badge.
    assert "do not increase simulation resolution" in DASHBOARD_RESOLUTION_NOTICE
    assert "below one saved simulation cell" in DASHBOARD_RESOLUTION_NOTICE
    assert 'id="map-resolution-summary"' in INDEX
    assert 'id="map-resolution-explanation"' in INDEX
