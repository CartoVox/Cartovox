"""Causal-evidence contracts for the interactive Why here mode."""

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
             "detail": "Generated least-cost land route"},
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
