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
        assert "**Decisive" in target["provenance_markdown"]
        assert "**Uncertain" in target["provenance_markdown"]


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
