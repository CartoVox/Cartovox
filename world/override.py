"""
The world pipeline, and the author's non-destructive override engine.

Every world is built here. :func:`generate_world` builds a new one -- the first
rebuild of an empty folder -- and :func:`resimulate_with_overrides` rebuilds an
existing one with the author's sculpt edits, story pins, briefs and kept
features; both run :func:`_simulate_world` and then :func:`_publish_world`.
"""

import copy
import dataclasses
import json
import math
import os
import shutil
import time
import zipfile
import zlib
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import numpy as np

from .config import (CONFIG, PlanetConfig, apply_dict_overrides,
                     describe_config_migration,
                     write_world_config)
from .sphere import (Grid, Noise3D, best_seam_shift, ground_offsets_km,
                     recenter_fields)
from .tectonics import Tectonics, isolated_zones
from .climate import (Climate, moisture_state_frames as _moisture_state_frames,
                      seasonal_frames as _seasonal_climate_frames)
from .glaciation import Glaciation
from .terrain_protection import (TerrainProtection, validate_sculpt_protection,
                                 sculpt_protection_mask)
from .range_brush import range_delta, validate_range_path
from .sculpt_stroke import PortableNoise, apply_stroke
from .built_islands import raise_platform as raise_built_platform
from .crisp_coasts import (apply as apply_outlined_island, disc_offsets_km,
                           is_outlined as is_outlined_island, overwrite_dome, overwrite_group,
                           overwrites as island_overwrites, plane_of as island_plane)
from .flat_land import level_height, level_land
from .hydrology import Hydrology
from .tides import Tides
from .biomes import classify
from .custom_biomes import SIGNATURE_GROUND_FIELDS
from .surface import SurfaceGeology
from .resources import GeologicalResources
from .civilization import Civilization
from .settlement import Settlements
from .fantasy import Fantasy
from .analysis import landmass_counts, memoized_components
from .names import NameForge
from .plate_memory import deferred_plate, out_of_memory_note
from .allocator import trim as allocator_trim, allocation_scope, release_freed_blocks
from .lore import LoreForge
from .codex import build_codex_vault
from .export import export_geojson, export_vector_bundle
from .hydrology_export import write_hydrology_graph
from .manager import register_world, worlds_dir
import world.render as render
import world.atlas as atlas
from .plates import (choose_plates, normalise_label_output,
                     plate_output_paths, plate_progress_label,
                     plate_variant_records, reset_plate_dir,
                     staging_plate_dir, discard_plate_dir, commit_plate_dir,
                     relocate_plate_records, region_framing,
                     region_framing_choice, simulated_plate_count,
                     subject_mask)
from .jobs import GenerationCancelled
from .atlas_stages import stage_summary
from .progress import Progress, FULL_PIPELINE, RESIM_PIPELINE, build_reporters
from .manifest import (
    UnreadableProjectFile, atomic_savez_compressed, atomic_write_json,
    preserve_unreadable_json, read_json,
)
from .edit_schema import (enabled_operations, normalise_overrides)
from .feature_edits import (apply_biome_feature_removals,
                            apply_civilization_feature_changes,
                            apply_fantasy_feature_changes,
                            apply_realm_feature_changes,
                            apply_realm_removals,
                            apply_realm_source,
                            configure_author_roads,
                            configure_route_feature_changes,
                            configure_hydrology_feature_removals,
                            apply_hydrology_feature_removals,
                            report_author_roads,
                            report_route_feature_changes)
from .terrain_footprint import decode_mask
from .ui_text import Joined, Text, signed_figure
from worldbook import write_worldbook, measure_only


def get_world_overrides(world_dir: str) -> Dict[str, Any]:
    """Load overrides.json from world directory.

    These are the durable operations the editor stages and the re-simulation
    applies: terrain changes, generated-feature removals and story pins. There
    used to be a further ``custom_realms`` bucket which was declared and
    merged and then read by nobody — no producer in `web/editor.js`, no
    consumer here. Author-described realms have a real home in `nation_brief`,
    which anchors hearths, answers each request against the measured ground
    and survives a re-simulation. An empty slot beside it was not that feature
    half-built; it was a promise this file's shape made and nothing kept.

    An `overrides.json` still carrying the key loads and re-saves unharmed:
    `_merge_overrides` copies through every key it is given.
    """
    path = os.path.join(world_dir, "overrides.json")
    if not os.path.exists(path):
        return normalise_overrides({})
    # Absent means "no edits". Unreadable does not: substituting an empty
    # set here used to make a corrupt file look like a clean world, and the
    # next save then wrote that emptiness over the author's real edits.
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise UnreadableProjectFile(path, str(exc)) from exc
    if not isinstance(data, dict):
        raise UnreadableProjectFile(path, "not a JSON object")
    return normalise_overrides(data)


def _merge_overrides(stored: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """
    Append an incoming batch of author edits to the ones already recorded.

    Every kind of edit here is an event -- this peak was raised, that pin was
    dropped -- so merging is concatenation. Nothing is de-duplicated: two
    identical nudges in the same place are two nudges, which is what the author
    drew.
    """
    stored = normalise_overrides(stored)
    incoming = normalise_overrides(incoming)
    out = dict(stored)
    for key, value in incoming.items():
        if key == "schema_version":
            continue
        if isinstance(value, list):
            out[key] = list(out.get(key) or []) + value
        else:
            out[key] = value
    return normalise_overrides(out)


def save_world_overrides(world_dir: str, data: Dict[str, Any]):
    """Save overrides.json to world directory."""
    path = os.path.join(world_dir, "overrides.json")
    preserve_unreadable_json(path)
    atomic_write_json(path, normalise_overrides(data))


#: The longest a story pin's words may be: its name, what it is, its lore.
STORY_PIN_LIMITS = {"name": 120, "kind": 80, "description": 20000}


def add_story_pin(world_dir: str, raw: Any) -> Dict[str, Any]:
    """Save a new story pin with the author's words, straight away.

    A pin's name, kind and lore are the author's material, so they are kept
    the moment they are written, as an edited lore page is. The simulation
    never reads a pin: it reaches the names, lore, gazetteer and maps at the
    next rebuild, which starts at the names when nothing the simulation
    reads has changed (world/stage_checkpoint.py). Until then it is one of
    ``unbuilt_story_pins``.
    """
    from .edit_schema import normalise_operation, valid_edit_id

    if not isinstance(raw, Mapping):
        raise ValueError("Send the story pin as an object")
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ValueError("Give the story pin a name")
    try:
        lat, lon = float(raw.get("lat")), float(raw.get("lon"))
    except (TypeError, ValueError):
        raise ValueError("A story pin needs a latitude and longitude") from None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError("A story pin's latitude is -90 to 90 and its longitude -180 to 180")
    pin_id = str(raw.get("id") or "")
    if not valid_edit_id(pin_id):
        raise ValueError("A story pin needs an edit identity")
    words = {key: str(raw.get(key) or "").strip() for key in ("kind", "description")}
    for key, limit in STORY_PIN_LIMITS.items():
        if len(name if key == "name" else words[key]) > limit:
            raise ValueError(f"A story pin's {key} is at most {limit} characters")
    overrides = get_world_overrides(world_dir)
    record = {
        "id": pin_id, "name": name, "lat": lat, "lon": lon,
        "kind": words["kind"] or "Landmark",
        "magical": raw.get("magical") is True,
        "description": words["description"],
    }
    if raw.get("town_site") is True:
        record["town_site"] = True
    # The symbol and colour it is drawn with (world/pin_icons.py), if chosen.
    record.update(_pin_style(raw.get("icon"), raw.get("colour")))
    pin = normalise_operation("custom_pois", record, len(overrides.get("custom_pois") or []))
    for existing in overrides.get("custom_pois") or []:
        if existing.get("id") == pin_id:
            # Retrying the same town after a lost response opens its original plan.
            if pin.get("town_site") and all(existing.get(key) == value for key, value in record.items()):
                return existing
            raise ValueError("That story pin is already saved")
    overrides.setdefault("custom_pois", []).append(pin)
    save_world_overrides(world_dir, overrides)
    return pin


def unbuilt_story_pins(world_dir: str) -> list:
    """Story pins saved since the last rebuild, which are not in the world yet.

    The active revision keeps the edits its rebuild was made from; a pin
    saved straight away (``add_story_pin``) is in ``overrides.json`` alone
    until the next rebuild. A world with no revision to compare says none.
    """
    from .manifest import load_manifest, read_json, revision_file

    revision = str((load_manifest(world_dir) or {}).get("active_revision") or "")
    try:
        path = revision_file(world_dir, revision, "overrides.json")
    except ValueError:
        return []
    built = read_json(path, {}) if path else {}
    built_ids = {str(row.get("id")) for row in (built or {}).get("custom_pois") or []
                 if isinstance(row, Mapping)}
    try:
        current = get_world_overrides(world_dir)
    except UnreadableProjectFile:
        return []
    return [str(row["id"]) for row in current.get("custom_pois") or []
            if str(row.get("id")) not in built_ids]


def set_story_pin_players(world_dir: str, pin_id: Any, shown: Any) -> Dict[str, Any]:
    """Tick or untick one story pin's Players box, in place.

    The box is read only by players' copies and player mode
    (``hex_map.STORY_PIN_PLAYERS``), never by the simulation, so it is saved
    straight away rather than waiting for Review & re-simulate.
    """
    from .hex_map import STORY_PIN_PLAYERS

    if not isinstance(shown, bool):
        raise ValueError("Say whether players see this story pin (true or false)")
    overrides = get_world_overrides(world_dir)
    pin = next((row for row in overrides.get("custom_pois") or []
                if str(row.get("id")) == str(pin_id or "")), None)
    if pin is None:
        raise KeyError("That story pin is not in this world")
    if shown:
        pin[STORY_PIN_PLAYERS] = True
    else:
        pin.pop(STORY_PIN_PLAYERS, None)
    save_world_overrides(world_dir, overrides)
    return {"id": pin["id"], STORY_PIN_PLAYERS: shown}


def _pin_style(icon: Any, colour: Any) -> Dict[str, str]:
    """A pin's chosen icon and colour, each only when it is one: an icon of
    world/pin_icons.py, a ``#rrggbb`` colour. Empty is the category's own."""
    from .pin_icons import clean_colour, clean_icon

    if icon not in (None, "") and clean_icon(icon) is None:
        raise ValueError("Choose a pin icon from the list")
    if colour not in (None, "") and clean_colour(colour) is None:
        raise ValueError("A pin colour is written #rrggbb")
    style = {"icon": clean_icon(icon), "colour": clean_colour(colour)}
    return {key: value for key, value in style.items() if value}


def set_story_pin_style(world_dir: str, pin_id: Any, icon: Any, colour: Any) -> Dict[str, Any]:
    """Choose the icon and colour one story pin is drawn with, in place.

    Like the Players box, the symbol is read only by the maps that draw the
    pin, never by the simulation or the names, so it is saved straight away.
    An empty icon or colour goes back to the Author landmarks symbol.
    """
    style = _pin_style(icon, colour)
    overrides = get_world_overrides(world_dir)
    pin = next((row for row in overrides.get("custom_pois") or []
                if str(row.get("id")) == str(pin_id or "")), None)
    if pin is None:
        raise KeyError("That story pin is not in this world")
    for key in ("icon", "colour"):
        if key in style:
            pin[key] = style[key]
        else:
            pin.pop(key, None)
    save_world_overrides(world_dir, overrides)
    return {"id": pin["id"], "icon": style.get("icon", ""), "colour": style.get("colour", "")}


def _resolve_override_submission(world_dir: str, incoming: Dict[str, Any],
                                 merge_existing: bool = True) -> Dict[str, Any]:
    """Resolve an append batch or a complete revision-checked replacement."""
    if merge_existing:
        return _merge_overrides(get_world_overrides(world_dir), incoming)
    return normalise_overrides(incoming)


def _resolved_config_for_world(world_dir: str, seed: int, preset: str,
                               report: Dict[str, Any] = None) -> PlanetConfig:
    """Load the exact configuration that produced a world.

    Legacy worlds without ``world_config.json`` fall back to their preset.  A
    saved config always wins, including Studio overrides and quick-run grid
    settings, so a local sculpt cannot silently rebuild a different planet.

    A config written by an older CartoVox has always been tolerated — missing
    fields kept today's defaults — but never reported. Pass a dict as
    ``report`` to receive what had to be filled in, so re-simulating a world
    built three releases ago is not a silent change of planet.
    """
    from .presets import get_preset_config
    from .config import load_saved_config

    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if isinstance(saved, dict) and saved:
        cfg, migration = load_saved_config(saved)
        if report is not None:
            report.update(migration)
    else:
        cfg = get_preset_config(preset)
        if report is not None:
            report.update({"is_current": True, "no_saved_config": True})
    return dataclasses.replace(cfg, seed=seed, out_dir=world_dir)


def _carry_nation_brief_presentation(
        world_dir: str, stats: Dict[str, Any],
        previous_summary: Mapping[str, Any]) -> None:
    """Keep author-described realms promoted across a terrain re-simulation."""
    from .nation_brief import load_roster

    nation_brief = load_roster(world_dir)
    if not nation_brief.get("realms"):
        return
    previous_brief = (
        previous_summary.get("nation_brief") or {}
        if isinstance(previous_summary, Mapping) else {})
    stats["nation_brief"] = {
        **previous_brief,
        "realms_described": len(nation_brief["realms"]),
    }


def _brush_detail_seed(lat: float, lon: float, supplied: Any = None) -> int:
    """Stable seed shared with the browser's shaped-footprint preview."""
    derived = (round((lat + 90.0) * 1000) * 1_000_003
               + round((lon + 180.0) * 1000) * 97)
    return int(derived if supplied is None else supplied) & 0x7fffffff


def _irregular_boundary_factor(angle: np.ndarray, amount: float,
                               detail_seed: int) -> np.ndarray:
    """Low-order shoreline lobes without random one-cell coast noise."""
    phase1 = math.radians(detail_seed % 360)
    phase2 = math.radians((detail_seed // 7) % 360)
    phase3 = math.radians((detail_seed // 31) % 360)
    warp = (0.56 * np.sin(3.0 * angle + phase1)
            + 0.29 * np.sin(5.0 * angle + phase2)
            + 0.15 * np.sin(8.0 * angle + phase3))
    return np.clip(1.0 + float(amount) * 0.34 * warp, 0.66, 1.34)


def apply_elevation_nudges(grid: Grid, elev: np.ndarray, nudges: List[Dict[str, Any]],
                           terrain_protection=None,
                           gravity_ms2: Optional[float] = None,
                           island_landings: Optional[list] = None, *, family=None) -> np.ndarray:
    """Apply non-destructive spherical terrain operations.

    ``gravity_ms2`` is the planet's surface gravity, which an impact
    crater's shape reads (world/craters.py); Earth's when None.
    ``island_landings``, a list, is given where each moved island's land
    came from (world/island_moves.apply), for its crust to follow it.

    Older override files contain only ``delta_m`` and remain radial raise/lower
    brushes. New records may select smoothing, coast, basin, plateau, or
    roughness operations and can stretch the falloff along a bearing for
    ranges, drainage corridors, and elongated depressions.
    """
    if not nudges:
        return elev

    out = elev.copy()
    if getattr(grid, "plane", False):
        from .sculpt_sheet import sheet_grid
        grid = sheet_grid(grid)
    if terrain_protection is None:
        terrain_protection = TerrainProtection.from_elevation(grid, elev, nudges)
    if terrain_protection is not None:
        terrain_protection.restore(out)
    xyz = grid.xyz
    r_km = grid.radius_km

    # Protections take effect at their position in the durable edit history.
    # Earlier sculpt work remains; every later brush/feature operation must
    # restore these samples before the next operation reads the terrain.
    protected = None
    protected_values = None
    # Drawn ranges combine by their highest crest, not by the sum of both.
    # Summing gave a crossing twice the height of either range -- a spike
    # that glaciation then scoured into a pit, and a notch where a branch
    # met its trunk. Carved courses combine by their deepest cut likewise.
    range_raise = None
    range_cut = None
    # Overwriting islands placed together from one drawing: the cells each
    # one raised, so a later one's cleared margin spares its siblings.
    island_groups: Dict[str, np.ndarray] = {}
    from .terrain_snapshot import baked
    for nudge in enabled_operations(nudges):
        if family:
            family.tags[out <= 0] = 0
        if baked(nudge) or nudge.get("mode") in ("plate_motion", "mountain_guide"):
            # A plate's motion and a mountain guide are read by the
            # tectonics, before any ground exists to move
            # (world/plate_motion.py, world/mountain_guide.py).
            continue
        if nudge.get("mode") == "protect":
            if protected is None:
                protected = np.zeros(out.shape, dtype=bool)
                protected_values = out.copy()
            added = sculpt_protection_mask(grid, nudge) & ~protected
            protected_values[added] = out[added]
            protected |= added
            continue
        lat = float(nudge.get("lat", 0.0))
        lon = float(nudge.get("lon", 0.0))
        radius_km = max(10.0, float(nudge.get("radius_km", 200.0)))
        delta_m = float(nudge.get("delta_m", 1500.0))
        mode = str(nudge.get("mode", "delta"))
        strength = min(1.0, max(0.05, float(nudge.get("strength", 0.7))))
        aspect = min(8.0, max(1.0, float(nudge.get("aspect", 1.0))))
        irregularity = min(1.0, max(0.0, float(
            nudge.get("irregularity", 0.0))))
        bearing = math.radians(float(nudge.get("bearing_deg", 0.0)))

        if mode.startswith("footprint_"):
            footprint = decode_mask(nudge.get("footprint"), out.shape)
            if mode == "footprint_target":
                target_m = float(nudge.get("target_m", 0.0))
                alpha = strength
                out[footprint] = (out[footprint] * (1.0 - alpha)
                                  + target_m * alpha)
            elif mode == "footprint_delta":
                changed = out[footprint] + delta_m * strength
                if nudge.get("floor_m") is not None:
                    changed = np.maximum(changed, float(nudge["floor_m"]))
                if nudge.get("ceiling_m") is not None:
                    changed = np.minimum(changed, float(nudge["ceiling_m"]))
                out[footprint] = changed
            elif mode == "footprint_smooth":
                smoothing_km = max(10.0, float(nudge.get(
                    "smoothing_km", radius_km * 0.35)))
                softened = grid.smooth_km(out, smoothing_km, isotropic=False)
                out[footprint] = (out[footprint] * (1.0 - strength)
                                  + softened[footprint] * strength)
            else:
                raise ValueError(f"Unsupported footprint mode: {mode}")
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode == "level":
            # All the land levelled to a low plain (world/flat_land), in its
            # place in the history: later edits build on the plain.
            out[...] = level_land(grid, out, level_height(nudge))
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode == "stroke":
            # A painted stroke: one record for one movement of the hand,
            # evaluated as the capsule its path sweeps (world/sculpt_stroke).
            apply_stroke(grid, out, nudge, gravity_ms2)
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode == "fold":
            # A stroke painted on a continent map: each world cell changes
            # by the stroke's mean over its fine cells (world/continent_sculpt).
            from .continent_sculpt import apply_fold
            apply_fold(grid, out, nudge, gravity_ms2)
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode == "built_island":
            # A built island's platform, as the filled polygon it compiles to
            # (world/built_islands). The terrain protection holds it at its
            # height from here on, so later edits cannot move it.
            raise_built_platform(grid, out, nudge)
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode == "island_move":
            # A landmass picked up and set down elsewhere on the sphere
            # (world/island_moves): its old site sinks to the sea floor round
            # it and its ground stands at the new one, before the climate.
            from .island_moves import apply as move_island
            holds = []
            if protected is not None:
                holds.append((protected, protected_values))
            kept = None
            if terrain_protection is not None:
                kept = terrain_protection.whole(out.shape)
                holds.append(kept)
            move_island(grid, out, nudge, holds=holds, landings=island_landings, family=family)
            if kept is not None:
                terrain_protection.carried(*kept)
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode == "archipelago":
            # A seeded family of islands along a stroke (world/archipelago):
            # one record, applied through the same outlined Island path, so
            # the history and undo see one edit.
            from .archipelago import apply as apply_archipelago
            apply_archipelago(grid, out, nudge, family=family)
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode in ("island", "cut_water") and is_outlined_island(nudge):
            # A crisp island, a ring or a drawn polygon: raised inside the
            # outline the author drew, with no apron beyond it
            # (world/crisp_coasts). A round one without a crisp edge is the
            # dome below.
            group = overwrite_group(nudge) if island_overwrites(nudge) else None
            raised = apply_outlined_island(grid, out, nudge, keep=island_groups.get(group))
            if group is not None:
                island_groups[group] = raised | island_groups.get(group, False)
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        if mode == "range":
            # A drawn crest: peaks where the author clicked, saddles between
            # them, one record rather than a string of overlapping brushes.
            mask, change = range_delta(grid, nudge)
            if range_raise is None:
                range_raise = np.zeros(out.shape, dtype=np.float64)
                range_cut = np.zeros(out.shape, dtype=np.float64)
            raised_before = range_raise[mask]
            cut_before = range_cut[mask]
            raised_after = np.maximum(raised_before, np.maximum(change, 0.0))
            cut_after = np.minimum(cut_before, np.minimum(change, 0.0))
            out[mask] += (raised_after - raised_before) + (cut_after - cut_before)
            range_raise[mask] = raised_after
            range_cut[mask] = cut_after
            if protected is not None:
                out[protected] = protected_values[protected]
            if terrain_protection is not None:
                terrain_protection.restore(out)
            continue

        # Target center vector
        clat = math.cos(math.radians(lat))
        tx = clat * math.cos(math.radians(lon))
        ty = clat * math.sin(math.radians(lon))
        tz = math.sin(math.radians(lat))
        target_v = np.array([tx, ty, tz])

        # An island drawn on a disc's own map is round on the disc
        # (world/crisp_coasts.py), not on its hidden globe.
        on_disc = mode == "island" and island_plane(nudge) is not None
        on_sheet = getattr(grid, "plane", False)
        if on_sheet or on_disc or aspect > 1.0 or irregularity > 0.0:
            # Offsets on the ground around the click let one click describe
            # an elongated ridge or river course with a repeatable bearing,
            # the same shape at a pole as at the equator.
            if on_sheet:
                from .sculpt_sheet import offsets
                east, north = offsets(grid, lat, lon)
            elif on_disc:
                east, north = disc_offsets_km(grid, lat, lon)
            else:
                east, north = ground_offsets_km(
                    grid, math.radians(lat), math.radians(lon))
            along = north * math.cos(bearing) + east * math.sin(bearing)
            across = -north * math.sin(bearing) + east * math.cos(bearing)
            shaped_along = along / aspect
            dist_km = np.sqrt(shaped_along ** 2 + across ** 2)
            if irregularity > 0.0:
                angle = np.arctan2(across, shaped_along)
                detail_seed = _brush_detail_seed(
                    lat, lon, nudge.get("detail_seed"))
                dist_km = dist_km / _irregular_boundary_factor(
                    angle, irregularity, detail_seed)
        else:
            dots = np.clip(np.einsum("ijk,k->ij", xyz, target_v), -1.0, 1.0)
            dist_km = np.arccos(dots) * r_km

        # Smooth Gaussian falloff
        mask = dist_km < (radius_km * 2.0)
        if on_sheet:
            mask &= grid.inside
        if mask.any():
            sigma = radius_km * 0.5
            falloff = np.exp(-0.5 * (dist_km[mask] / sigma) ** 2)
            if mode == "smooth":
                passes = max(1, min(12, int(round(radius_km / max(grid.dlat_km, 1.0)))))
                softened = grid.smooth(out, passes=passes, weight=0.45, isotropic=False)
                alpha = np.clip(falloff * strength, 0.0, 1.0)
                out[mask] = out[mask] * (1.0 - alpha) + softened[mask] * alpha
            elif mode == "flatten":
                target_m = float(nudge.get("target_m", np.median(out[mask])))
                alpha = np.clip(falloff * strength, 0.0, 1.0)
                out[mask] = out[mask] * (1.0 - alpha) + target_m * alpha
            elif mode == "coast":
                target_m = float(nudge.get("target_m", 0.0))
                alpha = np.clip(falloff * strength, 0.0, 1.0)
                out[mask] = out[mask] * (1.0 - alpha) + target_m * alpha
            elif mode == "basin":
                amount = abs(delta_m)
                out[mask] -= falloff * amount * strength
                # A subdued flexural shoulder keeps the result from reading as
                # a Gaussian crater while still allowing a deep basin to flood.
                rim = np.exp(-0.5 * ((dist_km[mask] / radius_km - 1.0) / 0.20) ** 2)
                out[mask] += rim * amount * strength * 0.22
            elif mode == "plateau":
                target_m = float(nudge.get(
                    "target_m",
                    np.percentile(out[mask], 62) + abs(delta_m) * 0.55))
                raised = np.maximum(out[mask], target_m)
                alpha = np.clip(falloff * strength, 0.0, 1.0)
                out[mask] = out[mask] * (1.0 - alpha) + raised * alpha
            elif mode == "island":
                # "Add island" is an outcome tool, not a relative uplift.
                # A +1,800 m delta applied to a -4,000 m abyss still leaves
                # water, which made a successful-looking pending operation do
                # nothing its name promised. Build a smooth shelf-to-summit
                # target instead and only raise terrain toward it.
                summit_m = max(50.0, abs(delta_m))
                shelf_m = -240.0
                target = shelf_m + (summit_m - shelf_m) * falloff
                if island_overwrites(nudge):
                    # Overwrite: the dome replaces the ground it stands on
                    # and lays its shelf down to the sea round it
                    # (world/crisp_coasts.overwrite_dome).
                    out[mask] = overwrite_dome(out[mask], target, dist_km[mask], radius_km)
                else:
                    out[mask] = np.maximum(out[mask], target)
            elif mode == "roughen":
                # The browser's live engine replays this brush too, so the
                # lattice comes from the portable noise both languages share.
                detail_seed = _brush_detail_seed(
                    lat, lon, nudge.get("detail_seed"))
                wavelength_km = max(radius_km * 0.22, grid.dlat_km * 2.5)
                frequency = np.clip(
                    2.0 * np.pi * r_km / wavelength_km, 8.0, 180.0)
                cells = grid.xyz[mask]
                texture = PortableNoise(detail_seed).fbm(
                    cells[:, 0], cells[:, 1], cells[:, 2], octaves=4,
                    freq=float(frequency), lacunarity=2.05, gain=0.52,
                    offset=float(detail_seed % 997))
                out[mask] += (texture * abs(delta_m) * falloff * strength)
            else:
                out[mask] += falloff * delta_m
        if protected is not None:
            out[protected] = protected_values[protected]
        if terrain_protection is not None:
            terrain_protection.restore(out)

    if terrain_protection is not None:
        # A kept area with a soft edge blends the ground around it into its
        # own, once every edit has been made.
        from .terrain_protection import soften_kept_edges
        soften_kept_edges(grid, out, nudges, terrain_protection.mask)
    return out


@allocation_scope()
def resimulate_with_overrides(world_id: str, seed: int, preset: str,
                              overrides_data: Dict[str, Any],
                              log_callback=None,
                              progress_callback=None,
                              cancel_callback=None,
                              merge_existing: bool = True,
                              output_dir: str | None = None,
                              register: bool = True,
                              commit_callback=None,
                              name_continuity: bool = False,
                              reuse_checkpoint: bool = True,
                              migrate_legacy_datum: bool = False,
                              local: bool = False,
                              build_kind: str = "whole_rebuild",
                              repair_attempts: Sequence[Mapping[str, Any]] = (),
                              preview_callback=None,
                              require_whole_ground: bool = False,
                              basin_repair: Mapping[str, Any] | None = None) -> Dict[str, Any]:
    """Re-run the world with the author's tongues installed, as the build had them.

    ``commit_callback`` is called once, at the last point where stopping
    leaves the world exactly as it was: after every simulation phase and
    before the first file is rewritten.  The Studio uses it to withdraw the
    cancel offer.

    ``name_continuity`` keeps the generated names of everything that is still
    the same place (see :mod:`world.name_continuity`). An ordinary
    re-simulation of an existing world asks for it; restores and drafts,
    which rebuild a world as it was, do not.

    ``reuse_checkpoint=False`` forces a version update to simulate fresh
    ground without discarding the old resumable state before the commit point.

    ``migrate_legacy_datum`` is reserved for version updates that keep a copy
    of the old world. It accepts only stored edits, translates qualified
    absolute heights in memory and always runs the full simulation.

    ``local`` lets the rebuild solve again only the part of the world the new
    edits reach, when :mod:`world.edit_influence` says that is a small part
    (:mod:`world.local_rebuild`). The Sculptor's Apply can ask for it.
    ``require_whole_ground`` is the explicit whole-world choice. It declines
    checkpoints made by stitching local solves into the saved ground.

    ``build_kind`` is what the world's manifest calls this build when its wall
    time is recorded (``world.build_history.WORLD_BUILD_KINDS``); a local
    rebuild that runs is recorded as one whatever the caller said.

    ``repair_attempts`` are health repairs this rebuild carries out that are
    not sculpt edits (a setting a health finding offered), for the health
    comparison to say what came of them beside the edits' own.

    ``preview_callback`` receives the provisional pictures of the world as
    the rebuild reaches each stage (:mod:`world.live_preview`), as a new
    world's build hands them out; none is drawn without it.
    """
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    from .progress import cancel_scope
    from .precommit_hold import PreCommitHold
    from . import publication
    from .low_memory import saved_worker_policy
    world_dir = output_dir or os.path.join(worlds_dir(), world_id)
    from .terrain_datum import generation_config
    # Capture before reading, so an edit between loading the inputs and
    # preparing their translated copy cannot become the accepted baseline.
    input_reads = {}
    if migrate_legacy_datum:
        from .terrain_datum_migration import _digest
        input_reads = {name: _digest(os.path.join(world_dir, name))
                       for name in ('world_config.json', 'overrides.json')}
    original_cfg = _resolved_config_for_world(world_dir, seed, preset)
    datum_migration = None
    if migrate_legacy_datum:
        if overrides_data or not merge_existing:
            raise ValueError('Datum migration accepts only the existing saved author edits')
        from .terrain_datum_migration import prepare
        datum_migration = prepare(original_cfg, get_world_overrides(world_dir), world_dir)
    if datum_migration is None:
        generation_config(original_cfg, saved_world=True)
    else:
        if any(datum_migration.input_digests[name] != digest
               for name, digest in input_reads.items()):
            raise ValueError('World changed while preparing datum migration; retry the update')
        reuse_checkpoint = False
    os.makedirs(world_dir, exist_ok=True)
    # Stopping before the commit point puts back what the run already wrote.
    hold = PreCommitHold(world_dir)
    committed = False
    publication_started = None

    def _commit() -> None:
        nonlocal committed
        # A late checkpoint miss falls back to a full simulation inside this
        # same publication. Its commit point has already been crossed.
        if committed:
            return
        if datum_migration is not None:
            datum_migration.verify_inputs(world_dir)
        if commit_callback is not None:
            commit_callback()
        # The caller may need to publish its recovery copy at this boundary.
        # If that fails, the input hold still puts the original back.
        publication.writing(world_dir)
        committed = True
        hold.close()

    try:
        publication_started = publication.begin(world_dir)
        from .markets import world_goods
        # The author's tongues and their own market goods are the world's
        # for the whole rebuild, as for its requests.
        from .publication_readers import scope as readers_scope
        with saved_worker_policy(world_dir), installed_tongues(specs_from_world_dir(world_dir)), \
                world_goods(world_dir), cancel_scope(cancel_callback), readers_scope():
            return _resimulate_with_overrides(
                world_id, seed, preset, overrides_data, log_callback=log_callback,
                progress_callback=progress_callback, cancel_callback=cancel_callback,
                merge_existing=merge_existing, output_dir=output_dir,
                register=register, commit_callback=_commit,
                name_continuity=name_continuity, precommit_hold=hold,
                reuse_checkpoint=reuse_checkpoint, datum_migration=datum_migration,
                local=local, build_kind=build_kind, repair_attempts=repair_attempts,
                preview_callback=preview_callback, require_whole_ground=require_whole_ground,
                basin_repair=basin_repair)
    except BaseException:
        if not committed:
            hold.restore()
        publication.abandon(world_dir, publication_started, committed=committed)
        raise
    finally:
        hold.close()
        # Its stage pictures, drawn beside it, end with it: none is written
        # after this, and none is cleared while one is still being drawn.
        from .live_preview import settle as _settle_pictures
        _settle_pictures(world_dir, cancel=True)
        if preview_callback is not None:
            # The rebuild's provisional pictures were for watching it; the
            # world keeps none of them, however the rebuild ended.
            from .live_preview import discard_pictures
            discard_pictures(world_dir)


def generate_world(cfg: PlanetConfig, atlas_enabled: bool = False,
                   atlas_region: Optional[str] = None, log_callback=None,
                   progress_callback=None, cancel_callback=None,
                   atlas_plan: Optional[Mapping[str, Any]] = None,
                   atlas_stop_callback=None, prepare_deferred_atlas: bool = False,
                   preview_callback=None) -> Dict[str, Any]:
    """Build a new world: the rebuild's pipeline with nothing to rebuild from.

    There used to be two pipelines, this file's and ``generate.py``'s, and
    whatever was added to one and not the other drifted: a rebuild dropped
    the author's river channels, a new imported world skipped the plate
    refit its first rebuild then applied, extensions and the realm roster's
    checks ran only when a world was new. Now a new world is simply
    the first rebuild of an empty folder -- no edits, no previous world to
    keep names or numbers from -- so a world and its first rebuild agree by
    construction, and a new world keeps the simulated world for its first
    story-only rebuild like any other.

    The caller installs the author's tongues and the cancel probe
    (``generate.build_world``).
    """
    from .world_reproduction import enabled, check_edits, rebuild
    if enabled(cfg.out_dir):
        check_edits(cfg.out_dir, cfg, get_world_overrides(cfg.out_dir))
        return rebuild(cfg, atlas_enabled=atlas_enabled, atlas_plan=atlas_plan,
                       atlas_stop_callback=atlas_stop_callback,
                       log_callback=log_callback, progress_callback=progress_callback,
                       cancel_callback=cancel_callback)
    from .terrain_datum import generation_config
    cfg = generation_config(cfg)
    t_start = time.time()
    out_dir = cfg.out_dir
    os.makedirs(out_dir, exist_ok=True)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    from .generation_policy import story_config
    from .live_preview import emitter as _preview_emitter
    # The roads drawn on the blank canvas or carried by an imported map are
    # the world's first edits: the Road tool's records, laid as drawn.
    from . import recipe_roads, recipe_rivers
    from .terrain_import import ground_as_supplied
    overrides_data, adopted_roads = recipe_roads.adopt(out_dir, get_world_overrides(out_dir))
    # So are its rivers: the River line tool's records (world/recipe_rivers.py).
    overrides_data, adopted_rivers = recipe_rivers.adopt(
        out_dir, overrides_data, ground_kept=ground_as_supplied(cfg))
    # And its Exact shape coasts: Sculpt's crisp islands (world/recipe_coasts.py).
    from . import recipe_coasts
    overrides_data, adopted_coasts = recipe_coasts.adopt(
        out_dir, overrides_data, radius_km=float(cfg.radius_km))

    def _write_author_edits() -> None:
        if adopted_roads or adopted_rivers or adopted_coasts:
            save_world_overrides(out_dir, overrides_data)
        if adopted_roads:
            recipe_roads.mark_adopted(out_dir)
        if adopted_rivers:
            recipe_rivers.mark_adopted(out_dir)
        if recipe_coasts.SOURCES in overrides_data:
            recipe_coasts.mark_adopted(out_dir, overrides_data[recipe_coasts.SOURCES])

    ctx = SimpleNamespace(
        generation=True, build_kind="new", world_build_kind="new",
        world_id=os.path.basename(os.path.realpath(out_dir)),
        seed=int(cfg.seed), preset=None, out_dir=out_dir, cfg=cfg, grid=grid,
        overrides_data=overrides_data, terrain_protection=None,
        previous_summary={}, previous_health={}, names_before=None,
        name_continuity=False, repair_attempts=[], register=False,
        t_start=t_start, cancel_callback=cancel_callback, commit_callback=None,
        precommit_hold=None, write_author_edits=_write_author_edits,
        atlas_request=_generation_atlas_request(
            atlas_enabled, atlas_region, atlas_plan, atlas_stop_callback,
            prepare_deferred_atlas),
        emit_preview=_preview_emitter(out_dir, preview_callback),
        local_paths={})
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = int(ctx.story_cfg.seed)
    skip = []
    if not ctx.atlas_request["draw"]:
        skip.append("plates")
    if not cfg.fantasy_enabled:
        skip.append("fantasy")
    # ctx.build_kind is the estimate's family from here on; the manifest's
    # name for this build stays in ctx.world_build_kind.
    ctx.build_kind = "generation"
    prog = _build_progress(ctx, FULL_PIPELINE, skip, progress_callback, cancel_callback)
    step, build_timings = build_reporters(prog, t_start, log_callback)
    ctx.prog, ctx.step, ctx.build_timings = prog, step, build_timings
    step(f"seed {cfg.seed} — grid {cfg.width}x{cfg.height} "
         f"({cfg.width * cfg.height / 1e6:.2f}M cells)")
    if ctx.story_seed != int(cfg.seed):
        step(f"  story seed {ctx.story_seed} for places of power, names and lore")
    if adopted_roads:
        step(recipe_roads.describe(adopted_roads))
    if adopted_rivers:
        step(recipe_rivers.describe(adopted_rivers))
    if adopted_coasts:
        step(recipe_coasts.describe(adopted_coasts))
    from . import publication
    publication.begin(out_dir)
    ctx.commit_callback = lambda: publication.writing(out_dir)
    from .live_preview import settle as _settle_pictures
    try:
        stats = _publish_world(ctx, _simulate_world(ctx))
    except BaseException:
        # The stage pictures are drawn beside the build: a build that stops
        # draws none of those not yet begun, and none after it has ended.
        _settle_pictures(out_dir, cancel=True)
        raise
    _settle_pictures(out_dir)
    return stats


def _source_kind(ctx: SimpleNamespace) -> str:
    """'authored' when the author's edits or drawn realms shape this build:
    such a build is not evidence about how long a procedural recipe takes."""
    authored = any(value for key, value in ctx.overrides_data.items()
                   if key != "schema_version")
    return "authored" if authored or (read_json(os.path.join(
        ctx.out_dir, "nation_brief.json"), {}) or {}).get("realms") else "procedural"


def _opens_on_map(ctx):
    from .publication_work import enabled
    return ctx.cfg.save_json and ctx.cfg.save_npz and enabled(ctx.out_dir)


def _build_progress(ctx, pipeline, skip, progress_callback, cancel_callback):
    # Plate drawing can account for two thirds of an eager build's bar.
    # Neither that work nor the library writers hold up the Studio now.
    if _opens_on_map(ctx):
        if "plates" not in skip:
            skip = (*skip, "plates")
        labels = {"maps": Text("Preparing data maps for first use"),
                  "handbooks": Text("Saving political boundaries")}
        pipeline = [(key, labels.get(key, label), weight) for key, label, weight in pipeline]
    return Progress(pipeline, progress_callback, skip=skip,
                    cancel_check=cancel_callback, prior=_build_prior(ctx, skip))


def _build_prior(ctx: SimpleNamespace, skip: Sequence[str]):
    """What this build's phases are expected to take (world/build_estimate.py),
    or None, which leaves the bar on its fixed weights."""
    from .build_estimate import prior
    from .low_memory import saved_profile
    try:
        expected = prior(ctx.build_kind, ctx.cfg, skip=skip, atlas_request=ctx.atlas_request,
                         memory_profile=saved_profile(ctx.out_dir),
                         source_kind=_source_kind(ctx), plates=_plates_planned(ctx))
    except Exception:  # noqa: BLE001 - an estimate never fails a build
        return None
    ctx.plate_seconds_each = getattr(expected, "plate_seconds", None)
    return expected


def _plates_planned(ctx: SimpleNamespace) -> Optional[Tuple[int, int]]:
    """How many plates a rebuilt world has and how many this rebuild is
    expected to draw again, before it starts: a local rebuild keeps each
    plate framed away from the area it solves (``_render_plates``). None for
    a new world or a rebuild that draws none."""
    if ctx.generation or not ctx.atlas_request.get("draw"):
        return None
    from .build_estimate import plates_to_draw
    influence = getattr(ctx, "planned_influence", None)
    return plates_to_draw(ctx.previous_summary,
                          None if influence is None else influence.masks["ground"])


def _generation_atlas_request(atlas_enabled, atlas_region, atlas_plan,
                              atlas_stop_callback, prepare_deferred_atlas
                              ) -> Dict[str, Any]:
    """What a new world's build was asked to do about the atlas plates."""
    plan = dict(atlas_plan or {})
    draw = bool(atlas_enabled or atlas_region)
    return {
        "draw": draw,
        "later": bool(prepare_deferred_atlas and not draw),
        "quality": str(plan.get("quality") or "publication"),
        "selection": {
            "include_world": bool(plan.get("include_world", True)),
            "include_continents": bool(plan.get("include_continents", True)),
            "include_regions": bool(plan.get("include_regions", True)),
            **({"world_format": plan["world_format"]} if "world_format" in plan else {}),
            **({"projection": plan["projection"]} if "projection" in plan else {}),
            # Recorded only when chosen, so a world that never asks keeps
            # exactly the plan (and summary) it always had.
            **_region_plates_choice(plan),
            **region_framing_choice(plan),
        },
        # The selection filters only the ordinary atlas; a window given on
        # the command line is drawn as asked.
        "filter": bool((atlas_enabled or prepare_deferred_atlas) and not atlas_region),
        "label_output": (normalise_label_output(plan.get("label_output"))
                         if "label_output" in plan else None),
        "region": atlas_region or None,
        "world_sheet": bool(atlas_enabled or not atlas_region),
        "stop": atlas_stop_callback,
        "previous_audits": {},
    }


def _region_plates_choice(options: Mapping[str, Any]) -> Dict[str, Any]:
    """Carry post-generation subject choices into generation and rebuilds."""
    from .atlas_subjects import regional_choice
    return {key: value for key, value in regional_choice(options).items()
            if key in {"region_plates", "region_bounds", "region_title"}}


def _rebuild_atlas_request(out_dir: str, previous_summary: Mapping[str, Any]
                           ) -> Dict[str, Any]:
    """A rebuild redraws the plates a world already has, as they were chosen."""
    # Atlas plates are the slowest render; only refresh them for worlds that
    # already carry them (studio generations do, plain CLI runs may not).
    has_plates = os.path.isdir(os.path.join(out_dir, "plates")) or \
        os.path.exists(os.path.join(out_dir, "16_atlas_world.png"))
    previous_atlas = dict(previous_summary.get("atlas_render") or {})
    selection = dict(previous_atlas.get("selection") or {})
    from .deferred_atlas import _authored_completed_plates
    authored_subjects = [plate for plate in _authored_completed_plates(
        [*(previous_summary.get("atlas_plates") or []), *(previous_atlas.get("deferred") or [])])
        if plate.get("custom_bounds") or plate.get("realm_subject")]
    return {
        "draw": has_plates,
        "later": bool(previous_atlas.get("available_later")) and not has_plates,
        "quality": str(previous_atlas.get("quality") or "publication"),
        "authored_subjects": authored_subjects,
        "selection": {
            "include_world": bool(selection.get("include_world", True)),
            "include_continents": bool(selection.get("include_continents", True)),
            "include_regions": bool(selection.get("include_regions", True)),
            **({"world_format": selection["world_format"]} if "world_format" in selection else {}),
            **({"projection": selection["projection"]} if "projection" in selection else {}),
            **_region_plates_choice(selection),
            **region_framing_choice(selection),
        },
        "filter": True,
        "label_output": (
            normalise_label_output(selection.get("label_output"), default="") or None
            if "label_output" in selection else None),
        "region": None,
        "world_sheet": True,
        "stop": None,
        "previous_audits": {
            str(row.get("path") or ""): row.get("label_audit")
            for row in (previous_summary.get("atlas_plates") or [])
            if isinstance(row, Mapping) and isinstance(row.get("label_audit"), Mapping)},
    }


def _rebuild_checkpoints(ctx, *, reuse_checkpoint, require_whole_ground, datum_migration):
    """Find the deepest usable starting point before planning the rebuild."""
    # A rebuild whose simulation reads exactly what the last one's did -- a
    # story pin, a rename, a lore edit -- starts at the names.
    from . import stage_checkpoint
    resumed, reason = (stage_checkpoint.resume(ctx) if reuse_checkpoint
                       else (None, 'this version update requires fresh simulation'))
    # A rebuild that changes only the peoples -- the Peoples setting, a drawn
    # realm, a cleared or removed one -- starts at the civilisation phase.
    terrain, terrain_reason = ((None, "") if resumed is not None or not reuse_checkpoint
                               else stage_checkpoint.resume_terrain(ctx))
    # A rebuild whose only change is the planet's rainfall or temperature
    # keeps the terrain and solves the climate on it again
    # (world/climate_rebuild.py).
    climate_ground = None
    if (resumed is None and terrain is None and reuse_checkpoint and datum_migration is None
            and not str(ctx.cfg.terrain_heightmap_path or "").strip()):
        climate_ground, _climate_reason = stage_checkpoint.resume_climate_ground(ctx)
    if require_whole_ground:
        for saved in (resumed, terrain, climate_ground):
            if saved is not None and (saved.published or {}).get("local_rebuild"):
                return None, "the saved ground was rebuilt locally", None, "", None
    return resumed, reason, terrain, terrain_reason, climate_ground


def _resimulate_with_overrides(world_id: str, seed: int, preset: str,
                               overrides_data: Dict[str, Any],
                               log_callback=None,
                               progress_callback=None,
                               cancel_callback=None,
                               merge_existing: bool = True,
                               output_dir: str | None = None,
                               register: bool = True,
                               commit_callback=None,
                               name_continuity: bool = False,
                               precommit_hold=None,
                               reuse_checkpoint: bool = True,
                               datum_migration=None,
                               local: bool = False,
                               build_kind: str = "whole_rebuild",
                               repair_attempts: Sequence[Mapping[str, Any]] = (),
                               preview_callback=None,
                               require_whole_ground: bool = False,
                               basin_repair: Mapping[str, Any] | None = None) -> Dict[str, Any]:
    """
    Re-simulate the entire world cascade after applying author sculpt edits and custom POIs.
    """
    t_start = time.time()
    out_dir = output_dir or os.path.join(worlds_dir(), world_id)
    migration: Dict[str, Any] = {}
    cfg = _resolved_config_for_world(out_dir, seed, preset, migration)
    from .terrain_datum import generation_config
    cfg = (datum_migration.config if datum_migration is not None
           else generation_config(cfg, saved_world=True))
    from .world_reproduction import enabled, check_edits, rebuild
    if enabled(out_dir):
        edits = _resolve_override_submission(out_dir, overrides_data, merge_existing=merge_existing)
        check_edits(out_dir, cfg, edits)
        return rebuild(cfg, log_callback=log_callback, progress_callback=progress_callback,
                       cancel_callback=cancel_callback, commit_callback=commit_callback, begin=False)
    os.makedirs(out_dir, exist_ok=True)
    # Density drawings are display caches, not revision state. Retire them at
    # the start of a full rebuild so no request can reuse a pre-simulation PNG
    # after the numerical archive and render configuration begin changing.
    from .upsample import invalidate_scaled_cache
    invalidate_scaled_cache(out_dir)
    previous_summary = read_json(
        os.path.join(out_dir, "world_summary.json"), {}) or {}
    from .candidate_build import read as read_shape
    shape_data = read_shape(out_dir, required=bool(previous_summary.get("candidate_shape")))
    if cfg.world_shape == "disc":
        from .workshop_shape import read as read_workshop
        shape_data = read_workshop(out_dir, required=bool(previous_summary.get("workshop_shape"))) or None
    if name_continuity:
        from .project_name import preserve_manifest_name
        preserve_manifest_name(out_dir, hold=precommit_hold)
    from . import name_continuity as _continuity
    names_before = _continuity.previous(out_dir) if name_continuity else None
    previous_health = read_json(
        os.path.join(out_dir, "simulation_health.json"), {}) or {}
    submitted_edits = (
        overrides_data.get("elevation_nudges", [])
        if isinstance(overrides_data, Mapping) else [])
    repair_attempts = [
        edit["guided_repair"]
        for edit in submitted_edits
        if isinstance(edit, Mapping)
        and isinstance(edit.get("guided_repair"), Mapping)
    ] + [dict(attempt) for attempt in repair_attempts or () if isinstance(attempt, Mapping)]

    # Sculpt edits normally accumulate.
    #
    # The browser only ever holds the batch you have drawn since the page
    # loaded, and this used to save exactly that batch over overrides.json --
    # so raising a peak, applying, reloading, and raising a second peak lost
    # the first one. The edits are advertised as author decisions that survive
    # regeneration, so they have to be merged with what is already on disk
    # rather than replacing it. (`get_world_overrides` was written for this and
    # had never been called.)
    # Feature-aware editing can also submit the complete desired operation
    # list after disabling or removing an earlier edit.  That path must not
    # append the same records again; the Studio endpoint revision-checks it
    # before the worker starts and opts into replacement explicitly.
    # What the saved world was built with: a local rebuild reads its ground
    # back for these and solves again only what the new edits reach.
    stored_overrides = get_world_overrides(out_dir)
    overrides_data = (_merge_overrides(stored_overrides, overrides_data) if merge_existing
                      else normalise_overrides(overrides_data))
    if datum_migration is not None:
        overrides_data = datum_migration.overrides
        reuse_checkpoint = False
    # A world made before roads from a drawing or an imported map were real
    # roads gets them now, once: they join its edits as the Road tool's records.
    from . import recipe_roads, recipe_rivers
    from .terrain_import import ground_as_supplied
    overrides_data, adopted_roads = recipe_roads.adopt(out_dir, overrides_data)
    overrides_data, adopted_rivers = recipe_rivers.adopt(
        out_dir, overrides_data, ground_kept=ground_as_supplied(cfg))
    from . import recipe_coasts
    overrides_data, adopted_coasts = recipe_coasts.adopt(
        out_dir, overrides_data, radius_km=float(cfg.radius_km))
    # Read before this rebuild restamps the world: which build made the
    # ground the edits were drawn on (world/build_stamp.py).
    from .build_stamp import log_line as _generator_line, world_generator_notice
    generator_line = _generator_line(world_generator_notice(out_dir))
    # A moved island takes its places with it (world/island_moves): the
    # names, towns, story pins and built islands the last build saved on it
    # are carried to where it now stands, before anything reads them.
    from .island_moves import follow as _follow_moved_islands
    moved_islands = _follow_moved_islands(out_dir, overrides_data, names_before)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    # A drawn region that says "keep this coastline" preserves the saved
    # ground under it exactly as a Preserve brush does, so it joins the same
    # protection the author's own edits build.
    from .region_briefs import terrain_operations as _region_terrain
    terrain_protection = TerrainProtection.from_world(
        grid, out_dir, list(overrides_data.get("elevation_nudges", []))
        + [op for op in _region_terrain(overrides_data.get("region_briefs", []))
           if op.get("mode") == "protect"])
    if datum_migration is not None and terrain_protection is not None:
        terrain_protection.values -= datum_migration.record['source_world_sea_level_m']
        if not np.isfinite(terrain_protection.values).all():
            raise ValueError('Legacy datum migration produced non-finite preserved heights')

    # The edit list and the preserved-terrain snapshot are part of the world
    # this rebuild replaces, so they are written at the commit point below,
    # not here. Saved up front, a cancelled or failed rebuild left the new
    # batch recorded while the Sculptor still held it as pending -- and the
    # next "append" applied every stroke twice.
    def _write_author_edits() -> None:
        if terrain_protection is not None:
            terrain_protection.save(out_dir, grid)
        else:
            snapshot = os.path.join(out_dir, "terrain_preservation.npz")
            if os.path.isfile(snapshot):
                os.unlink(snapshot)
        save_world_overrides(out_dir, overrides_data)
        from .island_moves import write_applied as _write_moved_islands
        _write_moved_islands(out_dir, moved_islands)
        if datum_migration is not None:
            atomic_write_json(os.path.join(out_dir, 'terrain_datum_migration.json'),
                              datum_migration.record)
        if adopted_roads:
            recipe_roads.mark_adopted(out_dir)
        if adopted_rivers:
            recipe_rivers.mark_adopted(out_dir)
        if recipe_coasts.SOURCES in overrides_data:
            recipe_coasts.mark_adopted(out_dir, overrides_data[recipe_coasts.SOURCES])

    from .live_preview import emitter as _preview_emitter
    ctx = SimpleNamespace(
        generation=False, atlas_request=_rebuild_atlas_request(out_dir, previous_summary),
        # The same provisional pictures a new world shows, without the
        # packed fields its build workbench works on.
        emit_preview=_preview_emitter(out_dir, preview_callback, fields=False,
                                      prefix="rebuild"),
        local_paths=None,
        world_id=world_id, seed=seed, preset=preset, out_dir=out_dir, cfg=cfg,
        grid=grid, overrides_data=overrides_data,
        terrain_protection=terrain_protection,
        previous_summary=previous_summary, previous_health=previous_health,
        names_before=names_before, name_continuity=name_continuity,
        repair_attempts=repair_attempts, register=register, t_start=t_start,
        cancel_callback=cancel_callback, commit_callback=commit_callback,
        precommit_hold=precommit_hold, write_author_edits=_write_author_edits,
        build_kind=build_kind, world_build_kind=build_kind, basin_repair=basin_repair)
    from .coast_lasso import changed_loops
    ctx.coast_lasso_scope = (None if datum_migration is not None else
                            changed_loops(grid, stored_overrides, overrides_data))
    from .generation_policy import story_config
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = int(ctx.story_cfg.seed)

    from . import stage_checkpoint
    resumed, reason, terrain, terrain_reason, climate_ground = _rebuild_checkpoints(
        ctx, reuse_checkpoint=reuse_checkpoint, require_whole_ground=require_whole_ground,
        datum_migration=datum_migration)
    # A terrain, river or built-ground edit that reaches a small part of the
    # world solves that part again (world/edit_influence.py).
    influence, influence_note = None, ""
    # Windowed solves start at the saved surface without the native Shape
    # mask. Resume from a qualified stage instead so cuts stay protected.
    if (local and shape_data is None and cfg.real_earth != "observed" and resumed is None
            and terrain is None and climate_ground is None and reuse_checkpoint and datum_migration is None):
        from .edit_influence import analyse
        from .manifest import shared_reads
        try:
            with shared_reads(("world_summary.json",), frozen=True):
                influence = analyse(out_dir, stored_overrides, overrides_data)
        except Exception as exc:  # noqa: BLE001 - an estimate never fails a rebuild
            influence_note = f"the edit's reach could not be measured ({type(exc).__name__}: {exc})"
        else:
            if not influence.local:
                influence_note = "; ".join(row["reason"] for row in influence.report["blockers"])
                influence = None
    from . import stage_points
    ctx.resume_stage, ctx.resume_point = None, None
    if (reuse_checkpoint and resumed is None and climate_ground is None and datum_migration is None
            and influence is None and not (terrain and terrain.published.get("local_rebuild"))):
        ctx.resume_stage, ctx.resume_point = stage_points.resume(ctx, terrain=terrain)
    skip = (stage_points.SKIP[ctx.resume_stage] if ctx.resume_stage else
            stage_checkpoint.SKIPPED_PHASES if resumed is not None
            else stage_checkpoint.TERRAIN_SKIPPED_PHASES if terrain is not None
            else stage_checkpoint.CLIMATE_SKIPPED_PHASES if climate_ground is not None
            else LOCAL_SKIPPED_PHASES if influence is not None else ())
    skip = rebuild_skips(skip, ctx.atlas_request, cfg)
    # What this rebuild is, for its estimate and for the timing it records.
    ctx.build_kind = ("names_rebuild" if resumed is not None
                      else "peoples_rebuild" if terrain is not None
                      else "climate_rebuild" if climate_ground is not None
                      else "local_rebuild" if influence is not None else "rebuild")
    # The area a local rebuild is expected to solve, for the plates it is
    # expected to draw again (``_plates_planned``).
    ctx.planned_influence = influence

    prog = _build_progress(ctx, RESIM_PIPELINE, skip, progress_callback, cancel_callback)

    step, build_timings = build_reporters(prog, t_start, log_callback)
    ctx.prog, ctx.step, ctx.build_timings = prog, step, build_timings

    step(f"Re-simulating {world_id} with author edits & story seeds...")

    note = describe_config_migration(migration)
    if note:
        step(note)
    if adopted_roads:
        step(recipe_roads.describe(adopted_roads))
    if adopted_rivers:
        step(recipe_rivers.describe(adopted_rivers))
    if adopted_coasts:
        step(recipe_coasts.describe(adopted_coasts))
    if (generator_line and resumed is None and terrain is None and climate_ground is None
            and influence is None):
        step(generator_line)

    # Scope and restart stage are independent. A new coast needs a global
    # climate solve even when we can reuse the plates beneath the sculpt.
    if influence_note:
        step(f"  simulating the whole world: {influence_note}")
    if ctx.resume_stage:
        stage = ctx.resume_stage
        step(f"  rebuild resumes after {stage_points.STAGE_NAMES[stage]}")
        try:
            if stage in ("civ", "fant"):
                sim = _simulate_peoples(ctx, terrain)
            else:
                ground = _resume_ground(ctx, stage, ctx.resume_point)
                ctx.resume_point = None
                sim = _simulate_peoples(ctx, _hold_terrain(ctx, ground))
            return _publish_world(ctx, sim)
        except stage_checkpoint.CheckpointMiss as exc:
            stage_points.abandon(ctx)
            ctx.resume_stage = ctx.resume_point = None
            ctx.build_kind = "rebuild"
            step(f"  the {stage_points.STAGE_NAMES[stage]} checkpoint did not hold {exc}; simulating the whole world")
    elif resumed is not None:
        step("  nothing the simulation reads has changed since the last rebuild, "
             "so this one starts at the names")
        try:
            return _publish_world(ctx, resumed)
        except stage_checkpoint.CheckpointMiss as exc:
            stage_checkpoint.discard(out_dir)
            step(f"  the saved simulation did not hold {exc}; simulating the whole world")
            ctx.build_kind = "rebuild"
    elif terrain is not None:
        step("  only the peoples changed since the last rebuild, so this one starts at "
             f"the peoples ({reason}); the ground is the one it stood on")
        try:
            return _publish_world(ctx, _simulate_peoples(ctx, terrain))
        except (stage_checkpoint.CheckpointMiss, AttributeError) as exc:
            if not _ground_fell_short(exc, terrain):
                raise
            stage_checkpoint.discard(out_dir)
            step(f"  the saved ground did not hold {exc}; simulating the whole world")
            ctx.build_kind = "rebuild"
    elif climate_ground is not None:
        from . import climate_rebuild
        step("  only the planet's rainfall or temperature, or a disc's warm ring, changed "
             "since the last rebuild, so this one keeps the terrain and starts at the climate")
        saved_climate_ground = climate_ground
        try:
            ground = climate_rebuild.rebuild_ground(ctx, climate_ground)
            climate_ground = None
            stats = _publish_world(ctx, _simulate_peoples(ctx, _hold_terrain(ctx, ground)))
        except (climate_rebuild.ClimateRebuildUnavailable, stage_checkpoint.CheckpointMiss,
                AttributeError) as exc:
            if not _ground_fell_short(exc, saved_climate_ground):
                raise
            stage_checkpoint.discard(out_dir)
            step(f"  the terrain could not be kept ({exc}); simulating the whole world")
            ctx.build_kind = "rebuild"
        else:
            stats["rebuilt"] = "climate"
            return stats
    elif influence is not None:
        from . import local_rebuild
        report = influence.report
        # The review's estimate: a river the edit turns widens the area once
        # the water is routed (world/local_rebuild.rebuild_ground).
        estimated_share = report.get("share_of_world")
        # Worded as the review words it (world/edit_plan.local_share_text),
        # so a small edit reads "less than 1%" in both, never "0.0%".
        from .edit_plan import local_share_text
        reach = report.get("share_of_world", report["share_of_land"])
        step(f"  the edit reaches {local_share_text(reach)} of the world, so this "
             "rebuild solves that area again and keeps the rest of the world as it was")
        saved = None
        # The dunes' drift table is worked out beside the ground's stages,
        # as a whole rebuild works it out beside its climate (_simulate_world).
        from .generation_performance import current_limit
        # The products of the ground, the saved world's checks and its
        # library are worked out in processes of their own, warm by the time
        # the ground is solved.
        if _opens_on_map(ctx):
            from . import publication_readers
            from .generation_preflight import memory_estimate
            ctx.readers = publication_readers.start(
                int(cfg.width) * int(cfg.height), memory_estimate(cfg, workers=1)["estimate_bytes"])
        if current_limit() > 1 and getattr(ctx, "readers", None) is None:
            from .dune_fields import work_out_ahead
            work_out_ahead()
        elif hasattr(getattr(ctx, "emit_preview", None), "readers"):
            ctx.emit_preview.readers = ctx.readers
        try:
            # The ground read back and worn again is the bar's first phase:
            # on a Full world it is half a minute the bar used to sit at 0%.
            prog.enter("sculpt", Text("reading the saved ground back"))
            saved = local_rebuild.saved_ground(ctx, stored_overrides)
            ground = local_rebuild.rebuild_ground(ctx, saved, influence)
        except (local_rebuild.LocalUnavailable, stage_checkpoint.CheckpointMiss,
                AttributeError) as exc:
            if not _ground_fell_short(exc, saved):
                raise
            step(f"  a local rebuild was not possible ({exc}); simulating the whole world")
            ctx.build_kind = "rebuild"
        else:
            # The towns, roads and realms outside the area stay where they
            # stand (world/local_peoples.py).
            from . import local_peoples
            ctx.held_peoples, why_not = local_peoples.hold(out_dir, influence, (grid.h, grid.w))
            if why_not:
                step(f"  towns, roads and realms are placed again over the whole world: {why_not}")
            # The area the edit reached, final once the ground is solved:
            # plates framed away from it are kept (``_render_plates``).
            ctx.local_influence = influence
            try:
                stats = _publish_world(ctx, _simulate_peoples(ctx, _hold_terrain(ctx, ground)))
            except AttributeError as exc:
                if not _ground_fell_short(exc, saved):
                    raise
                stage_checkpoint.discard(out_dir)
                step(f"  the saved ground did not hold {exc}; simulating the whole world")
                ctx.build_kind = "rebuild"
                ctx.held_peoples = ctx.local_influence = None
                return _publish_world(ctx, _simulate_world(ctx))
            # Told to the Studio, not saved: the summary's ``local_rebuild``
            # gathers every local solve since the last full rebuild. The
            # finish message gives the area as solved beside the review's.
            stats["rebuilt"] = "local"
            stats["rebuilt_area"] = {
                "share_of_world": influence.report.get("share_of_world"),
                "estimated_share_of_world": estimated_share}
            return stats
    elif reason and not influence_note:
        step(f"  simulating the whole world: {reason}"
             + (f"; the saved ground: {terrain_reason}"
                if terrain_reason and terrain_reason != "there is no saved ground" else ""))
    return _publish_world(ctx, _simulate_world(ctx))


#: Pipeline phases a local rebuild (world/local_rebuild.py) does not run.
LOCAL_SKIPPED_PHASES = ("tectonics", "glaciation", "climate_final")
#: The most moisture steps the first climate takes (epoch 250). It feeds the
#: ice, the erosion's water and the final solve's warm start only; the
#: finished ground is always solved again to the tier's own standard.
FIRST_CLIMATE_MOISTURE_STEPS = 72


def rebuild_skips(skip: Sequence[str], atlas_request: Mapping[str, Any],
                  cfg: PlanetConfig) -> Tuple[str, ...]:
    """The rebuild phases left out of the bar: those a resumed or local
    rebuild does not run, and, as for a new world, the plates when the world
    has none and the impossible layer when it is off.

    Most worlds have no plates, and the plates' two-thirds of the bar used to
    stay in it: the bar sat under 35% for nine-tenths of a whole rebuild and
    jumped to 97% at the end, and the time left, read off the bar, was about
    three times the real figure.
    """
    return tuple(skip) + tuple(
        key for key, wanted in (("plates", atlas_request.get("draw")),
                                ("fantasy", cfg.fantasy_enabled))
        if not wanted and key not in skip)


def _kept_ground(elev: np.ndarray, coverage, terrain_protection):
    """A protection over the imported cells, holding them as they stand now.

    ``coverage`` is where the author's sheet lies (None: the whole world);
    cells an author's own kept area already holds keep that area's values,
    which ``elev`` carries after the sculpt pass restored them.
    """
    mask = (np.ones(elev.shape, dtype=bool) if coverage is None
            else np.asarray(coverage, dtype=bool).copy())
    if terrain_protection is not None:
        mask |= terrain_protection.mask
    return TerrainProtection(mask, np.asarray(elev[mask], dtype=np.float64).copy())


def placed_climates(grid: Grid, cfg: PlanetConfig, region_briefs, *, seam_shift: int,
                    from_card: bool) -> SimpleNamespace:
    """The climates the author placed, ready for :func:`steer_climate`.

    In the World Brief ("a large desert in the centre of the continent") and
    in the words of a described region ("desert" written inside a drawn
    circle). Where each brief zone sits is resolved on the structure its card
    was drawn from and turned into this world's frame, so a card and its build
    lay the zone in one place (world/climate_zones.py); imported and
    deep-time land was never a card (``from_card`` False), and its zones are
    resolved on its own land.
    """
    from .climate_zones import load_zones
    from .region_briefs import climate_masks
    masks, mask_climates = climate_masks(grid, region_briefs)
    zones = load_zones(cfg.out_dir)
    anchors = None
    if zones and from_card:
        from .climate_zones import reference_anchors, rotate_anchors
        anchors = rotate_anchors(reference_anchors(cfg, zones, seed=cfg.seed),
                                 seam_shift * 360.0 / grid.w)
    return SimpleNamespace(zones=zones, masks=masks, mask_climates=mask_climates,
                           anchors=anchors)


def steer_climate(clim, grid: Grid, cfg: PlanetConfig, land: np.ndarray, height: np.ndarray,
                  placed: SimpleNamespace, region_briefs, step):
    """Lay the author's placed climates and described sand on a solved climate.

    Returns the two reports, ``(climate_zones, sand_air)``.
    """
    from .climate_zones import apply_zones
    from .desert_ground import apply_air_temperature
    zone_report = apply_zones(
        clim, grid, land, placed.zones, cfg=cfg, masks=placed.masks,
        mask_climates=placed.mask_climates, seed=cfg.seed,
        anchors=placed.anchors, elevation=height)
    if zone_report:
        step(f"  climate placed by the author on "
             f"{zone_report['steered_land_share']:.0%} of land")
    # The ground a described region is made of ("white gypsum sand", "black
    # volcanic sand") moves the air over it a little, as White Sands does.
    sand_report = apply_air_temperature(clim, grid, cfg, land, region_briefs)
    if sand_report and sand_report["applied"]:
        low, high = sand_report["summer_air_shift_c"]
        step(f"  described sand on {sand_report['cells']} cells: summer air "
             f"{signed_figure(low, 1)} to {signed_figure(high, 1)} °C")
    return zone_report, sand_report


def _resume_ground(ctx, stage, point):
    """Always take operations from the edit being applied, including undo."""
    from .stage_checkpoint import reuse_frame
    ground = point.ground if stage == "surface" else point
    reuse_frame(ctx, ground)
    if ground.terrain_import is not None:
        ctx.import_coverage = ground.terrain_import.coverage
    if stage == "tec":
        return _sculpt_ground(ctx, point)
    if stage in ("clim", "glacial"):
        return _simulate_water(ctx, point)
    ground.feature_removals = ctx.overrides_data.get("feature_removals", [])
    if getattr(ground, "candidate_lines", None):
        ground.feature_removals = [*ground.candidate_lines, *ground.feature_removals]
    if stage == "hyd":
        if ctx.cfg.real_earth == "observed":
            ctx.observations = ground.hyd.observations
        return _finish_ground(ctx, ground)
    return _finish_resources(ctx, point)


def _simulate_world(ctx: SimpleNamespace) -> SimpleNamespace:
    """Tectonics through settlements, natural regions and aquifers.

    Nothing here reads a story pin, a name or the written world: a pin is
    added to the magical regions only after settlements are decided (see
    :mod:`world.edit_plan`), and naming, lore and every file come after it in
    :func:`_publish_world`.
    """
    return _simulate_peoples(ctx, _hold_terrain(ctx, _simulate_terrain(ctx)))


def _kept_stamp(ctx: SimpleNamespace) -> Optional[Dict[str, Any]]:
    """The build stamp a local rebuild leaves on a world an older generator made.

    A local rebuild keeps the ground, and away from the edit the towns, roads
    and realms, as the build that made them left them, so it does not stamp
    the world as this generator's own: Update to this version
    (world/version_update.py) still offers to bring the rest up to date.
    None (stamp it as this build) for every other rebuild.
    """
    if getattr(ctx, "local_influence", None) is None:
        return None
    from .build_stamp import GENERATOR_EPOCH, STAMP_FIELD, read_stamp
    saved = read_json(os.path.join(ctx.out_dir, "world_config.json"), {}) or {}
    stamp = read_stamp(saved)
    if stamp is None or stamp["generator_epoch"] >= GENERATOR_EPOCH:
        return None
    return dict(saved[STAMP_FIELD])


def _ground_fell_short(exc: BaseException, ground: Any) -> bool:
    """Whether a rebuild on saved ground should start again from tectonics.

    Every refusal of the saved ground does (a part the checkpoint left out, a
    local or climate rebuild that cannot carry the edit). A missing attribute
    does only on ground another build saved, whose stage objects this build's
    code may read differently (world/stage_checkpoint.py ``other_build``);
    anywhere else it is a fault and is raised.
    """
    if isinstance(exc, AttributeError):
        return bool(getattr(ground, "other_build", False))
    return True


def _hold_terrain(ctx: SimpleNamespace, terrain: SimpleNamespace) -> SimpleNamespace:
    """Keep the ground as the peoples find it, for a rebuild that changes only them.

    From here on the ground is read at the archive's precision, whether it
    was simulated now or read back (:func:`world.stage_checkpoint.capture_terrain`).
    """
    from . import stage_checkpoint
    try:
        terrain.kept = stage_checkpoint.capture_terrain(ctx, terrain)
    except Exception as exc:  # noqa: BLE001 - a cache must never cost a rebuild
        terrain.kept = None
        ctx.step(f"  the ground was not kept for the next rebuild: {type(exc).__name__}: {exc}")
    return terrain


def course_memo(ctx: SimpleNamespace):
    """The river courses the world's last build drew, for this build's
    routings to take back where their ground did not change
    (world/river_course.CourseMemo); kept beside the checkpoints once the
    world is written (_publish_world), never in them."""
    memo = getattr(ctx, "course_memo", None)
    if memo is None:
        from .river_course import COURSE_MEMO, CourseMemo
        from .stage_checkpoint import cache_dir
        memo = ctx.course_memo = CourseMemo(
            CourseMemo.read(os.path.join(cache_dir(ctx.out_dir), COURSE_MEMO)))
    return memo


def name_drafts(ctx: SimpleNamespace):
    """The drafts the world's last build's name forge drew, for this one's
    to take back (world/names.DraftMemo): drawn with the same code and
    installed tongues, or none at all. Kept beside the checkpoints once the
    world is written (_publish_world)."""
    import hashlib
    from .names import DRAFT_MEMO, DRAFT_MEMO_SCHEMA, DraftMemo, family_specs
    from .stage_checkpoint import _code_fingerprint, cache_dir
    identity = hashlib.sha256(json.dumps(
        [DRAFT_MEMO_SCHEMA, _code_fingerprint(), family_specs()],
        sort_keys=True, default=str).encode("utf-8")).hexdigest()
    ctx.draft_memo = DraftMemo.read(os.path.join(cache_dir(ctx.out_dir), DRAFT_MEMO), identity)
    return ctx.draft_memo


def prepare_terrain(ctx: SimpleNamespace) -> SimpleNamespace:
    """Run through coastal erosion in the build's frame, before river grading."""
    from .region_briefs import terrain_operations as _region_terrain
    cfg, grid, out_dir, seed = ctx.cfg, ctx.grid, ctx.out_dir, ctx.seed
    step, prog = ctx.step, ctx.prog
    overrides_data = ctx.overrides_data
    terrain_protection = ctx.terrain_protection
    previous_summary = ctx.previous_summary

    rng = np.random.default_rng(seed)
    generation = bool(getattr(ctx, "generation", False))

    # 1. Tectonics Base
    step("tectonics: plates, cratons, boundaries, orogeny", phase="tectonics")
    plate_guide = None
    if cfg.terrain_heightmap_path:
        from .terrain_import import _resolve_source
        from .tectonic_guide import load_sidecar as load_plates
        plate_source = _resolve_source(cfg)
        plate_guide = load_plates(plate_source, grid.w, grid.h)
        recipe = read_json(os.path.join(os.path.dirname(plate_source), "terrain_import_recipe.json"), {}) or {}
        if "tectonic" in ((recipe.get("guides") or {}).get("layers") or {}) and plate_guide is None:
            raise ValueError("The confirmed tectonic guide archive is missing; restore it before rebuilding.")
    # The plates the author turned with the Plate motion tool: their records
    # sit among the sculpt edits, but the tectonics read them.
    from .plate_motion import from_edits as plate_motions
    # Where the author marked mountains: an import's picture beside its
    # foundation and the Sculptor's painted layer (world/mountain_guide.py).
    # A described region's mountains and hills are marks of it too
    # (world/region_briefs.py).
    from .mountain_guide import build_guide, is_guide, published_shift
    described_mountains = [op for op in _region_terrain(overrides_data.get("region_briefs", []))
                           if is_guide(op)]
    mountain_guide = build_guide(
        grid, list(overrides_data.get("elevation_nudges", [])) + described_mountains,
        source=plate_source if cfg.terrain_heightmap_path else None,
        seam_shift=published_shift(grid, cfg, previous_summary.get("frame")))
    tec = Tectonics(grid, cfg, rng, plate_guide=plate_guide,
                    plate_motions=plate_motions(overrides_data.get("elevation_nudges", [])),
                    mountain_guide=mountain_guide)
    if generation and tec.intent is not None:
        from .tectonic_intent import describe
        step(f"  {describe(tec.intent)}")
    elev = tec.run(progress=prog.subfn())
    land = tec.land
    if generation:
        # Copied beside a new world so the run stays reproducible even if the
        # author edits or moves the files it was generated from; its config
        # then points at the copies, which is what every rebuild reads.
        if tec.intent is not None:
            atomic_write_json(os.path.join(out_dir, "tectonic_intent.json"), tec.intent)
            ctx.local_paths["tectonic_intent_path"] = "tectonic_intent.json"
        if tec.foundation is not None:
            from .geologic_history import write_foundation_copy
            write_foundation_copy(tec.foundation, out_dir)
            ctx.local_paths["geologic_foundation_path"] = "geologic_foundation.json"
            # Which blocks of crust lay together, era by era: the realms of
            # wild life read it (world/biogeography.py), every rebuild from
            # this copy.
            from .biogeography import write_lineage
            from .geologic_history import _resolve_foundation_path
            write_lineage(_resolve_foundation_path(cfg.geologic_foundation_path, out_dir),
                          out_dir, tec.foundation_selected_age_myr)
            step(f"  promoted geological era "
                 f"{tec.foundation_selected_age_myr:g} Myr as tectonic foundation")

    terrain_import = None
    observations = None
    observed_levels = None
    if cfg.terrain_heightmap_path:
        if tec.foundation is not None:
            raise ValueError(
                "A world cannot use an imported heightfield and a deep-time foundation together")
        from .terrain_import import import_heightfield
        terrain_import = import_heightfield(
            cfg, grid, reference_elevation=elev,
            mountain_guide=(None if mountain_guide is None else
                            (mountain_guide, tec.mountain_guide_relief_m)))
        # Where the author's sheet lies, for the health report to say which
        # findings are in it (world/health_places.author_ground).
        ctx.import_coverage = terrain_import.coverage
        elev, land = terrain_import.elevation, terrain_import.land
        if cfg.real_earth == "observed":
            from .observed_earth import Observations, burn_water
            observations = Observations.load(land.shape)
            elev, land, observed_levels = burn_water(
                grid, elev, land, observations, float(cfg.lake_min_depth_m) + 5.)
        elif cfg.real_earth:
            # Simulated water on Earth's ground: real rivers still drain
            # their basins (RD52, world/observed_earth.drain_mapped_rivers).
            from .observed_earth import drain_mapped_rivers
            elev = drain_mapped_rivers(grid, elev, land, float(cfg.lake_min_depth_m) + 5.)
        tec.elevation, tec.land = elev, land
        tec.continental_mask = grid.smooth(
            land.astype(float), passes=5, weight=0.45) > 0.12
        tec.terrain_import = terrain_import.report
        # The mosaic was drawn around continents that no longer exist. Fit it
        # to the ones the author actually supplied, so the tectonics sheet,
        # the geological survey, bedrock and resources describe this map
        # rather than the one the seed happened to make first.
        refit = tec.refit_plates_to_land(land) if plate_guide is None else None
        if plate_guide is not None:
            terrain_import.report["tectonic_guide"] = tec.tectonic_guide_report
            atomic_write_json(os.path.join(out_dir, "terrain_import.json"), terrain_import.report)
        if refit:
            tec.terrain_import = dict(tec.terrain_import or {})
            tec.terrain_import["plate_refit"] = refit
            step(f"  plates re-fitted to {refit['landmasses_fitted']} "
                 "imported landmass"
                 f"{'' if refit['landmasses_fitted'] == 1 else 'es'}",
                 phase="tectonics")
        if terrain_import.intent is not None:
            tec.map_moisture_intent = terrain_import.intent["moisture"]
            tec.map_moisture_confidence = terrain_import.intent["moisture_confidence"]
            tec.map_temperature_intent = terrain_import.intent["temperature"]
            tec.map_temperature_confidence = terrain_import.intent["temperature_confidence"]
        if generation:
            ctx.local_paths["terrain_heightmap_path"] = terrain_import.local_source
        step(f"  imported author heightfield: "
             f"{terrain_import.report['realized_land_fraction']:.1%} land")

    # Sea floor the coast closed off is a lake's basin on land; over the ages
    # it has filled with sediment and salt. An author's imported ground is
    # theirs, and the pull-apart basins are hollows of their own.
    from .tectonics import fill_relict_pockets, has_no_sea
    if terrain_import is None and not has_no_sea(cfg):
        elev, pockets = fill_relict_pockets(
            grid, elev, land, tec.continental_mask,
            keep=getattr(tec, "pull_apart", np.zeros(elev.shape)) < 0.0)
        if pockets.any():
            tec.elevation = elev
            step(f"  {int(pockets.sum())} cells of enclosed sea floor filled to a "
                 f"sediment floor", phase="tectonics")

    # Flat land stands under the author's edits in every rebuild, exactly as
    # it stood when the world was first built.
    from .flat_land import apply_land_relief
    elev, levelled = apply_land_relief(cfg, grid, elev)
    if levelled:
        tec.elevation = elev
        step("  land levelled to a plain to sculpt", phase="tectonics")

    # The frame the author drew every edit on must survive the rebuild: an
    # author-pinned intent holds it, and an ordinary world reuses the shift it
    # was generated with instead of searching again on sculpted terrain.
    from .frame import resolve_seam_shift
    seam_shift, frame_record = resolve_seam_shift(
        grid, land, cfg, getattr(tec, "intent", None),
        previous_summary.get("frame"),
        terrain_import=terrain_import is not None,
        mountain_marks=mountain_guide is not None)
    if seam_shift:
        recenter_fields(tec, seam_shift, grid.h, grid.w)
        elev, land = tec.elevation, tec.land
        step(f"  seam {'kept' if frame_record.get('reused') else 'moved'} at "
             f"{signed_figure(seam_shift * 360.0 / grid.w)}° of longitude")
    elif frame_record.get("held"):
        step("  seam left where it is so the pinned longitudes still hold")
    # The moon of a giant: its tidal heat raises volcanoes where the host's
    # tide flexes the ground, which is a place on the finished map, so after
    # the seam. Imported and levelled ground is the author's, untouched.
    if terrain_import is None and not levelled:
        tidal_plumes = tec.add_tidal_plumes()
        if tidal_plumes:
            elev, land = tec.elevation, tec.land
            step(f"  tidal volcanism: {tidal_plumes} plume"
                 f"{'' if tidal_plumes == 1 else 's'} raised by the giant host's tide",
                 phase="tectonics")
    # Coasts worn back by the waves that reach them (0 skips this entirely).
    # After the frame, so the seam a world was given does not move with the
    # setting and the author's kept areas line up with the ground they hold.
    from .coastal_erosion import apply_coastal_erosion, held_ground
    elev, coastal_erosion_report = apply_coastal_erosion(
        cfg, grid, elev, tec,
        terrain_protection=held_ground(cfg, elev, terrain_import, terrain_protection))
    if coastal_erosion_report:
        land = tec.land
        step(f"  coastal erosion: {coastal_erosion_report['cells_eroded']} shore "
             f"cells cut back ({coastal_erosion_report['km2_lost']:,.0f} km²), "
             f"{coastal_erosion_report['cliff_cells']} cliffs", phase="tectonics")
    return SimpleNamespace(
        tec=tec, elev=elev, land=land, terrain_import=terrain_import, author_ground=None,
        observations=observations, observed_levels=observed_levels, frame_record=frame_record,
        seam_shift=seam_shift, coastal_erosion_report=coastal_erosion_report)


def _simulate_terrain(ctx: SimpleNamespace) -> SimpleNamespace:
    """The ground: tectonics through resources, crops, natural regions and aquifers.

    Nothing here reads what a world's peoples are made of -- the Peoples
    settings, the realm roster, the towns and borders an author drew, the
    settlement, road and realm edits -- so a rebuild that changes only those
    can start after it (:data:`world.stage_checkpoint.CIVILISATION_FIELDS`).
    """
    from . import candidate_build
    point = prepare_terrain(ctx)
    accepted = candidate_build.read(ctx.out_dir)
    if accepted is not None:
        candidate_build.apply(ctx, point, accepted)
    elif ctx.cfg.world_shape == 'disc':
        from .workshop_shape import apply_disc, read
        records = read(ctx.out_dir)
        if records:
            apply_disc(ctx, point, records)
    cfg, grid, step, out_dir = ctx.cfg, ctx.grid, ctx.step, ctx.out_dir
    elev, land, terrain_import = point.elev, point.land, point.terrain_import
    emit_preview = getattr(ctx, "emit_preview", None) or (lambda *_a, **_k: None)
    # Rivers an import brought (a drawing, a map, a river guide) carry their
    # water: the ground under each is graded toward the coast it reaches, and
    # a river guide's lakes are cut to their drawn extent (world/river_guide.py).
    # Ground the author asked for as supplied is not touched.
    lines = point.shape.lines if accepted is not None else []
    if terrain_import is not None or lines:
        from . import river_guide
        from .terrain_import import ground_as_supplied
        author_lines = lines or river_guide.author_lines(ctx.overrides_data.get("feature_removals", []))
        author_guide = river_guide.guide_from_recipe(out_dir)
        if (author_lines or author_guide) and not ground_as_supplied(cfg):
            network = river_guide.author_network(
                grid, elev, land, author_lines, author_guide,
                heights_win=river_guide.author_heights(
                    terrain_import.report if terrain_import is not None else None))
            graded, shaped = river_guide.shape_ground(
                grid, elev, land, author_lines, author_guide, network=network,
                lake_depth_m=float(cfg.lake_min_depth_m) + 5.0)
            elev = np.asarray(graded, dtype=np.asarray(elev).dtype)
            point.tec.elevation = point.elev = elev
            point.author_ground = SimpleNamespace(
                lines=author_lines, guide=author_guide, report=shaped, network=network,
                lakes=(network.lake > 0).reshape(grid.h, grid.w))
            step(f"  author rivers: {shaped['networks']} network"
                 f"{'' if shaped['networks'] == 1 else 's'} graded toward "
                 f"{'their' if shaped['networks'] != 1 else 'its'} mouth"
                 f"{'s' if shaped['networks'] != 1 else ''}, {len(shaped['lakes'])} drawn lake"
                 f"{'' if len(shaped['lakes']) == 1 else 's'} cut to "
                 f"{'their' if len(shaped['lakes']) != 1 else 'its'} drawn extent"
                 + (f"; {shaped['ended_short']} river stretches end short of ground too high to cut"
                    if shaped["ended_short"] else ""))
    step(f"  land {grid.cell_area_km2[land].sum() / grid.total_area_km2:.1%}, "
         f"relief {elev.min():z.0f} m to {elev.max():z.0f} m")
    # The first moment there is a world to look at, rather than a bar.
    emit_preview("relief", grid=grid, elevation=elev, land=land)

    from . import stage_points
    stage_points.capture(ctx, "tec", point)
    return _sculpt_ground(ctx, point)


def _sculpt_ground(ctx, point):
    return _simulate_water(ctx, apply_ground_edits(ctx, point))


def apply_ground_edits(ctx, point):
    """Apply the initial brief or saved edits once, stopping before climate."""
    from .region_briefs import terrain_operations as _region_terrain
    cfg, grid, out_dir, step = ctx.cfg, ctx.grid, ctx.out_dir, ctx.step
    overrides_data, terrain_protection = ctx.overrides_data, ctx.terrain_protection
    tec, elev, land = point.tec, point.elev, point.land
    terrain_import = point.terrain_import
    # 2. Apply Elevation Sculpt Nudges
    # A drawn region that says "volcanic" or "drowned" moves the ground under
    # it. It does that by writing the same sculpt records a brush writes --
    # not a second way of moving terrain -- so it re-applies on every
    # regeneration and an author sees what their sentence did beside the
    # edits they made by hand.
    region_briefs = overrides_data.get("region_briefs", [])
    # Where an import's own heights place the ground, the guide has no ground
    # of CartoVox's to build on, so a region's mountains are raised by the
    # brushes that stamp them instead.
    guide_built = not (terrain_import is not None and not (
        terrain_import.report.get("mapping", {}).get("mountain_guide") or {}).get("applied", True))
    region_terrain = _region_terrain(region_briefs, mountain_guide=guide_built)
    if hasattr(point, "shape"):
        from .candidate_build import digest
        region_terrain = [n for n in region_terrain if digest(n) not in point.shape.consumed]
    if region_terrain:
        step(f"applying {len(region_terrain)} terrain change"
             f"{'' if len(region_terrain) == 1 else 's'} asked for by drawn "
             "regions...", phase="sculpt")

    nudges = list(overrides_data.get("elevation_nudges", [])) + region_terrain
    if hasattr(point, "shape") and terrain_import is not None:
        # Adopted exact outlines were already present when Shape opened.
        # A later revision of one in Sculpt still runs normally.
        nudges = [n for n in nudges if digest(n) not in point.shape.consumed]
    sculpt_layer = None
    if nudges:
        step(f"applying {len(nudges)} terrain sculpt edits...", phase="sculpt")
        before_sculpt = elev
        from .island_families import Family
        family = getattr(point, "family", None)
        if family:
            family = Family(family.tags.copy(), family.names.copy())
        elif any(n.get("mode") == "archipelago"
                 or (n.get("mode") == "island_move" and n.get("family_selection"))
                 for n in enabled_operations(nudges)):
            # If the placement was disabled, no unrelated ground at the old
            # coordinates may be carried away by a later move.
            family = Family.empty(elev.shape)
        island_landings = []
        elev = apply_elevation_nudges(grid, elev, nudges, terrain_protection=terrain_protection,
                                      gravity_ms2=cfg.gravity, island_landings=island_landings, family=family)
        if family:
            point.family = SimpleNamespace(tags=family.tags, names=family.names)
        if island_landings:
            # A moved island's crust goes with it, so its rocks and mineral
            # deposits are its own, not those of the sea floor it landed on.
            from .island_moves import carry_crust
            carry_crust(tec, island_landings)
        if not np.array_equal(elev, before_sculpt):
            from .sea_basins import land_mask
            land = land_mask(grid, elev)
        # A stroke painted on a continent or region map is worn by that map,
        # which holds its shape: the world's ice and erosion passes run on its
        # ground without it, and its mean is put back where it was painted
        # on the eroded ground (world/continent_sculpt.py world_layer).
        from .continent_sculpt import world_layer
        sculpt_layer = world_layer(
            grid, nudges, elev, float(getattr(cfg, "sea_level_m", 0.0)),
            protected=None if terrain_protection is None else terrain_protection.mask)
        if sculpt_layer is not None:
            elev = elev - sculpt_layer

    # Ground the author asked for as supplied: what the import gave, with
    # their own sculpting on top, is held against glacial and river wear the
    # way a kept area is. The solvers still read it -- ice, rivers and lakes
    # form on it -- they only may not reshape it.
    wear_protection = terrain_protection
    kept_ground = None
    if terrain_import is not None:
        from .terrain_import import ground_as_supplied
        if ground_as_supplied(cfg):
            kept_ground = _kept_ground(elev, terrain_import.coverage, terrain_protection)
            wear_protection = kept_ground
            terrain_import.report.setdefault("ground", {})["kept_cells"] = int(
                kept_ground.mask.sum())
            step(f"  imported ground kept as supplied on "
                 f"{kept_ground.mask.mean():.0%} of the world")
    # A crater that keeps its lake is held as it was placed, as a kept lake
    # basin is: the ice, the erosion, the drainage repair and the outlet
    # passes leave its bowl and rim, and the rain decides its water
    # (world/craters.py).
    from .craters import hold_kept
    wear_protection = hold_kept(grid, nudges, elev, wear_protection)
    # A crisp island's edge is held as the edits left it, so no pass moves
    # its coast a cell (world/crisp_coasts.py).
    from .crisp_coasts import hold as hold_crisp_edges
    wear_protection = hold_crisp_edges(grid, nudges, elev, wear_protection)
    from . import coast_lasso
    wear_protection = coast_lasso.hold(grid, nudges, elev, wear_protection)
    lasso_scope = getattr(ctx, "coast_lasso_scope", None)
    if lasso_scope is not None and os.path.isfile(os.path.join(out_dir, "world_data.npz")):
        # The lasso can change the first climate and the rivers and waves
        # it drives. Start those passes from the saved ground outside the
        # loop and hold it, so even a changed delta stops at the loop.
        with np.load(os.path.join(out_dir, "world_data.npz"), allow_pickle=False) as saved:
            previous = saved["elevation"]
            if previous.shape == elev.shape:
                elev = np.where(lasso_scope, elev, previous)
                land = np.where(lasso_scope, land, saved["land"])
                wear_protection = coast_lasso.hold_mask(~lasso_scope, elev, wear_protection)
                if sculpt_layer is not None:
                    sculpt_layer = np.where(lasso_scope, sculpt_layer, 0.0)

    if hasattr(point, "shape"):
        from .candidate_build import protect
        wear_protection = protect(point, point.elev, elev, wear_protection)
    point.elev, point.land = elev, land
    point.region_briefs, point.nudges = region_briefs, nudges
    point.sculpt_layer, point.wear_protection, point.kept_ground = sculpt_layer, wear_protection, kept_ground
    return point


def _simulate_water(ctx, point):
    """First climate and ice, then erosion and the coupled final water solve."""
    from . import stage_points
    cfg, grid, out_dir = ctx.cfg, ctx.grid, ctx.out_dir
    step, prog = ctx.step, ctx.prog
    emit_preview = getattr(ctx, "emit_preview", None) or (lambda *_a, **_k: None)
    overrides_data = ctx.overrides_data
    tec, elev, land = point.tec, point.elev, point.land
    frame_record, seam_shift = point.frame_record, point.seam_shift
    observations, observed_levels = point.observations, point.observed_levels
    terrain_import, author_ground = point.terrain_import, point.author_ground
    coastal_erosion_report = point.coastal_erosion_report
    region_briefs, nudges = point.region_briefs, point.nudges
    family_data = getattr(point, "family", None)
    shape = getattr(point, "shape", None)
    sculpt_layer, wear_protection, kept_ground = point.sculpt_layer, point.wear_protection, point.kept_ground

    # 3. Climate Cascade
    selected_orbit = None
    if tec.foundation is not None:
        selected_orbit = (tec.foundation.manifest.get("metrics") or {}).get(
            "orbital_state")
    placed = placed_climates(grid, cfg, region_briefs, seam_shift=seam_shift,
                             from_card=terrain_import is None and tec.foundation is None)
    # Built ground: described "manmade city" regions and built islands.
    from .built_islands import sealed_ground as _sealed_ground
    sealed_ground = _sealed_ground(grid, region_briefs, nudges)

    from . import transport_kernel
    transport_logged = []

    def solve_climate(height, warm_start=None, land_evaporation=None, *, first=False):
        transports = transport_kernel.applied()
        solve_cfg = cfg
        if first and cfg.moisture_iterations > FIRST_CLIMATE_MOISTURE_STEPS:
            # The first climate only feeds the ice, the erosion's water and
            # the final solve's warm start; the finished ground is solved
            # again in full. Capped, it no longer settles fully, which moves
            # the final rain by about 1% (land r = 0.9993, 97% of land
            # biomes alike at Full) for half the first solve's time.
            solve_cfg = dataclasses.replace(cfg, moisture_iterations=FIRST_CLIMATE_MOISTURE_STEPS)
        clim = Climate(
            grid, solve_cfg, height, land, orbital_state=selected_orbit).run(
                progress=prog.subfn(), warm_start=warm_start,
                land_evaporation=land_evaporation)
        if observations is not None:
            observations.apply_climate(clim)
            surveyed, classes = land, observations.koppen
            if observations.moved is not None:
                surveyed, classes = land & ~observations.moved, observations.moved_koppen
            clim.observed_koppen = np.where(land, classes, -1)
            clim.observed_land_cover = np.where(surveyed, observations.cover, 255).astype(np.uint8)
            ctx.observations = observations
        climate_workers = getattr(clim, 'execution_workers', 1)
        step(f"climate seasons: {climate_workers} worker{'s' if climate_workers != 1 else ''}; simulation detail unchanged")
        if not transport_logged:
            # Once per build: whether the compiled transport kernel moved this
            # world's moisture, or why the NumPy path did.
            transport_logged.append(True)
            step(transport_kernel.build_line(transport_kernel.applied() > transports))
        if terrain_import is not None and getattr(tec, "map_moisture_intent", None) is not None:
            from .map_intent import apply_configured_climate_intent
            terrain_import.report["climate_steer"] = apply_configured_climate_intent(
                clim, tec, land, cfg)
            atomic_write_json(os.path.join(cfg.out_dir, "terrain_import.json"),
                              terrain_import.report)
        climate_zone_report, sand_air_report = steer_climate(
            clim, grid, cfg, land, height, placed, region_briefs, step)
        return clim, climate_zone_report, sand_air_report

    # The dunes' drift table depends on nothing in the world, and the climate
    # solve keeps this thread waiting on its seasons: it is worked out beside
    # them (Low memory works it out when the dunes ask, as it always did).
    if hasattr(point, "clim"):
        clim = point.clim
        climate_zone_report, sand_air_report = point.climate_zone_report, point.sand_air_report
        if observations is not None:
            ctx.observations = observations
    else:
        step("climate: insolation, pressure, winds, currents, moisture transport",
             phase="climate")
        from .generation_performance import current_limit
        if current_limit() > 1:
            from .dune_fields import work_out_ahead
            work_out_ahead()
        clim, climate_zone_report, sand_air_report = solve_climate(elev, first=True)
        emit_preview("climate", grid=grid, elevation=elev, land=land,
                     temperature=clim.temp_annual, precipitation=clim.precip_annual)
        point.clim = clim
        point.climate_zone_report, point.sand_air_report = climate_zone_report, sand_air_report
        stage_points.capture(ctx, "clim", point)

    if hasattr(point, "glacial"):
        glacial = point.glacial
    else:
        step("glacial history: ice extent, flow, erosion and retreat deposits",
             phase="glaciation")
        # An imported or drawn map keeps the coast it was drawn with, and built
        # ground stays land: the ice may wear them, but cuts no fjord into them.
        fjord_held = (np.ones(land.shape, dtype=bool) if terrain_import is not None
                      else None if sealed_ground is None
                      else np.asarray(sealed_ground, dtype=bool))
        if shape is not None:
            fjord_held = shape.mask if fjord_held is None else (fjord_held | shape.mask)
        glacial = Glaciation(
            grid, cfg, elev, land, clim, tectonics=tec,
            terrain_protection=wear_protection, held=fjord_held).run()
        elev = glacial.elevation
        if glacial.fjord_sea.any():
            # The troughs the outlet glaciers cut below the sea are sea now.
            land = land & ~glacial.fjord_sea
            summary = glacial.summary
            step(f"  fjords: {summary['fjord_cells']} cells of glacial trough flooded by "
                 f"the sea ({summary['fjord_area_km2']:,.0f} km², deepest "
                 f"{summary['deepest_fjord_m']:,.0f} m)")
        point.glacial, point.elev, point.land = glacial, elev, land
        stage_points.capture(ctx, "glacial", point)
    del point

    # 4. Hydrology Cascade
    step("hydrology: depression filling, flow routing, rivers, erosion",
         phase="hydrology")
    feature_removals = overrides_data.get("feature_removals", [])
    if shape is not None and shape.lines:
        feature_removals = [*shape.lines, *feature_removals]
    from .lake_suggestions import is_fill
    has_authored_lakes = any(is_fill(op) for op in enabled_operations(feature_removals))
    from .region_briefs import delta_requests as _region_deltas
    delta_requests = _region_deltas(grid, region_briefs)
    built_deltas = []
    estuary_mouths = []

    from . import held_lakes
    carried_lakes = held_lakes.for_build(cfg, grid) if terrain_import is not None else None
    fresh_lakes = held_lakes.fresh_for_build(cfg, grid) if carried_lakes is not None else None

    def make_hydrology(height, climate, *, final=False, sources=None):
        water = Hydrology(
            grid, cfg, height, land, climate.precip_annual, climate.temp_annual,
            climate=climate, glaciation=glacial, tectonics=tec, sealed=sealed_ground,
            terrain_protection=wear_protection)
        water.source_memo = sources
        if terrain_import is not None:
            water.authored_land_mask = terrain_import.authored_land
        water.delta_requests = delta_requests
        water.built_deltas = built_deltas
        water.estuary_mouths = estuary_mouths
        water.course_memo = course_memo(ctx)
        if final and author_ground is not None and (author_ground.guide or {}).get("mode") == "only-mine":
            # ``river_guide.only_mine`` traces the channels again without the
            # world's own, and draws their courses then.
            water.draw_courses = False
        if terrain_import is not None:
            from .drawn_rivers import drawn_sources_from_recipe
            recipe_sources = drawn_sources_from_recipe(out_dir)
            if recipe_sources:
                water.author_river_sources = recipe_sources
        configure_hydrology_feature_removals(grid, water, feature_removals, include_lake_fills=final)
        if observations is not None:
            lake = observations.lakes != 0
            lines = observations.channels & land & ~lake
            water.observations = observations
            water.observed_downstream = observations.downstream
            water.channel_inclusion_mask = lines | getattr(water, "channel_inclusion_mask", False)
            water.channel_exclusion_mask = ~lines
            water.authored_land_mask = land & ~lake
            water.authored_lake_fills = [*observed_levels, *getattr(water, "authored_lake_fills", ())]
        if carried_lakes is not None and observations is None:
            # The lakes the imported heightmap carries are its own water
            # (world/held_lakes.py): they may stand on its confirmed land,
            # each at its level, whatever this climate would leave of them.
            if getattr(water, "authored_land_mask", None) is not None:
                water.authored_land_mask = (np.asarray(water.authored_land_mask, dtype=bool)
                                            & ~np.isfinite(carried_lakes))
            if fresh_lakes is not None:
                # Each carried lake's cells for fresh (1) or for salt (-1).
                water.carried_lake_sign = np.where(np.isfinite(carried_lakes), np.where(fresh_lakes, 1, -1), 0)
            water.authored_lake_fills = [*held_lakes.fills(grid, carried_lakes, height, land),
                                         *getattr(water, "authored_lake_fills", ())]
        if author_ground is not None and author_ground.lakes.any():
            # A drawn lake is the author's water: it may stand on confirmed
            # land, and a river line crossing it ends at its shore and starts
            # again at its outlet, so the lake floor is not taken for the
            # line's mouth.
            if getattr(water, "authored_land_mask", None) is not None:
                water.authored_land_mask = (np.asarray(water.authored_land_mask, dtype=bool)
                                            & ~author_ground.lakes)
            if author_ground.guide["mode"] == "only-mine":
                # The lakes they drew are the lakes: no other hollow of
                # their map holds one, and its water passes on.
                covered = getattr(terrain_import, "coverage", None)
                undrawn = land & ~author_ground.lakes
                if covered is not None:
                    undrawn &= np.asarray(covered, dtype=bool)
                water.authored_land_mask = (undrawn if water.authored_land_mask is None
                                            else undrawn | water.authored_land_mask)
            lines = getattr(water, "channel_inclusion_mask", None)
            if lines is not None:
                water.channel_inclusion_mask = np.asarray(lines, dtype=bool) & ~author_ground.lakes
            # Held at its level, as a lake level the author set is, whatever
            # the climate would leave standing there.
            water.authored_lake_fills = [
                *({"lon": row["lon"], "lat": row["lat"], "level_m": row["level_m"]}
                  for row in author_ground.report["lakes"]),
                *getattr(water, "authored_lake_fills", ())]
        if author_ground is not None and author_ground.lines:
            # Its rivers run the way they were found to on the ground they
            # were drawn on (world/author_drainage.py), not each connected
            # patch of them to its one lowest cell.
            network = author_ground.network
            water.line_downstream = network.down.reshape(land.shape)
            water.author_channels = ((network.down != -2) & (network.lake == 0)).reshape(land.shape)
            joined = np.zeros(land.shape, dtype=bool)
            joined.flat[network.joined] = True
            held_lines = getattr(water, "channel_inclusion_mask", None)
            if held_lines is not None:
                water.channel_inclusion_mask = np.asarray(held_lines, dtype=bool) | (joined & land)
            if network.heights_win:
                water.line_ground_kept = (network.down != -2).reshape(land.shape)
        return water

    # The eroded terrain's own water is needed only where the drainage repair
    # below leaves that terrain as it is (its rivers then find the delta
    # mouths) or no later routing replaces it; otherwise the water is settled
    # on the repaired terrain instead, so it is not settled here first.
    # The ground the passes wear, kept so a local rebuild can wear an edit
    # from it as this rebuild does (world/local_rebuild.wear).
    from .river_inclusion import valley_profiles
    hyd = make_hydrology(elev, clim)
    profiles = valley_profiles(grid, feature_removals, getattr(hyd, "channel_inclusion_mask", None), land)
    erosion_before = (np.asarray(elev, dtype=np.float32).copy()
                      if int(cfg.erosion_passes or 0) > 0 or profiles else None)
    hyd.run(water=False, valley_profiles=profiles)
    del profiles
    if author_ground is not None:
        # The erosion passes wear a drawn lake's rim and cut its outlet's
        # valley deeper: the author's lakes are held at their drawn extent
        # again, and their rivers falling to their mouths (cuts only), before
        # the drainage repair reads the ground.
        from . import river_guide
        held, author_ground.report["after_erosion"] = river_guide.shape_ground(
            grid, hyd.elev, land, author_ground.lines, author_ground.guide, basins=False,
            lake_depth_m=float(cfg.lake_min_depth_m) + 5.0,
            levels={row["key"]: row["level_m"] for row in author_ground.report["lakes"]},
            network=author_ground.network)
        hyd.elev = np.asarray(held, dtype=np.asarray(hyd.elev).dtype)
    if sculpt_layer is not None:
        # The strokes painted on continent and region maps, back on the
        # eroded ground: the drainage repair, the outlets, deltas and coasts
        # and the final climate and water read them.
        hyd.elev = np.asarray(hyd.elev, dtype=np.float64) + sculpt_layer
    eroded = hyd.elev
    erosion_flow_model_version = getattr(hyd, 'erosion_flow_model_version', None)
    line_valley_cut = getattr(hyd, 'line_valley_cut_m', None)
    repair_before = np.asarray(hyd.elev, dtype=np.float32).copy()
    from .drainage_terrain import repair as repair_drainage_terrain, MODEL_VERSION as DRAINAGE_REPAIR_VERSION
    repair_protected = np.zeros(land.shape, dtype=bool)
    if wear_protection is not None:
        repair_protected |= wear_protection.mask
    if sealed_ground is not None:
        # Built ground is land; where its shape reaches over the sea it keeps
        # no water from the delta its river builds there.
        repair_protected |= np.asarray(sealed_ground, dtype=bool) & land
    # Authored land remains land without an automatic channel cut through it.
    # Relief borrowed into an author's coastline is not theirs: its hollows
    # are repaired like any generated ground's, since no lake may stand on
    # that land and a hollow left dry ends every river that reaches it
    # (world/terrain_import.py). The repair never moves the coast.
    if terrain_import is not None:
        mapping = (terrain_import.report or {}).get("mapping") or {}
        if "borrowed_relief_drainage" not in mapping:
            repair_protected |= np.asarray(terrain_import.authored_land, dtype=bool)
    if author_ground is not None:
        # A drawn lake is a hollow on purpose: its shore and its outlet's
        # sill stay, or the repair would drain it as a stray pit.
        drawn = np.asarray(author_ground.lakes, dtype=bool)
        repair_protected |= (drawn | grid.neighbors8(drawn).any(axis=0)) & land
    # The repair reads the eroded ground as the archive keeps it, as a local
    # rebuild (world/local_rebuild.py) reads it back.
    elev, repair_delta, terrain_repair = repair_drainage_terrain(
        grid, cfg, repair_before.astype(np.float64), land, protected=repair_protected)
    # A humid basin that overflows has cut down its outlet over the basin's
    # age; a dry one stays closed, and glacial and rift lakes keep their
    # young depth (world/basin_outlets.py). The lakes are settled on the
    # repaired ground to say which overflow and by how much; a second pass
    # follows on the final climate. The cut is saved as its own ground
    # (``outlet_incision_m``), so the repair's record still describes the
    # repair.
    from .basin_outlets import incise as incise_outlets
    outlet_protected = repair_protected.copy()
    if author_ground is not None:
        # Their river lines too (the lakes are in the repair's mask).
        outlet_protected |= (author_ground.network.down != -2).reshape(land.shape)
    lines = getattr(make_hydrology(elev, clim), "channel_inclusion_mask", None)
    if lines is not None:
        # A river the author drew keeps the ground it was drawn on.
        outlet_protected |= np.asarray(lines, dtype=bool) & land
    graben = getattr(tec, "rift_graben", None)
    outlets = incise_outlets(
        grid, cfg, elev, land, lambda ground: make_hydrology(ground, clim).settle_lakes(),
        protected=outlet_protected, glacial=glacial, graben=graben)
    outlet_change = outlets.change_m
    # The second pass's own cuts, kept apart from the total: a local rebuild
    # drowns valleys and reads river mouths on the ground before them, as
    # this rebuild does, and lays them back afterwards (world/local_rebuild.py).
    late_outlet_change = np.zeros_like(outlet_change)
    elev = outlets.elevation
    terrain_repair["outlet_incision"] = outlets.report
    if outlets.report["cut_cells"]:
        step(f"  lake outlets: {outlets.report['outcomes'].get('applied', 0)} humid basins "
             f"cut their outlets down by up to {outlets.report['maximum_cut_m']:,.0f} m")
    ground_moved = bool(np.any(repair_delta) or np.any(outlet_change))
    if not ground_moved:
        hyd.settle_water()
    hyd.elev = elev
    # Big rivers build their deltas out into the sea: new low ground at the
    # mouths the hydrology finds, sized by each river's load and its shelf
    # (world/delta_building.py). The mouths are read on the repaired ground,
    # where the rivers the repair let through reach the sea; when the repair
    # changed anything, that takes one more routing on it. The final climate
    # and water then see the new coast, and wetlands, soils and towns follow
    # it. The repair's own record is unchanged: the fans are saved as their
    # own ground (``delta_built_ground``). An imported map keeps the coast it
    # was drawn with; kept areas are never filled.
    delta_building = None
    request_outcomes = {}
    coastal_forms_change = coastal_forms_report = None
    coastal_deposits = None
    if terrain_import is None:
        from .delta_building import build_deltas
        if ground_moved:
            # Read for its mouths and channels only, then let go: its rivers
            # are not drawn.
            mouths = make_hydrology(elev, clim)
            mouths.draw_courses = False
            mouths.run(erosion_passes=0)
        else:
            mouths = hyd
        request_outcomes = dict(getattr(mouths, "delta_request_outcomes", None) or {})
        if getattr(mouths, "deltas", None):
            delta_building = build_deltas(grid, mouths, elev, land,
                                          blocked=repair_protected)
            estuary_mouths.extend(delta_building["estuaries"])
            if delta_building["fans"]:
                elev = delta_building["elevation"]
                land = delta_building["land"]
                hyd.elev = elev
                built_deltas.extend(delta_building["fans"])
                report = delta_building["report"]
                step(f"  deltas: {report['fans']} built out into the sea "
                     f"({report['area_km2']:,.0f} km², {report['land_share_added']:.2%} of land)")
        # The sea's rise since the last glacial lowstand drowns the valleys
        # the rivers cut toward it, and the big tides open funnels at mouths
        # no delta fills; then the drift builds barriers, lagoons and spits
        # and reefs grow in warm clear water (world/coastal_forms.py,
        # world/coastal_deposits.py); kept areas, built ground and the fans
        # are held. Each saved as its own ground (``coastal_form_m``,
        # ``coastal_deposit_m``).
        from .built_islands import built_mask as _walls
        from .coastal_forms import form_coast
        formed = form_coast(cfg, grid, mouths, elev, land, blocked=repair_protected,
                            built_deltas=built_deltas, glacial_intensity=glacial.intensity,
                            climate=clim, hotspots=getattr(tec, "hotspots", None),
                            wear_m=getattr(tec, "coastal_wear_m", None),
                            walls=_walls(grid, nudges))
        if formed is not None:
            elev, land = formed["elevation"], formed["land"]
            hyd.elev = elev
        if formed is not None and formed["forms"] is not None:
            coastal_forms_change = formed["forms"]["change_m"]
            coastal_forms_report = formed["forms"]["report"]
            step(f"  drowned coasts: {coastal_forms_report['rias']} river valleys and "
                 f"{coastal_forms_report['estuaries']} tidal estuaries "
                 f"({coastal_forms_report['drowned_km2']:,.0f} km² under the sea)")
        if formed is not None and formed["deposits"] is not None:
            coastal_deposits = formed["deposits"]
            report = coastal_deposits["report"]
            step(f"  coastal deposits: {report['barrier_systems']} barrier systems "
                 f"({report['lagoon_km2']:,.0f} km² of lagoon), {report['spits']} spits, "
                 f"{report['reef_cells']} reef cells, {report['atolls']} atolls")
        formed = None
        mouths = None
    delta_report = (delta_building["report"] if delta_building is not None else None)
    if delta_requests:
        outcomes = dict((delta_report or {}).get("requests") or request_outcomes)
        for request in delta_requests:
            outcomes.setdefault(request["id"], {
                "built": False, "reason": ("an imported map keeps the coast it was drawn with"
                                           if terrain_import is not None else
                                           "no river reaches the sea inside this region")})
        delta_report = dict(delta_report or {"fans": 0, "area_km2": 0.0}, requests=outcomes)
    # From here on the ground is the archive's: the final climate and water
    # read the heights, plates and ice at the precision the world saves them,
    # so routing the saved ground again finds the same rivers.
    from .stage_checkpoint import round_ground
    # The ground the climate was solved on, at the archive's precision and
    # copied before the rounding below: clim.elev can be the plates' own
    # array, which round_ground rounds in place. Rounding alone is not a
    # change of ground, so it never costs a second climate solve.
    climate_ground = np.asarray(clim.elev, dtype=np.float32).astype(np.float64)
    elev = np.asarray(elev, dtype=np.float32).astype(np.float64)
    hyd.elev = elev
    round_ground(grid, tec, glacial)
    from .climate_coupling import terrain_change, report as coupling_report
    coupling_change = terrain_change(grid, climate_ground, elev, land, cfg.lapse_rate_c_per_km)
    # A capped first climate is never the world's: it is solved again even
    # on unchanged ground.
    recalculate_climate = (not np.array_equal(climate_ground, elev)
                           or cfg.moisture_iterations > FIRST_CLIMATE_MOISTURE_STEPS)
    climate_ground = None
    first_climate = None
    if recalculate_climate:
        step("climate: reconciling winds and rainfall with the finished terrain",
             phase="climate_final")
        # The first outlet pass settled its lakes on this climate, which the
        # world does not keep: what that pass read of it is kept beside the
        # final one, so a local rebuild cuts the edited basins' outlets on
        # it again (world/local_rebuild.py).
        from .local_rebuild import first_climate as keep_first_climate
        first_climate = keep_first_climate(clim)
        # The first solve's air is where the second starts: the terrain moved
        # by tens of metres, so each season settles again in a few cycles
        # instead of filling a dry sky from nothing.
        warm_start = clim.moisture_states()
        # And its soil: the seasons are solved in parallel, so none can carry
        # the soil's store to the next; the first solve's soil year does
        # (world/soil_water.py), and the land returns what that soil
        # evaporated each season.
        from .soil_water import climate_evaporation
        land_evaporation = climate_evaporation(grid, cfg, clim, clim.land)
        # Glaciation is a historic landform record. Release its old climate and
        # the first water solver before allocating another set of seasonal fields.
        glacial.climate = None
        hyd = None
        clim = None
        clim, climate_zone_report, sand_air_report = solve_climate(
            elev, warm_start=warm_start, land_evaporation=land_evaporation)
        warm_start = land_evaporation = None
        # Nothing solves from the final climate again: its seasons' moisture
        # accounting goes before the water is routed on it.
        clim.release_moisture_accounting()
        round_ground(grid, clim)
        # The final climate returns the soil's evaporation as rain, so it can
        # fill basins the first climate left dry; their overflow, and that of
        # the pockets of a lowered lake's old floor, cuts its outlets too, in
        # one pass on this climate. A lake the first pass cut is not cut
        # again. The climate is not solved again for these channels
        # (``climate_coupling.json`` lists them). Built deltas, drowned
        # valleys and coastal deposits stand.
        late_protected = outlet_protected.copy()
        for fan in built_deltas:
            late_protected.reshape(-1)[np.asarray(fan["cells"], dtype=np.int64)] = True
        if coastal_forms_change is not None:
            late_protected |= np.asarray(coastal_forms_change) != 0
        if coastal_deposits is not None and coastal_deposits["change_m"] is not None:
            late_protected |= np.asarray(coastal_deposits["change_m"]) != 0
        # This pass and the final routing settle on one climate, land and
        # ice, which nothing between them changes: the second reads the
        # first's climate-only source planes (PERF-S7c, hydrology.SourceMemo).
        from .hydrology import SourceMemo
        final_sources = SourceMemo()
        late = incise_outlets(
            grid, cfg, elev, land,
            lambda ground: make_hydrology(ground, clim, sources=final_sources).settle_lakes(),
            protected=late_protected, glacial=glacial, graben=graben,
            already_cut=outlet_change < 0.0)
        terrain_repair["outlet_incision_after_climate"] = late.report
        if late.report["cut_cells"]:
            step(f"  lake outlets on the final rainfall: "
                 f"{late.report['outcomes'].get('applied', 0)} more cut")
            # At the archive's precision, as the rest of the final ground.
            elev = np.where(late.change_m < 0.0, late.elevation, elev).astype(
                np.float32).astype(np.float64)
            outlet_change = outlet_change + late.change_m
            late_outlet_change = late.change_m
        late = None
        step("hydrology: routing final rainfall without further terrain erosion")
        hyd = make_hydrology(elev, clim, final=True, sources=final_sources).run(erosion_passes=0)
        final_sources = None
        if not np.array_equal(elev, hyd.elev):
            raise ValueError("Final hydrology changed the terrain used by climate")
    elif has_authored_lakes:
        # The terrain passes use natural drainage. The author fills the
        # resulting basin on the same finished ground the survey reads.
        round_ground(grid, clim)
        hyd = make_hydrology(elev, clim, final=True).run(erosion_passes=0)
    elif np.any(repair_delta):
        # The repair changed the ground but the climate stands: the eroded
        # terrain's water is the world's, as it always was.
        round_ground(grid, clim)
        final = hyd.elev
        hyd.elev = eroded
        hyd.settle_water()
        hyd.elev = final
    else:
        round_ground(grid, clim)
    clim.release_moisture_accounting()
    climate_coupling = coupling_report(
        grid, coupling_change, elev, land, clim, recomputed=recalculate_climate)
    late_cuts = (terrain_repair.get("outlet_incision_after_climate") or {}).get("cut_cells", 0)
    if late_cuts:
        late_report = terrain_repair["outlet_incision_after_climate"]
        climate_coupling["outlet_cuts_after_climate"] = {
            "cells": late_cuts, "maximum_cut_m": late_report["maximum_cut_m"],
            "scope": ("Lake outlets the final climate's water cut, one cell wide; the climate "
                      "was solved on the ground before them (world/basin_outlets.py).")}
    if erosion_flow_model_version is not None:
        hyd.erosion_flow_model_version = erosion_flow_model_version
    if line_valley_cut is not None:
        hyd.line_valley_cut_m = line_valley_cut
    if erosion_before is not None:
        hyd.erosion_before_m = erosion_before
    if first_climate is not None:
        hyd.first_climate = first_climate
    hyd.terrain_repair_model_version = DRAINAGE_REPAIR_VERSION
    hyd.terrain_repair_delta_m = repair_delta
    hyd.terrain_repair_before_m = repair_before
    hyd.terrain_repair_protected = repair_protected
    hyd.outlet_incision_m = outlet_change
    hyd.outlet_incision_late_m = late_outlet_change
    if coastal_forms_change is not None:
        hyd.coastal_form_m = coastal_forms_change
    if coastal_deposits is not None:
        if coastal_deposits["change_m"] is not None:
            hyd.coastal_deposit_m = coastal_deposits["change_m"]
        for name, values in coastal_deposits["fields"].items():
            setattr(hyd, name, values)
    if author_ground is not None and author_ground.guide is not None:
        from . import river_guide
        if author_ground.guide["mode"] == "only-mine":
            # The author's rivers are the only channels on their map.
            network = author_ground.network
            author_ground.report["channels"] = river_guide.only_mine(
                hyd, (network.down != -2) & (network.lake == 0),
                getattr(terrain_import, "coverage", None))
        author_ground.report["mode"] = author_ground.guide["mode"]
        author_ground.report["lakes_kept"] = river_guide.lakes_kept(hyd, author_ground.network)
    feature_edit_report = {
        "hydrology": apply_hydrology_feature_removals(
            grid, hyd, feature_removals),
        "ecology": [],
    }
    # Measured on the channels the world keeps: a removed river retraces
    # them above, and the publication check measures the saved ones.
    from .drainage_validation import reach_elevation_report
    terrain_repair.update(reach_elevation_report(elev, hyd.river_reaches))
    climate_coupling["terrain_repair"] = terrain_repair
    elev = hyd.elev
    if terrain_import is not None:
        # How much of each drawn river the solved channels follow, so the
        # author is told rather than left to assume the line is canon.
        from .drawn_rivers import evaluate_from_recipe, evaluate_sources_from_recipe
        drawn_rivers = evaluate_from_recipe(out_dir, hyd,
                                            ground_kept=kept_ground is not None,
                                            edits=feature_removals)
        drawn_sources = evaluate_sources_from_recipe(out_dir, grid, hyd)
        if author_ground is not None:
            # How the ground was graded under the author's rivers and lakes.
            terrain_import.report["author_river_ground"] = author_ground.report
        if drawn_rivers is not None or drawn_sources is not None or author_ground is not None:
            if drawn_rivers is not None:
                terrain_import.report["drawn_rivers"] = drawn_rivers
            if drawn_sources is not None:
                terrain_import.report["river_sources"] = drawn_sources
            atomic_write_json(os.path.join(out_dir, "terrain_import.json"),
                              terrain_import.report)
        if drawn_rivers is not None:
            step(f"  drawn rivers: {drawn_rivers['followed_count']} of "
                 f"{drawn_rivers['count']} followed by simulated channels "
                 f"({drawn_rivers['followed_share']:.0%} of drawn cells)")
        if drawn_sources is not None:
            step(f"  river sources: {drawn_sources['kept_count']} of "
                 f"{drawn_sources['count']} kept by simulated channels "
                 f"({drawn_sources['kept_share']:.0%} of traced course)")
    hyd.tides = Tides(
        grid, cfg, elev, land, orbital_state=clim.orbital_state, lake=hyd.lake).run()
    from .built_islands import built_mask, clear_tidal_shore
    clear_tidal_shore(hyd.tides, built_mask(grid, nudges))
    from .candidate_build import verify
    families = {}
    if family_data:
        from .island_families import Family
        family = Family(family_data.tags, family_data.names)
        families["island_families"] = family.built(land, enabled_operations(nudges))
    return _finish_ground(ctx, SimpleNamespace(
        **families, candidate_report=verify(shape, land), candidate_lines=shape.lines if shape else None,
        tec=tec, clim=clim, glacial=glacial, hyd=hyd, elev=elev, land=land,
        region_briefs=region_briefs, nudges=nudges, terrain_import=terrain_import,
        feature_removals=feature_removals, feature_edit_report=feature_edit_report,
        climate_zone_report=climate_zone_report, sand_air_report=sand_air_report,
        climate_coupling=climate_coupling, coastal_erosion_report=coastal_erosion_report,
        delta_report=delta_report, coastal_forms_report=coastal_forms_report,
        coastal_deposits_report=(coastal_deposits["report"]
                                 if coastal_deposits is not None else None),
        frame_record=frame_record, seam_shift=seam_shift))


def _finish_ground(ctx: SimpleNamespace, ground: SimpleNamespace) -> SimpleNamespace:
    """The ground read off the settled terrain, climate and water.

    Ridges, biomes, soils, resources, dunes, wild life, crops, natural regions
    and aquifers, and the reports measured beside them. A full rebuild reaches
    here from tectonics; a local one (world/local_rebuild.py) from the saved
    ground with a window of it solved again, so both read the ground the same
    way.
    """
    from . import stage_points
    stage_points.capture(ctx, "hyd", ground)
    cfg, grid, out_dir = ctx.cfg, ctx.grid, ctx.out_dir
    step = ctx.step
    emit_preview = getattr(ctx, "emit_preview", None) or (lambda *_a, **_k: None)
    tec, clim, glacial, hyd = ground.tec, ground.clim, ground.glacial, ground.hyd
    elev, land = ground.elev, ground.land
    region_briefs, nudges = ground.region_briefs, ground.nudges
    terrain_import, feature_removals = ground.terrain_import, ground.feature_removals
    feature_edit_report = ground.feature_edit_report
    step(f"  {len(hyd.rivers)} river systems, longest "
         f"{max((r['length_km'] for r in hyd.rivers), default=0):.0f} km")
    step("mountain structure: deriving ridge evidence and centerlines")
    from .ridge_skeleton import build_ridge_skeleton, write_ridge_skeleton
    ridge_analysis = build_ridge_skeleton(
        grid, elev, land, boundary_type=tec.btype,
        boundary_intensity=tec.b_intensity,
        igneous_intensity=getattr(tec, "igneous_province_intensity", None),
        held=getattr(ground, "held_ridges", None))
    tec.ridge_analysis = ridge_analysis
    tec.ridge_skeleton_mask = ridge_analysis["skeleton"]
    write_ridge_skeleton(out_dir, ridge_analysis)

    # 5. Biomes
    step("biomes: Koeppen classification and canopy", phase="biomes")
    # Forest or open country the author wrote into a drawn region, times
    # what they painted with the Forest and Clearing brushes.
    from .region_briefs import woodland_field as _region_woodland
    from .sculpt_stroke import combine_woodland, woodland_from_strokes
    woodland = combine_woodland(_region_woodland(grid, region_briefs),
                                woodland_from_strokes(grid, nudges))
    # A biome guide the author asked CartoVox to follow: its classes become
    # the biomes, and its forest and desert set the canopy.
    painted = None
    guide_intent = terrain_import.intent if terrain_import is not None else None
    if guide_intent is not None and guide_intent.get("follow_biomes"):
        from .biomes import painted_woodland
        painted = {"classes": guide_intent["classes"],
                   "class_ids": guide_intent["class_ids"]}
        guide_wood = painted_woodland(painted["classes"], painted["class_ids"])
        woodland = guide_wood if woodland is None else woodland * guide_wood
    # A bog, marsh or swamp an author wrote into a drawn region.
    from .region_briefs import wetland_field as _region_wetland
    # The water the soil carries from season to season, run through the
    # climate's seasons in order (world/soil_water.py): what the biomes grow
    # on the humid side of the dry line, saved with the climate. It is the
    # balance that fed the rivers, solved by the hydrology on its ground.
    soil_water = hyd.soil_water
    signature_ground = {}
    biome_id, canopy, aridity = classify(grid, cfg, elev, land, clim, hyd,
                                         woodland=woodland, painted=painted,
                                         wetland_wish=_region_wetland(
                                             grid, region_briefs),
                                         soil_water=soil_water,
                                         signature_ground=signature_ground)
    if cfg.real_earth == "observed":
        biome_id, canopy = ctx.observations.apply_cover(
            biome_id, canopy, land, hyd.lake, clim.temp_annual)
        del ctx.observations
    biome_id, feature_edit_report["ecology"] = apply_biome_feature_removals(
        grid, land, biome_id, feature_removals)
    # The climate rides along so an author working while the world builds
    # can read it cell by cell. References only: nothing is computed for it.
    # Which described sand shows where: open, dry ground inside the shape.
    from .desert_ground import ground_surface_map, dune_biomes
    ground_surface = ground_surface_map(grid, land, biome_id, region_briefs)
    if cfg.biome_vocabulary == "terran":
        from .biomes import BIOME_INDEX
        biome_id = dune_biomes(grid, land, biome_id, ground_surface, region_briefs)
        canopy = np.where(biome_id == BIOME_INDEX["sand_dunes"], 0.0, canopy)
    # A built island is paved stone: its own class, no canopy, nothing the
    # climate or the soil would grow there (world/built_islands.py).
    from .built_islands import apply_biome as _built_biome, built_mask as _built_mask
    biome_id, canopy = _built_biome(biome_id, canopy, land, _built_mask(grid, nudges))
    # A painted biome replaces the classified one on the land the author
    # marked. Temperature, rain, aridity and the Köppen reading are already
    # settled and are not touched. Nothing is painted: the same arrays return
    # and no mask is kept, so the archive stays the one it always was.
    from .biome_author import apply_author_biomes, author_field
    _canvas = (getattr(terrain_import, "biome_author", None)
               if terrain_import is not None else None)
    biome_id, canopy, biome_author = apply_author_biomes(
        biome_id, canopy,
        author_field(grid, nudges, canvas=_canvas, world_dir=out_dir),
        land=land, lake=getattr(hyd, "lake", None),
        salt_pan=getattr(hyd, "salt_pan", None))
    emit_preview("biomes", biome_id=biome_id, land=land, grid=grid, elevation=elev,
                 temperature=clim.temp_annual, precipitation=clim.precip_annual,
                 rivers=getattr(hyd, "is_river", None), lakes=getattr(hyd, "lake", None))

    step("surface geology: bedrock, soil depth, fertility and rockiness")
    surface = SurfaceGeology(
        grid, cfg, elev, land, tec, clim, hyd, biome_id, aridity,
        glaciation=glacial).run()
    # Paving has no soil (world/built_islands.py), before anything reads it.
    from .built_islands import seal_soil as _seal_soil
    _seal_soil(surface, _built_mask(grid, nudges), land)

    cover = SimpleNamespace(
        ground=ground, surface=surface, ridge_analysis=ridge_analysis, canopy=canopy, biome_id=biome_id,
        biome_author=biome_author, aridity=aridity, soil_water=soil_water, ground_surface=ground_surface,
        signature_ground=signature_ground)
    stage_points.capture(ctx, "surface", cover)
    return _finish_resources(ctx, cover)


def _finish_resources(ctx, cover):
    from .desert_ground import region_report as _sand_report
    ground = cover.ground
    surface, ridge_analysis = cover.surface, cover.ridge_analysis
    biome_id, canopy, biome_author = cover.biome_id, cover.canopy, cover.biome_author
    aridity, soil_water = cover.aridity, cover.soil_water
    ground_surface, signature_ground = cover.ground_surface, cover.signature_ground
    cfg, grid, out_dir = ctx.cfg, ctx.grid, ctx.out_dir
    step = ctx.step
    terrain_protection = ctx.terrain_protection
    tec, clim, glacial, hyd = ground.tec, ground.clim, ground.glacial, ground.hyd
    elev, land = ground.elev, ground.land
    region_briefs = ground.region_briefs
    terrain_import = ground.terrain_import
    feature_edit_report = ground.feature_edit_report
    climate_zone_report, sand_air_report = ground.climate_zone_report, ground.sand_air_report
    climate_coupling = ground.climate_coupling
    coastal_erosion_report, delta_report = ground.coastal_erosion_report, ground.delta_report
    frame_record, seam_shift = ground.frame_record, ground.seam_shift

    from concurrent.futures import Future
    from contextvars import copy_context
    from .generation_performance import SidePool, current_limit, worker_limit
    from .allocator import allocation_scope
    from .progress import active_check, cancel_scope

    limit = current_limit()
    pool = (SidePool(max_workers=min(4, max(2, limit)), thread_name_prefix="ground-stage")
            if limit > 1 else None)
    check = active_check()

    def stage(call):
        if pool is None:
            done = Future()
            try:
                done.set_result(call())
            except BaseException as exc:
                done.set_exception(exc)
            return done

        def scoped():
            with worker_limit(limit), allocation_scope(), cancel_scope(check):
                return call()
        return pool.submit(copy_context().run, scoped)

    # A local rebuild's readers (world/publication_readers.py) are warm by
    # now, and work a chain out without taking turns under the interpreter
    # lock with the ones left here.
    readers = getattr(ctx, "readers", None)

    def chain(lane, function, *args):
        """A chain of world/ground_products.py: a call that waits for it."""
        job = (readers.submit(lane, "ground_products", function.__name__, None,
                              _products.packed_grid(grid), *args)
               if readers is not None and readers.count > 1 else None)
        if job is None:
            return stage(lambda: function(grid, *args)).result

        def wait():
            from .publication_readers import result_or
            return result_or(job, lambda: function(grid, *args), check=check)
        return wait

    # These stages read the settled ground and write independent products.
    # Run them side by side, each chain in its own order (the regions read
    # the dunes, the crops the wild realms), so a Quick stroke does not pay
    # their sum on one core.
    from . import ground_products as _products
    step("geological resources: basin, shield and hydrothermal prospectivity",
         phase="resources")
    resources_job = stage(lambda: GeologicalResources(
        grid, cfg, elev, land, tec, clim, hyd, surface,
        glaciation=glacial).run())

    # Sand seas: where the seasonal winds pile the desert's loose sand, and
    # the dunes they raise. A reading of the ground; only the surficial
    # cover is told, so the geology shows sand where the dunes are. The
    # world's natural regions follow, which tell a sand sea from a plain.
    step("dune fields and physiography: sand seas, dune types, and the world's natural regions")
    from .dune_fields import cover_sand
    land_job = chain(
        "goods", _products.sand_and_regions,
        dict(land=land, elevation=elev, aridity=aridity, canopy=canopy,
             biome_id=biome_id,
             season_winds=[(season["wind_u"], season["wind_v"])
                           for season in clim.seasons.values()],
             season_weights=getattr(clim, "season_weights", None),
             season_temperatures=[season["temperature"] for season in clim.seasons.values()],
             is_river=hyd.is_river, channel_regime=hyd.channel_regime_id,
             salt_pan=hyd.salt_pan, lake=hyd.lake, lake_regime=hyd.lake_regime_id,
             lithology_id=surface.lithology_id, surface_cover=surface.surface_cover_id,
             ice_fraction=clim.ice_fraction, temp_warmest=clim.temp_warmest,
             drainage_km2=hyd.drainage_km2),
        dict(moisture=aridity, temperature=clim.temp_annual, biome_id=biome_id,
             bedrock_id=getattr(surface, "bedrock_id", None),
             drainage_km2=getattr(hyd, "drainage_km2", None),
             is_river=getattr(hyd, "is_river", None),
             # A local rebuild divides again only the regions its edit reaches.
             held=getattr(ground, "held_regions", None)),
        getattr(ground, "saved_winds", None),
        readers.drift_table() if readers is not None else None)

    # Wild crops, natural regions and aquifers.
    #
    # These four stages were added to the build in Waves 3 and 4 and never to
    # the re-simulation, so every sculpt edit silently stripped their fields
    # out of world_data.npz and left aquifers.json, physiography.json and
    # domestication.json on disk describing the terrain the author had just
    # changed. Stale is worse than absent: the aquifer view still answered,
    # and answered about a world that no longer existed.
    step("biogeography and domestication: realms of wild life, and where farming could begin")
    from world.biogeography import read_lineage, unit_map
    from world.biogeography import published as _bio_published
    lineage = read_lineage(out_dir) if tec.foundation is not None else None
    foundation_fields = getattr(tec, "foundation_fields", None) if lineage else None
    bio_units = (unit_map(foundation_fields["plate_id"], foundation_fields["terrane_id"],
                          foundation_fields["crust_kind"], lineage["n_plates"])
                 if foundation_fields is not None else None)
    bio_lineage = lineage if foundation_fields is not None else None
    life_job = chain(
        "ground", _products.wild_life, land, elev,
        dict(aridity=aridity, biome_id=biome_id, units=bio_units, lineage=bio_lineage),
        dict(temp_annual=clim.temp_annual, temp_coldest=clim.temp_coldest,
             precip_mm=clim.precip_annual, moisture=aridity, biome_id=biome_id,
             soil_fertility=getattr(surface, "fertility", None),
             slope=getattr(hyd, "max_slope", None),
             held=getattr(ground, "held_crops", None)))

    step("aquifers: water-bearing bodies and their geometry")
    from world.aquifers import pluvial_strength
    from world.surface import BEDROCK_INDEX
    water_job = chain("ground", _products.ground_water, elev, land, dict(
        permeability=getattr(hyd, "substrate_permeability", None),
        storage_mm=getattr(hyd, "groundwater_storage_mm", None),
        bedrock_id=surface.bedrock_id, bedrock_index=BEDROCK_INDEX,
        recharge_mm=getattr(hyd, "groundwater_recharge_mm_yr", None),
        recharge_field=('groundwater_recharge_mm_yr' if
                        getattr(hyd, 'groundwater_flux_schema', None) == 1 else None),
        moisture=aridity,
        surface_water=(np.asarray(hyd.is_river, dtype=bool)
                       | np.asarray(hyd.lake, dtype=bool)),
        # A local rebuild holds the saved world's storage scale (world/local_rebuild.py).
        storage_scale_mm=getattr(ground, "aquifer_storage_scale_mm", None),
        held_ids=getattr(ground, "held_aquifer_ids", None),
        held_water=getattr(ground, "held_aquifer_water", None),
        # Fossil water under dry ground, from the world's wetter past, and
        # the faults it rises along.
        pluvial=pluvial_strength(cfg),
        fault_intensity=getattr(tec, "b_intensity", None)))

    resources = resources_job.result()
    biogeography, domestication = life_job()
    aquifers = water_job()
    step(f"  {len(biogeography['realms'])} realms of wild life")
    dunes, physiography = land_job()
    surface.surface_cover_id = cover_sand(surface.surface_cover_id,
                                          dunes["dune_type_id"])
    if pool is not None:
        pool.shutdown(wait=True)
    if physiography.get("local_rebuild"):
        step(f"  natural regions divided again around the edit: "
             f"{physiography['local_rebuild']['regions_divided_again']}; "
             f"kept as they were: {physiography['local_rebuild']['regions_kept']}")

    # What the rebuild reports about the simulated ground. None of it reads a
    # story pin, a name, the peoples or the written world, so it is measured
    # here, beside the world it describes.
    from .subcell import describe as _describe_detail
    from world.geosite_ground import plume_records as _plume_records
    published: Dict[str, Any] = {
        "aquifers": {key: value for key, value in aquifers.items()
                     if key not in ("aquifer_map", "depth_to_water_m",
                                    "saturated_thickness_m", "productivity_field",
                                    "aquifers")},
        "physiography": {key: value for key, value in physiography.items()
                         if key not in ("region_map", "regions")},
        "biogeographic_realms": _bio_published(biogeography),
        "igneous_provinces": [
            {key: value for key, value in province.items() if key != "xyz"}
            for province in getattr(tec, "igneous_provinces", [])],
        # The plumes behind the hotspot chains, so the volcano records
        # (world/geosites.py) can draw their tracks; read-only.
        "mantle_plumes": _plume_records(tec),
        # Declared, not silent: a reader should never mistake a drawn
        # shoreline for a resolved one.
        "data_map_detail": _describe_detail(
            getattr(cfg, "data_map_detail_scale", 1),
            getattr(cfg, "data_map_coast_detail", 0.0)),
        "climate_zones": climate_zone_report,
        "climate_coupling": climate_coupling,
        "ridge_skeleton": ridge_analysis["report"],
        "surface_geology": surface.summary,
        "glacial_history": glacial.summary,
        "terrain_protection": (terrain_protection.report(grid)
                               if terrain_protection is not None else None),
        "geological_resources": resources.summary,
    }
    if getattr(ground, "island_families", None):
        published["island_families"] = ground.island_families
    if getattr(ground, "candidate_report", None):
        key = "workshop_shape" if "faces" in ground.candidate_report else "candidate_shape"
        published[key] = ground.candidate_report
    if coastal_erosion_report:
        published["coastal_erosion"] = coastal_erosion_report
    if delta_report:
        published["delta_building"] = delta_report
    coastal_forms_report = getattr(ground, "coastal_forms_report", None)
    if coastal_forms_report:
        published["coastal_forms"] = coastal_forms_report
    coastal_deposits_report = getattr(ground, "coastal_deposits_report", None)
    if coastal_deposits_report:
        published["coastal_deposits"] = coastal_deposits_report
    if dunes["report"]["erg_km2"] > 0:
        published["dune_fields"] = dunes["report"]
    if ground_surface is not None:
        published["desert_ground"] = {
            "air": sand_air_report,
            "regions": _sand_report(grid, ground_surface, region_briefs)}
    atomic_write_json(os.path.join(out_dir, "climate_coupling.json"), climate_coupling)
    from .tectonic_provenance import write_tectonic_provenance
    published["tectonic_provenance"] = write_tectonic_provenance(
        out_dir, grid, tec, elev, land)
    published["terrain_import"] = (terrain_import.report
                                   if terrain_import is not None else None)
    from .orbit import write_orbital_provenance
    published["orbital_forcing"] = write_orbital_provenance(
        out_dir, clim, hyd.tides)
    from .moisture import write_moisture_provenance
    published["moisture_provenance"] = write_moisture_provenance(out_dir, clim)
    if tec.foundation is not None:
        published["geologic_foundation"] = {
            "selected_age_myr": tec.foundation_selected_age_myr,
            "source_seed": tec.foundation.manifest.get("seed"),
            "phase": tec.foundation.manifest.get("phase"),
            "plate_count": len(tec.plates),
            "sutured_plate_group_count": int(len(np.unique(
                tec.foundation_plate_group_id))),
            "manifest": "geologic_foundation.json",
            "data": "geologic_foundation.npz",
            # The supercontinents the history held before this era, named,
            # for the lore's deep past (world/lore.py).
            **({"past_geography": tec.foundation.manifest["past_geography"]}
               if tec.foundation.manifest.get("past_geography") else {}),
        }

    return SimpleNamespace(
        resumed=False, tec=tec, clim=clim, glacial=glacial, hyd=hyd,
        elev=elev, land=land, biome_id=biome_id, canopy=canopy,
        **({"biome_author": biome_author} if biome_author is not None else {}),
        aridity=aridity, soil_water=soil_water, ground_surface=ground_surface, dunes=dunes,
        surface=surface, resources=resources, domestication=domestication,
        biogeography=biogeography,
        physiography=physiography, aquifers=aquifers,
        ridge_analysis=ridge_analysis, frame_record=frame_record,
        seam_shift=seam_shift, feature_edit_report=feature_edit_report,
        published=published, **signature_ground)


#: Why a whole rebuild could not seat a previous realm again
#: (Settlements.realms_ended), as the rebuild log says it.
REALM_ENDED_REASONS = {
    "land": "its land is gone",
    "town": "no town stands on its land",
    "shared": "its capital now shares ground with another",
}


def _realms_ended_text(ended, names_before: Optional[Mapping[str, Any]]) -> str:
    """The ended realms by their previous names, each with why."""
    names = ((names_before or {}).get("names") or {}).get("realms") or {}
    return ", ".join(f"{names.get(row['id']) or row['id']} ({REALM_ENDED_REASONS[row['reason']]})"
                     for row in ended)


def _saved_realms(out_dir: str, shape) -> Optional[np.ndarray]:
    """The saved world's realm raster, or None when there is none on this grid."""
    try:
        with np.load(os.path.join(out_dir, "world_data.npz")) as saved:
            if "realm" not in saved.files:
                return None
            realm = np.asarray(saved["realm"])
    except (OSError, ValueError, EOFError, zipfile.BadZipFile, zlib.error):
        return None
    return realm if realm.shape == tuple(shape) else None


def _simulate_peoples(ctx: SimpleNamespace, terrain: SimpleNamespace) -> SimpleNamespace:
    """Hearths, towns, the impossible layer, roads and realms on the ground.

    ``terrain`` is :func:`_simulate_terrain`'s ground, simulated now or read
    back from the terrain checkpoint when only the peoples changed.
    """
    from . import name_continuity as _continuity
    cfg, grid, out_dir = ctx.cfg, ctx.grid, ctx.out_dir
    step = ctx.step
    overrides_data = ctx.overrides_data
    names_before = ctx.names_before
    story_cfg, story_seed = ctx.story_cfg, ctx.story_seed
    tec, clim, glacial, hyd = terrain.tec, terrain.clim, terrain.glacial, terrain.hyd
    elev, land, biome_id = terrain.elev, terrain.land, terrain.biome_id
    canopy, aridity = terrain.canopy, terrain.aridity
    surface, resources = terrain.surface, terrain.resources
    domestication = terrain.domestication
    feature_removals = overrides_data.get("feature_removals", [])
    feature_edit_report = {
        "requested": len(enabled_operations(feature_removals)),
        "hydrology": terrain.feature_edit_report["hydrology"],
        "ecology": terrain.feature_edit_report["ecology"],
        "civilization": [],
        "fantasy": [],
        "settlement": [],
    }

    # Re-simulation must preserve both pinned homelands and per-realm language
    # intent. Rebuild the same anchors as first generation against the changed
    # ground before selecting hearths.
    from .nation_brief import Ground as NationGround
    from .nation_brief import anchors as nation_anchors, load_roster
    from .nation_brief import unhomed_realms as _unhomed_realms
    from .biomes import BIOME_NAMES
    nation_brief = load_roster(out_dir)
    from .drawn_rivers import (
        drawn_cities_from_recipe, drawn_realms_from_recipe, town_anchors,
    )
    drawn_cities = drawn_cities_from_recipe(out_dir)
    drawn_realms = drawn_realms_from_recipe(out_dir)
    # A realm whose border was traced on a saved world (the Sculptor's Realm
    # tool writes it onto the realm roster) holds the ground inside it, as a
    # border drawn on the blank canvas does.
    traced = {str(realm.get("name") or "").strip().lower() for realm in drawn_realms}
    # Its colour is the one the author chose, else the canvas's first: the
    # realm's maps read it from the roster (world/nations.author_colours).
    drawn_realms += [
        {"name": realm["name"], "colour": realm.get("colour") or "#e4b85f",
         "points": realm["border"]}
        for realm in nation_brief.get("realms") or []
        if realm.get("border") and str(realm.get("name") or "").strip().lower() not in traced]
    brief_anchors = []
    ground = None
    held = getattr(ctx, "held_peoples", None)
    if nation_brief.get("realms") or drawn_cities:
        pre_civ = Civilization(
            grid, cfg, elev, land, clim, hyd, biome_id, canopy, aridity,
            surface=surface, resources=resources, groundwater=terrain.aquifers, held=held)
        pre_civ.score()
        ground = NationGround(
            grid, land, suitability=pre_civ.suitability,
            biome_id=biome_id, biome_names=BIOME_NAMES,
            resource=getattr(resources, "prospectivity", None))
        if nation_brief.get("realms"):
            brief_anchors = nation_anchors(nation_brief, ground)
            step(f"  realm roster: {len(nation_brief['realms'])} realms, "
                 f"{len(brief_anchors)} homelands pinned")
        if drawn_cities:
            primary_capitals = [
                realm.get("capital") for realm in nation_brief.get("realms", [])
                if realm.get("capital")]
            brief_anchors += town_anchors(
                drawn_cities, ground, primary_capitals=primary_capitals,
                taken=[anchor["index"] for anchor in brief_anchors])

    # 6. Civilization, then fantasy (so blight can tax travel), then roads
    restored = getattr(ctx, "resume_stage", None)
    if restored not in ("civ", "fant"):
        step("civilisation: suitability and hearth selection", phase="civilisation")
    # A whole rebuild holds each settlement where it stood unless its ground
    # really changed: the places name continuity keeps the names of.
    standing = (_continuity.previous_cells(names_before, grid)
                if _continuity.applies(names_before, story_seed) else None)
    # The author's dams and the reservoirs they hold back on this ground
    # (world/dams.py): no town is sited under the water and no road crosses it.
    from .dams import lay_dams, report_author_dams, submerged as _submerged
    dam_works = lay_dams(grid, elev, land, hyd, feature_removals, clim)
    if dam_works.dams:
        _submerged(dam_works, out_dir)
        for number, dam in enumerate(dam_works.dams, 1):
            if dam.get("status") == "applied":
                drowned = dam.get("submerged") or []
                step(f"  dam {number}: a reservoir of {dam['area_km2']:,.0f} km² behind a crest at "
                     f"{dam['crest_m']:,.0f} m" + (f"; {len(drowned)} place{'s' if len(drowned) != 1 else ''} "
                                                   f"under the water move away" if drowned else ""))
            else:
                step(f"  dam {number} holds back no reservoir ({str(dam.get('status')).replace('_', ' ')})")
    from . import stage_points
    if restored in ("civ", "fant"):
        civ = ctx.resume_point.civ
    else:
        civ = Civilization(
            grid, cfg, elev, land, clim, hyd, biome_id, canopy, aridity,
            flooded=dam_works.mask,
            surface=surface, resources=resources, groundwater=terrain.aquifers,
            # Passed unconditionally, exactly as the build does. Civilization
            # itself checks `use_domestication_hearths` before letting it decide
            # anything, and duplicating that gate here is how the two paths drift.
            farming=domestication["farming_potential"],
            anchors=brief_anchors,
            adopt=_unhomed_realms(nation_brief, brief_anchors), held=held,
            previous=standing).run()
        stage_points.capture(ctx, "civ", SimpleNamespace(civ=civ), terrain)
    from .runaway_greenhouse import peoples_mode as _peoples_mode
    if _peoples_mode(cfg) != str(getattr(cfg, "civilisation", "full") or "full"):
        # Past the runaway-greenhouse edge (world/runaway_greenhouse.py).
        step("  the seas boiled away and no one could live here, so no peoples were placed")
    if (_peoples_mode(cfg) == "none"
            and (nation_brief.get("realms") or drawn_cities)):
        # "No peoples at all" promises to leave out what was drawn; it must
        # not do it without a word (the roster's report says so realm by realm).
        step(f"  Towns and settlements is set to no peoples at all, so the "
             f"{len(nation_brief.get('realms') or [])} realms and "
             f"{len(drawn_cities)} cities you drew or described were left out")
    feature_edit_report["civilization"] = apply_civilization_feature_changes(
        grid, civ, feature_removals)
    realm_removals = apply_realm_removals(grid, civ, feature_removals)
    # "Only the realms I draw": the model's hearths stay towns, not realms.
    realm_source = apply_realm_source(civ, cfg)
    if realm_source["stepped_down"] or (realm_source["source"] == "authored"
                                        and getattr(cfg, "civilisation", "full") != "none"):
        step(f"  only the realms you drew: {realm_source['kept']} kept, "
             f"{realm_source['stepped_down']} generated hearths are towns")
    step(f"  {len(civ.cradles)} cradles, {len(civ.secondary)} secondary centres")
    if drawn_cities:
        # How many of the cities drawn on the canvas stand where they were
        # drawn, measured on every build rather than only the first.
        from .drawn_rivers import write_placement_report
        placed = write_placement_report(
            out_dir, drawn_cities, civ, ground,
            roster=nation_brief if nation_brief.get("realms") else None,
            anchors=brief_anchors)
        stranded = placed["open_water_count"]
        step(f"  {placed['placed_count']} of {placed['count']} drawn cities "
             f"stand where they were drawn"
             + (f"; {placed['moved_count']} sit further off than a cell"
                if placed["moved_count"] else "")
             + (f"; {stranded} were drawn in open water" if stranded else "")
             + (f"; {placed['unplaced_count'] - stranded} found no settlement"
                if placed["unplaced_count"] - stranded else ""))
    # The placement's own order, before keep_places renumbers it: what a later
    # rebuild of the same ground would start from.
    placed_order = {attribute: list(getattr(civ, attribute, None) or [])
                    for _prefix, attribute in _continuity.SETTLEMENT_LISTS}
    # A settlement that is still the same place keeps its number, so what
    # the author keyed by id stays on it (world/name_continuity.py).
    continuing = _continuity.applies(names_before, story_seed)
    settlement_order = (_continuity.keep_places(names_before, civ, grid, float(cfg.radius_km))
                        if continuing else None)
    if settlement_order:
        step(f"  settlements kept their numbers: {settlement_order['kept']} "
             f"of {settlement_order['of']}")
    # Who can reach whom across the sea: the shores whose peoples grow their
    # own tongues, and the worlds an ocean divides. The sea lanes, the names
    # and the lore all read this one map (world/contact.py).
    from .contact import build_contact
    civ.contact = build_contact(grid, land, cfg, civ)
    if civ.contact.mode != "connected":
        divide = civ.contact.narrowest_divide_km()
        step(f"  contact between continents: {civ.contact.mode.replace('_', ' ')}; "
             + (f"{civ.contact.worlds} inhabited worlds, at least {divide:,.0f} km of "
                f"ocean apart" if civ.contact.divided else
                "no ocean here is wide enough to divide the peoples, so all are in contact"))

    # Fantasy reads just the ordered hearth and secondary cells. Moving a
    # town can keep it, moving a capital must recalculate the affected magic.
    hearths = tuple(tuple((c["row"], c["col"]) for c in rows)
                    for rows in (civ.cradles, civ.secondary))
    magic = ctx.resume_point.magic if restored == "fant" else None
    if magic is not None and magic.hearths == hearths:
        fant, feature_edit_report["fantasy"] = magic.fant, magic.report
        if fant is not None:
            fant.civ = civ
    else:
        fant = None
        if cfg.fantasy_enabled:
            step("the impossible layer", phase="fantasy")
            # A local rebuild places each place of power outside the area again
            # from its saved draws (world/local_peoples.py).
            layout = getattr(held, "fantasy_layout", None) if held is not None else None
            fant = Fantasy(grid, story_cfg, elev, land, clim, hyd, biome_id, canopy,
                           aridity, civ, np.random.default_rng(story_seed + 4242), tec=tec,
                           held=(held.region, layout) if layout else None).run()
            if held is not None:
                step(f"  places of power outside the area around the edit stand as they were; "
                     f"{len(fant.resited)} sited again" if layout else
                     "  places of power are sited again over the whole world: the saved world "
                     "does not record how they were drawn")
                held.resited_places = list(fant.resited) if layout else None
        feature_edit_report["fantasy"] = apply_fantasy_feature_changes(
            grid, land, fant, feature_removals)

        stage_points.capture(ctx, "fant", SimpleNamespace(
            hearths=hearths, fant=fant, report=feature_edit_report["fantasy"]), terrain)

    step("roads, realms", phase="settlement")
    settle = Settlements(grid, cfg, elev, land, hyd, biome_id, civ,
                         fantasy=fant, surface=surface,
                         drawn_realms=drawn_realms,
                         zones=isolated_zones(tec))
    settle.held = held
    # How the roster's realms claim ground: strength, naval reach and
    # natural borders, where the author set them (world/nation_brief.py).
    from .nation_brief import powers_by_id, powers_by_realm
    settle.realm_powers = powers_by_id(nation_brief)
    # And the generated realms', by the realm id they had when the author
    # set them: a founding hearth is the capital the names pair it with.
    settle.realm_id_powers = powers_by_realm(
        read_json(os.path.join(out_dir, "lore_overrides.json"), {}) or {})
    if continuing and settle.realm_id_powers:
        settle.previous_capitals = {
            int(new[1:]) - 1: old for new, old in (settlement_order or {}).get("pairs", {}).items()
            if new[:1] == "C" and old[:1] == "C"}
    configure_route_feature_changes(grid, settle, feature_removals)
    settle.reservoir_mask = dam_works.mask
    # The roads the author drew with the Sculptor's Road tool: author canon,
    # built as drawn on every rebuild, with generated roads or without.
    configure_author_roads(settle, feature_removals)
    # The walls the author drew with the Wall tool, laid as drawn.
    from .walls import configure_author_walls, report_author_walls
    configure_author_walls(settle, feature_removals)
    # The canals the author cut with the Road tool: sea to the lanes.
    from .canals import configure_author_canals, report_author_canals
    configure_author_canals(settle, feature_removals)
    if continuing:
        settle.previous_seats = ((names_before or {}).get("sites") or {}).get("realm_seats") or {}
        # The grid they were placed on: an upgrade matches on the coarser one.
        settle.previous_seat_rows = _continuity.previous_grid_rows(names_before)
        # And the ground each realm held, where a realm whose capital is
        # gone seats its strongest remaining town.
        settle.previous_realm = _saved_realms(out_dir, land.shape)
        settle.previous_hearths = _continuity.fallen_hearths(
            names_before, (settlement_order or {}).get("pairs") or {}, len(civ.cradles))
    from .stage_checkpoint import cache_dir
    from .transport_routing import SEA_LANE_MEMO
    settle.lane_memo_path = os.path.join(cache_dir(out_dir), SEA_LANE_MEMO)
    settle.run()
    from .trade_features import apply_promotions
    apply_promotions(settle)
    # The roads in, each place grows by its roads and river crossing; the
    # roads were laid and ranked between the places as the ground peopled
    # them, and all that follows reads the grown figure
    # (world/settlement_population.py grow_at_crossroads).
    from .settlement_population import grow_at_crossroads
    grown_places = grow_at_crossroads(grid, hyd, elev, land, civ, settle,
                                      sites=getattr(civ, "_sites", None))
    if grown_places:
        step(f"  {grown_places} places grew where their roads meet or cross a river")
    # Kept beside the checkpoints once the world is written (_publish_world),
    # never in them.
    ctx.lane_memo = settle.__dict__.pop("lane_memo_found", None)
    del settle.lane_memo_path
    feature_edit_report["settlement"] = (
        report_route_feature_changes(settle, feature_removals)
        + report_author_roads(settle, feature_removals)
        + report_author_walls(settle, feature_removals)
        + report_author_canals(settle, feature_removals)
        + report_author_dams(dam_works, feature_removals)
        + realm_removals
        + apply_realm_feature_changes(
            grid, land, settle, feature_removals))

    drawn_count = sum(1 for key in getattr(settle, "road_drawn", []) or [] if key)
    step(f"  {len(settle.roads)} roads"
         + (f", {drawn_count} of them yours" if drawn_count else ""))
    from .route_repair import log_lines as _route_mends
    for line in _route_mends(feature_edit_report["settlement"]):
        step(line)
    drawn_lanes = sum(1 for key in getattr(settle, "sea_lane_drawn", []) or [] if key)
    if drawn_lanes:
        step(f"  {len(settle.sea_lanes)} sea lanes, {drawn_lanes} of them yours")
    rails = len(getattr(settle, "railways", []) or [])
    if rails:
        step(f"  {rails} railway{'s' if rails != 1 else ''} you drew")
    river_svcs = len(getattr(settle, "river_services", []) or [])
    if river_svcs:
        step(f"  {river_svcs} river service{'s' if river_svcs != 1 else ''}")
    walls = len(getattr(settle, "walls", []) or [])
    if walls:
        step(f"  {walls} wall{'s' if walls != 1 else ''} you drew")
    for index, through in enumerate(getattr(settle, "canal_lanes", None) or []):
        saved = [row["km_without"] - row["km"] for row in through if row["km_without"] is not None]
        step(f"  canal {index + 1}: {len(through)} sea lane{'s' if len(through) != 1 else ''} "
             f"sail through it" + (f", the longest saving {max(saved):,.0f} km" if saved else ""))
    for kept, switch, setting, noun in (
            (settle.author_roads, "drawn_roads", "Roads is set to no roads", "road"),
            (getattr(settle, "author_sea_lanes", []), "drawn_sea_lanes",
             "Sea lanes is set to no sea lanes", "sea lane")):
        if kept and not getattr(cfg, switch, True):
            step(f"  {setting}, so your {len(kept)} {noun}{'s' if len(kept) != 1 else ''} "
                 f"{'were' if len(kept) != 1 else 'was'} left out")
    if held is not None:
        kept = held.report(civ, settle)
        step(f"  outside the area around the edit {kept['settlements_kept']} settlements, "
             f"{kept['roads_kept']} roads and {kept['realms'] - kept['realms_redrawn']} of "
             f"{kept['realms']} realms stand as they were; {kept['settlements_placed_again']} "
             f"settlements were placed again")
        solves = ((terrain.published.get("local_rebuild") or {}).get("solves") or [])
        if solves:
            solves[-1]["peoples"] = kept
    # The sites the next rebuild will hold, and whether it would choose them
    # again: only then does a checkpoint answer it (stage_checkpoint._fixed_point).
    civ.standing_next = _continuity.standing_cells(grid, civ)
    civ.settled = civ.settles(civ.standing_next)
    from .domestication import summarise as _summarise_domestication
    published: Dict[str, Any] = {
        "domestication": {key: value for key, value in dict(
            _summarise_domestication(domestication),
            influenced_hearths=bool(cfg.use_domestication_hearths)).items()
            if key not in ("centres", "crops")},
        **terrain.published}

    from .health import build_simulation_health
    from .health_places import UNKNOWN, author_ground
    # A rebuild that did not read the import again (a local one, or one that
    # kept the ground) reads where the sheet lies from its recipe.
    author = author_ground(
        cfg, out_dir, land, coverage=getattr(ctx, "import_coverage", UNKNOWN),
        preserved=getattr(getattr(ctx, "terrain_protection", None), "mask", None))
    health = build_simulation_health(
        grid, cfg, elevation=elev, land=land, climate=clim,
        hydrology=hyd, civilization=civ, settlement=settle,
        biome_id=biome_id, tectonics=tec,
        tectonic_provenance=published["tectonic_provenance"], author=author)

    return SimpleNamespace(
        resumed=False, tec=tec, clim=clim, glacial=glacial, hyd=hyd,
        elev=elev, land=land, biome_id=biome_id, canopy=canopy,
        aridity=aridity, soil_water=terrain.soil_water, ground_surface=terrain.ground_surface,
        dunes=terrain.dunes, surface=surface, resources=resources,
        domestication=domestication, biogeography=terrain.biogeography,
        civ=civ, fant=fant, settle=settle,
        nation_brief=nation_brief, physiography=terrain.physiography,
        aquifers=terrain.aquifers, ridge_analysis=terrain.ridge_analysis,
        frame_record=terrain.frame_record, seam_shift=terrain.seam_shift,
        feature_edit_report=feature_edit_report, continuing=continuing, dam_works=dam_works,
        settlement_order=settlement_order, placed_order=placed_order,
        published=published, health=health,
        **{name: getattr(terrain, name) for name in SIGNATURE_GROUND_FIELDS if hasattr(terrain, name)},
        terrain_resumed=bool(terrain.resumed),
        terrain_kept=getattr(terrain, "kept", None))


@memoized_components
def _publish_world(ctx: SimpleNamespace, sim: SimpleNamespace) -> Dict[str, Any]:
    # Every stage picture drawn beside the simulation (world/live_preview.py)
    # is on disk before publication writes the world.
    from .live_preview import flush as _flush_pictures
    _flush_pictures(ctx.out_dir)
    ctx.drawn_beside = []
    #: What a failure must end before the folder is put back.
    ctx.unfinished = []
    try:
        from .population import publication_references
        with publication_references():
            return _publish(ctx, sim)
    except BaseException:
        for end in ctx.unfinished:
            end()
        raise
    finally:
        # Work drawn on a worker beside the rest (the city plans) is done
        # before this returns or fails: nothing writes into the world after.
        for wait in ctx.drawn_beside:
            wait(quiet=True)
        del ctx.drawn_beside, ctx.unfinished


#: What a drawing done beside the build is allowed to add to it, unless the
#: call says: the city plans' sheets and their resampling at Quick and Full.
DRAWN_BESIDE_BYTES = 512 * 1024 ** 2


def _drawn_beside(ctx: SimpleNamespace, draw: Callable[..., Any], *args, log=None,
                  room: int = DRAWN_BESIDE_BYTES, **kwargs):
    """``draw(*args, **kwargs)`` on a worker thread; a call that waits for it.

    ``log``, when given, is passed on as ``draw``'s own; the waiting call
    returns the result (or raises the error) and replays those log lines in
    order, on the caller's thread. Low memory, any run held to one worker,
    and a machine without ``room`` to spare beyond the build's reserve draw
    in place: the drawing waits its turn rather than stacking on the build.
    """
    from .generation_performance import artwork_workers, current_limit, worker_limit
    if log is not None:
        kwargs["log"] = log
    limit = current_limit()
    if limit <= 1 or artwork_workers(2, room) < 2:
        result = draw(*args, **kwargs)
        return lambda quiet=False: result
    import contextvars
    from .generation_performance import SidePool
    lines: List[str] = []
    if log is not None:
        kwargs["log"] = lines.append

    def scoped():
        # The run's policy is this thread's; the worker keeps it.
        with worker_limit(limit):
            return draw(*args, **kwargs)
    pool = SidePool(max_workers=1, thread_name_prefix="drawn-beside")
    job = pool.submit(contextvars.copy_context().run, scoped)
    pool.shutdown(wait=False)

    def wait(quiet=False):
        try:
            return job.result()
        except BaseException:
            if quiet:
                return None
            raise
        finally:
            for line in lines:
                log(line)
            lines.clear()
    ctx.drawn_beside.append(wait)
    return wait


def _waited(wait: Callable[[], Any], quiet: bool) -> None:
    """``wait()``, its error raised unless ``quiet``."""
    try:
        wait()
    except BaseException:
        if not quiet:
            raise


def _publish(ctx: SimpleNamespace, sim: SimpleNamespace) -> Dict[str, Any]:
    """Story pins, names, lore and every file the rebuild writes.

    ``sim`` is the simulated world, straight from :func:`_simulate_world`.
    """
    from . import name_continuity as _continuity
    from . import publication_work
    resumed = bool(sim.resumed)
    out_dir = o = ctx.out_dir
    early = _opens_on_map(ctx)
    # Local publication is checked while it can still fall back to the
    # whole world. Its markets must already describe the finished ground.
    local_map = early and getattr(ctx, "local_influence", None) is not None
    defer_goods = early and not local_map
    world_id, seed, preset = ctx.world_id, ctx.seed, ctx.preset
    cfg, grid, t_start = ctx.cfg, ctx.grid, ctx.t_start
    step, prog, build_timings = ctx.step, ctx.prog, ctx.build_timings
    overrides_data, previous_summary = ctx.overrides_data, ctx.previous_summary
    names_before = ctx.names_before
    story_cfg, story_seed = ctx.story_cfg, ctx.story_seed
    precommit_hold, register = ctx.precommit_hold, ctx.register
    cancel_callback, commit_callback = ctx.cancel_callback, ctx.commit_callback
    _write_author_edits = ctx.write_author_edits
    tec, clim, glacial, hyd = sim.tec, sim.clim, sim.glacial, sim.hyd
    elev, land, biome_id = sim.elev, sim.land, sim.biome_id
    canopy, aridity = sim.canopy, sim.aridity
    surface, resources = sim.surface, sim.resources
    civ, fant, settle = sim.civ, sim.fant, sim.settle
    nation_brief, physiography = sim.nation_brief, sim.physiography
    continuing, settlement_order = sim.continuing, sim.settlement_order
    # A prose link names a place by its page title. What each title named is
    # read now, before this rebuild writes anything, so the links can follow
    # their places once the rebuilt world is written (world/rebuild_follow.py).
    from . import rebuild_follow as _follow
    places_before = (_follow.place_index(out_dir)
                     if continuing and _follow.has_links(out_dir) else None)
    # The places as they stand, for the author's pages to say what this
    # rebuild changed under them. Only a world with pages of its author's.
    try:
        lore_watch_before = (_follow.lore_watch(out_dir)
                             if continuing and _follow.has_lore_pages(out_dir) else None)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        step(f"  your lore pages will not be told what this rebuild changed: {type(exc).__name__}: {exc}")
        lore_watch_before = None
    follow_pairs = None
    frame_record, published = sim.frame_record, sim.published
    feature_edit_report = sim.feature_edit_report
    region_briefs = overrides_data.get("region_briefs", [])
    from . import stage_checkpoint
    # The simulated world, held for the next rebuild. From here on the float
    # fields this function reads are at the archive's precision, so a rebuild
    # that resumes from the saved world draws exactly what this one does.
    simulation_kept = None
    if not resumed:
        from .population import prepare_simulation
        prepare_simulation(sim)
        try:
            simulation_kept = stage_checkpoint.capture(ctx, sim)
        except Exception as exc:  # a cache must never cost a rebuild
            step(f"  the simulated world was not kept for the next rebuild: {exc}")

    # The peoples' reference numbers read the ground, the towns and the roads,
    # all settled here: a reader works them out beside the naming.
    parcels_job = None
    if (getattr(ctx, "readers", None) is not None and not resumed
            and getattr(settle, "realm", None) is not None):
        from .population import simulation_ahead
        parcels_job = ctx.readers.submit("ground", "population", "parcel_reference", None,
                                         simulation_ahead(sim, seed, grid, float(cfg.radius_km)))

    # Placement needs only the archive fields and the delta arms, which
    # are final here. Run it beside naming. Pricing still reads the saved
    # archive and the finished roads, and only reuses an exact field match.
    archive = None
    placements = None
    if local_map and not resumed:
        from .deposits import placement_inputs, warm_placement
        from .generation_performance import artwork_workers, current_limit
        readers = getattr(ctx, "readers", None)
        room = int(cfg.width) * int(cfg.height) * 1600
        if current_limit() > 1 and (readers is not None or artwork_workers(2, room) > 1):
            # Which landmass each cell is on, saved with the archive.
            from .continents import landmass_labels
            sim.landmass_id = landmass_labels(grid, land)
            archive = _archive_members(cfg, sim)
            placed = placement_inputs(archive, cfg, getattr(hyd, "lake_routing", None))
            if readers is not None:
                # In the reader that prices the goods, which finds it there.
                readers.submit("goods", "deposits", "warm_placement", None, *placed)
            else:
                placements = _drawn_beside(ctx, warm_placement, *placed, room=room)

    # Inject custom Story Pins into fantasy regions
    custom_pois = overrides_data.get("custom_pois", [])
    custom_pois = enabled_operations(custom_pois)
    if custom_pois and fant:
        from .region_briefs import pin_place
        fant.regions.extend(pin_place(cpoi) for cpoi in custom_pois)

    # A drawn region becomes a place on the map, a page in the Compendium and an
    # entry in the gazetteer, carrying the author's own words as its lore.
    # It borrows the shape a story pin already has, so none of those three
    # had to learn what a described region is.
    from . import region_briefs as _region_briefs
    region_report = _region_briefs.report(region_briefs)
    # Whether each region that asked for a delta got one.
    delta_outcomes = (published.get("delta_building") or {}).get("requests") or {}
    for row in region_report["regions"]:
        outcome = delta_outcomes.get(row["id"])
        if outcome is not None:
            row["delta"] = dict(outcome)
            row["reading"] += _region_briefs.delta_sentence(outcome)
    if region_briefs:
        if fant is not None:
            described = _region_briefs.describe_regions(grid, region_briefs)
            fant.regions.extend(described)
            painted = _region_briefs.paint_fantasy(
                grid, fant.id_map, region_briefs, land=land)
            region_report["painted_cells"] = painted["cells"]
            for row in region_report["regions"]:
                step(f"  described region {row['id']}: {row['reading']}", phase="fantasy")
        else:
            # Without the fantasy layer there is nowhere to place them, and
            # saying so is better than dropping the author's sentences.
            region_report["unplaced"] = (
                "Magical anomalies are switched off for this world, so described "
                "regions are kept as written but not placed on the map.")

    # The realm roster against the world this build made: which of its
    # realms it could satisfy, and the roster's own names locked before
    # anything is named, so every map, export and page agrees.
    brief_report = None
    if nation_brief.get("realms"):
        from .biomes import BIOME_NAMES
        from .nation_brief import Ground as _Ground, name_locks, reconcile
        from .runaway_greenhouse import peoples_mode
        from .naming import load_name_choices as _load_choices
        from .naming import save_name_choices as _save_choices
        brief_report = reconcile(nation_brief, _Ground(
            grid, land, suitability=civ.suitability, biome_id=biome_id,
            biome_names=BIOME_NAMES,
            resource=getattr(resources, "prospectivity", None),
            fantasy=getattr(fant, "intensity", None)),
            founded=[record.get("nation_realm_id") for record in civ.cradles
                     if record.get("nation_realm_id")],
            unfounded_reason=(Text("Realms & settlements is set to no peoples at all")
                              if getattr(cfg, "civilisation", "full") == "none"
                              else Text("No one could live on a world whose seas boiled away")
                              if peoples_mode(cfg) == "none" else ""))
        atomic_write_json(os.path.join(out_dir, "nation_brief_report.json"), brief_report)
        step(f"  realm roster checked: {brief_report['counts']['satisfied']} satisfied, "
             f"{brief_report['counts']['compromised']} compromised, "
             f"{brief_report['counts']['impossible']} impossible")
        choices = _load_choices(out_dir)
        choices["entities"].update(name_locks(nation_brief)["entities"])
        _save_choices(out_dir, choices)
        if precommit_hold is not None:
            precommit_hold.wrote("name_choices.json")

    # 8. Naming & Lore Forge
    step("naming the world", phase="names")
    from .manifest import load_manifest
    creation_key = (load_manifest(out_dir) or {}).get("creation_name_key", 0)
    # A local rebuild: every hearth keeps the tongue it spoke
    # (world/local_peoples.py).
    held_peoples = getattr(ctx, "held_peoples", None)
    from .lore_override import get_lore_overrides as _lore_overrides
    # The languages the author chose for nations (world/realm_tongues.py).
    realm_tongues = _lore_overrides(out_dir).get("realm_tongues") or {}
    forge = NameForge(grid, cfg, civ, story_seed, nation_brief=nation_brief,
                      world_key=creation_key,
                      held_languages=(held_peoples.languages()
                                      if held_peoples is not None else None),
                      realm_tongues=realm_tongues)
    forge.draft_memo = name_drafts(ctx)
    from .publication_cache import ResultMemo
    forge.choice_memo = ResultMemo(out_dir, 'name-results', identity=forge.draft_memo.identity)
    from world.physiography import name_regions, region_anchors
    # A natural region that is still the same ground keeps its number and its
    # name, as a settlement does (world/name_continuity.keep_regions). It is
    # renumbered here, before anything reads the regions; it is named last.
    region_order = (_continuity.keep_regions(out_dir, physiography)
                    if continuing else None)
    # The regions have the numbers the archive saves; nothing after this
    # changes a field of it. A local rebuild with cores to spare compresses it
    # beside the naming, and puts it in place at the commit point.
    staged = (_stage_archive(ctx, archive, simulation_kept, getattr(sim, "terrain_kept", None))
              if archive is not None and getattr(ctx, "readers", None) is not None and cfg.save_npz else None)
    from .lore_override import get_lore_overrides, rename_regions
    # Every river whose valley the sea drowned is named, so its firth or ria
    # carries a real river's name (world/geosite_shaped.py).
    from .coastal_forms import drowned_rivers
    _pre = measure_only(grid, cfg, tec, clim, hyd, civ, elev, land, biome_id, aridity, fantasy=fant,
                        drowned=drowned_rivers(grid, hyd, land, published.get("coastal_forms")))
    # A feature that is still the same one keeps its number, as a settlement
    # does; the order its number now points at travels with the names.
    feature_order = (_continuity.keep_features(names_before, _pre, grid, float(cfg.radius_km))
                     if continuing else None)
    named = forge.name_world(_pre, hyd, fantasy=fant, settle=settle)
    if getattr(settle, "capital_moves", None):
        named["capital_moves"] = dict(settle.capital_moves)
    # An imported map that was saved with a name names its world; the
    # author's own rename, a lore override, still comes after it.
    from .imported_structure import world_name as _imported_world_name
    if _imported_world_name(out_dir):
        named["world"] = _imported_world_name(out_dir)
    elif creation_key and not continuing and not get_lore_overrides(out_dir)["renames"].get("world"):
        from .creation_names import reserve_generated_name
        named["world"] = reserve_generated_name(out_dir, named["world"])
    if feature_order and feature_order["order"]:
        named["feature_order"] = feature_order["order"]
    name_sites = _continuity.current_sites(grid, _pre, civ, named, fant, settle)
    author_carry = None
    if continuing:
        if feature_order["of"]:
            step(f"  features kept their numbers: {feature_order['kept']} of {feature_order['of']}")
        if region_order["of"]:
            step(f"  natural regions kept their numbers: {region_order['kept']} of {region_order['of']}")
        reserve, redraw = _continuity.forge_hands(forge)
        kept = _continuity.carry(
            names_before, named, name_sites, radius_km=float(cfg.radius_km),
            settlement_reach=_continuity.settlement_reach_km(grid, float(cfg.radius_km), names_before),
            settlement_pairs=settlement_order["pairs"], feature_pairs=feature_order["pairs"],
            redraw=redraw, reserve=reserve, spoken=_continuity.carried_tongues(names_before, forge),
            retongued=_continuity.retongued(names_before, forge),
            # Read past the checkpoint's shell: a rebuild resumed after the
            # simulation seated no realms, so none moved or ended in it.
            seat_moves=vars(settle).get("seat_successors"))
        ended = _realms_ended_text(vars(settle).get("realms_ended") or (), names_before)
        if ended:
            step(f"  realms this rebuild could not keep: {ended}")
        if region_order["of"]:
            kept["pairs"]["regions"] = dict(region_order["pairs"])
        held, total = sum(kept["carried"].values()), sum(kept["of"].values())
        step(f"  names kept where their places stayed: {held} of {total}"
             + (f"; {kept['redrawn']} redrawn to avoid a repeat" if kept["redrawn"] else ""))
        # What the author keyed by id follows its place; what was written for
        # a place the rebuild did not find goes to the released-names review.
        author_carry = _continuity.carry_author_data(out_dir, kept["pairs"], names_before,
                                                     hold=precommit_hold, power_rows=(
                                                         previous_summary.get("places_of_power") or [],
                                                         getattr(fant, "regions", None) or []))
        if author_carry["moved"]:
            step(f"  {len(author_carry['moved'])} of your names or notes followed their place "
                 f"to its new number: {', '.join(author_carry['moved'][:12])}"
                 + (" …" if len(author_carry["moved"]) > 12 else ""))
        released = [f"{row['bucket']}:{row['feature_id']} ({row['name']})"
                    for row in author_carry["released_names"]]
        released += [f"{row['section']} {row['bucket']}:{row['feature_id']}"
                     + (f" ({row['name']})" if row.get("name") else "")
                     for row in author_carry["released_entries"]]
        if released:
            step(f"  {len(released)} of your names or notes were written for a place this rebuild "
                 f"did not find; they are held in the naming studio, under Released in a rebuild, "
                 f"to give to another place: {', '.join(released[:12])}"
                 + (" …" if len(released) > 12 else ""))
        follow_pairs = kept["pairs"]
        _follow_marks_and_regions(ctx, sim, kept["pairs"], name_sites, named)
    # The natural regions are named last, in the language spoken where they
    # sit. Every name drawn enters the record later draws avoid, so a region
    # merged or split by a rebuild or a model change, named any earlier,
    # renamed hundreds of unrelated places. A region whose name another
    # feature holds is named again; the other feature keeps its own.
    # Each is drawn from its own ground, not its number, so a region gained
    # or lost does not rename the regions whose ground stayed.
    anchors = region_anchors(physiography["regions"], physiography["region_map"])
    if cfg.real_earth == "observed":
        from .observed_names import regional_names
        regional_names(physiography,grid)
    else:
        name_regions(forge, physiography["regions"], anchors)
    paired = bool(region_order and region_order["pairs"])
    _continuity.carry_region_names(names_before if paired else None, physiography["regions"],
                                   region_order["pairs"] if paired else {}, forge,
                                   retongued=paired and _continuity.retongued(names_before, forge),
                                   taken=_continuity.names_in_use(named), anchors=anchors)
    # The author's region renames, read after the carry above has moved each
    # one to its region's number (or released it with the region).
    rename_regions(physiography["regions"],
                   (get_lore_overrides(out_dir).get("renames") or {}).get("regions"))
    # A town drawn on the canvas keeps its own name whether or not a realm was
    # drawn round it: with no realms the brief is empty, and the drawn towns
    # used to be named by the world like any other.
    pinned_towns = any(record.get("pinned_name") for record in
                       list(civ.secondary) + list(getattr(civ, "towns", [])))
    if nation_brief.get("realms") or pinned_towns:
        try:
            from .nation_brief import resolve_name_locks
            from .drawn_rivers import city_sites_from_recipe
            from .naming import load_name_choices as _load_choices
            from .naming import save_name_choices as _save_choices
            resolved = resolve_name_locks(
                nation_brief, civ.cradles, civ.secondary, getattr(civ, "towns", []),
                getattr(settle, "realm", None), city_sites_from_recipe(out_dir))
            if resolved["entities"]:
                choices = _load_choices(out_dir)
                choices["entities"].update(resolved["entities"])
                _save_choices(out_dir, choices)
                if precommit_hold is not None:
                    precommit_hold.wrote("name_choices.json")
        except Exception as exc:  # a lock must never fail a rebuild
            print(f"Warning: realm roster names were not locked: {exc}")
    # A realm name read off the author's map and accepted names the realm
    # the world grew under it (world/map_text.py).
    from .map_text import lock_realm_names
    realm_names_read = lock_realm_names(out_dir, getattr(settle, "realm", None))
    if realm_names_read["named"] or realm_names_read["unplaced"] or realm_names_read["taken"]:
        if precommit_hold is not None:
            precommit_hold.wrote("name_choices.json")
        step(f"  realm names read off the map: {len(realm_names_read['named'])} named their realm"
             + (f"; not over any realm: {', '.join(realm_names_read['unplaced'])}"
                if realm_names_read["unplaced"] else "")
             + (f"; a realm already named: {', '.join(realm_names_read['taken'])}"
                if realm_names_read["taken"] else ""))
    # Built islands are named after everything else, so adding one never
    # moves another place's name (world/built_islands.py).
    from . import built_islands as _built
    built_places = _built.places(grid, overrides_data.get("elevation_nudges", []), land=land)
    if built_places:
        named["built"] = forge.name_built(built_places)
        # Where each stands, as the seas carry their sites, so a plate can
        # letter it without reading the edit list.
        named["built_sites"] = [{"id": place["id"], "row": place["row"], "col": place["col"],
                                 "name": named["built"][place["id"]]}
                                for place in built_places]
    # The high ranges' summits, last of all, so naming them moves no other
    # place's name (world/names.py name_peaks). A summit whose range is the
    # same range keeps its name; a new summit's draw avoids the kept ones.
    if continuing:
        range_pairs = kept["pairs"].get("ranges") or {}
        old_peaks = (names_before.get("names") or {}).get("peaks") or {}
        reserve(old_peaks[old_id] for old_id in _continuity.summit_pairs(range_pairs).values()
                if isinstance(old_peaks.get(old_id), str))
    if cfg.real_earth == "named":
        from .real_earth import name_features
        name_features(grid, _pre, hyd, named)
    named.update(forge.name_peaks(_pre, named.get("ranges") or {}))
    if continuing and named.get("peaks"):
        summits_kept = _continuity.carry_peaks(
            names_before, named, range_pairs,
            spoken=_continuity.carried_tongues(names_before, forge),
            retongued=_continuity.retongued(names_before, forge))
        step(f"  summits kept their names with their ranges: {summits_kept} of {len(named['peaks'])}")
    if cfg.real_earth == "observed":
        from .observed_names import apply as apply_observed_names
        apply_observed_names(grid, _pre, hyd, named)
    if cfg.real_earth == "named":
        from .real_earth import (name_peaks as name_real_peaks,
                                 name_regions as name_real_regions,
                                 real_name_counts)
        name_real_peaks(grid, _pre, named)
        name_real_regions(grid, physiography["regions"], anchors, named)
        named["real_earth_names"] = real_name_counts(named, physiography["regions"])
    _continuity.write_sites(out_dir, name_sites, story_seed, grid_rows=int(grid.h))
    from .naming import (write_name_registry, load_name_choices,
                         apply_name_choices)
    name_registry = write_name_registry(out_dir, named, story_seed)
    generated_names = named  # apply_name_choices returns a separate deep copy
    from .lore_override import save_generated_names
    save_generated_names(out_dir, generated_names)
    # A locked name carries its own meaning into every page and export, not
    # the generated name's (world/naming.py apply_name_meanings).
    named = apply_name_choices(named, load_name_choices(out_dir))
    from .lexicon import root_meanings
    from .naming import apply_name_meanings
    apply_name_meanings(named, load_name_choices(out_dir), root_meanings(out_dir))
    # A wall the author left unnamed takes a name in the world's old tongue;
    # the walls are saved for every map and page that reads them
    # (world/walls.py). A world with no wall writes nothing.
    from .walls import name_walls, write_saved_walls
    name_walls(settle, named, story_seed, out_dir)
    write_saved_walls(out_dir, settle, grid)
    # The canals the author cut and the lanes that sail them (world/canals.py);
    # a world with no canal writes nothing.
    from .canals import name_canals, write_saved_canals
    name_canals(settle, named.get("cities") or {})
    write_saved_canals(out_dir, settle, grid)
    # The dams and their reservoirs (world/dams.py). A rebuild that resumed
    # after the simulation did not lay them again and keeps the saved file.
    if hasattr(sim, "dam_works"):
        from .dams import name_dams, write_saved_dams
        name_dams(sim.dam_works, named.get("cities") or {}, named)
        write_saved_dams(out_dir, sim.dam_works)
        # For the maps drawn from the settlements below: each dam's line and
        # its reservoir's shore.
        settle.dam_points = [dam["points"] for dam in sim.dam_works.dams]
        settle.reservoir_masks = [dam["mask"] for dam in sim.dam_works.dams if dam.get("mask") is not None]
    if published["terrain_import"] is not None:
        # Drawn borders seeded realms; say how much of each the realm holds,
        # by the names the locks above put on the map.
        try:
            from .drawn_rivers import evaluate_realms_from_recipe
            _drawn_realms = evaluate_realms_from_recipe(
                out_dir, getattr(settle, "realm", None), named, land=land)
            if _drawn_realms is not None:
                published["terrain_import"]["drawn_realms"] = _drawn_realms
                atomic_write_json(f"{o}/terrain_import.json", published["terrain_import"])
                _at_sea = _drawn_realms["open_water_count"]
                step(f"  drawn borders: {_drawn_realms['honoured_count']} of "
                     f"{_drawn_realms['count']} held by the realm drawn there"
                     + (f"; {_at_sea} enclose no land and cannot be held"
                        if _at_sea else ""))
        except Exception as exc:  # a report must never fail a build
            print(f"Warning: drawn borders were not evaluated: {exc}")
    # Deferred publication rendering must describe this revision, not the
    # pre-sculpt world. Keep the lightweight linework/point source current
    # even when no illustrated plate exists yet. The Studio also reads
    # this source for the data maps drawn on first view.
    request = ctx.atlas_request
    if early and request["draw"]:
        request["later"] = True
    if early or not ctx.generation or request["draw"] or request["later"]:
        from .deferred_atlas import write_atlas_source
        write_atlas_source(out_dir, hyd, civ, settle, fant)

    step("measuring world and writing dossier", phase="dossier")
    # The dossier precedes LoreForge, whose immutable baseline must keep the
    # generated name. Its displayed world title still follows the author's
    # canonical choice, just as the final lore, maps and Library do.
    author_world_name = get_lore_overrides(out_dir).get("renames", {}).get("world")
    book_names = dict(named, world=author_world_name) if author_world_name else named
    stats = write_worldbook(grid, cfg, tec, clim, hyd, civ, elev, land,
                            biome_id, canopy, aridity, f"{out_dir}/WORLDBOOK.md",
                            fantasy=fant, settle=settle, names=book_names,
                            dunes=sim.dunes)
    # Which landmass each cell is on, saved with the archive, and each
    # continent's bounds (world/continents.py): what a continent map is
    # framed from. Read off the land the archive saves, so a local rebuild
    # keeps the two together.
    from .continents import continent_bounds, landmass_labels
    if archive is None:
        sim.landmass_id = landmass_labels(grid, land)
    stats["continent_bounds"] = continent_bounds(grid, sim.landmass_id, stats["landmasses"])
    stats["region_briefs"] = region_report
    if published.get("workshop_shape"):
        stats["workshop_shape"] = published["workshop_shape"]
    if published.get("candidate_shape"):
        stats["candidate_shape"] = published["candidate_shape"]
    if built_places:
        stats["built_islands"] = _built.summary_rows(built_places, named.get("built") or {})
    stats["climate_coupling"] = published["climate_coupling"]
    if published["climate_zones"]:
        stats["climate_zones"] = published["climate_zones"]
    if published.get("desert_ground"):
        stats["desert_ground"] = published["desert_ground"]
    if published.get("dune_fields"):
        stats["dune_fields"] = published["dune_fields"]
    if published.get("coastal_erosion"):
        stats["coastal_erosion"] = published["coastal_erosion"]
    if published.get("delta_building"):
        stats["delta_building"] = published["delta_building"]
    if published.get("coastal_forms"):
        stats["coastal_forms"] = published["coastal_forms"]
    if published.get("coastal_deposits"):
        stats["coastal_deposits"] = published["coastal_deposits"]
    # What a local rebuild solved again, and what it held (world/local_rebuild.py).
    if published.get("local_rebuild"):
        stats["local_rebuild"] = published["local_rebuild"]
    # The climate solved again on the kept terrain (world/climate_rebuild.py).
    if published.get("climate_rebuild"):
        stats["climate_rebuild"] = published["climate_rebuild"]
    stats["ridge_skeleton"] = published["ridge_skeleton"]
    stats["frame"] = frame_record
    stats["names"] = named
    from .codex import keep_city_page_ids
    keep_city_page_ids(stats, previous_summary, follow_pairs)
    if getattr(civ, "contact", None) is not None:
        stats["contact"] = civ.contact.summary()
    # How the ground was scored for the towns, which a local rebuild holds
    # (world/local_peoples.py).
    if getattr(civ, "scale", None):
        stats["suitability_scale"] = {key: list(value) for key, value in civ.scale.items()}
    # Every draw the places of power took, which a local rebuild holds.
    if getattr(fant, "layout", None):
        stats["impossible_layer"] = fant.layout
    stats["name_registry"] = name_registry
    stats["generation_intent"] = {
        "magic_source": cfg.magic_source,
        "magic_cost": cfg.magic_cost,
        "name_max_syllables": cfg.name_max_syllables,
        "name_apostrophe_policy": cfg.name_apostrophe_policy,
        "language_families": named.get("language_intent"),
    }
    stats["surface_geology"] = published["surface_geology"]
    stats["glacial_history"] = published["glacial_history"]
    if published["terrain_protection"] is not None:
        stats["terrain_protection"] = published["terrain_protection"]
    stats["geological_resources"] = published["geological_resources"]
    stats["feature_edits"] = feature_edit_report
    # LoreForge reads the described-realm count, so realms the author
    # described keep their long-form presentation in every build.
    if brief_report is not None:
        stats["nation_brief"] = {"counts": brief_report["counts"],
                                 "settled": brief_report["settled"],
                                 "realms_described": len(nation_brief["realms"])}
    stats["domestication"] = published["domestication"]
    stats["aquifers"] = published["aquifers"]
    stats["physiography"] = published["physiography"]
    stats["biogeographic_realms"] = published["biogeographic_realms"]
    stats["igneous_provinces"] = published["igneous_provinces"]
    stats["mantle_plumes"] = published.get("mantle_plumes") or []
    if published["data_map_detail"]:
        stats["data_map_detail"] = {
            "scale": int(cfg.data_map_detail_scale),
            "coast_detail": float(cfg.data_map_coast_detail),
            "note": published["data_map_detail"],
        }
    _run_extensions(ctx, stats, sim, named)
    stats["tectonic_provenance"] = published["tectonic_provenance"]
    if published["terrain_import"] is not None:
        stats["terrain_import"] = published["terrain_import"]
    stats["orbital_forcing"] = published["orbital_forcing"]
    stats["moisture_provenance"] = published["moisture_provenance"]
    if "geologic_foundation" in published:
        stats["geologic_foundation"] = published["geologic_foundation"]

    from .health import finish_simulation_health
    stats["simulation_health"] = finish_simulation_health(
        out_dir, sim.health, previous_report=ctx.previous_health,
        repair_attempts=ctx.repair_attempts)

    from .handbook import (build_handbooks, measure_natural_region_links,
                           measure_realm_geography)
    stats["realm_geography"] = measure_realm_geography(
        grid, land, elev, hyd, civ, settle, fant, biome_id, named,
        physiographic_region=physiography["region_map"],
        physiographic_regions=physiography["regions"])
    stats["natural_region_links"] = measure_natural_region_links(
        physiography["region_map"], physiography["regions"],
        stats["realm_geography"], stats.get("cradles") or [],
        stats.get("secondary_centres") or [], names=named, towns=stats.get("towns") or [])

    step("forging world lore, geopolitics, history, and Obsidian vault",
         phase="lore")
    lore_forge = LoreForge(story_seed, named, civ, hyd, fant, settle, stats,
                          nation_brief=nation_brief, publication_dir=out_dir)
    lore_data = lore_forge.generate_all_lore()
    # An author who brings their own lore gets names and territories, not
    # invented histories, faiths and governments.
    from .lore import apply_generated_lore_setting
    lore_data = apply_generated_lore_setting(lore_data, cfg)
    # Faiths an imported project brought are the author's, not suggestions,
    # so they stand whatever the lore setting says.
    from . import imported_structure
    imported_faiths = imported_structure.apply_religions(lore_data, out_dir)
    if imported_faiths:
        step(f"  {imported_faiths} religion{'' if imported_faiths == 1 else 's'} "
             "from the imported map")
    imported_peoples = imported_structure.apply_cultures(lore_data, out_dir)
    if imported_peoples:
        step(f"  {imported_peoples} culture{'' if imported_peoples == 1 else 's'} "
             "from the imported map")
    # The author's lore edits survive re-simulation too.
    from .lore_override import (get_lore_overrides, apply_lore_overrides, power_sheet_for,
                                save_generated_lore)
    save_generated_lore(out_dir, lore_data, generated_names=generated_names,
                        names_used=named)
    # Each realm divided among its towns, at the size the author asked for;
    # the files are written with the rest, below the commit line.
    from . import provinces
    from .names import installed_specs
    author_lore = get_lore_overrides(out_dir)
    # A local rebuild seats each realm among the towns it was seated among
    # while they stand on its ground, so its borders hold away from the edit;
    # a seat the rebuild moved or renumbered is followed to the town it is
    # now, as the author's names and arms for it are.
    saved_division = (provinces.read(out_dir) if getattr(ctx, "held_peoples", None) is not None
                      else None)
    seat_now = ({old: new for new, old in (follow_pairs.get("cities") or {}).items()}
                if follow_pairs is not None else None)
    province_geometry, province_raster = provinces.divide(
        getattr(settle, "realm", None) if getattr(settle, "realm", None) is not None
        else np.full(land.shape, -1, np.int16),
        elev, hyd.drainage_km2, stats, lore_data, radius_km=float(cfg.radius_km),
        seed=int(cfg.seed), size=provinces.clean_overrides(author_lore.get("provinces"))["size"],
        names=named, specs=installed_specs(),
        imported=imported_structure.provinces(out_dir),
        seats_of=provinces.saved_seats(saved_division, seat_now))
    lore_data["provinces"] = json.loads(json.dumps(province_geometry["provinces"]))
    from .regiments import stations as regiment_stations
    from .population import adopt_parcels, simulation_reference
    if parcels_job is not None:
        from .publication_readers import result_or
        adopt_parcels(result_or(parcels_job, lambda: None))
    stats['population_reference'] = simulation_reference(
        sim, stats, lore_data, seed, grid, provinces=(province_raster, province_geometry["provinces"]))
    lore_data["realm_settlements"] = regiment_stations(province_geometry["realms"], stats, named)
    from .markets import generated as generated_markets
    from .transport_facts import transport_records
    # A local rebuild reads the world's counts of makers and markets as the
    # saved text was written (world/markets.held_counts).
    lore_data["market_counts"] = _held_market_counts(ctx)
    lore_data["markets"] = generated_markets(lore_data, stats, province_geometry["realms"], named,
                                             float(cfg.radius_km), transport=transport_records(settle, named, grid=grid))
    lore_data = apply_lore_overrides(lore_data, author_lore, names=named, power_sheet=power_sheet_for(grid, author_lore),
        regiment_context={'summary': stats, 'realms': province_geometry['realms'],
                          'population': stats['population_reference'],
                          'previous': ((previous_summary or {}).get('lore') or {}).get('regiments') or []})
    stats["lore"] = lore_data
    # Everything above is recomputed in memory, apart from a few small files
    # that resimulate_with_overrides puts back if the run stops before here
    # (world/precommit_hold.py); everything below rewrites the world's files.
    # A cancellation honoured past this line would leave new drawings beside
    # the old archive, so this is where the offer ends.
    if cancel_callback is not None:
        cancel_callback()
    if getattr(ctx, "basin_repair", None) is not None:
        from .health_repair import verify_basin_repair
        verify_basin_repair(out_dir, ctx.basin_repair, elev, land, hyd)
    if commit_callback is not None:
        commit_callback()
    from .publication import retire_disabled_outputs
    retire_disabled_outputs(out_dir, numerical=bool(cfg.save_npz), summary=bool(cfg.save_json))
    _write_author_edits()
    if "settlement" in feature_edit_report:
        # The routes an imported map brought that this build mended or left
        # out, in the import report kept beside the world (world/route_repair.py).
        from .route_repair import write_import_report as _route_report
        try:
            _route_report(out_dir, feature_edit_report["settlement"])
        except OSError as exc:
            step(f"  the import report was not updated: {exc}")
    if author_carry is not None:
        _continuity.write_released(out_dir, author_carry, named)
        _continuity.remap_scene_links(author_carry["scenes"])
        from .city_world import apply_moves as _follow_cities
        try:
            cities = _follow_cities(out_dir, author_carry.get("cities") or [], named.get("cities") or {})
        except (OSError, ValueError, TypeError, KeyError) as exc:
            step(f"  your cities were not moved to their towns' numbers: {type(exc).__name__}: {exc}")
        else:
            for line, rows in (("cities followed their towns to new numbers", cities["moved"]),
                               ("cities were renamed with their towns", cities["renamed"]),
                               ("cities stand on towns this rebuild did not find; kept in cities/.released",
                                cities["released"])):
                if rows:
                    step(f"  {len(rows)} of your {line}: {', '.join(rows[:8])}" + (" …" if len(rows) > 8 else ""))
    if not resumed:
        # The world's files are about to be replaced; so is its checkpoint.
        # A rebuild that started at the peoples stands on the saved ground,
        # which it leaves as it is. A local rebuild reads what its plates were
        # drawn from first, to keep the ones the edit does not reach.
        if getattr(ctx, "local_influence", None) is not None:
            ctx.local_plate_record = stage_checkpoint.plate_record(out_dir)
        stage_checkpoint.discard(out_dir, keep_terrain=bool(getattr(sim, "terrain_resumed", False)))
    # A live local edit already has every vector input. Draw alongside
    # the archive and sheet keys, before pricing the goods
    # (the deposits read world_features.geojson).
    geojson = None

    def draw_vectors():
        try:
            export_vector_bundle(o, grid, land, hyd, civ, fant, settle, named,
                                 elevation=elev, geojson=geojson)
        except GenerationCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - one export, not the world
            return f"  the vector exports were not written: {type(exc).__name__}: {exc}"

    readers = getattr(ctx, "readers", None) if local_map else None
    vectors = (_drawn_beside(ctx, draw_vectors) if local_map and readers is None
               else draw_vectors)

    # The numerical archive goes first, before a single map is drawn from it.
    # Every archive-backed request the studio makes while the rest of this
    # rebuild runs -- the relief it redraws at any scale, the dynamic maps,
    # HD detail, a turned sheet -- reads this file. Written last, as it used
    # to be, those requests spent the whole atlas phase redrawing the world
    # from before the sculpt, and even overwrote the fresh relief with it:
    # a tester saw edits take five minutes to appear and "flicker in and out
    # of existence" as they panned.
    if not resumed:
        _write_simulation_record(ctx, sim, archive, staged)
        del archive, staged

    from .transport_facts import write_transport_source
    write_transport_source(out_dir, settle, grid, named)

    # In a local rebuild with readers, the markets, the ground's half of the
    # saved world's checks and the pictures of its realms and cities are read
    # from what is on disk by now, in their own processes, while the rest of
    # the story is written here.
    goods_reckoned = bool(cfg.save_json and cfg.save_npz)
    priced = ground_checks = library = None
    if readers is not None:
        # The markets' ground reads the features; the drawing and the bundle
        # follow beside the rest.
        try:
            geojson = export_geojson(o, grid, land, hyd, civ, fant, settle, named)
        except GenerationCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - one export: the bundle tries again
            step(f"  the vector features were not written ahead: {type(exc).__name__}: {exc}")
        if not resumed:
            write_hydrology_graph(o, hyd)
        write_world_config(o, cfg, stamp=_kept_stamp(ctx), **(ctx.local_paths or {}))
        ground_checks = readers.submit("ground", "scientific_validation", "publication_ground_checks", o)
        if goods_reckoned:
            story = publication_work.packed_story(lore_data, stats)
            priced = readers.submit("goods", "override", "_goods_beside", o, story,
                                    province_geometry["realms"], named, author_lore,
                                    float(cfg.radius_km), _held_market_counts(ctx))
            library = publication_work.Library(o, readers, _library_plan(ctx), story)
        vectors = _drawn_beside(ctx, draw_vectors)

    # 9. Pin the new sources before handing any layer to a reader.
    if early:
        from .data_sheets import plan as plan_sheets
        from .codex import _write_lore
        step("preparing data maps for first use", phase="maps")
        stats["data_sheets"] = plan_sheets(ctx, sim, named)
        stats["city_plans"] = []
        stats["city_maps_deferred"] = not cfg.generate_city_maps
        if defer_goods:
            # Political overlays and cell inspection need this immediately.
            _write_lore(os.path.join(o, "world_lore.json"), lore_data)
    else:
        _eager_sheets(ctx, sim, named, stats, lore_data)
    step("saving political boundaries" if early else
         "writing the Compendium vault and novel handbooks", phase="handbooks")
    # The data maps' planes are freed; on macOS they stay resident, counted
    # against the build, until released (world/allocator.py).
    release_freed_blocks()
    # Every realm's arms, drawn from the finished lore (an author's own
    # design included) before the Compendium that shows them.
    provinces.write(out_dir, province_geometry, province_raster)
    # Publish the political hierarchy before its Compendium pages are built.
    # Use this build's fields even when saving the numerical archive is off.
    from . import divisions
    political_settings = author_lore.get("provinces") or {}
    if divisions.deepest(political_settings) > 1 and province_geometry["provinces"]:
        saved_divisions = divisions.read(out_dir) if continuing else None
        division_geometry, division_rasters = divisions.divide(
            province_raster, province_geometry["provinces"], elev, hyd.drainage_km2, stats,
            radius_km=float(cfg.radius_km), seed=int(cfg.seed),
            depth=divisions.depth_of(political_settings),
            size=provinces.clean_overrides(political_settings)["size"],
            names=named, specs=installed_specs(),
            realm_depths=divisions.realm_depths_of(political_settings),
            # Manors that still seat their divisions keep their names, as
            # towns keep theirs (world/divisions.divide).
            saved=saved_divisions,
            # A local rebuild offers each province and division the seats
            # its parts had, a moved seat followed to its town, so a
            # province whose seat moved keeps its counties and baronies.
            seats_of=(divisions.saved_seats(saved_divisions, seat_now)
                      if saved_division is not None else None))
        divisions.write(out_dir, division_geometry, division_rasters)
    else:
        divisions.remove(out_dir)
    if not early:
        from . import heraldry
        stats["arms"] = heraldry.summary_rows(
            heraldry.write(out_dir, lore=lore_data, summary=stats, seed=int(cfg.seed)))
        from . import flags
        stats["flags"] = flags.write(out_dir, lore_data)
    # The markets' goods are reckoned from the finished world below, and the
    # Compendium and handbooks were always drawn again from that reckoning:
    # they are drawn once, after it (0.7 s at Quick). A world without its
    # archive or summary reckons nothing and draws them here.
    if not goods_reckoned:
        build_codex_vault(out_dir, lore_data, stats)
        build_handbooks(out_dir, lore_data, stats)

    plates_meta, deferred_plates, atlas_memory, plate_fingerprints = _render_plates(
        ctx, sim, named, resumed)
    request = ctx.atlas_request
    stats["atlas_plates"] = plates_meta
    if early and request["draw"] and not ctx.generation:
        from .data_sheets import retire_plates
        retire_plates(o)
    if ctx.generation or request["draw"] or request["later"]:
        stats["atlas_render"] = {
            **({"on_demand": True} if early else {}),
            "quality": request["quality"],
            "requested": bool(request["draw"]),
            "available_later": bool(request["later"]),
            "selection": dict(request["selection"],
                              label_output=request["label_output"] or "mixed"),
            "requested_count": simulated_plate_count(plates_meta) + len(deferred_plates),
            "completed_count": simulated_plate_count(plates_meta),
            "output_count": len(plates_meta),
            # Already reduced to the record that can rebuild each plate,
            # including why it was left -- a pause and an out-of-memory plate
            # are both "deferred", and the author should tell them apart.
            "deferred": deferred_plates,
            "complete": not deferred_plates,
            "memory": atlas_memory,
            "label_profile": str(getattr(cfg, "atlas_label_profile", "balanced")),
            "lake_display_profile": str(getattr(
                cfg, "lake_display_profile", "balanced")),
        }
    from .lake_display import select_lakes_for_display
    stats["lake_display"] = select_lakes_for_display(
        grid, hyd, names=named,
        profile=getattr(cfg, "lake_display_profile", "balanced")).provenance

    # Styles share the saved numeric archive. Drawing all eight here delays the
    # first usable world; the map picker/export route draws only a chosen style.
    step("preparing visual styles for first use", phase="styles")
    from .styles import deferred_style_state
    stats["style_render"] = deferred_style_state(o)
    step("writing vector exports")
    warning = vectors()
    if warning:
        step(warning)
    if readers is None and not resumed:
        write_hydrology_graph(o, hyd)

    # The exact configuration this world was built from, next to the world:
    # without it a saved world cannot be reproduced or diagnosed. A new
    # world's config points at the copies kept beside it.
    stats["build_timings"] = build_timings(cfg.width, cfg.height)
    from .gpu_acceleration import world_provenance
    acceleration = (dict(previous_summary["acceleration"])
                    if resumed and isinstance(previous_summary.get("acceleration"), dict)
                    else world_provenance(grid) if not resumed else None)
    if acceleration is not None:
        stats["acceleration"] = acceleration
    if cfg.save_json and (defer_goods or not goods_reckoned):
        atomic_write_json(f"{o}/world_summary.json", stats)
    if readers is None:
        write_world_config(o, cfg, stamp=_kept_stamp(ctx), **(ctx.local_paths or {}))
    # What each place makes is read from the finished world: the species
    # ranges from its archive, the worked deposits from its archive, summary,
    # roads and features. Only now are all of them written, so the markets
    # are reckoned again here -- the same reading every later lore save makes
    # -- and the Compendium and the summary follow when the goods changed.
    if goods_reckoned and not defer_goods:
        step("reckoning the markets' goods from the finished world")
        # No half-priced summary on disk. Deferred builds above still need
        # their first readable summary before they release the map.
        from .manifest import pending_summary
        if placements is not None:
            # A speculative miss (including a memory failure) is harmless.
            # The mandatory pass below still propagates a real pricing error.
            placements(quiet=True)
        from .publication_readers import result_or
        reckoned = result_or(priced, lambda: None)
        if reckoned is not None:
            _take_goods(lore_data, stats, reckoned)
        else:
            with pending_summary(o, stats):
                _reckon_goods(out_dir, lore_data, stats, province_geometry["realms"], named,
                              author_lore, float(cfg.radius_km), _held_market_counts(ctx))
        if not local_map:
            # The vault and handbooks below share one political
            # presentation through the summary; resolve it before the
            # summary is written, as the publication stage does, or the
            # saved file goes without it (6b4bdc746 moved this write up).
            from .political_presentation import resolve_political_presentation
            resolve_political_presentation(out_dir, lore_data, stats)
        if library is not None:
            library.fold(stats)
        atomic_write_json(f"{o}/world_summary.json", stats)
        if local_map:
            _write_lore(os.path.join(o, "world_lore.json"), lore_data)
        else:
            build_codex_vault(out_dir, lore_data, stats)
            build_handbooks(out_dir, lore_data, stats)
    if early and os.path.isfile(os.path.join(o, "terrain_import_recipe.json")):
        from .data_sheets import ensure
        from .imported_map import write as write_imported_map
        ensure(o, "01_relief.png")
        write_imported_map(o)
    if cfg.save_npz:
        _report_deposit_edits(ctx)
    if places_before is not None and follow_pairs is not None:
        from .rebuild_follow import publish_links
        publish_links(ctx.out_dir, places_before, follow_pairs, named, log=ctx.step)
    if follow_pairs is not None:
        _list_plain_mentions(ctx)
    _note_lore_changes(ctx, lore_watch_before, follow_pairs)
    # Every file those checks read is final; what is left here does not
    # touch one.
    checking = (publication_work.LocalChecks.begin(o, readers, ground_checks)
                if readers is not None else None)
    if library is not None:
        library.bind()

    from . import stage_points
    terrain_kept = getattr(sim, "terrain_kept", None)

    def keep_answers(out_dir, step):
        """What this build searched, named and drew, for the next to take
        back where its edit does not reach."""
        lane_memo = getattr(ctx, "lane_memo", None)
        if lane_memo is not None:
            # The sea lanes' searches, for the next rebuild to take the lanes its
            # edit does not reach from (transport_routing.SolveMemo).
            from .transport_routing import SEA_LANE_MEMO
            try:
                lane_memo.save(os.path.join(stage_checkpoint.cache_dir(out_dir), SEA_LANE_MEMO))
            except OSError as exc:
                step(f"  the sea lanes were not kept for the next rebuild: {exc}")
        drafts = getattr(ctx, "draft_memo", None)
        forge.choice_memo.save()
        if drafts is not None:
            # The names' drafts, for the next rebuild to take back those its
            # edit does not reach (names.DraftMemo).
            from .names import DRAFT_MEMO
            try:
                drafts.save(os.path.join(stage_checkpoint.cache_dir(out_dir), DRAFT_MEMO))
            except OSError as exc:
                step(f"  the names' drafts were not kept for the next rebuild: {exc}")
        river_courses = getattr(ctx, "course_memo", None)
        if river_courses is not None and not resumed:
            # The reaches' courses, for the next rebuild to take back those its
            # edit does not reach (river_course.CourseMemo).
            from .river_course import COURSE_MEMO
            try:
                river_courses.save(os.path.join(stage_checkpoint.cache_dir(out_dir), COURSE_MEMO))
            except OSError as exc:
                step(f"  the river courses were not kept for the next rebuild: {exc}")

    # From here on the saved world's files are final, all but the records
    # below, so its checkpoints can be written: beside the rest in a local
    # rebuild, which must first check the world it saved, and in the
    # background publication otherwise.
    import logging
    saved = copy.copy(ctx)
    saved.step = logging.getLogger(__name__).info

    def cache_simulation(root):
        # Create can rename a world after naming it. No writer follows
        # a stale path, or calls back into the now completed build job.
        saved.out_dir = root
        saved.cfg = dataclasses.replace(ctx.cfg, out_dir=root)
        if getattr(ctx, "checkpoints_packed", None) is not None:
            ctx.checkpoints_packed.exception()
        stage_checkpoint.save_both(saved, sim, simulation_kept, terrain_kept)
        # publish consumes saved_head and saved_ground from save_both.
        stage_points.publish(saved)
        if local_map:
            keep_answers(root, saved.step)

    checkpoint_job = None

    def settle_checkpoint():
        # Nothing may still write the checkpoint once the build fails and
        # the folder is rolled back, or once its stage writers are closed.
        nonlocal checkpoint_job
        job, checkpoint_job = checkpoint_job, None
        if job is None:
            return None
        try:
            job.result()
        except Exception:
            return None
        return job

    def keep_courses(memo=getattr(ctx, "course_memo", None)):
        # The rivers of the map the author opens next (upsample.keep_drawn_courses).
        if not (cfg.save_npz and cfg.save_json):
            return
        from .upsample import keep_drawn_courses
        try:
            keep_drawn_courses(out_dir, Grid(int(cfg.width), int(cfg.height), float(cfg.radius_km),
                                             drawing=True), memo)
        except (OSError, ValueError, KeyError) as exc:
            saved.step(f"  the map's rivers will be drawn at its first open: {exc}")

    if local_map:
        # The checkpoint pair reads different files and can compress while
        # the checks inspect the saved world, so a Quick edit does not pay
        # their sum in background publication. A one-worker (low memory) run
        # keeps them one after the other: the checks alone read the archive
        # back.
        from .generation_performance import current_limit, worker_limit
        limit = current_limit()
        if limit > 1:
            from concurrent.futures import ThreadPoolExecutor
            from contextvars import copy_context

            def overlapped(root):
                # A fresh thread has no run policy of its own.
                with worker_limit(limit):
                    # First: the map is opened again within seconds. A first
                    # drawing that comes sooner draws the rivers itself.
                    keep_courses()
                    cache_simulation(root)

            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='local-checkpoint')
            checkpoint_job = pool.submit(copy_context().run, overlapped, o)
            pool.shutdown(wait=False)
            ctx.unfinished.append(settle_checkpoint)

    actual_name = (named or {}).get("world", f"World {seed}")
    abs_lat = np.abs(grid.lat2d_deg)
    usable = float(grid.cell_area_km2[land & (abs_lat >= 8.0) & (abs_lat <= 58.0)].sum())
    land_total = float(grid.cell_area_km2[land].sum())
    preview_info = {
        "continent_count": landmass_counts(
            lm.get("area_km2", 0) for lm in stats.get("landmasses", []))[0],
        "total_land_mkm2": round(land_total / 1e6, 2),
        "usable_land_pct": round(usable / max(land_total, 1.0) * 100.0, 1),
        "highest_peak_m": round(float(elev.max()))
    }
    if register:
        register_world(world_id, seed=seed, name=actual_name, preset=preset, stats=preview_info)

    if cfg.save_json and plates_meta:
        from .atlas_freshness import stamp_plates
        stamp_plates(out_dir, plates_meta)

    # Snapshot for continuity diffing: the next edit can be explained against
    # this world.
    from .diff import snapshot_world
    try:
        snapshot_world(out_dir, stats=stats,
                       label="generation" if ctx.generation else "re-simulation")
    except Exception as e:
        print(f"Warning: snapshot failed: {e}")

    if checkpoint_job is None:
        keep_courses()

    # Every file the saved world's checks read is final here, and the
    # checkpoints below are mostly compressing: the checks run beside them
    # (publication.finish takes their report).
    checks = None
    if cfg.save_npz and not early:
        from .scientific_validation import publication_checks
        # The checks read the archive back and the deposits and markets from
        # it: 402 MiB at their height on a Quick world (seed 20260914), about
        # 1,600 bytes a cell.
        checks = _drawn_beside(ctx, publication_checks, out_dir,
                               room=int(cfg.width) * int(cfg.height) * 1600)
    # The two checkpoints are written side by side (world/stage_checkpoint.py).
    if not early:
        why_not, ground_not = stage_checkpoint.save_both(ctx, sim, simulation_kept, terrain_kept)
        stage_points.publish(ctx)
        if simulation_kept is not None:
            step("  kept the simulated world: a rebuild that changes only story pins, "
                 "names or lore will start at the names" if not why_not else
                 f"  the next rebuild will simulate the whole world: {why_not}")
        else:
            why_not = "" if resumed else "no simulation was kept"
        if terrain_kept is not None:
            step("  kept the ground: a rebuild that changes only the peoples, realms or "
                 "settlements will start at the peoples" if not ground_not else
                 f"  a rebuild that changes the peoples will simulate the ground again: {ground_not}")
    if not local_map:
        keep_answers(out_dir, step)
    if not early and plate_fingerprints and not why_not:
        # The plates on disk and what they were drawn from, for the next
        # rebuild that resumes from this simulation.
        try:
            stage_checkpoint.write_plate_record(out_dir, plate_fingerprints)
        except OSError as exc:
            step(f"  the plates were not recorded for the next rebuild: {exc}")

    from . import publication
    if early:
        verification = None
        if local_map:
            try:
                verification = (checking() if checking is not None
                                else publication_work.LocalChecks.run(out_dir))
            except BaseException:
                settle_checkpoint()
                raise
            checked = verification.report
            if not checked.get("integrity_passed", checked["passed"]):
                settle_checkpoint()
                raise ValueError(publication._validation_failure_message(
                    [row for row in checked["checks"] if row["status"] == "error"]))

        def checkpoint_after(root):
            if settle_checkpoint() is not None and root == o:
                return
            cache_simulation(root)

        def release_stages():
            settle_checkpoint()
            stage_points.abandon(saved)
            if readers is not None:
                readers.close()

        if verification is not None:
            verification.library = library
        publication_work.open_map(o, dict(_library_plan(ctx), radius=float(cfg.radius_km),
                                          goods_ready=local_map, held_counts=_held_market_counts(ctx)),
            checkpoint_after if local_map else cache_simulation,
            release_stages, checked=verification)
        if readers is not None:
            # The background publication has them now, and closes them.
            readers.kept = True
    else:
        step("verifying the saved world and recording its completed outputs")
        publication.finish(out_dir, numerical=bool(cfg.save_npz), summary=bool(cfg.save_json),
                           validated=checks)
        if cfg.save_npz and cfg.save_json:
            # The deposits the markets were reckoned from, beside the finished
            # world for the next session's first reader (the lore map, the cell
            # inspector, the first lore save), which otherwise placed them again.
            from .deposits import keep as keep_deposits
            try:
                keep_deposits(out_dir)
            except (OSError, ValueError, TypeError) as exc:
                step(f"  the deposits were not kept for the next session: {exc}")
    prog.finish()
    # The wall time of this build, sealed with the world it made, for the
    # Library (world/build_history.record_world).
    from .build_history import record_world
    from .generation_quality import tier_for_grid
    record_world(out_dir, time.time() - t_start, tier=tier_for_grid(cfg.width),
                 kind=("local_rebuild" if getattr(ctx, "local_influence", None) is not None
                       else ctx.world_build_kind))
    workers = getattr(getattr(sim, "clim", None), "execution_workers", 1)
    if early:
        step("map ready; writing the library in the background")
    elif ctx.generation:
        _finish_generation(ctx, stats, plates_meta, deferred_plates)
    else:
        step(f"Re-simulation complete in {time.time() - t_start:.1f}s!")
    _record_build(ctx, stats, plates_meta, deferred_plates, climate_workers=workers)
    return stats



def _library_plan(ctx):
    """What the library is drawn from besides the saved world."""
    return dict(seed=int(ctx.cfg.seed), story_seed=int(ctx.story_seed),
                cities=bool(ctx.cfg.generate_city_maps))


def _eager_sheets(ctx, sim, named, stats, lore_data):
    """Standalone exports and private staging builds require a complete directory."""
    from . import stage_checkpoint
    out_dir = o = ctx.out_dir
    cfg, grid, step, story_seed = ctx.cfg, ctx.grid, ctx.step, ctx.story_seed
    resumed = bool(sim.resumed)
    tec, clim, glacial, hyd = sim.tec, sim.clim, sim.glacial, sim.hyd
    elev, land, biome_id = sim.elev, sim.land, sim.biome_id
    canopy, aridity = sim.canopy, sim.aridity
    surface, resources = sim.surface, sim.resources
    civ, fant, settle = sim.civ, sim.fant, sim.settle
    from .city_plans import city_sites, fields_from_objects
    from .map_worker import MapWorker
    from .custom_biomes import from_config as biome_specs
    city_plans = None
    maps = None
    if not resumed or cfg.generate_city_maps:
        maps = MapWorker(grid, log=step, biome_specs=biome_specs(cfg),
                         city_room=DRAWN_BESIDE_BYTES if cfg.generate_city_maps else 0)
        ctx.drawn_beside.append(lambda quiet=False: _waited(maps.wait, quiet))
    # Admit the map processes before dispatching overlapping artwork.
    # The realms' arms are known now; their pictures are drawn on worker
    # threads while the city plans and data maps are (heraldry.write takes
    # them, design for design).
    from . import heraldry
    try:
        heraldry.draw_ahead(out_dir, lore=lore_data, summary=stats, seed=int(cfg.seed))
    except Exception as exc:  # noqa: BLE001 - heraldry.write draws them itself
        step(f"  the arms were not drawn ahead: {type(exc).__name__}: {exc}")
    if cfg.generate_city_maps:
        step("drawing city plans")
        # Freeze the sites before the rest of publication updates names and lore.
        # City sheets share the admitted map processes and finish before the Compendium.
        plan_fields = fields_from_objects(land, elev, hyd, canopy, settle, radius_km=cfg.radius_km)
        sites = copy.deepcopy(city_sites(
            named, list(stats.get("cradles") or civ.cradles),
            list(stats.get("secondary_centres") or civ.secondary),
            list(lore_data.get("realms") or []), plan_fields.get("realm"), towns=stats.get("towns") or []))
        city_plans = maps.cities(
            out_dir, names={}, cradles=[], secondary=[], realms=[],
            fields=plan_fields, seed=story_seed, sites=sites)
        stats["city_plans"] = None
    else:
        step("city maps deferred; settlements and lore kept")
        stats["city_plans"] = []
    stats["city_maps_deferred"] = not cfg.generate_city_maps

    # Retain route evidence after canon names are applied, including compact
    # builds without an illustrated atlas or optional JSON summary.
    step("rendering maps and visualizations", phase="maps")
    o = out_dir
    # The world's own biomes are the table its maps are drawn with (this
    # build's context only; world/custom_biomes.py), whatever was read last.
    from .custom_biomes import install_config as _install_custom_biomes
    _install_custom_biomes(cfg)
    from .publication_reuse import PublicationReuse, ground_inputs
    reuse = PublicationReuse(o, log=step)
    ground = ground_inputs(ctx, sim)
    ground_key = reuse.key(ground)
    can_reuse_ground = resumed or bool(getattr(sim, 'terrain_resumed', False))
    physical_files = [name for name in stage_checkpoint.SIMULATION_OUTPUTS if name.endswith('.png')]
    physical_files += [f"15_winds_{index}_{name}.png" for index, name in enumerate(clim.seasons, 1)]
    keep_physical = (can_reuse_ground and reuse.can_keep('physical maps', ground_key, physical_files))
    # Existing simulation checkpoints also verify the physical outputs and do
    # not carry all their renderer arrays. Without a publication record they
    # retain their original checked skip; ground checkpoints can redraw them.
    draw_physical = not resumed and not keep_physical
    # A data map is also kept, map by map, when the fields it shows did not
    # change: a local rebuild leaves most of them as they were.
    map_reuse = PublicationReuse(o, name='data-maps')
    render_inputs = {key: value for key, value in ground.items() if key != 'ground'}
    kept_maps = []
    # All map files are joined before their reuse records and checks read them.
    drawn_maps = []

    def data_map(product, files, inputs, draw, beside=False):
        # ``inputs`` and ``draw`` are read only when the map is: a resumed
        # rebuild keeps neither the maps nor every field they show. ``draw``
        # draws the map here, or ``beside``, gives a render function's name
        # and its arguments after the grid for the worker to draw it.
        if resumed:
            return
        try:
            key = map_reuse.key({'map': product, 'render': render_inputs,
                                 'land': land, 'inputs': inputs()})
        except (TypeError, ValueError):
            key = None
        if keep_physical:
            if key is not None:
                map_reuse.record(product, key, files)
            return
        if key is not None and map_reuse.can_keep(product, key, files):
            kept_maps.append(product)
            return
        if beside:
            name, args, kwargs = draw()
            maps.draw(name, *args, **kwargs)
        else:
            draw()
            # A map's figure and planes are freed once it is saved, and the next
            # map's rarely fit them: handed back here, they do not pile up over
            # the twenty maps (world/allocator.py).
            release_freed_blocks()
        if key is not None:
            drawn_maps.append((product, key, files))
    relief_files = ['01_relief.png', 'projection_sources/01_relief.png', '03_globes.png']
    relief_key = reuse.key({'ground':ground_key, 'lake_sites':named.get('lake_sites') or []})
    keep_relief = can_reuse_ground and reuse.can_keep('relief and globes', relief_key, relief_files)
    projection_sources = os.path.join(o, "projection_sources")
    os.makedirs(projection_sources, exist_ok=True)
    # The relief, biome, Settlement, Landmarks, soil and resource sheets are
    # drawn on the map workers beside the rest of the publication, sent the
    # fields they read of the water, the peoples and the soils
    # (map_worker.SHEET_FIELDS); a sheet that reads another is drawn here
    # from the whole objects. Their records are kept, and the imported map
    # laid over the relief, once they are on disk (``sheets_on_disk``).
    from .map_worker import SHEET_FIELDS, biome_sheets, relief_sheets, ship
    sent = {"hydro": ship(hyd, SHEET_FIELDS["hydro"]), "civ": ship(civ, SHEET_FIELDS["civ"]),
            "settlement": ship(settle, SHEET_FIELDS["settlement"])}
    sheet_records = []

    def sheet(name, args, kwargs, here):
        if maps is None:
            here()
        else:
            maps.draw(name, *args, here=here, **kwargs)

    def write_imported():
        # The author's imported picture over the re-simulated surroundings.
        try:
            from .imported_map import write as write_imported_map
            write_imported_map(o)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            step(f"  the imported map was not kept as a sheet: {exc}")

    def sheets_on_disk():
        if sheets_on_disk.done:
            return
        if maps is not None:
            maps.wait()
        if not keep_relief:
            write_imported()
        for product, key, files in sheet_records:
            reuse.record(product, key, files)
        sheet_records.clear()
        # The last frame: the map as it will open, already on disk. Only its
        # path goes out (world/live_preview.py).
        (getattr(ctx, "emit_preview", None) or (lambda *_a, **_k: None))(
            "map", file="20_landmarks_routes.png")
        sheets_on_disk.done = True
    sheets_on_disk.done = False

    from .climate import ocean_freezing_onset_c
    from .sea_ice import frozen_sea_cover
    # The sea that never thaws is drawn as ice on the general sheets.
    frozen_sea = frozen_sea_cover(land, clim.temp_warmest,
                                  ocean_freezing_onset_c(cfg.ocean_salinity_ppt),
                                  grid=grid, temp_coldest=clim.temp_coldest,
                                  ice_fraction=clim.ice_fraction,
                                  albedo_cooling_c=cfg.ice_albedo_cooling_c, seed=cfg.seed)
    if not keep_relief:
        relief_kwargs = dict(title="Physical relief, rivers and lakes", names=named,
                             biome_id=biome_id, canopy=canopy,
                             ground_surface=sim.ground_surface,
                             ice_thickness=clim.ice_thickness_m, sea_ice=frozen_sea)
        sheet('map_worker.relief_sheets', (cfg, elev, land, sent["hydro"], o), relief_kwargs,
              lambda: relief_sheets(grid, cfg, elev, land, hyd, o, **relief_kwargs))
        sheet_records.append(('relief and globes', relief_key, relief_files))
    else:
        write_imported()
    if draw_physical:
        biome_kwargs = dict(title="Biomes and vegetation", ground_surface=sim.ground_surface,
                            ice_thickness=clim.ice_thickness_m, sea_ice=frozen_sea)
        sheet('map_worker.biome_sheets', (cfg, elev, land, sent["hydro"], biome_id, canopy, o),
              biome_kwargs,
              lambda: biome_sheets(grid, cfg, elev, land, hyd, biome_id, canopy, o,
                                   **biome_kwargs))
    from .data_sheets import recipes
    recipes(data_map, grid, o, land, elev, tec, clim, hyd, glacial, biome_id, aridity, resumed)
    # The Settlement and Landmarks sheets are lit and inked as maps
    # (render._sheet_base): these settings change how they look.
    sheet_look = tuple(getattr(cfg, key, None) for key in (
        'hillshade_exaggeration', 'hillshade_azimuth_deg', 'lake_display_profile',
        'river_threshold_km2'))
    from .sheet_style import SUITABILITY_STOPS
    civ_inputs = {'ground':ground_key, 'names':named, 'look':sheet_look,
                  'palette':SUITABILITY_STOPS,
                  'civ':{key:getattr(civ, key) for key in ('suitability','towns','secondary','cradles')},
                  'settlement':{key:getattr(settle, key, None) for key in stage_checkpoint.READ['Settlements']}}
    civ_key = reuse.key(civ_inputs)
    if not (can_reuse_ground and reuse.can_keep('civilisation map', civ_key, ['12_civilisation.png'])):
        sheet('render_civilization', (land, sent["civ"], sent["hydro"], f"{o}/12_civilisation.png"),
              dict(names=named, settlement=sent["settlement"], cfg=cfg, elev=elev),
              lambda: render.render_civilization(grid, land, civ, hyd,
                                                 f"{o}/12_civilisation.png", names=named,
                                                 settlement=settle, cfg=cfg, elev=elev))
        sheet_records.append(('civilisation map', civ_key, ['12_civilisation.png']))

    if draw_physical:
        # Shaded relief and rivers under them: an edit always changes these.
        sheet('render_soils', (cfg, elev, land, sent["hydro"],
                               ship(surface, SHEET_FIELDS["surface"]), f"{o}/17_soils.png"),
              dict(title="Surface geology and soils"),
              lambda: render.render_soils(grid, cfg, elev, land, hyd, surface,
                                          f"{o}/17_soils.png", title="Surface geology and soils"))
        sheet('render_resources', (cfg, elev, land, sent["hydro"],
                                   ship(resources, SHEET_FIELDS["resources"]),
                                   f"{o}/19_resources.png"),
              dict(title="Geological resource prospectivity"),
              lambda: render.render_resources(grid, cfg, elev, land, hyd, resources,
                                              f"{o}/19_resources.png",
                                              title="Geological resource prospectivity"))
    if kept_maps:
        step(f"  kept {len(kept_maps)} data maps whose fields did not change")
    landmarks_key = reuse.key({'civilisation':civ_key,
        'fantasy':None if fant is None else {key:getattr(fant, key, None) for key in stage_checkpoint.READ['Fantasy']}})
    if not (can_reuse_ground and reuse.can_keep('landmarks and routes map', landmarks_key, ['20_landmarks_routes.png'])):
        sheet('render_landmarks_routes',
              (elev, land, sent["civ"], sent["hydro"], f"{o}/20_landmarks_routes.png"),
              dict(names=named, settlement=sent["settlement"],
                   fantasy=ship(fant, SHEET_FIELDS["fantasy"]), cfg=cfg),
              lambda: render.render_landmarks_routes(
                  grid, elev, land, civ, hyd, f"{o}/20_landmarks_routes.png",
                  names=named, settlement=settle, fantasy=fant, cfg=cfg))
        sheet_records.append(('landmarks and routes map', landmarks_key,
                              ['20_landmarks_routes.png']))


    # The Compendium embeds the relief and biome maps and the city plans, so it is
    # written once they are drawn. Written before them, a new world's Compendium
    # had no maps and a rebuild's showed the maps of the world it replaced.
    if city_plans is not None:
        stats["city_plans"] = city_plans()
    # The data maps the worker drew are on disk from here on, for the
    # checks, the checkpoints and the publication record that read them.
    sheets_on_disk()
    for product, key, files in drawn_maps:
        map_reuse.record(product, key, files)
    reuse.record('physical maps', ground_key, physical_files)
    reuse.save()
    if not resumed:
        map_reuse.save()



def _chosen_plates(ctx: SimpleNamespace, sim: SimpleNamespace,
                   named: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The plates this build draws or frames, as they were asked for."""
    cfg, grid, request = ctx.cfg, ctx.grid, ctx.atlas_request
    framing = region_framing(request["selection"])
    plates = choose_plates(grid, cfg, sim.land, sim.elev, sim.hyd, sim.civ, sim.fant,
                           sim.settle, named, max_continents=cfg.plate_max_continents,
                           max_regions=cfg.plate_max_regions, **framing)
    from .author_plates import plan as _follow_regions
    from .atlas_subjects import plan as subject_plan, slot
    subjects = subject_plan(dict(cfg=cfg, grid=grid, land=sim.land, settlement=sim.settle, names=named),
                            request["selection"]) if request["selection"].get("include_regions", True) else []
    if subjects is not None:
        plates, note = [plate for plate in plates if plate['kind'] != 'region'] + subjects, None
    else:
        plates, note = _follow_regions(plates, grid, cfg, sim.land, ctx.out_dir,
                                       request["selection"].get("region_plates"),
                                       outline=framing["outline"],
                                       realm_names=named.get("realms"))
    if note:
        ctx.step(f"  {note}")
    if request["region"]:
        # A window given on the command line, beside the world sheet.
        box = [float(v) for v in str(request["region"]).split(",")]
        plates = [p for p in plates if p["kind"] == "world"] + [{
            "kind": "region", "file": "custom-region", "title": None,
            "mode": None, "region": (box[0], box[1], box[2], box[3]),
            "width_px": 2600, "why": "window given on the command line",
        }]
        if not request["world_sheet"]:
            plates = [p for p in plates if p["kind"] != "world"]
    if request["label_output"]:
        plates = [dict(plate, label_output=request["label_output"]) for plate in plates]
    if request["filter"]:
        from .plates import select_plate_formats
        plates = select_plate_formats(plates, request["selection"])
    # Separately authored sheets remain part of the world, even if the last
    # atlas action drew only a world sheet or one different rectangle.
    chosen = {slot(plate) for plate in plates}
    for saved in request.get("authored_subjects") or []:
        if slot(saved) not in chosen:
            plate = dict(saved)
            if plate.get("realm_subject"):
                identifier = int(plate["realm_id"])
                plate["title"] = (named.get("realms") or {}).get(f"C{identifier + 1}") or plate.get("title")
                realm = getattr(sim.settle, 'realm', None)
                if realm is not None and np.shape(realm) == np.shape(sim.land):
                    cells = np.argwhere(np.asarray(sim.land, bool) & (realm == identifier))
                    if cells.size:
                        from .plates import _whole_window
                        plate["region"] = _whole_window(grid, cells, cfg.plate_region_km * .6)
            plates.append(plate)
            chosen.add(slot(plate))
    # The author's plates list and frames (world/atlas_plate_edits.py).
    from . import atlas_plate_edits
    edits = atlas_plate_edits.load(ctx.out_dir)
    if not atlas_plate_edits.is_empty(edits):
        plates = atlas_plate_edits.plan(plates, edits, cfg, dict(
            grid=grid, cfg=cfg, land=sim.land, settle=sim.settle, civ=sim.civ,
            names=named, world_dir=ctx.out_dir))
        plates = [atlas_plate_edits.dress(plate, edits) for plate in plates]
    return plates


def _render_plates(ctx: SimpleNamespace, sim: SimpleNamespace,
                   named: Mapping[str, Any], resumed: bool):
    """Draw, keep or frame the atlas plates; what was drawn and what was left.

    Returns ``(plates_meta, deferred_plates, atlas_memory, plate_fingerprints)``.
    """
    from . import performance, stage_checkpoint
    cfg, grid, o, step = ctx.cfg, ctx.grid, ctx.out_dir, ctx.step
    request = ctx.atlas_request
    fant = sim.fant
    plates_meta: List[Dict[str, Any]] = []
    deferred_plates: List[Dict[str, Any]] = []
    atlas_memory = None
    # Plate -> (fingerprint, plan, files): what each plate on disk was drawn
    # from, recorded beside the checkpoint (stage_checkpoint.plate_fingerprint).
    plate_fingerprints = None
    if request["later"]:
        # A world with an exact future plate plan but no plates yet: frame it
        # without turning the build into a surprise publication render.
        step("preparing the later publication-atlas plan")
        plates = _chosen_plates(ctx, sim, named)
        allocator_trim()
        atlas_memory = atlas.atlas_memory_report(grid, cfg, plates)
        deferred_plates = [deferred_plate(plate) for plate in plates]
        step(f"  saved framing for {len(plates)} publication plate"
             f"{'s' if len(plates) != 1 else ''}; no plate was rendered")
        return plates_meta, deferred_plates, atlas_memory, plate_fingerprints
    if not request["draw"]:
        return plates_meta, deferred_plates, atlas_memory, plate_fingerprints

    # New plates are drawn into a staging folder and swapped in only once at
    # least one exists. This used to wipe `plates/` before the first plate was
    # drawn and then swallow every failure below, so a sculpt that ran out of
    # memory deleted a finished atlas and still reported the world complete.
    final_pdir = os.path.join(o, "plates")
    pdir = reset_plate_dir(staging_plate_dir(final_pdir))
    plates: List[Dict[str, Any]] = []
    plates_kept = 0
    try:
        step("choosing atlas plates", phase="plates")
        plates = _chosen_plates(ctx, sim, named)
        # What the atlas will cost, said before the stage rather than after a
        # plate dies in the middle of it.
        allocator_trim()
        atlas_memory = atlas.atlas_memory_report(
            grid, cfg, plates, budget_bytes=performance.plate_budget(cfg))
        for line in atlas_memory["lines"]:
            step(f"  {line}")
        step(f"rendering {len(plates)} plates")
        # A rebuild that resumed after the simulation keeps each plate its
        # edit does not reach: same simulation, same story inside the plate,
        # same plan, same code -- the same file. A local rebuild keeps each
        # plate framed away from the area it solved again whose own ground
        # and story, out to a margin round its frame, are as they were.
        plate_fingerprints = {}
        plate_record = stage_checkpoint.plate_record(o) if resumed else {}
        influence = getattr(ctx, "local_influence", None)
        local_record = getattr(ctx, "local_plate_record", None) or {}
        reached = None
        if influence is not None and local_record:
            from .local_peoples import MARGIN_CELLS, _dilate
            reached = _dilate(np.asarray(influence.masks["ground"], dtype=bool), MARGIN_CELLS)
        from .lake_display import select_lakes_for_display
        shown_lakes = select_lakes_for_display(
            grid, sim.hyd, names=named, profile=getattr(cfg, "lake_display_profile", "balanced"))
        previous_audits = request["previous_audits"]
        # Plates this edit does not reach are kept first, in order; the rest
        # are drawn -- one at a time, or side by side within a memory
        # allowance (world.performance) -- and their records put back in
        # plate order afterwards.
        outcomes: Dict[int, Dict[str, Any]] = {}
        pending = []
        for i, pl in enumerate(plates):
            paths = plate_output_paths(pl, pdir)
            staged = [candidate for candidate in (paths["named"], paths["unlabelled"])
                      if candidate]
            live = [os.path.relpath(os.path.join(final_pdir, os.path.basename(candidate)), o)
                    for candidate in staged]
            fingerprint = stage_checkpoint.plate_fingerprint(pl, grid, named, fant)
            plan_now = stage_checkpoint.plate_plan(pl, grid, cfg)
            reach = stage_checkpoint.plate_reach_record(pl, grid, cfg, sim, named, shown_lakes)
            plate_fingerprints[pl["file"]] = (fingerprint, plan_now, live, reach)
            if (plate_record and stage_checkpoint.kept_plate(
                    o, plate_record, pl["file"], fingerprint, plan_now, live)) or (
                    reached is not None
                    and not (reached & stage_checkpoint.plate_reach(pl, grid)).any()
                    and stage_checkpoint.kept_plate(o, local_record, pl["file"], reach["reach"],
                                                    plan_now, live, key="reach")):
                for candidate, relative in zip(staged, live):
                    shutil.copy2(os.path.join(o, relative), candidate)
                # The stamps it drew go with it (world/atlas_plate_edits.py).
                from .atlas_plate_edits import stamps_path
                kept_stamps = stamps_path(os.path.join(o, live[0])) if live else ""
                if kept_stamps and os.path.isfile(kept_stamps):
                    shutil.copy2(kept_stamps, stamps_path(staged[0]))
                audits = {candidate: previous_audits.get(relative)
                          for candidate, relative in zip(staged, live)}
                outcomes[i] = {"records": plate_variant_records(
                    pl, o, paths["named"],
                    {key: value for key, value in audits.items() if value},
                    paths["unlabelled"])}
                plates_kept += 1
                continue
            pending.append((i, pl, paths, fingerprint, live))
        # The plates kept are known now: the time left counts those drawn.
        ctx.plates_drawn = len(pending)
        planned = ctx.prog.expected("plates")
        if planned is not None and plates:
            each = getattr(ctx, "plate_seconds_each", None)
            ctx.prog.revise("plates", (planned / len(plates) if each is None else each)
                            * len(pending))
        outcomes.update(_draw_plates(ctx, sim, named, plates, pending, pdir,
                                     plate_fingerprints, deferred_plates))
        for i in sorted(outcomes):
            plates_meta.extend(outcomes[i]["records"])
    except BaseException:
        # Cancellation, memory exhaustion, or a failure preparing the plate
        # list: the atlas the world already has stays where it is.
        discard_plate_dir(pdir)
        raise
    if plates_kept:
        step(f"  {plates_kept} of {len(plates)} plates kept: this edit does not "
             "reach them" + (" or anything they show" if reached is not None else ""))
    if plates_meta:
        commit_plate_dir(pdir, final_pdir)
        relocate_plate_records(plates_meta, pdir, final_pdir)
    else:
        discard_plate_dir(pdir)
        plate_fingerprints = None
    return plates_meta, deferred_plates, atlas_memory, plate_fingerprints


def _draw_plates(ctx: SimpleNamespace, sim: SimpleNamespace,
                 named: Mapping[str, Any], plates: List[Dict[str, Any]],
                 pending: List[tuple], pdir: str,
                 plate_fingerprints: Dict[str, Any],
                 deferred_plates: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Draw the plates that were not kept; ``{index: {"records": [...]}}``.

    Automatic memory (no allowance): one plate at a time, each sized against
    the memory free when it starts -- as the atlas always has. With a memory
    allowance (``world.performance``), each plate is planned against the
    allowance and plates start side by side while their estimated peaks fit
    in it together; a plate that needs the whole allowance runs alone. The
    stamps each plate draws do not depend on the order (``BrushLibrary``), so
    a plate is the same file however many were drawn at once.
    """
    import threading
    from concurrent.futures import FIRST_COMPLETED, wait
    from .generation_performance import SidePool
    from . import performance, stage_checkpoint
    # Plates drawn side by side read the world's own biomes, as this thread
    # does (world/custom_biomes.py).
    from .custom_biomes import carried
    cfg, grid, step, prog = ctx.cfg, ctx.grid, ctx.step, ctx.prog
    tec, hyd, civ, fant, settle = sim.tec, sim.hyd, sim.civ, sim.fant, sim.settle
    elev, land, biome_id, canopy = sim.elev, sim.land, sim.biome_id, sim.canopy
    stop = ctx.atlas_request["stop"] or (lambda: False)
    allowance = performance.allowance_bytes()
    budget = performance.plate_budget(cfg)
    workers = performance.plate_workers() if allowance else 1
    total = len(plates)
    lock = threading.Lock()
    drawing: Dict[int, float] = {}
    # Kept plates are already done.
    finished = [total - len(pending)]

    def report(i, fraction, label):
        # One bar for the whole atlas: plates finished plus the share of each
        # plate still being drawn.
        with lock:
            if fraction is None:
                drawing.pop(i, None)
                finished[0] += 1
            else:
                drawing[i] = fraction
            done = finished[0] + sum(drawing.values())
            prog.sub(done, total, label)

    def draw(i, pl, paths):
        path = paths["named"] or paths["unlabelled"]
        companion_path = paths["unlabelled"] if paths["named"] else None
        drawn_plan: Dict[str, Any] = {}

        def plate_progress(fraction, stage_label, i=i, pl=pl):
            # The bar moves inside the plate, stage by stage, so a slow
            # machine can be told apart from a stuck one.
            report(i, fraction, Joined((Text("plate {number} of {total}, {plate}", number=i + 1,
                                             total=total, plate=plate_progress_label(pl)),
                                        stage_label), " — "))

        atlas.render_atlas(grid, cfg, elev, land, hyd, biome_id, canopy,
                           path, civ=civ, fantasy=fant, settle=settle,
                           tec=tec, names=named, region=pl["region"],
                           width_px=pl["width_px"], title=pl["title"],
                           mode=pl["mode"], seed=cfg.seed,
                           memory_report=lambda plan, box=drawn_plan: (
                               box.setdefault("plan", plan)),
                           label_mode=("full" if paths["named"] else "none"),
                           companion_path=companion_path,
                           progress=plate_progress, budget_bytes=budget,
                           projection=pl.get("projection"),
                           subject=subject_mask(pl, grid, land, settle, ctx.out_dir),
                           **({"rotation": pl["rotation"]} if pl.get("rotation") else {}))
        return drawn_plan

    def settle_plate(i, pl, paths, fingerprint, live, outcome, error):
        """Record one plate's result, in the log and the atlas records."""
        if error is not None:
            if isinstance(error, MemoryError):
                # One plate, not the rest of them: the world is finished and
                # saved, and this sheet is marked for a later, smaller retry.
                note = out_of_memory_note(error)
            elif isinstance(error, Exception):
                # Recorded against the plate so the atlas browser offers to
                # draw it later, instead of vanishing into a print().
                note = f"{type(error).__name__}: {error}"
            else:
                raise error
            step(f"  {pl['kind']:<9} {pl['file']} deferred — {note}")
            deferred_plates.append(deferred_plate(pl, note))
            plate_fingerprints.pop(pl["file"], None)
            return None
        if "plan" in outcome:
            plate_fingerprints[pl["file"]] = (
                fingerprint, stage_checkpoint.plan_row(outcome["plan"]), live,
                plate_fingerprints[pl["file"]][3])
        records = plate_variant_records(
            pl, ctx.out_dir, paths["named"], atlas.PLATE_AUDITS, paths["unlabelled"])
        step(f"  {pl['kind']:<9} {pl['file']}"
             + (" + no labels" if len(records) == 2 else ""))
        path = paths["named"] or paths["unlabelled"]
        timing = stage_summary(atlas.PLATE_AUDITS.get(str(path)))
        if timing:
            step(f"    drawn in {timing}")
        return {"records": records}

    outcomes: Dict[int, Dict[str, Any]] = {}
    if workers <= 1:
        for position, (i, pl, paths, fingerprint, live) in enumerate(pending):
            if stop():
                deferred_plates.extend(deferred_plate(row[1]) for row in pending[position:])
                left = len(pending) - position
                step(f"  atlas paused with {left} plate{'s' if left != 1 else ''} remaining")
                break
            # Announce the plate before drawing it, not after: each one takes
            # a minute or more, and a bar that only moves on completion looks
            # stalled for the whole expensive unit.
            report(i, 0.0, Text("plate {number} of {total}, {plate}", number=i + 1,
                                total=total, plate=plate_progress_label(pl)))
            try:
                outcome, error = draw(i, pl, paths), None
            except GenerationCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - one plate, not the run
                outcome, error = None, exc
            result = settle_plate(i, pl, paths, fingerprint, live, outcome, error)
            if result is not None:
                outcomes[i] = result
            report(i, None, Text("completed plate {number} of {total}: {plate}", number=i + 1,
                                 total=total, plate=plate_progress_label(pl)))
        return outcomes

    # Side by side: admit plates in order while their estimated peaks fit.
    peaks = {i: plan.peak_bytes for i, (_plate, plan) in enumerate(
        atlas.plan_plates(grid, cfg, plates, budget_bytes=budget))}
    step(f"  drawing up to {workers} plates at once within the "
         f"{allowance / 1e9:.0f} GB memory allowance")
    queue = list(pending)
    running: Dict[Any, tuple] = {}
    cancelled: List[BaseException] = []
    with SidePool(max_workers=workers, thread_name_prefix="atlas-plate") as pool:
        while queue or running:
            while queue and not cancelled and performance.admits(
                    [peaks[row[0]] for row in running.values()], peaks[queue[0][0]],
                    allowance, workers):
                if stop():
                    deferred_plates.extend(deferred_plate(row[1]) for row in queue)
                    left = len(queue)
                    step(f"  atlas paused with {left} plate{'s' if left != 1 else ''} remaining")
                    queue = []
                    break
                row = queue.pop(0)
                report(row[0], 0.0, Text("plate {number} of {total}, {plate}", number=row[0] + 1,
                                         total=total, plate=plate_progress_label(row[1])))
                running[pool.submit(carried(draw), row[0], row[1], row[2])] = row
            if not running:
                break
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            for future in done:
                i, pl, paths, fingerprint, live = running.pop(future)
                error = future.exception()
                if isinstance(error, GenerationCancelled) or (
                        error is not None and not isinstance(error, Exception)):
                    cancelled.append(error)
                    queue = []
                    continue
                result = settle_plate(i, pl, paths, fingerprint, live,
                                      None if error else future.result(), error)
                if result is not None:
                    outcomes[i] = result
                report(i, None, Text("completed plate {number} of {total}: {plate}", number=i + 1,
                                     total=total, plate=plate_progress_label(pl)))
    if cancelled:
        raise cancelled[0]
    return outcomes


def _run_extensions(ctx: SimpleNamespace, stats: Dict[str, Any],
                    sim: SimpleNamespace, named: Mapping[str, Any]) -> None:
    """User extensions read the finished world and return data.

    A broken one is reported and stepped over rather than failing the build.
    """
    cfg = ctx.cfg
    if not getattr(cfg, "extensions_enabled", False):
        return
    from . import paths as _paths
    from .extensions import (ExtensionContext, collect_findings, collect_lines,
                             discover, summarise)
    loaded = discover(str(_paths.data_root()), str(_paths.worlds_root()), enabled=True)
    context = ExtensionContext(
        ctx.out_dir, os.path.basename(os.path.realpath(ctx.out_dir)), config=cfg,
        fields={"elevation": sim.elev, "land": sim.land, "biome_id": sim.biome_id,
                "temp_annual": sim.clim.temp_annual,
                "precip_annual": sim.clim.precip_annual},
        summary=stats)
    lines = collect_lines(loaded, context)
    findings = collect_findings(loaded, context)
    stats["extensions"] = {
        **summarise(loaded),
        "dossier_lines": lines["lines"],
        "findings": findings["findings"],
        "failures": lines["failures"] + findings["failures"],
    }
    if loaded["loaded"]:
        ctx.step(f"  {len(loaded['loaded'])} extension(s) contributed "
                 f"{len(lines['lines'])} note(s)")
    for failure in stats["extensions"]["failures"]:
        ctx.step(f"  extension {failure['extension']} failed "
                 f"{failure['hook']}: {failure['error']}")


def _follow_marks_and_regions(ctx: SimpleNamespace, sim: SimpleNamespace,
                              pairs: Mapping[str, Mapping[str, str]],
                              name_sites: Mapping[str, Any], named: Mapping[str, Any]) -> None:
    """Marks drawn on a place that moved go with it; regional projects say what changed.

    Before the commit point, like the rest of the author's re-keyed files:
    a cancelled rebuild puts back what this wrote (world/rebuild_follow.py).
    """
    from . import rebuild_follow as follow
    out_dir, grid, step = ctx.out_dir, ctx.grid, ctx.step
    radius = float(ctx.cfg.radius_km)
    before = (ctx.names_before or {}).get("sites") or {}
    shown = (ctx.previous_summary or {}).get("names") or {}

    def old_name(bucket: str, ident: str) -> str:
        return str((shown.get(bucket) or {}).get(ident)
                   or (((ctx.names_before or {}).get("names") or {}).get(bucket) or {}).get(ident)
                   or ident)

    def new_name(bucket: str, ident: str) -> str:
        return str((named.get(bucket) or {}).get(ident) or ident)

    def write(name: str, payload: Any) -> None:
        atomic_write_json(os.path.join(out_dir, name), payload)
        if ctx.precommit_hold is not None:
            ctx.precommit_hold.wrote(name)

    try:
        anchors = follow.Anchors(pairs, before, name_sites, cell_km=math.pi * radius / grid.h,
                                 radius_km=radius)
        # Read by the rebuild review's mentions once the world is written.
        ctx.changed_places = follow.changed_places(anchors, old_name)
        marks = follow.follow_marks(out_dir, anchors, write=write)
        for name, what in (("regional_projects.json", "regional projects"),
                           ("historical_map.json", "the Chronicle"), ("campaigns.json", "campaigns"),
                           ("world_hotspots.json", "World map hotspots")):
            row = marks["files"].get(name) or {}
            if row.get("moved"):
                step(f"  marks in {what} moved with {len(row['moved'])} place(s): "
                     + ", ".join(old_name(*place) for place in row["moved"][:8])
                     + (" …" if len(row["moved"]) > 8 else ""))
            if row.get("stranded"):
                step(f"  marks in {what} stand where a place this rebuild did not find stood; "
                     f"left as drawn: " + ", ".join(old_name(*place) for place in row["stranded"][:8]))
        notes = follow.regional_changes(
            out_dir, grid, sim.elev, sim.land, follow.previous_ground(out_dir), pairs, before,
            name_sites, marks["projects"], old_name=old_name, new_name=new_name, write=write)
        for note in notes:
            step(f"  regional project {note['project']}: {' '.join(note['lines'])}")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        step(f"  marks and regional projects were not followed: {type(exc).__name__}: {exc}")


def _report_deposit_edits(ctx: SimpleNamespace) -> None:
    """What the rebuild did to the author's deposit edits (world/deposit_edits.py),
    as the Deposits panel lists it: the edits whose deposit it took away,
    those whose deposit it made another mineral, or a file it could not read.

    After the world is written, from the deposits the markets just read; a
    world with no edits reads nothing. A failure is said and stepped over.
    """
    from . import deposit_edits
    if not deposit_edits.has_edits(ctx.out_dir):
        return
    from .deposits import world_deposits
    try:
        result = world_deposits(ctx.out_dir, write_cache=False)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        ctx.step(f"  your deposit edits were not checked against the rebuilt world: {type(exc).__name__}: {exc}")
        return
    if result.get("edits_unreadable"):
        ctx.step(f"  {deposit_edits.UNREADABLE_NOTE}: {result['edits_unreadable']}")
    lost = result.get("unmatched") or []
    if lost:
        names = list(dict.fromkeys(row.get("name") or row["mineral_name"] for row in lost))
        ctx.step(f"  {len(lost)} deposit edit(s) lost their deposit in this rebuild "
                 f"({sum(row['reason'] == 'water' for row in lost)} now under water); they are kept "
                 f"under Deposits, Edits that lost their deposit: {', '.join(names[:8])}"
                 + (" …" if len(names) > 8 else ""))
    changed = result.get("mineral_changed") or []
    if changed:
        rows = [f"{row.get('name') or row['to_name']} ({row['from_name'].lower()} is now "
                f"{row['to_name'].lower()})" for row in changed]
        ctx.step(f"  {len(changed)} deposit edit(s) kept to their place where the rebuilt rock is now "
                 f"another mineral: {', '.join(rows[:8])}" + (" …" if len(rows) > 8 else ""))


def _note_lore_changes(ctx: SimpleNamespace, before: Optional[Mapping[str, Any]],
                       pairs: Optional[Mapping[str, Mapping[str, str]]]) -> None:
    """The places this rebuild renamed, moved, gave to another realm or did not
    find, kept for the author's pages that name them (world/rebuild_follow.py).

    After the commit point, like the mentions; a rebuild with nothing to
    compare clears the last one's list. A failure is said and stepped over.
    """
    from . import rebuild_follow as follow
    try:
        rows = []
        if before is not None and pairs is not None:
            radius = float(ctx.cfg.radius_km)
            rows = follow.lore_changes(before, follow.lore_watch(ctx.out_dir), pairs,
                                       radius_km=radius, cell_km=math.pi * radius / ctx.grid.h)
        follow.write_lore_changes(ctx.out_dir, rows)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        ctx.step(f"  your lore pages were not told what this rebuild changed: {type(exc).__name__}: {exc}")
        return
    if rows:
        names = list(dict.fromkeys(row["was_name"] or row["name"] for row in rows))
        ctx.step(f"  {len(rows)} place(s) your lore pages may name changed in this rebuild; each page that "
                 f"names one says so: {', '.join(names[:8])}" + (" …" if len(names) > 8 else ""))


def _list_plain_mentions(ctx: SimpleNamespace) -> None:
    """Chapters that name a moved or vanished place in plain words go to the rebuild review.

    After the commit point, like the links; a failure is said and stepped over.
    """
    from . import rebuild_follow as follow
    try:
        rows = follow.plain_mentions(ctx.out_dir, getattr(ctx, "changed_places", None) or [])
        follow.write_mentions(ctx.out_dir, rows)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        ctx.step(f"  your chapters were not read for places this rebuild moved: {type(exc).__name__}: {exc}")
        return
    if rows:
        places = list(dict.fromkeys(row["name"] for row in rows))
        ctx.step(f"  {len(rows)} chapter mention(s) of a place this rebuild moved or did not find "
                 f"are listed under Mentions to check: {', '.join(places[:8])}"
                 + (" …" if len(places) > 8 else ""))


def _finish_generation(ctx: SimpleNamespace, stats: Dict[str, Any],
                       plates_meta: List[Dict[str, Any]],
                       deferred_plates: List[Dict[str, Any]]) -> None:
    """Say what a new world holds."""
    request, o = ctx.atlas_request, ctx.out_dir
    if request["later"] and deferred_plates and not plates_meta:
        completion = ("maps, dossier, lore vault and data; publication-atlas "
                      "framing saved for later")
    elif deferred_plates:
        completion = ("maps, a partial illustrated atlas, dossier, lore vault and data "
                      f"({len(deferred_plates)} plates deferred)")
    elif plates_meta:
        completion = "maps, illustrated atlas, dossier, lore vault and data"
    elif request["draw"]:
        completion = "maps, dossier, lore vault and data (no atlas sheet types selected)"
    else:
        completion = "maps, dossier, lore vault and data (illustrated atlas skipped)"
    ctx.step(f"done — {completion} all in {o}/")


def _record_build(ctx: SimpleNamespace, stats: Dict[str, Any],
                  plates_meta: List[Dict[str, Any]],
                  deferred_plates: List[Dict[str, Any]], *,
                  climate_workers: int) -> None:
    """Record what this build took on this machine, phase by phase.

    The review step estimates the next new world from this machine rather
    than from a number somebody else measured, and a build's time left reads
    each phase's expected length from the same records (world/build_estimate.py).
    Rebuilds are recorded as what they were, so they say how long a rebuild
    takes and never how long a new world does. Best-effort on purpose: losing
    a timing record must never lose a world that has just finished being built.
    """
    cfg, request, o = ctx.cfg, ctx.atlas_request, ctx.out_dir
    seconds = time.time() - ctx.t_start
    stats["build_seconds"] = round(seconds, 1)
    try:
        from .build_history import record as record_build, directory_size
        from .generation_quality import tier_for_grid
        from .low_memory import saved_profile
        selection = request["selection"]
        sheet_types = {"world": selection["include_world"],
                       "continents": selection["include_continents"],
                       "regions": selection["include_regions"]}
        record_build(seconds,
                     cfg=cfg, build_kind=getattr(ctx, "build_kind", "rebuild"),
                     memory_profile=saved_profile(o), source_kind=_source_kind(ctx),
                     # Read now that every phase has closed: the summary's copy
                     # is taken before the styles are drawn.
                     phases=ctx.build_timings(cfg.width, cfg.height)["phases"],
                     tier=tier_for_grid(cfg.width),
                     atlas=bool(request["draw"]),
                     width=int(cfg.width), height=int(cfg.height),
                     samples_per_year=int(getattr(cfg, "climate_samples_per_year", 4)),
                     atlas_quality=request["quality"],
                     atlas_supersample=int(getattr(cfg, "atlas_supersample", 1)),
                     label_output=request["label_output"] or "mixed",
                     sheet_types=[name for name, chosen in sheet_types.items() if chosen]
                     if request["draw"] else [],
                     requested_plate_count=int(
                         simulated_plate_count(plates_meta) + len(deferred_plates)),
                     completed_plate_count=int(simulated_plate_count(plates_meta)),
                     drawn_plate_count=getattr(ctx, "plates_drawn", None),
                     render_bundles=["maps", "vectors", "record", "writing"]
                     + (["atlas"] if request["draw"] else []),
                     atlas_source=os.path.exists(os.path.join(o, "atlas_source.json")),
                     climate_workers=climate_workers, city_maps=cfg.generate_city_maps,
                     output_bytes=directory_size(o))
    except Exception as exc:                      # noqa: BLE001 - never fatal
        print(f"Warning: could not record build time: {exc}")


def _reckon_goods(out_dir: str, lore_data: Dict[str, Any], stats: Dict[str, Any],
                  realms: Mapping[str, List[str]], named: Mapping[str, Any],
                  author_lore: Mapping[str, Any], radius_km: float,
                  held_counts: Optional[Dict[str, Any]] = None) -> bool:
    """The markets again, read from the saved world (world/goods.py) with the
    author's changes in. Failure stops publication instead of keeping stale
    summary-word goods beside a newly written numerical archive.

    ``held_counts`` are the saved counts a local rebuild reads the world's
    against (:func:`_held_market_counts`), not the summary words' counts."""
    from .markets import apply as apply_markets, generated as generated_markets
    keys = ("markets", "market_counts", "own_goods")
    before = json.dumps({key: lore_data.get(key) for key in keys}, sort_keys=True, default=str)
    lore_data["market_counts"] = held_counts
    # The goods, the deposits and their names each read the saved summary (11
    # MB at Quick, four parses, 0.2 s): parsed once here and read-only, so a
    # reader that tried to change it would fail rather than change the next.
    from .manifest import shared_reads
    with shared_reads(("world_summary.json",), frozen=True):
        rows = generated_markets(lore_data, stats, realms, named, radius_km,
                                 world_dir=out_dir, strict_ground=True)
    lore_data["markets"] = rows
    apply_markets(lore_data, author_lore.get("markets"), named)
    stats["lore"] = lore_data
    return json.dumps({key: lore_data.get(key) for key in keys}, sort_keys=True, default=str) != before


def _goods_beside(out_dir: str, story: bytes, realms, named, author_lore, radius_km, held_counts) -> Tuple[Dict[str, Any], List[str]]:
    """:func:`_reckon_goods` in a process of its own: the parts of the lore
    it rewrote and the ones it took away, for :func:`_take_goods`.
    ``story`` is ``publication_work.packed_story``."""
    import pickle
    from .manifest import pending_summary
    lore_data, stats = pickle.loads(story)
    before = {key: pickle.dumps(value) for key, value in lore_data.items()}
    stats["lore"] = lore_data
    with pending_summary(out_dir, stats):
        _reckon_goods(out_dir, lore_data, stats, realms, named, author_lore, radius_km, held_counts)
    # The markets, and every page that quotes their goods (economic_facts.sync).
    return ({key: value for key, value in lore_data.items() if pickle.dumps(value) != before.get(key)},
            [key for key in before if key not in lore_data])


def _take_goods(lore_data: Dict[str, Any], stats: Dict[str, Any], reckoned) -> None:
    changed, gone = reckoned
    lore_data.update(changed)
    for key in gone:
        lore_data.pop(key, None)
    stats["lore"] = lore_data


def _held_market_counts(ctx: SimpleNamespace) -> Optional[Dict[str, Any]]:
    """The counts of makers and markets the saved lore was written with, for
    a local rebuild that holds the peoples (world/local_peoples.py); None
    otherwise, and a full rebuild counts afresh."""
    if getattr(ctx, "held_peoples", None) is None:
        return None
    counts = ((ctx.previous_summary or {}).get("lore") or {}).get("market_counts")
    return json.loads(json.dumps(counts)) if isinstance(counts, Mapping) else None


def _archive_members(cfg: PlanetConfig, sim: SimpleNamespace) -> dict:
    """The archive's values and lazy conversions, shared with placement."""
    tec, clim, glacial, hyd = sim.tec, sim.clim, sim.glacial, sim.hyd
    elev, land, biome_id = sim.elev, sim.land, sim.biome_id
    canopy, aridity = sim.canopy, sim.aridity
    surface, resources, domestication = sim.surface, sim.resources, sim.domestication
    civ, fant, settle = sim.civ, sim.fant, sim.settle
    physiography, aquifers = sim.physiography, sim.aquifers
    ridge_analysis = sim.ridge_analysis
    if cfg.save_npz:
        from .field_schema import ARCHIVE_SCHEMA_VERSION
        from .climate import SEASONAL_FRAME_VERSION
        from .moisture import moisture_export_fields
        from .ridge_skeleton import ridge_export_fields
        from .soil_water import export_fields as soil_water_export_fields
        geologic_arrays = {}
        if tec.foundation is not None:
            geologic_arrays = {
                "geologic_terrane_id": tec.foundation_terrane_id,
                "geologic_crust_age_myr": tec.foundation_crust_age_myr,
                "geologic_crust_thickness_km": tec.foundation_crust_thickness_km,
                "geologic_foundation_age_myr": np.array(
                    [tec.foundation_selected_age_myr], dtype=np.float32),
            }
            # The era's ore belts and old seas, when its history kept them
            # (world/geologic_history.py FOUNDATION_RECORD).
            for name, value in (("geologic_event_mask", tec.foundation_event_mask),
                                ("geologic_shelf_sea_myr", tec.foundation_shelf_sea_myr),
                                ("geologic_warm_shelf_myr", tec.foundation_warm_shelf_myr)):
                if value is not None:
                    geologic_arrays[name] = np.asarray(
                        value, dtype=np.uint8 if name == "geologic_event_mask" else np.float32)
        # Saved only when a described region names what its ground is made
        # of, so every other world's archive is exactly what it was.
        sand_arrays = {}
        if sim.ground_surface is not None:
            sand_arrays = {"ground_surface": sim.ground_surface.astype(np.int8)}
        # What the waves did to each cell, saved only when they wore the
        # coasts (world/coastal_erosion.py), so a world at 0 is unchanged.
        coastal_arrays = {}
        if getattr(tec, "coastal_wear_m", None) is not None:
            coastal_arrays = {"coastal_wear_m": np.asarray(tec.coastal_wear_m, dtype=np.float32)}
        # Where the author painted a biome. Absent unless they did, so an
        # unpainted world's archive is the one it always was.
        author_arrays = {}
        painted_mask = getattr(sim, "biome_author", None)
        if painted_mask is not None:
            author_arrays = {"biome_author": np.asarray(painted_mask, dtype=np.uint8)}
        # A member given as ``lambda: ...`` is made each time the archive's
        # checks, writer and index read it, and let go after: the float32
        # copies are not all held at once (manifest._MadeWhenRead).
        return dict(
            **({"island_families": np.frombuffer(json.dumps(sim.published["island_families"],
                                                            separators=(",", ":")).encode(), dtype=np.uint8)}
               if sim.published.get("island_families") else {}),
            archive_schema_version=np.array(ARCHIVE_SCHEMA_VERSION, dtype=np.int16),
            seasonal_frame_version=np.array(SEASONAL_FRAME_VERSION, dtype=np.int16),
            climate_coupling_schema=np.array(sim.published["climate_coupling"]["schema_version"], dtype=np.int16),
            elevation=lambda: elev.astype(np.float32),
            land=land,
            # Named later than deposit placement, before the archive write.
            landmass_id=lambda: sim.landmass_id,
            plate_id=lambda: tec.plate_id.astype(np.int16),
            boundary_type=tec.btype,
            boundary_intensity=lambda: tec.b_intensity.astype(np.float32),
            plate_velocity_east=lambda: tec.vel_e.astype(np.float32),
            plate_velocity_north=lambda: tec.vel_n.astype(np.float32),
            continental_crust=tec.continental_mask,
            temp_annual=lambda: clim.temp_annual.astype(np.float32),
            temp_warmest=lambda: clim.temp_warmest.astype(np.float32),
            temp_coldest=lambda: clim.temp_coldest.astype(np.float32),
            precip_annual=lambda: clim.precip_annual.astype(np.float32),
            **(dict(observed_lake_subcells=hyd.observed_lake_subcells, observed_river_name_id=hyd.observed_named_rivers, observed_lake_fraction=hyd.observed_lake_fraction.astype(np.float32),
                    observed_shore_id=hyd.observed_shore_id, observed_koppen=clim.observed_koppen, observed_land_cover=clim.observed_land_cover,
                    observed_temp_monthly=clim.observed_temp_monthly,
                    observed_precip_monthly=clim.observed_precip_monthly)
               if cfg.real_earth == "observed" else {}),
            **moisture_export_fields(clim),
            **ridge_export_fields(ridge_analysis),
            wind_u=lambda: clim.wind_u_annual.astype(np.float32),
            wind_v=lambda: clim.wind_v_annual.astype(np.float32),
            current_u=lambda: clim.current_u.astype(np.float32),
            current_v=lambda: clim.current_v.astype(np.float32),
            sst_anomaly=lambda: clim.sst_anomaly.astype(np.float32),
            **hyd.export_fields(),
            tidal_range_m=hyd.tides.tidal_range_m,
            coastal_tidal_range_m=hyd.tides.coastal_range_m,
            intertidal_fraction=hyd.tides.intertidal_fraction,
            orbital_obliquity_deg=np.array(
                [clim.orbital_state["obliquity_deg"]], dtype=np.float32),
            # Only fixed light saves its geometry; a rotating world's archive
            # stays as it was before fixed light existed (orbit.saved_illumination).
            **(dict(illumination_model_version=np.array([1], dtype=np.int16),
                    illumination_fixed=np.array([1], dtype=np.uint8),
                    substellar_lat_deg=np.array([cfg.substellar_lat_deg], dtype=np.float32),
                    substellar_lon_deg=np.array([cfg.substellar_lon_deg], dtype=np.float32))
               if cfg.illumination_mode == "fixed" else {}),
            orbital_eccentricity=np.array(
                [clim.orbital_state["eccentricity"]], dtype=np.float32),
            orbital_precession_deg=np.array(
                [clim.orbital_state["precession_deg"]], dtype=np.float32),
            orbital_distance_au=np.array(
                [clim.orbital_state["semi_major_axis_au"]], dtype=np.float32),
            annual_mean_stellar_flux_wm2=np.array([
                clim.orbital_state["annual_mean_stellar_flux_wm2"]],
                dtype=np.float32),
            ice_fraction=lambda: clim.ice_fraction.astype(np.float32),
            ice_thickness_m=lambda: clim.ice_thickness_m.astype(np.float32),
            biome_id=biome_id,
            canopy=lambda: canopy.astype(np.float32),
            **{name: getattr(sim, name) for name in SIGNATURE_GROUND_FIELDS if hasattr(sim, name)},
            aridity=lambda: aridity.astype(np.float32),
            **soil_water_export_fields(sim.soil_water),
            # The same fields the build writes. Without these a re-simulated
            # world lost its seasonal frames — which is what the Climate Lab
            # scrubber reads — along with its aquifers, natural regions,
            # farming layer and flood-basalt intensity.
            **_seasonal_climate_frames(clim),
            # Each season's settled air: where a later solve of part of the
            # world starts, and what it holds around its window.
            **_moisture_state_frames(clim),
            physiographic_region=lambda: physiography["region_map"].astype(np.int16),
            aquifer_id=lambda: aquifers["aquifer_map"].astype(np.int16),
            depth_to_water_m=lambda: aquifers["depth_to_water_m"].astype(np.float32),
            aquifer_thickness_m=lambda: aquifers["saturated_thickness_m"].astype(np.float32),
            farming_potential=lambda: domestication["farming_potential"].astype(np.float32),
            farming_origin=lambda: domestication["farming_origin"].astype(np.int16),
            wild_crop_count=lambda: domestication["stand_count"].astype(np.int16),
            bio_realm=lambda: sim.biogeography["realm_map"].astype(np.int16),
            igneous_province_intensity=np.asarray(
                getattr(tec, "igneous_province_intensity",
                        np.zeros_like(elev)), dtype=np.float32),
            lithology_model_version=np.array(1, dtype=np.int16),
            lithology_id=surface.lithology_id,
            rock_family_id=surface.rock_family_id,
            surface_cover_id=surface.surface_cover_id,
            present_ice_cover=surface.present_ice_cover,
            bedrock_id=surface.bedrock_id,
            soil_id=surface.soil_id,
            soil_depth_m=lambda: surface.soil_depth_m.astype(np.float32),
            soil_fertility=lambda: surface.fertility.astype(np.float32),
            soil_rockiness=lambda: surface.rockiness.astype(np.float32),
            soil_drainage=lambda: surface.drainage.astype(np.float32),
            soil_organic_carbon=lambda: surface.organic_carbon.astype(np.float32),
            surface_crust_age_myr=lambda: surface.crust_age_myr.astype(np.float32),
            glacial_intensity=lambda: glacial.intensity.astype(np.float32),
            glacial_maximum_ice_thickness_m=lambda: (
                glacial.maximum_ice_thickness_m.astype(np.float32)),
            glacial_ice_flux=lambda: glacial.ice_flux.astype(np.float32),
            glacial_erosion_m=lambda: glacial.erosion_m.astype(np.float32),
            glacial_deposition_m=lambda: glacial.deposition_m.astype(np.float32),
            glacial_lake_potential=lambda: glacial.lake_potential.astype(np.float32),
            glacial_lake_density_per_10000_km2=lambda: (
                glacial.lake_density_per_10000_km2.astype(np.float32)),
            fjord_density=lambda: glacial.fjord_density.astype(np.float32),
            resource_primary_id=lambda: resources.primary_id.astype(np.int16),
            resource_prospectivity=lambda: resources.prospectivity.astype(np.float32),
            resource_diversity=lambda: resources.diversity.astype(np.int16),
            resource_development_potential=lambda: (
                resources.development_potential.astype(np.float32)),
            resource_hydrocarbons=lambda: resources.hydrocarbons_potential.astype(np.float32),
            resource_coal=lambda: resources.coal_potential.astype(np.float32),
            resource_iron=lambda: resources.iron_potential.astype(np.float32),
            resource_banded_iron=lambda: resources.banded_iron_potential.astype(np.float32),
            resource_copper=lambda: resources.copper_potential.astype(np.float32),
            resource_precious=lambda: resources.precious_potential.astype(np.float32),
            resource_evaporites=lambda: resources.evaporites_potential.astype(np.float32),
            resource_strategic=lambda: resources.strategic_potential.astype(np.float32),
            resource_geothermal=lambda: resources.geothermal_potential.astype(np.float32),
            resource_uranium=lambda: resources.uranium_potential.astype(np.float32),
            resource_lithium=lambda: resources.lithium_potential.astype(np.float32),
            resource_rare_earths=lambda: resources.rare_earths_potential.astype(np.float32),
            resource_bauxite=lambda: resources.bauxite_potential.astype(np.float32),
            resource_phosphate=lambda: resources.phosphate_potential.astype(np.float32),
            resource_diamonds=lambda: resources.diamonds_potential.astype(np.float32),
            resource_offshore_hydrocarbons=lambda: (
                resources.offshore_hydrocarbons_potential.astype(np.float32)),
            suitability=lambda: civ.suitability.astype(np.float32),
            realm=settle.realm,
            realm_growth_km=np.asarray(getattr(settle, "realm_growth_km", np.full(
                settle.realm.shape, -1.0, np.float32)), dtype=np.float32),
            fantasy_id=(fant.id_map if fant is not None else np.zeros_like(biome_id)),
            fantasy_intensity=(fant.intensity.astype(np.float32) if fant is not None
                               else np.zeros(biome_id.shape, np.float32)),
            **geologic_arrays,
            **sand_arrays,
            **coastal_arrays,
            **author_arrays,
            dune_type_id=lambda: sim.dunes["dune_type_id"].astype(np.int8),
            dune_drift_deg=lambda: sim.dunes["dune_drift_deg"].astype(np.float32),
            dune_sand_thickness_m=lambda: sim.dunes["dune_sand_thickness_m"].astype(np.float32),
            dune_height_m=lambda: sim.dunes["dune_height_m"].astype(np.float32),
        )

    return {}


def _stage_archive(ctx: SimpleNamespace, archive: Mapping[str, Any], simulation=None, terrain=None
                   ) -> Callable[..., Any]:
    """The archive compressed on a thread of its own, beside its place; a
    call that gives the :class:`manifest.StagedArchive`. The checkpoints
    (``simulation``, ``terrain``) look their arrays up in it there next.

    Nothing of the saved world changes before that is published. Its
    invariants are read from the file by the checks a local rebuild must
    pass before its map opens (scientific_validation), not here as well.
    :func:`_publish_world` takes away one a build that stopped never
    published.
    """
    from concurrent.futures import ThreadPoolExecutor
    from .manifest import StagedArchive, clear_staged
    # One a build that was killed left; no other writes in this folder now.
    clear_staged(ctx.out_dir)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cartovox-archive")
    job = pool.submit(StagedArchive, f"{ctx.out_dir}/world_data.npz", archive, checked=False)

    def pack():
        from . import stage_checkpoint
        made = job.result().index
        try:
            stage_checkpoint.pack(terrain, made, signed=True)
            stage_checkpoint.pack(simulation, made)
        except Exception:  # noqa: BLE001 - the checkpoints then do it themselves
            pass
    packed = pool.submit(pack)
    pool.shutdown(wait=False)

    def unpublished():
        packed.exception()
        try:
            job.result().discard()
        except Exception:  # noqa: BLE001 - raised where the archive is written
            pass
    ctx.unfinished.append(unpublished)
    ctx.checkpoints_packed = packed
    return job.result


def _write_simulation_record(ctx: SimpleNamespace, sim: SimpleNamespace, archive=None, staged=None) -> None:
    """The numerical archive and the three reports that describe the simulation."""
    o, cfg = ctx.out_dir, ctx.cfg
    physiography, aquifers, domestication = sim.physiography, sim.aquifers, sim.domestication
    if staged is not None:
        staged().publish(wait_for_readers=True)
    elif cfg.save_npz:
        atomic_savez_compressed(f"{o}/world_data.npz", wait_for_readers=True,
                                **(archive if archive is not None else _archive_members(cfg, sim)))

    # The three reports the endpoints serve. Left unwritten they did not
    # disappear — they stayed on disk describing the terrain the author had
    # just changed, so the aquifer view went on answering, about a world that
    # no longer existed.
    atomic_write_json(f"{o}/physiography.json",
                      {key: value for key, value in physiography.items()
                       if key != "region_map"})
    atomic_write_json(f"{o}/aquifers.json",
                      {key: value for key, value in aquifers.items()
                       if key not in ("aquifer_map", "depth_to_water_m",
                                      "saturated_thickness_m",
                                      "productivity_field")})
    from .domestication import summarise as _summarise_domestication
    _domestication_report = _summarise_domestication(domestication)
    _domestication_report["influenced_hearths"] = bool(
        cfg.use_domestication_hearths)
    atomic_write_json(f"{o}/domestication.json", _domestication_report)
    from .biogeography import REALM_FILE, summarise as _summarise_realms
    atomic_write_json(os.path.join(o, REALM_FILE), _summarise_realms(sim.biogeography))
