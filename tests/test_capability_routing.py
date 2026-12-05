"""Late capability must join the routing layer when it joins the product."""

from __future__ import annotations

from app_composition_probe import run_app_section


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
    # The library, not the layer bar. A step that names seven maps has to
    # land where they are listed: "It should open the Map Library window
    # where those things are actually selected, took me a while to realize
    # that's where those were."
    assert task["element"] == "generated-map-library"
    assert task["prepare"] == "map_views"
    assert all(workflows.MAP_VIEW_ROUTES[view]
               == "capability_tour:scientific_maps" for view in expected)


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


def test_the_client_prepares_the_first_available_late_map():
    result = run_app_section('help', """
      const calls=[];state.mapCatalog=[{id:'rainfall',available:false},{id:'groundwater',available:true},
        {id:'koppen',available:true}];
      actions.setMapLibraryOpen=(...args)=>calls.push(['library',...args]);
      actions.selectMapView=id=>calls.push(['view',id]);
      for(const map_views of [['missing','rainfall','groundwater','koppen'],['rainfall'],[]]){
        section.prepareCapabilityTask({prepare:'map_views',map_views});
      }
      section.prepareCapabilityTask({prepare:'map_views'});
      return calls;
    """)
    assert result == [['library', True, {'persist': False}], ['view', 'groundwater'],
                      ['library', True, {'persist': False}], ['library', True, {'persist': False}],
                      ['library', True, {'persist': False}]]


