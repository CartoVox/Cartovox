"""Causal-evidence contracts for the interactive Why here mode."""

import inspect
import re

from world import why_here as why_here_module
from world.map_catalog import STATIC_MAP_VIEWS
from world.why_here import WHY_HERE_SCHEMA_VERSION, build_why_here


def _cell():
    return {
        "coordinates": {
            "row": 4, "column": 7,
            "cell_center_latitude": 12.25,
            "cell_center_longitude": -44.75,
        },
        "surface": {"kind": "land", "elevation_m": 620.0},
        "climate": {
            "koppen": {"code": "Cfb", "name": "Oceanic"},
            "temperature_annual_c": 13.4,
            "precipitation_annual_mm": 940.0,
            "wind_speed": 7.2,
        },
        "surface_geology": {
            "bedrock": "Orogenic belt",
            "surface_crust_age_myr": 480.0,
        },
        "geological_resources": {
            "primary_id": 3, "primary": "Copper / base metals",
            "prospectivity": 0.72,
        },
        "ecology": {
            "biome_id": 8, "biome": "Temperate forest",
            "canopy_fraction": 0.68,
        },
        "civilization": {
            "settlement_suitability": 0.81,
            "settlement": {"id": "C1", "name": "Namar", "tier": "Capital"},
        },
        "hydrology": {},
        "fantasy": {"classification_id": 2, "intensity": 0.77},
        "editable_features": [
            {"type": "road", "name": "Copper Road",
             "detail": "Generated least-cost land route", "on_line": True},
            {"type": "magical_region", "name": "The River Door"},
        ],
    }


def test_why_here_builds_all_six_selectable_subjects_with_linked_evidence():
    result = build_why_here(_cell())
    assert result["schema_version"] == WHY_HERE_SCHEMA_VERSION
    assert result["preferred_target"] == "settlement"
    by_id = {target["id"]: target for target in result["targets"]}
    assert set(by_id) == {
        "settlement", "biome", "resource", "rainfall", "route",
        "place_of_power",
    }
    assert "13.4 °C" in by_id["biome"]["summary"]
    assert "940 mm" in by_id["biome"]["summary"]
    assert by_id["settlement"]["subject"] == "Namar"
    assert by_id["route"]["subject"] == "Copper Road"
    assert by_id["place_of_power"]["subject"] == "The River Door"

    for target in by_id.values():
        roles = {factor["role"] for factor in target["evidence"]}
        assert "decisive" in roles
        assert "supporting" in roles
        assert "uncertain" in roles
        assert all(factor["source_map"] for factor in target["evidence"])
        assert all(factor["source_map_label"] for factor in target["evidence"])
        assert all(factor["inspector_section"] for factor in target["evidence"])
        assert all(factor["inspector_label"] for factor in target["evidence"])
        assert target["canon_slug"].startswith(f"why-here-{target['id']}-5-8")
        assert "## Measured evidence" in target["provenance_markdown"]
        assert "**Main reason" in target["provenance_markdown"]
        assert "**Not worked out" in target["provenance_markdown"]


def test_why_here_keeps_proxy_and_authorship_boundaries_explicit():
    result = build_why_here(_cell())
    by_id = {target["id"]: target for target in result["targets"]}
    assert "not population" in by_id["settlement"]["limitation"]
    assert "not a proven" in by_id["resource"]["limitation"]
    assert "not observed traffic" in by_id["route"]["limitation"]
    assert "supernatural interpretation" in by_id["place_of_power"]["limitation"]
    assert "simulation fields are unchanged" in result["persistence"]


def test_a_route_only_within_selection_reach_is_not_explained_as_crossing():
    cell = _cell()
    cell["editable_features"][0]["on_line"] = False
    result = build_why_here(cell)
    assert "route" not in {target["id"] for target in result["targets"]}
    assert result["preferred_target"] == "settlement"


def test_why_here_omits_feature_specific_subjects_when_the_cell_lacks_them():
    cell = _cell()
    cell["civilization"]["settlement"] = None
    cell["geological_resources"]["primary_id"] = None
    cell["fantasy"] = {"classification_id": None, "intensity": None}
    cell["editable_features"] = []
    result = build_why_here(cell)
    assert [target["id"] for target in result["targets"]] == [
        "biome", "rainfall"]
    assert result["preferred_target"] == "biome"


def test_a_water_cell_is_explained_as_water_not_as_a_land_biome():
    cell = _cell()
    cell["surface"] = dict(cell.get("surface") or {}, kind="water", elevation_m=-140.0)
    cell["ecology"] = dict(cell.get("ecology") or {}, biome_id=1, biome="Shelf sea")
    result = build_why_here(cell)
    target = next(row for row in result["targets"] if row["id"] == "biome")
    assert target["label"].startswith("Water ·")
    labels = [factor["label"] for factor in target["evidence"]]
    assert "Köppen climate" not in labels
    assert "Canopy cover" not in labels
    assert "Lake or sea" in labels
    assert "sea" in target["summary"]
    assert "Seafloor elevation" in labels
    assert "Currents, tides and sub-cell bathymetry" not in labels
    geology_links = [factor for target in result["targets"]
                     for factor in target["evidence"]
                     if factor["inspector_section"] == "cell-section-soil"]
    assert geology_links
    assert all(factor["inspector_label"] == "Underlying geology"
               for factor in geology_links)


def test_every_evidence_link_names_a_map_the_catalogue_can_actually_open():
    """A source map is a catalogue id, not a filename.

    The ocean evidence named `ocean_currents` — the stem of the rendered PNG
    — where the catalogue calls that view `currents`. The button beneath the
    evidence therefore matched no view and did nothing at all when clicked,
    which no test noticed because the string was truthy either way.
    """
    catalogue = {view["id"] for view in STATIC_MAP_VIEWS}
    source = inspect.getsource(why_here_module)
    # Every literal handed to source_map, including the conditional pairs.
    named = set()
    for call in re.finditer(r"source_map=([^,\n]+(?:\n\s+[^,\n]+)?)", source):
        named.update(re.findall(r'"([a-z0-9_]+)"', call.group(1)))
    assert named, "the evidence must name the maps it rests on"
    assert not named - catalogue, (
        f"evidence links to maps the catalogue has no view for: "
        f"{sorted(named - catalogue)}")

    # And the same holds for what the builder actually emits for a cell.
    cell = _cell()
    for kind in ("land", "water"):
        cell["surface"] = dict(cell["surface"], kind=kind)
        for target in build_why_here(cell)["targets"]:
            for factor in target["evidence"]:
                assert factor["source_map"] in catalogue, (
                    f"{target['id']} points at {factor['source_map']}")


def _lake_cell(**budget):
    return {
        "coordinates": {"row": 4, "column": 7, "cell_center_latitude": 19.0,
                        "cell_center_longitude": 115.0},
        "surface": {"kind": "water", "water_body": "lake", "elevation_m": 210.0},
        "climate": {"temperature_annual_c": 24.0},
        "ecology": {"biome_id": 3, "biome": "Salt lake"},
        "hydrology": {"lake": True, "lake_regime": "closed_saline",
                      "lake_budget": {"spills": False, "inflow_m3s": 1003.2,
                                      "direct_rain_m3s": 223.9, "evaporation_m3s": 1084.6,
                                      "seepage_m3s": 142.5, "outflow_m3s": 0.0, **budget}},
    }


def test_a_settled_lake_is_explained_by_its_water_budget():
    target = next(t for t in build_why_here(_lake_cell())["targets"] if t["id"] == "biome")
    assert "below its rim, so it has no outlet" in target["summary"]
    rows = {row["label"]: row for row in target["evidence"]}
    budget = rows["Settled water budget"]
    assert budget["role"] == "decisive"
    assert budget["value"] == "no outlet"
    assert budget["note"].startswith("1,227 m³/s arrives (inflow and rain on the water) and "
                                     "1,227 m³/s evaporates or seeps.")
    assert "salts stay behind" in rows["Salt"]["note"]

    open_lake = _lake_cell(spills=True, outflow_m3s=310.0)
    open_lake["hydrology"]["lake_regime"] = "open"
    target = next(t for t in build_why_here(open_lake)["targets"] if t["id"] == "biome")
    assert "overflows its rim" in target["summary"]
    rows = {row["label"]: row for row in target["evidence"]}
    assert rows["Settled water budget"]["value"] == "overflows 310 m³/s"
    assert "Salt" not in rows


def test_a_lake_without_a_saved_budget_keeps_the_general_explanation():
    cell = _lake_cell()
    del cell["hydrology"]["lake_budget"]
    target = next(t for t in build_why_here(cell)["targets"] if t["id"] == "biome")
    assert "named by whether it drains away or dries up" in target["summary"]
    assert "Settled water budget" not in {row["label"] for row in target["evidence"]}


def test_a_river_cell_is_explained_by_its_catchment_and_flow():
    cell = _cell()
    cell["civilization"]["settlement"] = None
    cell["hydrology"] = {"river": True, "drainage_basin_id": 11, "drainage_km2": 1225958.0,
                         "mean_discharge_m3s": 15816.4, "minimum_discharge_m3s": 8815.4,
                         "peak_discharge_m3s": 26881.1, "river_regime": "perennial",
                         "channel_morphology": "meandering", "bankfull_width_m": 871.45,
                         "bankfull_depth_m": 9.52}
    result = build_why_here(cell)
    assert result["preferred_target"] == "river"
    river = next(t for t in result["targets"] if t["id"] == "river")
    assert river["subject"] == "River in drainage basin #11"
    rows = {row["label"]: row for row in river["evidence"]}
    assert rows["Upstream drainage area"]["value"] == "1,225,958 km²"
    assert rows["Mean discharge"]["value"] == "15,816 m³/s"
    assert rows["Mean discharge"]["note"].startswith("Seasons range from 8,815 to 26,881 m³/s.")
    assert rows["Channel form"]["value"] == "meandering"
    assert rows["Channel form"]["note"].startswith("About 871 m wide and 9.5 m deep at bankfull")
    # Values stay short so the label beside them is never squeezed or cut.
    assert all(len(row["value"]) <= 24 for row in river["evidence"])
    assert {row["role"] for row in river["evidence"]} == {"decisive", "supporting", "uncertain"}
    assert "not a gauge record" in river["limitation"]
    # A channel of a named river is that river, above a lake it crosses as below.
    cell["hydrology"]["named_river"] = {"river_id": "R2", "name": "The Long Water",
                                        "entity_id": "rivers:R2"}
    river = next(t for t in build_why_here(cell)["targets"] if t["id"] == "river")
    assert river["subject"] == "The Long Water"
