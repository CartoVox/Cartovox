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
    assert '<span class="eyebrow" data-i18n="Useful tasks">Useful tasks</span>' in INDEX
    assert "Five useful tasks" not in INDEX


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


def test_the_three_regional_concepts_are_distinguished_where_chosen():
    """Where they are chosen is the tour, not a panel bolted above the map.

    This was first built as a standing "Three regional tools, three jobs" key
    in the World surface. Every control in it already existed -- Regional Lens
    on the map HUD and in the right-click menu, Explain climate on the same
    HUD, the natural region in the cell inspector and by clicking its own map
    layer -- so it added 78px of permanent glossary above the map and no reach
    at all. A glossary pinned to a workspace is what gets written when the
    names are wrong; the distinction belongs in the summary an author reads
    while deciding, which the capability tour already shows.
    """
    tasks = {row["id"]: row for row in workflows.CAPABILITY_TOUR}

    lens = tasks["regional_lens"]["summary"]
    assert "temporary close view" in lens
    assert "not a saved place" in lens

    project = tasks["regional_project"]["summary"]
    assert "working map" in project
    assert "Yours to annotate" in project

    lands = tasks["lands_gazetteer"]["summary"]
    assert "the simulation found" in lands
    assert "a realm is who claims it" in lands

    # And nothing stands above the map in its place. The controls it named
    # are on the map itself, in `.map-hud-tools`; an author meets them by
    # looking at the thing they came to look at.
    live = re.sub(r"<!--.*?-->", "", INDEX, flags=re.S)
    assert "Three regional tools" not in live
    assert "capability-crosslink-world" not in live
    assert "regional-concept-key" not in live
    assert "regional-concept-key" not in SHELL_CSS


def test_the_lens_control_states_what_it_is_not():
    """At the control, where the choice is made, rather than above the map."""
    start = INDEX.index('id="btn-region-lens"')
    block = INDEX[start:INDEX.index("</button>", start)]
    # Delta V16: one line that sets it apart from the other closer maps.
    assert "temporary closer look" in block
    assert "nothing is kept" in block


def test_the_working_map_is_called_that_everywhere_an_author_reads():
    """One name on every button and in the picker.

    A name that needs a glossary entry is usually just the wrong name. The
    child map became the working map in Delta V16, so it is no longer
    mistaken for a region map.
    """
    live = re.sub(r"<!--.*?-->", "", INDEX, flags=re.S)
    assert "Regional project" not in live
    assert "Regional Project" not in live
    assert "child map" not in live.lower()
    for label in ("Open as working map", "Save working map", "Delete working map"):
        assert label in live


def test_resolution_honesty_is_measured_on_the_world_it_describes():
    """The pre-run promise is gone; the measurement it promised is not.

    Create used to open with a paragraph swearing that CartoVox never invents
    geography below one saved simulation cell. It was removed at the author's
    request -- it stood on every visit forever and said the same thing every
    time -- along with the catalog field nothing else read.

    What made it true was never the paragraph. A saved world reports its own
    kilometres per cell, and the drawing resolution is stated separately from
    the simulation resolution, so the claim is checkable on the artefact
    rather than asserted before it exists. That is what this holds.
    """
    assert not hasattr(workflows, "RESOLUTION_PROMISE")
    assert "resolution_promise" not in workflows.catalog()
    assert "create-resolution-promise" not in INDEX

    # The pre-run promise becomes a number on a saved world; it is not a
    # substitute for the measured badge.
    assert "do not increase simulation resolution" in DASHBOARD_RESOLUTION_NOTICE
    assert "below one saved simulation cell" in DASHBOARD_RESOLUTION_NOTICE
    assert 'id="map-resolution-summary"' in INDEX
    assert 'id="map-resolution-explanation"' in INDEX
