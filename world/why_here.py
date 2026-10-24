"""Inspectable causal evidence for an author-selected saved-world cell.

The feature deliberately explains only what CartoVox has actually saved.  It
connects a selected subject to measured fields, their source maps, and the
matching inspector section; it does not turn local correlation into a claim
about human intention or future events.
"""

from __future__ import annotations

import re
from typing import Any, Mapping


WHY_HERE_SCHEMA_VERSION = 1
VALID_ROLES = {"decisive", "supporting", "uncertain"}


def _percent(value: Any) -> str:
    try:
        return f"{round(float(value) * 100):.0f}%"
    except (TypeError, ValueError):
        return "not recorded"


def _number(value: Any, suffix: str = "", digits: int = 0) -> str:
    try:
        return f"{float(value):.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return "not recorded"


def _evidence(label: str, value: str, role: str, *, source_map: str,
              source_map_label: str, inspector_section: str,
              inspector_label: str, source_field: str,
              note: str) -> dict[str, str]:
    if role not in VALID_ROLES:
        raise ValueError(f"invalid why-here evidence role: {role}")
    return {
        "label": label,
        "value": value,
        "role": role,
        "source_map": source_map,
        "source_map_label": source_map_label,
        "inspector_section": inspector_section,
        "inspector_label": inspector_label,
        "source_field": source_field,
        "note": note,
    }


def _slug(text: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return value[:64] or "place"


def _target(target_id: str, label: str, subject: str, summary: str,
            classification: str, evidence: list[dict[str, str]], *,
            row: int, column: int, latitude: Any, longitude: Any,
            limitation: str) -> dict[str, Any]:
    role_label = {
        "decisive": "Decisive",
        "supporting": "Supporting",
        "uncertain": "Uncertain",
    }
    lines = [
        f"# Why here? — {subject}",
        "",
        f"**Subject:** {label}",
        f"**Location:** {_number(latitude, '°', 3)}, "
        f"{_number(longitude, '°', 3)} · grid cell {row + 1}, {column + 1}",
        f"**Evidence class:** {classification}",
        "",
        summary,
        "",
        "## Measured evidence",
        "",
    ]
    for factor in evidence:
        lines.append(
            f"- **{role_label[factor['role']]} — {factor['label']}:** "
            f"{factor['value']}. {factor['note']} "
            f"Source: {factor['source_map_label']} map / "
            f"{factor['inspector_label']} inspector "
            f"(`{factor['source_field']}`).")
    lines.extend(["", f"> Limitation: {limitation}"])
    return {
        "id": target_id,
        "label": label,
        "subject": subject,
        "summary": summary,
        "classification": classification,
        "evidence": evidence,
        "limitation": limitation,
        "canon_slug": (
            f"why-here-{target_id}-{row + 1}-{column + 1}-"
            f"{_slug(subject)}"),
        "provenance_markdown": "\n".join(lines),
    }


def build_why_here(cell: Mapping[str, Any]) -> dict[str, Any]:
    """Build selectable, source-linked evidence from one cell response."""
    coordinates = cell.get("coordinates") or {}
    row = int(coordinates.get("row") or 0)
    column = int(coordinates.get("column") or 0)
    latitude = coordinates.get("cell_center_latitude")
    longitude = coordinates.get("cell_center_longitude")
    surface = cell.get("surface") or {}
    climate = cell.get("climate") or {}
    ecology = cell.get("ecology") or {}
    geology = cell.get("surface_geology") or {}
    resources = cell.get("geological_resources") or {}
    civilization = cell.get("civilization") or {}
    fantasy = cell.get("fantasy") or {}
    features = [row for row in (cell.get("editable_features") or [])
                if isinstance(row, Mapping)]
    targets: list[dict[str, Any]] = []

    settlement = civilization.get("settlement")
    if isinstance(settlement, Mapping):
        subject = str(settlement.get("name") or "Settlement")
        targets.append(_target(
            "settlement", f"Settlement · {subject}", subject,
            "The saved settlement location is explained by its local modelled "
            "fit and physical context; author intent and future growth remain separate.",
            "deterministic placement proxy",
            [
                _evidence(
                    "Settlement fit",
                    _percent(civilization.get("settlement_suitability")),
                    "decisive", source_map="civilization",
                    source_map_label="Settlement",
                    inspector_section="cell-section-story",
                    inspector_label="Story layer", source_field="suitability",
                    note="This saved score directly informed generated placement."),
                _evidence(
                    "Annual rainfall",
                    _number(climate.get("precipitation_annual_mm"), " mm"),
                    "supporting", source_map="precipitation",
                    source_map_label="Annual rainfall",
                    inspector_section="cell-section-climate",
                    inspector_label="Climate",
                    source_field="precip_annual",
                    note="Water availability contributes context but is not the full suitability model."),
                _evidence(
                    "Terrain elevation",
                    _number(surface.get("elevation_m"), " m"),
                    "supporting", source_map="relief",
                    source_map_label="Physical relief",
                    inspector_section="cell-section-ground",
                    inspector_label="Ground & plate", source_field="elevation",
                    note="Terrain affects access, climate, and usable ground."),
                _evidence(
                    "Population, policy, and author intent", "not simulated",
                    "uncertain", source_map="civilization",
                    source_map_label="Settlement",
                    inspector_section="cell-section-story",
                    inspector_label="Story layer", source_field="author canon",
                    note="CartoVox does not infer demographics or a human reason for founding this place."),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="Placement fit is not population, prosperity, or historical inevitability."))

    biome_id = ecology.get("biome_id")
    water = next((value for value in cell.values()
                  if isinstance(value, Mapping) and "lake" in value), {})
    is_water = str(surface.get("kind") or "").lower() == "water" or bool(water.get("lake"))
    geology_label = "Underlying geology" if is_water else "Soil & substrate"
    if biome_id is not None and is_water:
        # Sea, shelf and lake cells carry a water class, not a terrestrial
        # biome: a Köppen code and a canopy figure would explain nothing here.
        subject = str(ecology.get("biome") or "Water")
        lake = bool(water.get("lake"))
        depth = surface.get("elevation_m")
        budget = water.get("lake_budget") if lake else None
        budget = budget if isinstance(budget, Mapping) else None
        # A settled lake (lake routing model 2) is explained by its own
        # annual water budget: what arrives, what the surface loses, and
        # whether the rest overflows its rim.
        budget_evidence = []
        if budget is not None:
            losses = sum(float(budget.get(key) or 0.0)
                         for key in ("evaporation_m3s", "seepage_m3s"))
            arriving = sum(float(budget.get(key) or 0.0)
                           for key in ("inflow_m3s", "direct_rain_m3s"))
            spills = bool(budget.get("spills"))
            budget_evidence.append(_evidence(
                "Settled water budget",
                (f"overflows {float(budget.get('outflow_m3s') or 0.0):,.0f} m³/s"
                 if spills else "no outlet"),
                "decisive", source_map="drainage", source_map_label="Drainage",
                inspector_section="cell-section-water", inspector_label="Water",
                source_field="hydrology_graph lakes.annual_water_balance_m3",
                note=(f"{arriving:,.0f} m³/s arrives (inflow and rain on the water) and "
                      f"{losses:,.0f} m³/s evaporates or seeps. "
                      + ("The hollow filled to its rim; the rest flows on downstream."
                         if spills else
                         "The level rose until those losses used everything that arrives, "
                         "below the rim."))))
            regime = str(water.get("lake_regime") or "")
            if regime == "closed_saline":
                budget_evidence.append(_evidence(
                    "Salt", "closed lake in a dry basin", "supporting",
                    source_map="drainage", source_map_label="Drainage",
                    inspector_section="cell-section-water", inspector_label="Water",
                    source_field="lake_regime_id",
                    note=("Evaporation removes the water but not what it carries, so "
                          "salts stay behind in a lake with no outlet.")))
        targets.append(_target(
            "biome", f"Water · {subject}", subject,
            (("This cell is standing water on land: the hollow filled until "
              "evaporation and seepage balanced what flows in"
              + (", and it overflows its rim." if budget.get("spills") else
                 ", below its rim, so it has no outlet.")
              if budget is not None else
              "This cell is standing water on land: a lake left by the drainage "
              "solution, classed by whether it drains or evaporates.")
             if lake else
             "This cell is sea: its class follows the saved seafloor depth and "
             "surface temperature, not a land climate."),
            "deterministic derivative",
            [
                _evidence(
                    "Lake or sea", "lake" if lake else "sea",
                    "decisive", source_map="relief" if not lake else "drainage",
                    source_map_label="Physical relief" if not lake else "Drainage",
                    inspector_section="cell-section-ground" if not lake else "cell-section-water",
                    inspector_label="Ground & plate" if not lake else "Water",
                    source_field="land" if not lake else "lake",
                    note=("The land mask decides that this is open water."
                          if not lake else
                          "The drainage solution filled this depression with water.")),
                *budget_evidence,
                _evidence(
                    "Seafloor elevation" if not lake else "Lake-bed elevation",
                    _number(depth, " m"),
                    "decisive", source_map="relief",
                    source_map_label="Physical relief",
                    inspector_section="cell-section-ground",
                    inspector_label="Ground & plate", source_field="elevation",
                    note=("Shallow water within the shelf depth is shelf sea; deeper is open ocean."
                          if not lake else
                          "Saved terrain beneath the lake; this is not its water-surface level.")),
                _evidence(
                    "Surface temperature",
                    _number(climate.get("temperature_annual_c"), " °C", 1),
                    "supporting", source_map="temperature",
                    source_map_label="Annual temperature",
                    inspector_section="cell-section-climate",
                    inspector_label="Climate", source_field="temp_annual",
                    note=("Warm shallow water may be classed as reef; cold water may freeze."
                          if not lake else "Cold lakes freeze in winter; warm ones do not.")),
                _evidence(
                    ("Lake currents, tides and local bathymetry" if lake else
                     "Local currents, tide timing and sub-cell bathymetry"),
                    "not resolved",
                    # The catalogue calls this map `currents`; `ocean_currents`
                    # is the PNG's filename, and naming it here meant the
                    # button beneath the evidence matched nothing and did
                    # nothing when it was clicked.
                    "uncertain", source_map="drainage" if lake else "currents",
                    source_map_label="Drainage" if lake else "Ocean currents",
                    inspector_section="cell-section-water",
                    inspector_label="Water", source_field="grid scale",
                    note=("The ocean current and tidal models do not resolve lake circulation or tides."
                          if lake else
                          "Ocean currents and tidal ranges are regional estimates; local timing, banks and channels are not resolved.")),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="A grid-cell water class is not a chart: no soundings or hazards are implied."))
    elif biome_id is not None and isinstance(surface.get("built_island"), Mapping):
        # A built island's Built ground is the author's, not the climate's
        # (world/built_islands.py): the classifier gives its cells their own
        # class whatever the Köppen code says, so the climate explains nothing.
        island = surface["built_island"]
        subject = str(island.get("name") or "Built island")
        targets.append(_target(
            "biome", f"Built ground · {subject}", subject,
            "This ground was built by the author as a built island: paved stone "
            "standing at its own height behind a sea wall. It is not classified "
            "from the climate; whatever the climate here, its cells are Built ground.",
            "author-built ground",
            [
                _evidence(
                    "Built by the author", subject,
                    "decisive", source_map="biomes",
                    source_map_label="Biomes",
                    inspector_section="cell-section-ground",
                    inspector_label="Ground & plate", source_field="elevation_nudges",
                    note="A built island in the world's edits sets this ground and its class."),
                _evidence(
                    "Height", _number(surface.get("elevation_m"), " m"),
                    "decisive", source_map="relief",
                    source_map_label="Physical relief",
                    inspector_section="cell-section-ground",
                    inspector_label="Ground & plate", source_field="elevation",
                    note="Protected: every rebuild, erosion and the sea's wear keep it "
                         "flat at the height the author set."),
                _evidence(
                    "Sealed and paved", "no soil, no river, no lake",
                    "decisive", source_map="biomes",
                    source_map_label="Biomes",
                    inspector_section="cell-section-life",
                    inspector_label="Life", source_field="sealed_runoff_mask",
                    note="Paving has no soil or canopy; no river rises on it and no "
                         "lake fills it, and water reaching it runs on in culverts."),
                _evidence(
                    "Climate", str((climate.get("koppen") or {}).get("code") or "not recorded"),
                    "supporting", source_map="koppen",
                    source_map_label="Köppen climate",
                    inspector_section="cell-section-climate",
                    inspector_label="Climate", source_field="koppen",
                    note="The weather over the paving; it does not decide its class."),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="A built island is the author's construction; its streets and "
                       "buildings are not drawn at the grid's scale."))
    elif biome_id is not None:
        subject = str(ecology.get("biome") or "Biome")
        koppen = climate.get("koppen") or {}
        targets.append(_target(
            "biome", f"Biome · {subject}", subject,
            "This biome is a deterministic classification of the saved climate "
            "and vegetation fields at the simulation grid scale.",
            "deterministic derivative",
            [
                _evidence(
                    "Köppen climate", str(koppen.get("code") or "not recorded"),
                    "decisive", source_map="koppen",
                    source_map_label="Köppen climate",
                    inspector_section="cell-section-climate",
                    inspector_label="Climate", source_field="koppen",
                    note="The climate class is the primary biome-classification input."),
                _evidence(
                    "Annual temperature",
                    _number(climate.get("temperature_annual_c"), " °C", 1),
                    "decisive", source_map="temperature",
                    source_map_label="Annual temperature",
                    inspector_section="cell-section-climate",
                    inspector_label="Climate", source_field="temp_annual",
                    note="Saved thermal conditions constrain the biome class."),
                _evidence(
                    "Annual rainfall",
                    _number(climate.get("precipitation_annual_mm"), " mm"),
                    "decisive", source_map="precipitation",
                    source_map_label="Annual rainfall",
                    inspector_section="cell-section-climate",
                    inspector_label="Climate", source_field="precip_annual",
                    note="Saved moisture conditions constrain the biome class."),
                *([_evidence(
                    "Standing water", "waterlogged",
                    "decisive", source_map="biomes",
                    source_map_label="Biomes",
                    inspector_section="cell-section-life",
                    inspector_label="Life", source_field="biome_id",
                    note=str(ecology["wetland"].get("why") or ""))]
                  if isinstance(ecology.get("wetland"), dict) else []),
                _evidence(
                    "Canopy cover", _percent(ecology.get("canopy_fraction")),
                    "supporting", source_map="biomes",
                    source_map_label="Biomes",
                    inspector_section="cell-section-life",
                    inspector_label="Life", source_field="canopy",
                    note="Vegetation density supports the displayed ecological character."),
                _evidence(
                    "Sub-cell ecology and disturbance", "not resolved",
                    "uncertain", source_map="biomes",
                    source_map_label="Biomes",
                    inspector_section="cell-section-life",
                    inspector_label="Life", source_field="grid scale",
                    note="Fire, succession, land use, and local habitat mosaics are not resolved here."),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="A grid-cell biome is not a field survey or a claim of uniform local habitat."))

    hydrology = cell.get("hydrology") if isinstance(cell.get("hydrology"), Mapping) else {}
    if hydrology.get("river"):
        basin = hydrology.get("drainage_basin_id")
        # The named river whose water this is, as the build recorded it: the
        # same name above a lake it runs through as below it.
        named = hydrology.get("named_river") if isinstance(hydrology.get("named_river"), Mapping) else {}
        subject = (str(named["name"]) if named.get("name") else
                   f"River in drainage basin #{basin}" if basin else "River")
        low, mean, peak = (hydrology.get(key) for key in (
            "minimum_discharge_m3s", "mean_discharge_m3s", "peak_discharge_m3s"))
        width, depth = hydrology.get("bankfull_width_m"), hydrology.get("bankfull_depth_m")
        targets.append(_target(
            "river", f"River · {subject}", subject,
            "A channel runs here because enough ground drains through this cell; "
            "its flow is the runoff of everything upstream, in the world's own year.",
            "deterministic drainage solution",
            [
                _evidence(
                    "Upstream drainage area",
                    (f"{float(hydrology['drainage_km2']):,.0f} km²"
                     if hydrology.get("drainage_km2") is not None else "not recorded"),
                    "decisive", source_map="drainage", source_map_label="Drainage",
                    inspector_section="cell-section-water", inspector_label="Water",
                    source_field="drainage_km2",
                    note="Water follows the saved ground downhill; a channel is drawn where "
                         "the area draining through a cell passes the world's channel threshold "
                         "and the flow converges."),
                _evidence(
                    "Mean discharge",
                    (f"{float(mean):,.0f} m³/s" if mean is not None else "not recorded"),
                    "decisive", source_map="drainage", source_map_label="Drainage",
                    inspector_section="cell-section-water", inspector_label="Water",
                    source_field="discharge_mean_m3s",
                    note=((f"Seasons range from {float(low):,.0f} to {float(peak):,.0f} m³/s. "
                           if None not in (low, peak) else "")
                          + "Runoff from every upstream cell, plus what full lakes upstream overflow.")),
                _evidence(
                    "Flow regime", str(hydrology.get("river_regime") or "not recorded"),
                    "supporting", source_map="drainage", source_map_label="Drainage",
                    inspector_section="cell-section-water", inspector_label="Water",
                    source_field="channel_regime_id",
                    note="Perennial rivers keep enough flow through the driest season; seasonal "
                         "ones carry enough on average, ephemeral ones only at peak."),
                _evidence(
                    "Channel form", str(hydrology.get("channel_morphology") or "not recorded"),
                    "supporting", source_map="drainage", source_map_label="Drainage",
                    inspector_section="cell-section-water", inspector_label="Water",
                    source_field="channel_morphology_id/channel_width_m/channel_depth_m",
                    note=((f"About {float(width):,.0f} m wide and {float(depth):,.1f} m deep at "
                           "bankfull: " if None not in (width, depth) else "")
                          + "hydraulic geometry scaled from discharge and slope, not a surveyed bed.")),
                _evidence(
                    "Course within the cell, floods and channel shifts", "not resolved",
                    "uncertain", source_map="drainage", source_map_label="Drainage",
                    inspector_section="cell-section-water", inspector_label="Water",
                    source_field="grid scale",
                    note="The channel is placed by cell; meanders, braids and individual floods are below the map's scale."),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="An annual drainage solution is not a gauge record or a flood forecast."))

    if (resources.get("primary_id") is not None
            and int(resources.get("primary_id")) > 0):
        subject = str(resources.get("primary") or "Resource province")
        targets.append(_target(
            "resource", f"Resource province · {subject}", subject,
            "The province identifies the strongest saved geological potential, "
            "with its substrate evidence kept separate from commercial interpretation.",
            "geological prospectivity proxy",
            [
                _evidence(
                    "Dominant prospectivity", _percent(resources.get("prospectivity")),
                    "decisive", source_map="resources",
                    source_map_label="Resource prospectivity",
                    inspector_section="cell-section-resources",
                    inspector_label="Geological resources",
                    source_field="resource_prospectivity",
                    note="The strongest normalized geological potential selects the displayed province."),
                _evidence(
                    "Bedrock", str(geology.get("bedrock") or "not recorded"),
                    "supporting", source_map="bedrock",
                    source_map_label="Bedrock",
                    inspector_section="cell-section-soil",
                    inspector_label=geology_label, source_field="bedrock_id",
                    note="The substrate supplies part of the geological context."),
                _evidence(
                    "Surface-parent crust age",
                    _number(geology.get("surface_crust_age_myr"), " Myr"),
                    "supporting", source_map="crust_history",
                    source_map_label="Crust age & igneous provinces",
                    inspector_section="cell-section-soil",
                    inspector_label=geology_label,
                    source_field="surface_crust_age_myr",
                    note="Crustal history helps distinguish plausible deposit families."),
                _evidence(
                    "Commercial reserve and extraction", "not simulated",
                    "uncertain", source_map="resources",
                    source_map_label="Resource prospectivity",
                    inspector_section="cell-section-resources",
                    inspector_label="Geological resources",
                    source_field="economic evidence",
                    note="No discovery, grade, reserve, price, infrastructure, or permitting data exists."),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="Prospectivity is favourable geology, not a proven or economic reserve."))

    rainfall = _number(climate.get("precipitation_annual_mm"), " mm")
    targets.append(_target(
        "rainfall", f"Rainfall area · {rainfall} annually", "Local rainfall",
        "The saved rainfall reading can be traced to the climate maps and its "
        "local physical context; the fitted climate explanation remains available separately.",
        "simulated climate field",
        [
            _evidence(
                "Annual rainfall", rainfall, "decisive",
                source_map="precipitation", source_map_label="Annual rainfall",
                inspector_section="cell-section-climate",
                inspector_label="Climate", source_field="precip_annual",
                note="This is the saved value represented by the selected rainfall area."),
            _evidence(
                "Terrain elevation", _number(surface.get("elevation_m"), " m"),
                "supporting", source_map="relief",
                source_map_label="Physical relief",
                inspector_section="cell-section-ground",
                inspector_label="Ground & plate", source_field="elevation",
                note="Relief can lift air or place a cell in a rain shadow."),
            _evidence(
                "Prevailing wind speed",
                _number(climate.get("wind_speed"), " m/s", 1),
                "supporting", source_map="wind_midsummer",
                source_map_label="Seasonal winds",
                inspector_section="cell-section-climate",
                inspector_label="Climate", source_field="wind_u/wind_v",
                note="Saved winds provide transport context; use Explain climate for fitted attribution."),
            _evidence(
                "Storms and sub-grid moisture recycling", "not resolved",
                "uncertain", source_map="precipitation",
                source_map_label="Annual rainfall",
                inspector_section="cell-section-climate",
                inspector_label="Climate", source_field="grid scale",
                note="Individual storms and local evapotranspiration are below this model's resolution."),
        ], row=row, column=column, latitude=latitude,
        longitude=longitude,
        limitation="Annual grid rainfall is not a weather forecast or a local precipitation record."))

    route = next((feature for feature in features
                  if str(feature.get("type") or "") in {"road", "sea_lane"}
                  and feature.get("on_line")), None)
    if route:
        subject = str(route.get("name") or "Saved route")
        targets.append(_target(
            "route", f"Route · {subject}", subject,
            "This cell intersects a saved least-cost route; local going and "
            "network context are evidence, while political motives remain authored.",
            "deterministic route solution",
            [
                _evidence(
                    "Saved network intersection", str(route.get("detail") or route.get("type")),
                    "decisive", source_map="landmarks_routes",
                    source_map_label="Landmarks & routes",
                    inspector_section="cell-section-story",
                    inspector_label="Story layer", source_field="world_features route",
                    note="The route geometry itself crosses this inspected grid cell."),
                _evidence(
                    "Terrain elevation", _number(surface.get("elevation_m"), " m"),
                    "supporting", source_map="relief",
                    source_map_label="Physical relief",
                    inspector_section="cell-section-ground",
                    inspector_label="Ground & plate", source_field="elevation",
                    note="Local relief contributes to travel cost and passability."),
                _evidence(
                    "Local settlement fit",
                    _percent(civilization.get("settlement_suitability")),
                    "supporting", source_map="civilization",
                    source_map_label="Settlement",
                    inspector_section="cell-section-story",
                    inspector_label="Story layer", source_field="suitability",
                    note="Settled corridors are useful network context but do not alone determine the route."),
                _evidence(
                    "Maintenance, tolls, and political purpose", "not simulated",
                    "uncertain", source_map="landmarks_routes",
                    source_map_label="Landmarks & routes",
                    inspector_section="cell-section-story",
                    inspector_label="Story layer", source_field="author canon",
                    note="The solver finds a path; the author decides why people maintain and use it."),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="A least-cost path is not observed traffic, capacity, safety, or historical inevitability."))

    power = next((feature for feature in features
                  if str(feature.get("type") or "") == "magical_region"), None)
    if power or fantasy.get("classification_id") is not None:
        subject = str((power or {}).get("name") or "Place of power")
        targets.append(_target(
            "place_of_power", f"Place of power · {subject}", subject,
            "The site occupies a saved magical region whose footprint and local "
            "physical context are measurable; its meaning and wider effects remain canon choices.",
            "simulated footprint plus generated suggestion",
            [
                _evidence(
                    "Magical-region intensity", _percent(fantasy.get("intensity")),
                    "decisive", source_map="landmarks_routes",
                    source_map_label="Landmarks & routes",
                    inspector_section="cell-section-story",
                    inspector_label="Story layer", source_field="fantasy_intensity",
                    note="The saved magical footprint is the direct spatial basis for the site."),
                _evidence(
                    "Local biome", str(ecology.get("biome") or "not recorded"),
                    "supporting", source_map="biomes",
                    source_map_label="Biomes",
                    inspector_section="cell-section-life",
                    inspector_label="Life", source_field="biome_id",
                    note="Ecological context constrains how the site appears and is approached."),
                _evidence(
                    "Local geology", str(geology.get("bedrock") or "not recorded"),
                    "supporting", source_map="bedrock",
                    source_map_label="Bedrock",
                    inspector_section="cell-section-soil",
                    inspector_label=geology_label, source_field="bedrock_id",
                    note="Physical substrate provides a grounded setting for authored consequences."),
                _evidence(
                    "Meaning and effects beyond the footprint", "author decision",
                    "uncertain", source_map="landmarks_routes",
                    source_map_label="Landmarks & routes",
                    inspector_section="cell-section-story",
                    inspector_label="Story layer", source_field="lore canon",
                    note="CartoVox does not extend supernatural effects beyond the saved region without author canon."),
            ], row=row, column=column, latitude=latitude,
            longitude=longitude,
            limitation="The footprint is saved evidence; supernatural interpretation is generated or authored lore."))

    preferred = next((kind for kind in (
        "settlement", "river", "route", "place_of_power", "biome", "resource", "rainfall")
        if any(target["id"] == kind for target in targets)), "rainfall")
    return {
        "schema_version": WHY_HERE_SCHEMA_VERSION,
        "preferred_target": preferred,
        "targets": targets,
        "role_definitions": {
            "decisive": "Directly selects or defines the displayed result.",
            "supporting": "Contributes relevant measured context.",
            "uncertain": "Not resolved by the saved model or requires author canon.",
        },
        "persistence": (
            "Accepting or exporting evidence writes only to the regeneration-safe "
            "Lore/Compendium override layer; simulation fields are unchanged."),
    }
