"""Small deterministic saved world shared by professionalization tests.

This is test infrastructure, not a golden claim about what a generated world
should look like.  It supplies enough mutually coherent saved state to exercise
maps, land and sea Travel, health/Climate Lab, Campaign, Chronicle, Lore and
Codex flows without copying a several-hundred-megabyte user project into CI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from world.biomes import BIOME_INDEX
from world.health import build_saved_simulation_health
from world.manifest import atomic_savez_compressed, atomic_write_json


WORLD_ID = "world_professionalization"
WORLD_NAME = "Meridian Test World"
HEIGHT = 24
WIDTH = 48
SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def _lat(row: int) -> float:
    return 90.0 - (row + 0.5) * 180.0 / HEIGHT


def _lon(column: int) -> float:
    return -180.0 + (column + 0.5) * 360.0 / WIDTH


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False)
                    + "\n", encoding="utf-8")


def _map_image(path: Path, *, accent: tuple[int, int, int]) -> None:
    """Write a deterministic equirectangular-looking placeholder product."""
    width, height = 192, 96
    yy, xx = np.mgrid[:height, :width]
    ocean = np.zeros((height, width, 3), dtype=np.uint8)
    ocean[..., 0] = 22 + (yy * 13 // height)
    ocean[..., 1] = 45 + (xx * 17 // width)
    ocean[..., 2] = 68 + (yy * 19 // height)
    land = ((yy >= 20) & (yy < 76) & (xx >= 18) & (xx < 138))
    for channel, value in enumerate(accent):
        ocean[..., channel] = np.where(land, value, ocean[..., channel])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(ocean, "RGB").save(path, optimize=False)


def _saved_fields() -> dict[str, np.ndarray]:
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    land = ((yy >= 5) & (yy < 19) & (xx >= 4) & (xx < 34))
    # The two named ports actually reach the sea. Previously their metadata
    # called them coastal while the physical raster put them several cells inland.
    land &= ~(((xx == 7) | (xx == 29)) & (yy <= 12))
    elevation = np.where(land, 260.0, -2800.0)
    ridge = land & (xx >= 18) & (xx <= 20)
    elevation = np.where(ridge, 1750.0 - 180.0 * np.abs(xx - 19), elevation)
    latitude = np.linspace(86.25, -86.25, HEIGHT)[:, None]
    temperature = (24.0 - 0.34 * np.abs(latitude)
                   - np.maximum(elevation, 0.0) / 1000.0 * 6.1)
    precipitation = np.where(
        land, 920.0 + 420.0 * np.exp(-((xx - 8.0) / 6.0) ** 2), 1050.0)
    runoff = np.where(land, precipitation * 0.34, 0.0)
    biome = np.full((HEIGHT, WIDTH), BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["temperate_grass"]
    realm = np.full((HEIGHT, WIDTH), -1, dtype=np.int16)
    realm[land & (xx < 19)] = 0
    realm[land & (xx >= 19)] = 1
    # How far each realm grew from its capital to take the ground (km).
    realm_reach = np.where(realm == 0, np.hypot(yy - 12, xx - 8) * 400.0,
                           np.where(realm == 1, np.hypot(yy - 12, xx - 28) * 400.0, -1.0))
    is_river = land & (xx == 14)
    drainage = np.where(is_river, 18_000.0, np.where(land, 800.0, 0.0))
    suitability = np.where(land, 0.68, 0.0).astype(np.float32)
    suitability[ridge] = 0.18
    resources = np.zeros((HEIGHT, WIDTH), dtype=np.int16)
    resources[land & (xx >= 22) & (xx <= 26)] = 3
    roads = land & (yy == 12) & (xx >= 8) & (xx <= 28)
    physiography = np.full((HEIGHT, WIDTH), -1, dtype=np.int16)
    physiography[land & (xx < 19)] = 0
    physiography[land & (xx >= 19)] = 1
    aquifer = np.full((HEIGHT, WIDTH), -1, dtype=np.int16)
    aquifer[land & ~ridge] = 1

    fields: dict[str, np.ndarray] = {
        "land": land,
        "elevation": elevation.astype(np.float32),
        "biome_id": biome,
        "realm": realm,
        "realm_growth_km": realm_reach.astype(np.float32),
        "is_river": is_river,
        "drainage_km2": drainage.astype(np.float32),
        "lake": np.zeros((HEIGHT, WIDTH), dtype=bool),
        "salt_pan": np.zeros((HEIGHT, WIDTH), dtype=bool),
        "resource_primary_id": resources,
        "fantasy_intensity": np.where(land, 0.08, 0.0).astype(np.float32),
        "fantasy_id": np.zeros((HEIGHT, WIDTH), dtype=np.int16),
        "canopy": np.where(land, 0.35, 0.0).astype(np.float32),
        "soil_rockiness": np.where(ridge, 0.7, np.where(land, 0.16, 0.0))
                               .astype(np.float32),
        "suitability": suitability,
        "current_u": np.full((HEIGHT, WIDTH), 0.35, dtype=np.float32),
        "current_v": np.zeros((HEIGHT, WIDTH), dtype=np.float32),
        "wind_u": np.full((HEIGHT, WIDTH), 7.0, dtype=np.float32),
        "wind_v": np.zeros((HEIGHT, WIDTH), dtype=np.float32),
        "temp_annual": temperature.astype(np.float32),
        "temp_warmest": (temperature + 7.0).astype(np.float32),
        "temp_coldest": (temperature - 7.0).astype(np.float32),
        "precip_annual": precipitation.astype(np.float32),
        "runoff_annual_mm": runoff.astype(np.float32),
        "ice_fraction": np.zeros((HEIGHT, WIDTH), dtype=np.float32),
        "sst_anomaly": np.zeros((HEIGHT, WIDTH), dtype=np.float32),
        "boundary_type": np.where(xx == 19, 3, 0).astype(np.int8),
        "boundary_intensity": np.where(xx == 19, 0.72, 0.0).astype(np.float32),
        "physiographic_region": physiography,
        "aquifer_id": aquifer,
        "depth_to_water_m": np.where(aquifer >= 0, 22.0, 0.0).astype(np.float32),
        "aquifer_thickness_m": np.where(aquifer >= 0, 180.0, 0.0)
                                      .astype(np.float32),
        # Kept as an explicit field so tests can prove the road geometry and
        # raster agree; Travel itself reads roads from GeoJSON.
        "fixture_road": roads,
    }
    half = (HEIGHT // 2, WIDTH // 2)
    for index, season in enumerate(SEASONS):
        swing = (-6.0, 0.0, 6.0, 0.0)[index]
        fields[f"season_{season}_temperature"] = (
            temperature[:half[0] * 2:2, :half[1] * 2:2] + swing
        ).astype(np.float16)
        fields[f"season_{season}_precip_raw"] = np.full(
            half, 1.0 + index * 0.08, dtype=np.float16)
        fields[f"runoff_{season}_mm"] = (
            runoff * (0.72, 1.08, 0.82, 1.18)[index]
        ).astype(np.float32)
    return fields


def build_professionalization_world(root: Path,
                                    world_id: str = WORLD_ID, *,
                                    name: str = WORLD_NAME) -> Path:
    """Create and return a compact, disposable, populated world directory.

    ``name`` is written everywhere the world says its own name (manifest,
    summary, lore and overview), as a built world does. A name only in the
    manifest is undone by the first lore save, which takes the Library's
    name from the lore -- and since world folders follow their names, the
    folder then moves to ``<name>-<hex>``.
    """
    world = Path(root) / world_id
    world.mkdir(parents=True, exist_ok=True)
    fields = _saved_fields()
    atomic_savez_compressed(world / "world_data.npz", **fields)

    config = {
        "config_schema_version": 12,
        "seed": 20260830,
        "radius_km": 6100.0,
        "lapse_rate_c_per_km": 6.1,
        "axial_tilt_deg": 23.4,
        "global_mean_precip_mm": 1000.0,
        "biome_vocabulary": "terran",
        "seasons": list(SEASONS),
    }
    _write_json(world / "world_config.json", config)

    places = {
        "west": {
            "row": 12, "col": 8, "lat": _lat(12), "lon": _lon(8),
            "kind": "river port", "port": True, "coast_distance_km": 35.0,
            "suitability": 0.82, "realm_id": 0,
        },
        "east": {
            "row": 12, "col": 28, "lat": _lat(12), "lon": _lon(28),
            "kind": "trade port", "port": True, "coast_distance_km": 42.0,
            "suitability": 0.77, "realm_id": 1,
        },
    }
    summary = {
        "schema_version": 1,
        "world_name": name,
        "cradles": [places["west"]],
        "secondary_centres": [places["east"]],
        "towns": [],
        "names": {
            "world": name,
            "cities": {"C1": "Westhaven", "s1": "Eastmere"},
            "realms": {"C1": "Westreach", "C2": "Eastmark"},
        },
        "atlas_plates": [{
            "kind": "world", "file": "00-world", "mode": "world",
            "region": [-90, 90, -180, 180], "width_px": 192,
        }],
    }
    _write_json(world / "world_summary.json", summary)
    _write_json(world / "world.json", {
        "schema_version": 1,
        "id": world_id,
        "name": name,
        "seed": 20260830,
        "preset": "balanced",
        "created_at": 1,
        "updated_at": 1,
        "active_revision": None,
        "revisions": [],
        "project_status": "completed",
        "resolved_config": config,
        "is_favorite": False,
        "tags": ["fixture"],
        "notes": "Disposable professionalization test world.",
    })

    road_coordinates = [
        [_lon(column), _lat(12)] for column in range(8, 29)
    ]
    _write_json(world / "world_features.geojson", {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"type": "trade road", "name": "Meridian Road"},
            "geometry": {"type": "LineString", "coordinates": road_coordinates},
        }],
    })
    _write_json(world / "physiography.json", {
        "schema_version": 1,
        "regions": [
            {"id": "land_0", "name": "Western Lowlands", "area_km2": 1_800_000},
            {"id": "land_1", "name": "Eastern Uplands", "area_km2": 1_400_000},
        ],
    })
    _write_json(world / "aquifers.json", {
        "schema_version": 1,
        "aquifers": [{"id": 1, "name": "Meridian Basin Aquifer"}],
    })
    _write_json(world / "domestication.json", {
        "schema_version": 1, "centres": [], "crops": [],
    })
    _write_json(world / "tectonic_provenance.json", {
        "schema_version": 1,
        "checks": {"finite_motion_fields": True},
        "model_scope": {"kind": "fixture kinematic snapshot"},
    })
    _write_json(world / "atlas_source.json", {"schema_version": 1})
    _write_json(world / "name_registry.json", {
        "schema_version": 2,
        "records": [
            {"id": "C1", "canonical": "Westhaven", "scope": "city"},
            {"id": "s1", "canonical": "Eastmere", "scope": "city"},
        ],
    })

    lore = {
        "schema_version": 3,
        "field_status_schema_version": 1,
        "world_name": name,
        "realms": [
            {"id": "realm_0", "name": "Westreach", "capital": "Westhaven",
             "culture_id": "", "culture_name": "", "government_type": "Council",
             "government_desc": "A harbor council governs by charter.",
             "strategic_strength": "Controls the western harbor.",
             "strategic_vulnerability": "Depends on Meridian Road.",
             "allies": [], "rivals": ["Eastmark"], "disputes": [],
             "presentation_tier": "promoted", "provenance": {"realm_owner_id": 0}},
            {"id": "realm_1", "name": "Eastmark", "capital": "Eastmere",
             "culture_id": "", "culture_name": "", "government_type": "Council",
             "government_desc": "An upland council governs by compact.",
             "strategic_strength": "Holds the eastern road approaches.",
             "strategic_vulnerability": "Relies on western sea trade.",
             "allies": [], "rivals": ["Westreach"], "disputes": [],
             "presentation_tier": "promoted", "provenance": {"realm_owner_id": 1}},
        ],
        "cultures": [],
        "religions": [],
        "trade": {},
        "places_of_power": [],
        "story_hooks": [],
        "author_questions": [{
            "id": "question_fixture", "question": "Who controls Meridian Road?",
            "map_view": "civilization", "latitude": _lat(12),
            "longitude": _lon(18),
        }],
        "timeline": [{
            "era": "Founding Era",
            "events": [{
                "id": "event_fixture", "event": "Meridian Road opened",
                "year": "Year 1", "location": "Westhaven",
                "canon_status": "author_canon",
            }],
        }],
    }
    _write_json(world / "world_lore.generated.json", lore)
    _write_json(world / "world_lore.json", lore)
    _write_json(world / "lore_overrides.json", {"schema_version": 1})
    _write_json(world / "overrides.json", {"schema_version": 1, "operations": []})
    _write_json(world / "campaigns.json", {
        "schema_version": 1,
        "active_id": "campaign_fixture",
        "campaigns": [{
            "id": "campaign_fixture", "name": "Meridian Campaign",
            "player_title": "The Known Meridian",
            "player_summary": "A disposable player-safe fixture.",
            "base_map_view": "relief", "visible_map_views": ["relief"],
            "visible_lore_categories": [], "revealed_feature_ids": ["C1"],
            "tracks": [], "regions": [], "snapshots": [],
            "created_at": 1, "updated_at": 1,
        }],
    })
    _write_json(world / "historical_map.json", {
        "schema_version": 1,
        "active_era_id": "era_fixture",
        "base_map_view": "style_realms",
        "eras": [{
            "id": "era_fixture", "title": "Founding Era", "year_label": "Year 1",
            "summary": "The two ports opened a shared road.", "order": 0,
            "created_at": 1, "updated_at": 1,
            "events": [{
                "id": "event_fixture", "type": "route",
                "title": "Meridian Road opened", "description": "",
                "participants": ["Westreach", "Eastmark"],
                "geometry": {"type": "line", "coordinates": road_coordinates},
                "colour": "#d99a66", "persistent": True,
                "source_event_id": "event_fixture", "canon_status": "author_canon",
                "author_question": "", "measured_evidence": [], "updated_at": 1,
            }],
        }],
    })
    _write_json(world / "regional_projects.json", {
        "schema_version": 1, "active_id": None, "projects": [],
    })

    (world / "codex" / "_generated").mkdir(parents=True, exist_ok=True)
    (world / "codex" / "_generated" / "Overview.md").write_text(
        f"# {name}\n\nDisposable professionalization fixture.\n",
        encoding="utf-8")
    (world / "vectors").mkdir(parents=True, exist_ok=True)
    (world / "vectors" / "world_map.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 96">'
        '<path d="M18 20H138V76H18Z" fill="#8b956f"/></svg>\n',
        encoding="utf-8")
    _map_image(world / "01_relief.png", accent=(112, 126, 87))
    _map_image(world / "02_biomes.png", accent=(96, 134, 80))
    _map_image(world / "03_globes.png", accent=(105, 118, 91))
    _map_image(world / "styles" / "style_modern.png", accent=(124, 116, 92))
    _map_image(world / "plates" / "00-world.png", accent=(135, 112, 76))
    _map_image(world / "plates" / "00-world-unlabelled.png",
               accent=(135, 112, 76))

    health = build_saved_simulation_health(str(world))
    atomic_write_json(str(world / "simulation_health.json"), health)
    return world


def add_river_through_capital(world: Path) -> None:
    """Give the fixture a river its maps draw, north to south through
    Westhaven (C1, row 12, column 8): two routed reaches that meet at the
    capital's cell, as a saved hydrology graph keeps them."""
    def location(row: int, column: int) -> dict:
        return {"cell": row * WIDTH + column, "row": row, "column": column,
                "latitude": _lat(row), "longitude": _lon(column)}

    reaches = []
    for index, (first, last) in enumerate(((6, 12), (12, 18))):
        reaches.append({
            "id": index, "start": location(first, 8), "end": location(last, 8),
            "cell_count": last - first + 1,
            "cells": [row * WIDTH + 8 for row in range(first, last + 1)],
            "upstream_reaches": [0] if index == 1 else [],
            "downstream_reach": 1 if index == 0 else -1,
            "stream_order": 2 + index, "morphology": "meandering",
            "length_km": 4000.0, "mean_discharge_m3s": 900.0 + 600.0 * index,
            "minimum_discharge_m3s": 300.0, "peak_discharge_m3s": 2400.0,
            "bankfull_width_m": 180.0, "bankfull_depth_m": 6.0,
            "floodplain_width_km": 4.0, "sinuosity_target": 1.6, "confinement": 0.2,
        })
    _write_json(world / "hydrology_graph.json", {"schema_version": 1, "river_reaches": reaches})
    # The capital stands on its river's drawn line, which winds through and
    # past the cells it is routed by (world/river_course.py).
    import numpy as np
    from world.sphere import Grid
    from world.upsample import saved_river_reaches
    points = np.vstack([np.asarray(reach["geometry_xy"], dtype=float)
                        for reach in saved_river_reaches(str(world), Grid(WIDTH, HEIGHT, 6100.0))])
    near = points[int(np.argmin(np.hypot(points[:, 0] - 8.5, points[:, 1] - 12.5)))]
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    summary["cradles"][0].update(lat=90.0 - near[1] / HEIGHT * 180.0,
                                 lon=near[0] / WIDTH * 360.0 - 180.0)
    _write_json(world / "world_summary.json", summary)
