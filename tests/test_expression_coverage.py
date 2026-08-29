"""Every saved simulation field has somewhere honest to go.

This is the saved-data counterpart to ``STATE_OWNERSHIP`` in
``test_app_settings.py``.  The scanner follows the three producers expanded
into ``np.savez_compressed`` so adding a field to the build or re-simulation
path changes this contract automatically.  A new field must then be exported,
named on a product surface, or declared internal with a field-specific reason.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

from world.climate import SEASONAL_FRAME_FIELDS
from world.climate_lab import SEASONAL_LAYERS
from world.config import CONFIG
from world.scientific_export import FIELD_METADATA
from world.upsample import SCALED_VIEW_REGISTRY


ROOT = Path(__file__).resolve().parents[1]


def _tree(relative_path: str) -> ast.Module:
    return ast.parse((ROOT / relative_path).read_text(encoding="utf-8"))


def _save_call(relative_path: str) -> tuple[ast.Module, ast.Call]:
    tree = _tree(relative_path)
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "savez_compressed"
    ]
    if len(calls) != 1:
        raise AssertionError(
            f"{relative_path} has {len(calls)} np.savez_compressed calls; "
            "the expression scanner needs one authoritative saved archive")
    return tree, calls[0]


def _assigned_dict_keys(tree: ast.AST, variable: str) -> set[str]:
    keys = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not any(isinstance(target, ast.Name) and target.id == variable
                   for target in targets):
            continue
        if not isinstance(node.value, ast.Dict):
            continue
        for key in node.value.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys.add(key.value)
    return keys


def _hydrology_fields() -> set[str]:
    tree = _tree("world/hydrology.py")
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "export_fields")
    fields = {
        key.value
        for dictionary in ast.walk(function) if isinstance(dictionary, ast.Dict)
        for key in dictionary.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }
    seasons = None
    for node in ast.walk(function):
        if (isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name)
                        and target.id == "season_keys" for target in node.targets)):
            seasons = tuple(ast.literal_eval(node.value))
            break
    if not seasons:
        raise AssertionError("Hydrology.export_fields lost its season_keys contract")

    templates = []
    for node in ast.walk(function):
        if (not isinstance(node, ast.Subscript)
                or not isinstance(node.ctx, ast.Store)
                or not isinstance(node.value, ast.Name)
                or node.value.id != "fields"
                or not isinstance(node.slice, ast.JoinedStr)):
            continue
        parts = []
        for part in node.slice.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                parts.append(part.value)
            elif (isinstance(part, ast.FormattedValue)
                  and isinstance(part.value, ast.Name)
                  and part.value.id == "key"):
                parts.append("{key}")
            else:
                raise AssertionError(
                    "Hydrology.export_fields has an unsupported dynamic key: "
                    f"{ast.unparse(node.slice)}")
        templates.append("".join(parts))
    for season in seasons:
        fields.update(template.format(key=season) for template in templates)
    return fields


def _seasonal_climate_fields() -> set[str]:
    return {
        f"season_{season}_{field}"
        for season in tuple(CONFIG.seasons)
        for field in SEASONAL_FRAME_FIELDS
    }


EXPECTED_EXPANSIONS = {
    "hyd.export_fields()",
    "_seasonal_climate_frames(clim)",
    "geologic_arrays",
}


def _saved_fields(relative_path: str) -> tuple[frozenset[str], frozenset[str]]:
    tree, call = _save_call(relative_path)
    fields = {keyword.arg for keyword in call.keywords if keyword.arg is not None}
    expansions = {
        ast.unparse(keyword.value)
        for keyword in call.keywords if keyword.arg is None
    }
    if "hyd.export_fields()" in expansions:
        fields.update(_hydrology_fields())
    if "_seasonal_climate_frames(clim)" in expansions:
        fields.update(_seasonal_climate_fields())
    if "geologic_arrays" in expansions:
        fields.update(_assigned_dict_keys(tree, "geologic_arrays"))
    return frozenset(fields), frozenset(expansions)


GENERATED_FIELDS, GENERATED_EXPANSIONS = _saved_fields("generate.py")
RESIMULATED_FIELDS, RESIMULATED_EXPANSIONS = _saved_fields("world/override.py")


def _literal_call_fields(relative_path: str, function_name: str,
                         argument_index: int) -> set[str]:
    fields = set()
    for node in ast.walk(_tree(relative_path)):
        if (not isinstance(node, ast.Call)
                or not isinstance(node.func, ast.Name)
                or node.func.id != function_name
                or len(node.args) <= argument_index):
            continue
        value = node.args[argument_index]
        if not isinstance(value, (ast.Tuple, ast.List, ast.Set)):
            continue
        fields.update(
            item.value for item in value.elts
            if isinstance(item, ast.Constant) and isinstance(item.value, str))
    return fields


def _cell_inspector_fields() -> set[str]:
    fields = set()
    for node in ast.walk(_tree("world/cell_inspector.py")):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_cell"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)):
            fields.add(node.args[1].value)
    return fields


def _discovered_product_surfaces() -> dict[str, tuple[str, ...]]:
    surfaces = defaultdict(set)
    for view_id, view in SCALED_VIEW_REGISTRY.items():
        for field in view.get("required_fields") or ():
            surfaces[field].add(f"map:{view_id}")
    for field in _cell_inspector_fields():
        surfaces[field].add("cell inspector")
    for field in _literal_call_fields("world/climate_lab.py", "_read_fields", 1):
        surfaces[field].add("climate lab")
    for season in tuple(CONFIG.seasons):
        for layer in SEASONAL_LAYERS:
            surfaces[f"season_{season}_{layer}"].add(
                "climate lab seasonal scrubber")

    codex = (ROOT / "world/codex.py").read_text(encoding="utf-8")
    search = (ROOT / "world/search_index.py").read_text(encoding="utf-8")
    if "physiography.json" in codex and "region_detail" in codex:
        surfaces["physiographic_region"].add("codex:lands")
    if "physiography.json" in search and "physiography:" in search:
        surfaces["physiographic_region"].add("search:lands")
    return {field: tuple(sorted(rows)) for field, rows in surfaces.items()}


DISCOVERED_PRODUCT_SURFACES = _discovered_product_surfaces()

# Fields outside the scientific raster allowlist that an author can still read
# in the product.  Keep every row explicit: these are product decisions, not a
# prefix rule.  The tests below verify each claim against its reader.
PRODUCT_SURFACES = {
    "wind_u": ("cell inspector", "climate lab"),
    "wind_v": ("cell inspector", "climate lab"),
    "current_u": ("cell inspector",),
    "current_v": ("cell inspector",),
    "sst_anomaly": ("cell inspector", "climate lab"),
    "physiographic_region": (
        "cell inspector", "codex:lands", "map:natural_regions", "search:lands"),
    "aquifer_id": ("cell inspector", "map:groundwater"),
    "depth_to_water_m": ("cell inspector", "map:groundwater"),
    "aquifer_thickness_m": ("cell inspector", "map:groundwater"),
    "farming_potential": ("cell inspector", "map:domestication"),
    "farming_origin": ("cell inspector", "map:domestication"),
    "wild_crop_count": ("cell inspector", "map:domestication"),
    "season_midwinter_temperature": (
        "climate lab seasonal scrubber", "map:koppen"),
    "season_spring_temperature": (
        "climate lab seasonal scrubber", "map:koppen"),
    "season_midsummer_temperature": (
        "climate lab seasonal scrubber", "map:koppen"),
    "season_autumn_temperature": (
        "climate lab seasonal scrubber", "map:koppen"),
    "season_midwinter_pressure": ("climate lab seasonal scrubber",),
    "season_spring_pressure": ("climate lab seasonal scrubber",),
    "season_midsummer_pressure": ("climate lab seasonal scrubber",),
    "season_autumn_pressure": ("climate lab seasonal scrubber",),
    "season_midwinter_wind_u": ("climate lab seasonal scrubber",),
    "season_spring_wind_u": ("climate lab seasonal scrubber",),
    "season_midsummer_wind_u": ("climate lab seasonal scrubber",),
    "season_autumn_wind_u": ("climate lab seasonal scrubber",),
    "season_midwinter_wind_v": ("climate lab seasonal scrubber",),
    "season_spring_wind_v": ("climate lab seasonal scrubber",),
    "season_midsummer_wind_v": ("climate lab seasonal scrubber",),
    "season_autumn_wind_v": ("climate lab seasonal scrubber",),
    "season_midwinter_precip_raw": (
        "climate lab seasonal scrubber", "map:koppen"),
    "season_spring_precip_raw": (
        "climate lab seasonal scrubber", "map:koppen"),
    "season_midsummer_precip_raw": (
        "climate lab seasonal scrubber", "map:koppen"),
    "season_autumn_precip_raw": (
        "climate lab seasonal scrubber", "map:koppen"),
}

# Saved values that are intentionally not cell rasters or product readbacks.
# Each duplicates named provenance elsewhere; Phase 2.2 may promote that
# provenance, but leaving these one-value arrays out of a raster export is not
# an unclassified omission.
INTERNAL = {
    "orbital_obliquity_deg": (
        "One-value build provenance, not a cell raster; the named obliquity "
        "is preserved in orbital_forcing.json and the saved world settings."),
    "orbital_eccentricity": (
        "One-value build provenance, not a cell raster; the named eccentricity "
        "is preserved in orbital_forcing.json and the saved world settings."),
    "orbital_precession_deg": (
        "One-value build provenance, not a cell raster; the named precession "
        "is preserved in orbital_forcing.json and the saved orbital record."),
    "orbital_distance_au": (
        "One-value build provenance, not a cell raster; the semi-major-axis "
        "distance is preserved in orbital_forcing.json and world settings."),
    "annual_mean_stellar_flux_wm2": (
        "One-value derived orbital provenance, not a cell raster; the annual "
        "mean flux is preserved by name in orbital_forcing.json."),
    "geologic_foundation_age_myr": (
        "One-value imported-foundation provenance, not a cell raster; the "
        "selected age is preserved with the geologic foundation manifest."),
}


EXPRESSION_MATRIX = {
    field: {
        "scientific_export": field in FIELD_METADATA,
        "product_surfaces": DISCOVERED_PRODUCT_SURFACES.get(field, ()),
    }
    for field in sorted(GENERATED_FIELDS)
}


def _unexpressed(fields) -> list[str]:
    return sorted(
        field for field in fields
        if field not in FIELD_METADATA
        and field not in PRODUCT_SURFACES
        and field not in INTERNAL)


def test_the_scanner_knows_every_save_expansion():
    assert GENERATED_EXPANSIONS == EXPECTED_EXPANSIONS
    assert RESIMULATED_EXPANSIONS == EXPECTED_EXPANSIONS


def test_resimulation_preserves_the_generated_field_contract():
    assert RESIMULATED_FIELDS == GENERATED_FIELDS


def test_every_saved_field_records_both_expression_facts():
    assert set(EXPRESSION_MATRIX) == set(GENERATED_FIELDS)
    for field, facts in EXPRESSION_MATRIX.items():
        assert set(facts) == {"scientific_export", "product_surfaces"}, field
        assert isinstance(facts["scientific_export"], bool), field
        assert isinstance(facts["product_surfaces"], tuple), field


def test_every_saved_field_is_exported_surfaced_or_declared_internal():
    assert _unexpressed(GENERATED_FIELDS) == [], (
        "saved fields with no scientific export, product surface, or INTERNAL "
        "reason; classify each deliberately")


def test_the_manual_tables_are_complete_current_and_disjoint():
    outside_export = set(GENERATED_FIELDS) - set(FIELD_METADATA)
    classified = set(PRODUCT_SURFACES) | set(INTERNAL)
    assert classified == outside_export
    assert set(PRODUCT_SURFACES).isdisjoint(INTERNAL)
    assert set(FIELD_METADATA) <= set(GENERATED_FIELDS)


def test_every_declared_product_surface_has_a_reader():
    for field, declared in PRODUCT_SURFACES.items():
        assert tuple(sorted(declared)) == declared, (
            f"{field} surfaces must stay sorted so reviews show deliberate rows")
        assert declared == DISCOVERED_PRODUCT_SURFACES.get(field, ()), (
            f"{field} names a product surface its registered readers do not prove")


def test_internal_reasons_are_field_specific():
    assert len(set(INTERNAL.values())) == len(INTERNAL)
    for field, reason in INTERNAL.items():
        assert len(reason) >= 80, f"{field} needs a concrete internal reason"
        assert "not a cell raster" in reason, field


def test_an_injected_saved_field_cannot_pass_unclassified():
    assert _unexpressed(set(GENERATED_FIELDS) | {"new_solver_secret"}) == [
        "new_solver_secret"]
