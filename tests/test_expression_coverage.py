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
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from world.climate import MOISTURE_STATE_TRACERS, SEASONAL_FRAME_FIELDS
from world.climate_lab import SEASONAL_LAYERS
from world.config import CONFIG
from world.custom_biomes import SIGNATURE_GROUND_FIELDS
from world.orbit import saved_illumination, write_orbital_provenance
from world.moisture import SOURCE_FIELD_NAMES
from world.ridge_skeleton import RIDGE_FIELD_NAMES
from world.manifest import atomic_savez_compressed
from world import soil_water
from world.snow_reflection import FIELDS as SNOW_REFLECTION_FIELDS, ANNUAL_FIELD as SNOW_REFLECTION_ANNUAL, VERSION_FIELD as SNOW_REFLECTION_VERSION
from world.scientific_export import (_CATEGORICAL, _METADATA_FILES,
                                     FIELD_METADATA, SCHEMA_VERSION)
from world.upsample import SCALED_VIEW_REGISTRY


ROOT = Path(__file__).resolve().parents[1]


def _tree(relative_path: str) -> ast.Module:
    return ast.parse((ROOT / relative_path).read_text(encoding="utf-8"))


def _save_call(relative_path: str) -> tuple[ast.Module, ast.Call]:
    tree = _tree(relative_path)
    # The archive is written through `atomic_savez_compressed`, which takes
    # the same keyword arguments as `np.savez_compressed` and renames the
    # file into place only once every member is on disk.
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and ((isinstance(node.func, ast.Attribute)
              and node.func.attr == "savez_compressed")
             or (isinstance(node.func, ast.Name)
                 and node.func.id == "atomic_savez_compressed"))
    ]
    if len(calls) != 1:
        raise AssertionError(
            f"{relative_path} has {len(calls)} archive write calls; "
            "the expression scanner needs one authoritative saved archive")
    call = calls[0]
    # The writer may take its members whole from `_archive_members(cfg, sim)`
    # (placement reads the same dict first, 6ec811b56); its fields are then
    # the `return dict(...)` of that function.
    if any(keyword.arg is None and "_archive_members(" in ast.unparse(keyword.value)
           for keyword in call.keywords):
        members = [node for node in ast.walk(tree)
                   if isinstance(node, ast.FunctionDef) and node.name == "_archive_members"]
        returns = [node.value for node in ast.walk(members[0])
                   if isinstance(node, ast.Return) and isinstance(node.value, ast.Call)
                   and isinstance(node.value.func, ast.Name) and node.value.func.id == "dict"]
        if len(members) != 1 or len(returns) != 1:
            raise AssertionError(
                f"{relative_path}: _archive_members needs one `return dict(...)` "
                "for the expression scanner to read")
        call = returns[0]
    return tree, call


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
    keys.update(_loop_assigned_dict_keys(tree, variable))
    return keys


def _loop_assigned_dict_keys(tree: ast.AST, variable: str) -> set[str]:
    # ``for name, value in (("field", ...), ...): variable[name] = ...`` saves
    # each named field when its value exists (override.py's Deep Time
    # ore belts and old seas).
    keys = set()
    for loop in ast.walk(tree):
        if not (isinstance(loop, ast.For) and isinstance(loop.target, ast.Tuple)
                and loop.target.elts and isinstance(loop.target.elts[0], ast.Name)
                and isinstance(loop.iter, (ast.Tuple, ast.List))):
            continue
        name = loop.target.elts[0].id
        assigns = any(
            isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name)
                and target.value.id == variable and isinstance(target.slice, ast.Name)
                and target.slice.id == name for target in node.targets)
            for node in ast.walk(loop))
        if not assigns:
            continue
        for row in loop.iter.elts:
            if (isinstance(row, (ast.Tuple, ast.List)) and row.elts
                    and isinstance(row.elts[0], ast.Constant)
                    and isinstance(row.elts[0].value, str)):
                keys.add(row.elts[0].value)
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

    # Model-gated groups are added as keywords, `fields.update(name=...)`;
    # they are not dictionary keys in the AST either.
    for node in ast.walk(function):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "update"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "fields"):
            fields.update(keyword.arg for keyword in node.keywords
                          if keyword.arg is not None)

    # Fixed attribute-copy groups are fields too; they are not dictionary keys
    # in the AST and must not vanish from the saved-data coverage inventory.
    for node in ast.walk(function):
        if (isinstance(node, ast.For) and isinstance(node.target, ast.Name)
                and isinstance(node.iter, (ast.Tuple, ast.List))
                and all(isinstance(item, ast.Constant) and isinstance(item.value, str)
                        for item in node.iter.elts)):
            if any(isinstance(store, ast.Subscript) and isinstance(store.ctx, ast.Store)
                   and isinstance(store.value, ast.Name) and store.value.id == 'fields'
                   and isinstance(store.slice, ast.Name) and store.slice.id == node.target.id
                   for child in node.body for store in ast.walk(child)):
                fields.update(item.value for item in node.iter.elts)

    # The sea's deposit kinds and densities are saved from their module's
    # own table (world/coastal_deposits.FIELD_DTYPES).
    for node in ast.walk(function):
        if (isinstance(node, ast.For)
                and ast.unparse(node.iter) == "FIELD_DTYPES.items()"):
            from world.coastal_deposits import FIELD_DTYPES
            fields.update(FIELD_DTYPES)

    # A field saved under a condition is assigned by its constant name.
    for node in ast.walk(function):
        if (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
                and isinstance(node.value, ast.Name) and node.value.id == "fields"
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)):
            fields.add(node.slice.value)

    templates = []
    for node in ast.walk(function):
        if (not isinstance(node, ast.Subscript)
                or not isinstance(node.ctx, ast.Store)
                or not isinstance(node.value, ast.Name)
                or node.value.id != "fields"
                or not isinstance(node.slice, ast.JoinedStr)):
            continue
        parts = []
        if ast.unparse(node.slice) == "f'snow_reflection_{name}_fraction'":
            fields.update((*SNOW_REFLECTION_FIELDS, SNOW_REFLECTION_ANNUAL, SNOW_REFLECTION_VERSION))
            continue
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


SIGNATURE_GROUND_EXPANSION = "{name: getattr(sim, name) for name in SIGNATURE_GROUND_FIELDS if hasattr(sim, name)}"
# Saved only when an author tagged SH1 island families (9cb7ab708).
ISLAND_FAMILIES_EXPANSION = ("{'island_families': np.frombuffer(json.dumps(sim.published['island_families'], "
                             "separators=(',', ':')).encode(), dtype=np.uint8)} "
                             "if sim.published.get('island_families') else {}")


EXPECTED_EXPANSIONS = {
    "dict(observed_lake_subcells, observed_river_name_id, observed_lake_fraction, observed_shore_id, observed_koppen, observed_land_cover, observed_temp_monthly, observed_precip_monthly) if cfg.real_earth == 'observed' else {}",
    "hyd.export_fields()",
    "_seasonal_climate_frames(clim)",
    "_moisture_state_frames(clim)",
    "moisture_export_fields(clim)",
    "ridge_export_fields(ridge_analysis)",
    "soil_water_export_fields(sim.soil_water)",
    "geologic_arrays",
    "sand_arrays",
    # Saved only when coastal erosion wore the coasts.
    "coastal_arrays",
    # Saved only where the author painted a biome (UF18).
    "author_arrays",
    SIGNATURE_GROUND_EXPANSION,
    ISLAND_FAMILIES_EXPANSION,
    # Only a fixed-light build saves its illumination; the label pins both the
    # condition and the field list, so a field added there is seen by name.
    "dict(illumination_model_version, illumination_fixed, substellar_lat_deg, "
    "substellar_lon_deg) if cfg.illumination_mode == 'fixed' else {}",
}


def _conditional_fields(value: ast.expr) -> tuple[str, set[str]] | None:
    """`**(dict(a=..., b=...) if condition else {})` saves a and b under condition."""
    if (isinstance(value, ast.IfExp) and isinstance(value.body, ast.Call)
            and isinstance(value.body.func, ast.Name) and value.body.func.id == "dict"
            and not value.body.args
            and all(keyword.arg for keyword in value.body.keywords)
            and isinstance(value.orelse, ast.Dict) and not value.orelse.keys):
        names = [keyword.arg for keyword in value.body.keywords]
        return (f"dict({', '.join(names)}) if {ast.unparse(value.test)} else {{}}",
                set(names))
    return None


SOIL_WATER_FIELDS = frozenset((*soil_water.ANNUAL_FIELDS, soil_water.VERSION_FIELD,
                               soil_water.CAPACITY_FIELD, *soil_water.seasonal_field_names()))


def _saved_fields(relative_path: str) -> tuple[frozenset[str], frozenset[str]]:
    tree, call = _save_call(relative_path)
    fields = {keyword.arg for keyword in call.keywords if keyword.arg is not None}
    if isinstance(call.func, ast.Name) and call.func.id == "atomic_savez_compressed":
        # The writer consumes its own keyword-only controls before forwarding **arrays.
        fields.difference_update(p.name for p in inspect.signature(atomic_savez_compressed).parameters.values()
                                 if p.kind == inspect.Parameter.KEYWORD_ONLY)
    expansions = set()
    for keyword in call.keywords:
        if keyword.arg is not None:
            continue
        conditional = _conditional_fields(keyword.value)
        if conditional is None:
            expansions.add(ast.unparse(keyword.value))
        else:
            expansions.add(conditional[0])
            fields.update(conditional[1])
    if "hyd.export_fields()" in expansions:
        fields.update(_hydrology_fields())
    if "_seasonal_climate_frames(clim)" in expansions:
        fields.update(_seasonal_climate_fields())
    if "_moisture_state_frames(clim)" in expansions:
        fields.update(f"season_{season}_moisture_{tracer}"
                      for season in tuple(CONFIG.seasons)
                      for tracer in MOISTURE_STATE_TRACERS)
    if "geologic_arrays" in expansions:
        fields.update(_assigned_dict_keys(tree, "geologic_arrays"))
    if "sand_arrays" in expansions:
        fields.update(_assigned_dict_keys(tree, "sand_arrays"))
    if "coastal_arrays" in expansions:
        fields.update(_assigned_dict_keys(tree, "coastal_arrays"))
    if "author_arrays" in expansions:
        fields.update(_assigned_dict_keys(tree, "author_arrays"))
    if "moisture_export_fields(clim)" in expansions:
        fields.update(SOURCE_FIELD_NAMES)
        fields.add("moisture_provenance_schema")
    if "ridge_export_fields(ridge_analysis)" in expansions:
        fields.update(RIDGE_FIELD_NAMES)
    if "soil_water_export_fields(sim.soil_water)" in expansions:
        fields.update(SOIL_WATER_FIELDS)
    if SIGNATURE_GROUND_EXPANSION in expansions:
        fields.update(SIGNATURE_GROUND_FIELDS)
    if ISLAND_FAMILIES_EXPANSION in expansions:
        fields.add("island_families")
    return frozenset(fields), frozenset(expansions)


# A new world is built by the rebuild's own pipeline
# (world.override.generate_world), so one archive writer saves every world.
GENERATED_FIELDS, GENERATED_EXPANSIONS = _saved_fields("world/override.py")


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
        for layer, spec in SEASONAL_LAYERS.items():
            surfaces[spec.get("field", "season_{season}_" + layer).format(season=season)].add(
                "climate lab seasonal scrubber")
    inspector = (ROOT / "world/cell_inspector.py").read_text(encoding="utf-8")
    if "_soil_water_reading(data, row, col, shape)" in inspector:
        # The soil-water reading takes its fields by name from world/soil_water.py.
        for field in SOIL_WATER_FIELDS - {soil_water.VERSION_FIELD}:
            surfaces[field].add("cell inspector")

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
    "observed_lake_fraction": ("cell inspector",),
    "observed_lake_subcells": ("cell inspector",),
    "observed_river_name_id": ("cell inspector",),
    "observed_shore_id": ("cell inspector",),
    "observed_koppen": ("cell inspector",),
    "observed_land_cover": ("cell inspector",),
    "observed_temp_monthly": ("cell inspector",),
    "observed_precip_monthly": ("cell inspector",),
    # Painted or Simulated in the cell inspector's biome row (UF18).
    "biome_author": ("cell inspector",),
    "farming_potential": (
        "cell inspector", "map:agricultural_calendar", "map:domestication"),
    "farming_origin": ("cell inspector", "map:domestication"),
    "wild_crop_count": (
        "cell inspector", "map:agricultural_calendar", "map:domestication"),
    "precip_ocean_source_mm": (
        "cell inspector", "climate lab", "map:moisture_provenance"),
    "precip_recycled_source_mm": (
        "cell inspector", "climate lab", "map:moisture_provenance"),
    "precip_unresolved_source_mm": (
        "cell inspector", "climate lab", "map:moisture_provenance"),
    "moisture_unresolved_fraction": ("cell inspector", "climate lab"),
    "evaporation_annual_mm": ("map:annual_evaporation",),
    "ocean_evaporation_mm": ("climate lab", "map:annual_evaporation"),
    "land_evapotranspiration_mm": ("climate lab", "map:annual_evaporation"),
    "season_midwinter_temperature": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:maritime_accessibility", "map:monsoon",
        "map:snow_depth", "map:snow_season", "map:storm_climate",
        "map:tropical_cyclones"),
    "season_spring_temperature": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:maritime_accessibility", "map:monsoon",
        "map:snow_depth", "map:snow_season", "map:storm_climate",
        "map:tropical_cyclones"),
    "season_midsummer_temperature": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:maritime_accessibility", "map:monsoon",
        "map:snow_depth", "map:snow_season", "map:storm_climate",
        "map:tropical_cyclones"),
    "season_autumn_temperature": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:maritime_accessibility", "map:monsoon",
        "map:snow_depth", "map:snow_season", "map:storm_climate",
        "map:tropical_cyclones"),
    "season_midwinter_pressure": (
        "climate lab seasonal scrubber", "map:tropical_cyclones"),
    "season_spring_pressure": (
        "climate lab seasonal scrubber", "map:tropical_cyclones"),
    "season_midsummer_pressure": (
        "climate lab seasonal scrubber", "map:tropical_cyclones"),
    "season_autumn_pressure": (
        "climate lab seasonal scrubber", "map:tropical_cyclones"),
    "season_midwinter_wind_u": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    "season_spring_wind_u": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    "season_midsummer_wind_u": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    "season_autumn_wind_u": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    "season_midwinter_wind_v": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    "season_spring_wind_v": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    "season_midsummer_wind_v": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    "season_autumn_wind_v": (
        "climate lab seasonal scrubber", "map:maritime_accessibility",
        "map:monsoon", "map:storm_climate", "map:tropical_cyclones"),
    soil_water.CAPACITY_FIELD: ("cell inspector",),
    **{field: (("cell inspector", "climate lab seasonal scrubber")
               if field.endswith("_storage") else ("cell inspector",))
       for field in soil_water.seasonal_field_names()},
    "season_midwinter_precip_raw": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:monsoon", "map:snow_depth", "map:snow_season",
        "map:storm_climate", "map:tropical_cyclones", "map:water_security"),
    "season_spring_precip_raw": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:monsoon", "map:snow_depth", "map:snow_season",
        "map:storm_climate", "map:tropical_cyclones", "map:water_security"),
    "season_midsummer_precip_raw": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:monsoon", "map:snow_depth", "map:snow_season",
        "map:storm_climate", "map:tropical_cyclones", "map:water_security"),
    "season_autumn_precip_raw": (
        "climate lab seasonal scrubber", "map:agricultural_calendar",
        "map:koppen", "map:monsoon", "map:snow_depth", "map:snow_season",
        "map:storm_climate", "map:tropical_cyclones", "map:water_security"),
}

# Saved values that are intentionally not cell rasters or product readbacks.
# Each duplicates named provenance elsewhere; Phase 2.2 may promote that
# provenance, but leaving these one-value arrays out of a raster export is not
# an unclassified omission.
#: Tokens shared across field families, which therefore identify nothing on
#: their own. `orbital` appears in every orbital reason by way of
#: `orbital_forcing.json`, so it cannot be the evidence that a reason is about
#: obliquity rather than eccentricity.
COMMON_FIELD_TOKENS = frozenset({"orbital", "annual", "geologic", "field"})

INTERNAL = {
    "island_families": (
        "UTF-8 JSON of the author's SH1 island-family tags (members and enabled "
        "operations), saved so rebuilds and Sculpt's move/detach keep each family "
        "together (9cb7ab708); author bookkeeping, not a cell raster or solver output."),
    "signature_base_biome": (
        "Pre-signature biome classes let custom habitat rules and native species ranges read "
        "the underlying ecosystem when a signature biome replaces its map class."),
    "signature_base_canopy": (
        "Pre-signature canopy cover is retained for species habitat matching and can be "
        "restored when the custom biome stops replacing the original vegetation."),
    **{f"season_{season}_moisture_{tracer}": (
        f"Half-resolution end state of the {season} moisture solve's {tracer} "
        "tracer, kept so a local rebuild's climate window starts from the saved "
        "air (climate.moisture_states_from_frames); solver units, not a product.")
       for season in ("midwinter", "spring", "midsummer", "autumn")
       for tracer in MOISTURE_STATE_TRACERS},
    'surface_liquid_schema': (
        'Scalar identifies surface liquid rain plus shared snowmelt depths and '
        'lake source budgets; not a raster or a lake ice/thermal model.'),
    'groundwater_flux_schema': (
        'Scalar identifies saved shallow recharge/baseflow depths and aquifer '
        'source agreement; not a raster or a claim of complete groundwater physics.'),
    'erosion_flow_model_version': (
        'Scalar identifies actual-ground catchments used by the erosion passes; '
        'not a raster or a claim that river/lake/time physics is integrated.'),
    'terrain_slope_schema': (
        'Scalar ground slope model marker identifies the saved native terrain '
        'measurement and its stencil/precision contract; not a cell raster.'),
    'seasonal_frame_version': (
        'Scalar seasonal frame version identifies the saved seasonal climate '
        'synchronization and interpolation contract; not a cell raster.'),
    'snow_reflection_model_version': (
        'Scalar snow reflection model version identifies the seasonal optical '
        'snow cover proxy used for ultraviolet radiation; not a cell raster.'),
    'snow_model_version': (
        'Scalar snow model version identifies the snow-water storage and seasonal '
        'surplus contract recorded in hydrology_graph.json; not a cell raster.'),
    'soil_water_model_version': (
        'Scalar soil-water model version identifies the seasonal bucket balance '
        'behind the saved soil-water depths and stores; not a cell raster.'),
    'groundwater_model_version': (
        'Scalar groundwater model version identifies the periodic recharge and '
        'storage contract recorded in hydrology_graph.json; not a cell raster.'),
    'hydrology_conditioning_schema': (
        'Scalar hydrology conditioning model marker, not a cell raster; identifies '
        'remaining depression classification and repair proposals in hydrology_graph.json.'),
    "lake_routing_schema": (
        "Scalar lake routing model marker, not a cell raster; identifies the "
        "lake water budgets and downstream flux proof in hydrology_graph.json."),
    "drainage_terrain_schema": (
        "Scalar drainage terrain repair model marker, not a cell raster; identifies "
        "the saved repair bounds and before/after proof in climate_coupling.json."),
    "archive_schema_version": (
        "Scalar archive schema version, not a cell raster; identifies the complete "
        "required field set and validation contract used before publication."),
    "climate_coupling_schema": (
        "Scalar climate coupling schema marker, not a cell raster; identifies "
        "the final terrain and climate fingerprints in climate_coupling.json."),
    "lithology_model_version": (
        "One-value lithology model version, not a cell raster; identifies how "
        "the saved named-rock, rock-family, cover and present-ice fields are "
        "interpreted, while GIS exports carry their category lookup metadata."),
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
        "mean stellar flux is preserved by name in orbital_forcing.json."),
    "geologic_foundation_age_myr": (
        "One-value imported-foundation provenance, not a cell raster; the "
        "selected age is preserved with the geologic foundation manifest."),
    "moisture_provenance_schema": (
        "One-value moisture provenance schema marker, not a cell raster; its "
        "version identifies how the named source fields and sidecar are read."),
    "ridge_skeleton_schema": (
        "One-value ridge skeleton schema marker, not a cell raster; its version "
        "identifies how the ridge evidence and centerline fields and their "
        "sidecar are read."),
    "sealed_runoff_schema": (
        "Scalar sealed runoff model marker, not a cell raster; saved only when "
        "built ground exists and identifies the prompt-drain convention behind "
        "the exported sealed runoff mask and its glacier melt."),
    "illumination_model_version": (
        "One-value fixed illumination model version, not a cell raster; saved "
        "only by fixed-light builds and identifies how the saved flag and "
        "substellar point are read."),
    "illumination_fixed": (
        "One-value permanent day-and-night flag, not a cell raster; a fixed-light "
        "build saves 1 and orbital_forcing.json names the same illumination mode."),
    "substellar_lat_deg": (
        "One-value fixed-light build provenance, not a cell raster; the substellar "
        "latitude is preserved in the illumination record of orbital_forcing.json."),
    "substellar_lon_deg": (
        "One-value fixed-light build provenance, not a cell raster; the substellar "
        "longitude is preserved in the illumination record of orbital_forcing.json."),
}


GIS_PROMOTIONS = {
    "wind_u": "metres per second",
    "wind_v": "metres per second",
    "current_u": "relative vector",
    "current_v": "relative vector",
    "sst_anomaly": "degrees Celsius",
    "aquifer_id": "category, negative is none",
    "depth_to_water_m": "metres",
    "aquifer_thickness_m": "metres",
}

# The one-value NPZ records deliberately point to named scalar provenance
# rather than becoming constant global rasters.  Paths are verified against a
# real manifest below, so renaming either side cannot leave the declaration
# looking true while the value has disappeared.
ORBITAL_SCALAR_PROVENANCE = {
    "orbital_obliquity_deg": ("orbital_state", "obliquity_deg"),
    "orbital_eccentricity": ("orbital_state", "eccentricity"),
    "orbital_precession_deg": ("orbital_state", "precession_deg"),
    "orbital_distance_au": ("orbital_state", "semi_major_axis_au"),
    "annual_mean_stellar_flux_wm2": (
        "orbital_state", "annual_mean_stellar_flux_wm2"),
}
# A fixed-light build's one-value records resolve to the same manifest's
# illumination record; a world without them was built rotating.
ILLUMINATION_SCALAR_PROVENANCE = {
    "illumination_fixed": ("illumination", "mode"),
    "substellar_lat_deg": ("illumination", "substellar_lat_deg"),
    "substellar_lon_deg": ("illumination", "substellar_lon_deg"),
}


EXPRESSION_MATRIX = {
    field: {
        "scientific_export": field in FIELD_METADATA,
        "product_surfaces": DISCOVERED_PRODUCT_SURFACES.get(field, ()),
    }
    for field in sorted(GENERATED_FIELDS)
}

# Export-only fields need a deliberate derivation; they are not solver output.
# The actual GIS bundle test verifies this mask against the authored region and
# verifies that the native archive stays unchanged.
EXPORT_ONLY_FIELDS = {
    "lithology_authored": (
        "Boolean mask of the saved author-selected rock regions, derived by "
        "lithology.effective for GIS export; not a generated simulation field."),
}


def _unexpressed(fields) -> list[str]:
    return sorted(
        field for field in fields
        if field not in FIELD_METADATA
        and field not in PRODUCT_SURFACES
        and field not in INTERNAL)


def test_the_scanner_knows_every_save_expansion():
    assert GENERATED_EXPANSIONS == EXPECTED_EXPANSIONS


def test_a_new_world_is_saved_by_the_one_archive_writer():
    # Two writers drifted: a field added to one was missing from worlds
    # written by the other. generate.py now builds through the rebuild.
    source = (ROOT / "generate.py").read_text(encoding="utf-8")
    assert "atomic_savez_compressed" not in source
    assert "generate_world(" in source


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
    assert set(FIELD_METADATA) <= set(GENERATED_FIELDS) | set(EXPORT_ONLY_FIELDS)
    assert set(EXPORT_ONLY_FIELDS) <= set(FIELD_METADATA)
    assert set(EXPORT_ONLY_FIELDS).isdisjoint(GENERATED_FIELDS)


def test_every_declared_product_surface_has_a_reader():
    for field, declared in PRODUCT_SURFACES.items():
        assert tuple(sorted(declared)) == declared, (
            f"{field} surfaces must stay sorted so reviews show deliberate rows")
        assert declared == DISCOVERED_PRODUCT_SURFACES.get(field, ()), (
            f"{field} names a product surface its registered readers do not prove")


def test_internal_reasons_are_field_specific():
    """Distinct and substantial, but not required to share a phrase.

    This asked every reason to contain the words "not a cell raster". Every
    field declared internal so far happens to be a scalar, so the phrase was
    true and the check passed -- but it pinned house wording rather than a
    fact, and the first field that is internal for some other reason would
    have had to lie about why to get past it.
    """
    assert len(set(INTERNAL.values())) == len(INTERNAL)
    for field, reason in INTERNAL.items():
        assert len(reason) >= 80, f"{field} needs a concrete internal reason"
        # A reason has to name the quantity it is about. Matching the field's
        # first token was not enough: every orbital reason mentions
        # `orbital_forcing.json`, so "orbital" passed without the reason
        # saying which orbital value it meant.
        distinctive = [part for part in field.split("_")
                       if len(part) >= 5 and part not in COMMON_FIELD_TOKENS]
        assert any(part[:6].lower() in reason.lower() for part in distinctive), (
            f"{field}'s reason names no part of the quantity it excuses; "
            f"distinctive tokens are {distinctive}")


def test_gis_suitable_findings_are_documented_numeric_rasters():
    assert SCHEMA_VERSION == 11
    for field, units in GIS_PROMOTIONS.items():
        assert FIELD_METADATA[field]["units"] == units
        assert FIELD_METADATA[field]["title"], field
        assert EXPRESSION_MATRIX[field]["scientific_export"] is True
        assert EXPRESSION_MATRIX[field]["product_surfaces"], field
    assert "aquifer_id" in _CATEGORICAL
    assert (set(GIS_PROMOTIONS) - {"aquifer_id"}).isdisjoint(_CATEGORICAL)


def test_physiographic_regions_remain_explicitly_expressed_by_phase_one():
    facts = EXPRESSION_MATRIX["physiographic_region"]
    assert facts["scientific_export"] is True
    assert facts["product_surfaces"] == (
        "cell inspector", "codex:lands", "map:natural_regions", "search:lands")
    assert FIELD_METADATA["physiographic_region"]["categories"] == (
        "metadata/physiography.json::regions")
    assert "physiographic_region" in _CATEGORICAL


def test_orbital_scalars_resolve_to_exported_non_raster_provenance(tmp_path):
    values = {
        "orbital_obliquity_deg": 17.25,
        "orbital_eccentricity": 0.125,
        "orbital_precession_deg": 73.5,
        "orbital_distance_au": 1.4,
        "annual_mean_stellar_flux_wm2": 712.75,
    }
    orbital_state = {
        "obliquity_deg": values["orbital_obliquity_deg"],
        "eccentricity": values["orbital_eccentricity"],
        "precession_deg": values["orbital_precession_deg"],
        "semi_major_axis_au": values["orbital_distance_au"],
        "annual_mean_stellar_flux_wm2": values[
            "annual_mean_stellar_flux_wm2"],
    }
    # The fixed-light records exactly as the archive writer saves them.
    illumination = {
        "illumination_fixed": np.array([1], dtype=np.uint8),
        "substellar_lat_deg": np.array([12.5], dtype=np.float32),
        "substellar_lon_deg": np.array([-40.25], dtype=np.float32),
    }

    def manifest_for(folder, mode):
        config = SimpleNamespace(
            surface_pressure_bar=1.0, ocean_salinity_ppt=35.0,
            target_ice_fraction=-1.0, illumination_mode=mode,
            substellar_lat_deg=12.5 if mode == "fixed" else 0.0,
            substellar_lon_deg=-40.25 if mode == "fixed" else 0.0)
        climate = SimpleNamespace(
            seasons={}, orbital_state=orbital_state, cfg=config,
            radiative_temperature_offset_c=0.0,
            pressure_temperature_offset_c=0.0,
            greenhouse_temperature_offset_c=0.0,
            ice_target_temperature_offset_c=0.0,
            realized_ice_fraction=0.1)
        tides = SimpleNamespace(stats={"median_coastal_range_m": 0.8})
        folder.mkdir()
        write_orbital_provenance(str(folder), climate, tides)
        return json.loads(
            (folder / "orbital_forcing.json").read_text(encoding="utf-8"))

    manifest = manifest_for(tmp_path / "fixed", "fixed")
    rotating = manifest_for(tmp_path / "rotating", "rotating")

    assert "orbital_forcing.json" in _METADATA_FILES
    assert set(ORBITAL_SCALAR_PROVENANCE) | set(ILLUMINATION_SCALAR_PROVENANCE) == (
        set(INTERNAL) - {
            "archive_schema_version", 'snow_reflection_model_version', 'snow_model_version', 'soil_water_model_version', 'groundwater_model_version', 'seasonal_frame_version',
            "climate_coupling_schema", "lake_routing_schema", "drainage_terrain_schema", "hydrology_conditioning_schema", 'terrain_slope_schema', 'erosion_flow_model_version', 'groundwater_flux_schema', 'surface_liquid_schema',
            "geologic_foundation_age_myr", "moisture_provenance_schema",
            "ridge_skeleton_schema", "lithology_model_version",
            "sealed_runoff_schema", "illumination_model_version", "island_families",
                *SIGNATURE_GROUND_FIELDS,
            *(f"season_{season}_moisture_{tracer}"
              for season in ("midwinter", "spring", "midsummer", "autumn")
              for tracer in MOISTURE_STATE_TRACERS)})
    for field, path in ORBITAL_SCALAR_PROVENANCE.items():
        found = manifest
        for key in path:
            found = found[key]
        assert found == values[field], field
        assert field not in FIELD_METADATA, (
            f"{field} is scalar provenance and must not become a raster")
    # The saved records read back as the illumination the manifest names, and
    # a rotating world, which saves none of them, reads back as rotating.
    read = saved_illumination(illumination)
    for field, path in ILLUMINATION_SCALAR_PROVENANCE.items():
        found = manifest
        for key in path:
            found = found[key]
        assert found == read["illumination_mode" if path[-1] == "mode" else path[-1]], field
        assert field not in FIELD_METADATA, (
            f"{field} is scalar provenance and must not become a raster")
    assert manifest["illumination"]["mode"] == "fixed"
    assert saved_illumination({})["illumination_mode"] == rotating["illumination"]["mode"] == "rotating"


def test_an_injected_saved_field_cannot_pass_unclassified():
    assert _unexpressed(set(GENERATED_FIELDS) | {"new_solver_secret"}) == [
        "new_solver_secret"]
