"""A flat world's build (docs/design/flat-worlds.md, P1-P2; experimental).

With ``world_shape = "flat"`` the world is simulated on a plane, with no
globe behind it: the planar grid (world/planar_grid.py), the sun's
insolation field (world/flat_sun.py), plates and relief on the plane
(world/flat_tectonics.py), and P1's climate, water and biomes
(world/flat_climate.py). :func:`build` runs them end to end and writes the
world's folder, which is a Library world (P2):

* ``world_config.json``: every setting, as any world's;
* ``flat_world.npz``: the fields (elevation, land, the outline, plates,
  sunlight by month, temperature, winds, rain, currents, Köppen classes,
  discharge, rivers, lakes, biomes);
* ``world_data.npz``: the same fields under the names the globe's saved
  archive gives them (``elevation``, ``land``, ``temp_annual``,
  ``precip_annual``, ``biome_id``, ``is_river``, ``lake`` ...), so a
  reader of saved worlds finds what it reads;
* ``flat_world.json``: what was built and its measures;
* ``world_summary.json``: the world's summary as the Library reads one
  (``planet``, ``landmasses``, ``names``), with ``flat_world`` beside it;
* ``maps/*.png``: relief, biomes, sunlight, temperature, rain, winds,
  plates and the realms and roads (:data:`MAPS`), and the relief and biome
  sheets again as ``01_relief.png`` and ``02_biomes.png`` for the Library's
  cards, and under ``projection_sources/`` as the clean copies the players'
  handout and the interactive page are built on;
* the peoples (P5b): their places, realms, roads, sea lanes, names and
  lore, under the globe's names and files (world/flat_peoples.py places
  them, world/flat_publish.py writes them). A rebuild holds the places
  whose ground did not change, and their names.

The author's Sculpt marks (``overrides.json`` ``flat_sculpt``: raise,
lower, paint land, paint sea) are pressed into the ground after the plates
and before the climate, so a rebuild with them is a whole rebuild of the
world. world/flat_library.py reads the folder for the World map. Nothing
here is read by a globe or a disc.
"""

from __future__ import annotations

import io
import math
import os
import time
from typing import Any, Callable, Dict, Optional

import numpy as np

from .planar_grid import planar_grid_for

#: 2: the folder is a Library world (world_data.npz, world_summary.json,
#: the Sculpt marks). 3: the flat climate proper (P3): monthly fields, the
#: seasons under the globe's names, currents, Köppen classes. 4: the water
#: (P4, world/flat_hydrology.py): filled hollows, lakes by their balance,
#: the rivers' months and regimes under the globe's names. 5: the ground
#: the peoples read (P5a, world/flat_ground.py): soils, resources, canopy,
#: wild crops and aquifers under the globe's names. 6: the peoples (P5b,
#: world/flat_publish.py): places, realms, roads, sea lanes and names.
SCHEMA_VERSION = 6
MAPS = ("relief", "biomes", "sunlight", "temperature", "rain", "winds", "currents", "koppen",
        "rivers", "plates", "realms")
#: The globe archive's four seasons and the flat sun's months each is the
#: mean of: the year turns from the sun's widest path (month 0 begins just
#: after it), so midwinter, for the middle of the sheet, straddles the turn.
SEASON_MONTHS = {"midwinter": (11, 0), "spring": (2, 3), "midsummer": (5, 6),
                 "autumn": (8, 9)}
#: The Library's card pictures, copies of two of the maps.
CARD_SHEETS = {"relief": "01_relief.png", "biomes": "02_biomes.png"}
#: Sculpt marks: raise or lower the ground, or paint land or sea.
SCULPT_MODES = ("raise", "lower", "land", "sea", "landform", "island_outline")
#: The most marks a world keeps, and the brush's reach and push.
SCULPT_LIMIT = 400
SCULPT_RADIUS_KM = (10.0, 5000.0)
SCULPT_AMOUNT_M = (10.0, 6000.0)
SCULPT_DEFAULT_AMOUNT_M = 800.0
#: Painted land stands at least this high at the brush's middle, painted
#: sea at least this deep: enough to be land or sea, not a range or a trench.
PAINT_LAND_M = (60.0, 320.0)
PAINT_SEA_M = (60.0, 420.0)
#: The longest side of a drawn map, px.
MAP_LONG_SIDE_PX = 1200
VOID_RGB = (18, 20, 26)
WALL_RGB = (58, 52, 48)
RIVER_RGB = (52, 110, 184)


def is_flat(cfg) -> bool:
    return str(getattr(cfg, "world_shape", "globe") or "globe") == "flat"


def build(cfg, log_callback: Optional[Callable[[str], None]] = None,
          progress_callback: Optional[Callable[[float, str], None]] = None,
          preview_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
          terrain: Optional[Callable[..., Any]] = None,
          ) -> Dict[str, Any]:
    """Build a flat world into ``cfg.out_dir`` and return its summary.

    ``preview_callback`` receives the pictures of the plane as it is built
    (:func:`live_picture`), as a globe's build hands on its stages
    (world/live_preview.py); they are settled before this returns.

    ``terrain(grid, cfg, tec, sun, step=)`` replaces the climate step: it may
    work the prepared ground (``tec``) and returns the climate the build goes
    on with (the Slope Detail Curve, world/world_slope_detail.py). Any other
    build lays down new ground, so a slope grain of the old one is dropped."""
    from contextlib import nullcontext
    from dataclasses import replace
    from . import live_preview as lp
    from . import world_reproduction
    if world_reproduction.enabled(cfg.out_dir):
        from .override import get_world_overrides
        world_reproduction.check_edits(cfg.out_dir, cfg, get_world_overrides(cfg.out_dir))
        return redraw_preserved(cfg, log_callback=log_callback, progress_callback=progress_callback)
    if terrain is None:
        from .world_slope_detail import forget as forget_slope_detail
        forget_slope_detail(cfg.out_dir)
    scope = nullcontext()
    globe_source = None
    if cfg.flat_edge == "ring" and cfg.ring_globe and cfg.ring_globe_land_mode.endswith("_biomes"):
        from .custom_biomes import installed
        from .ringworld import read_globe_source
        os.makedirs(cfg.out_dir, exist_ok=True)
        globe_source = read_globe_source(cfg, cfg.out_dir)
        # Each id is meaningful in its world's table. Carry the source rows
        # with the pixels, retaining any other slots already authored on the ring.
        rows = {row["id"]: row for row in cfg.custom_biomes}
        rows.update((row["id"], row) for row in globe_source.custom_biomes)
        cfg = replace(cfg, custom_biomes=tuple(rows.values()))
        scope = installed(cfg.custom_biomes)
    finished = False
    try:
        with scope:
            summary = _build(cfg, log_callback, progress_callback, preview_callback, globe_source,
                             terrain=terrain)
        finished = True
        return summary
    finally:
        if preview_callback is not None:
            lp.settle(cfg.out_dir, cancel=not finished)


def live_picture(grid, stage: str, values: Dict[str, Any]):
    """A stage of a flat world's build as its own maps draw it
    (:func:`draw_maps`), on the plane's rectangle: its relief as the plates
    left it, the rain once the climate is solved, the biomes and rivers
    after. RGBA, clear past the sheet's outline, so the plane's shape shows
    on the build window's dark stage."""
    from PIL import Image
    from .biomes import BIOME_COLORS, BIOME_INDEX
    elev = np.asarray(values["elevation"], dtype=float)
    land = np.asarray(values["land"], dtype=bool)
    shade = np.where(land, hillshade(grid, elev), 0.36)
    if stage == "relief":
        rgb = np.where(land[..., None], _ramp(elev, LAND_RAMP), _ramp(elev, SEA_RAMP))
        image = _finish(grid, rgb, shade=shade)
    elif stage == "climate":
        rgb = np.where(land[..., None], _ramp(values["precipitation"], RAIN_RAMP),
                       _ramp(elev, SEA_RAMP))
        image = _finish(grid, rgb, shade=shade)
    else:
        colours = np.asarray(BIOME_COLORS, dtype=float)
        biome = np.asarray(values["biome"])
        rgb = colours[np.where(biome >= 0, biome, BIOME_INDEX["ocean"])]
        image = _finish(grid, rgb, shade=shade, rivers=np.asarray(values["rivers"], dtype=bool),
                        smooth=False)
    if grid.edge == "walled":
        # The wall is the sheet's frame: all of it is drawn.
        return image.convert("RGBA")
    inside = Image.fromarray(np.asarray(grid.inside, dtype=np.uint8) * 255, "L")
    image.putalpha(inside.resize(image.size, Image.Resampling.BILINEAR))
    return image


def prepare_ground(cfg, grid, *, marks=None, globe_source=None, say=lambda _: None,
                   progress=lambda fraction, phase: None):
    """Native workshop handoff, before world edits, sunlight and water.

    The caller owns cfg.out_dir. Imported maps and detailed globe floors
    archive their sources there, so a preview must supply a private folder.
    """
    from types import SimpleNamespace
    from . import flat_tectonics

    out_dir = cfg.out_dir
    rng = np.random.default_rng(int(cfg.seed))
    t = time.time()
    if grid.edge == "ring" and cfg.ring_globe:
        # The globe read at the ring's own detail along its belt (RD49).
        from .ring_globe_detail import detailed, report
        from .ringworld import read_globe_source
        if globe_source is None:
            globe_source = read_globe_source(cfg, out_dir)
        globe_source = detailed(globe_source, grid, cfg, out_dir,
                                progress=lambda share: progress(0.05 + 0.04 * share, "plates"))
        read = report(globe_source, grid, cfg)
        if read["scale"] > 1:
            say(f"  globe read along the belt at {read['read_cell_deg']} degree cells, "
                f"{read['scale']}x its saved {read['source_cell_deg']} ({read['kind']}), "
                f"in {time.time() - t:.1f} s")
    tec = flat_tectonics.build(grid, cfg, rng, destination=out_dir, globe_source=globe_source)
    from .terrain_import import ground_as_supplied
    from .terrain_snapshot import baked
    as_supplied = bool(cfg.terrain_heightmap_path) and ground_as_supplied(cfg)
    terrain = plate_guide = None
    if cfg.terrain_heightmap_path:
        from .terrain_import import import_heightfield
        from .tectonic_guide import load_sidecar as load_plates
        terrain = import_heightfield(cfg, grid, reference_elevation=tec.elevation)
        tec.elevation = np.where(grid.inside, terrain.elevation, np.float32(0.0)).astype(np.float32)
        tec.land = np.asarray(terrain.land, dtype=bool) & grid.inside
        plate_source = (terrain.local_source if os.path.isabs(terrain.local_source)
                        else os.path.join(out_dir, terrain.local_source))
        plate_guide = load_plates(plate_source, grid.w, grid.h)
        if plate_guide is not None and "plate_id" in plate_guide:
            tec.plate_id = np.asarray(plate_guide["plate_id"], dtype=tec.plate_id.dtype)
    if marks is None:
        marks = sculpt_marks(out_dir)
    else:
        marks = [clean_mark(mark) for mark in marks[:SCULPT_LIMIT]]
    unbaked_marks = [mark for mark in marks if not baked(mark)]
    if unbaked_marks:
        tec.elevation = apply_sculpt(grid, tec.elevation, unbaked_marks)
        tec.land = (tec.elevation > 0.0) & grid.inside
        say(f"  {len(unbaked_marks)} sculpt mark{'' if len(unbaked_marks) == 1 else 's'} pressed into the ground")
    return SimpleNamespace(grid=grid, tec=tec, marks=marks, as_supplied=as_supplied,
                           coverage=terrain.coverage if terrain is not None else None,
                           plate_guide=plate_guide)


def _build(cfg, log_callback, progress_callback, preview_callback, globe_source,
           terrain=None) -> Dict[str, Any]:
    from . import flat_climate, flat_sun
    from .terrain_snapshot import baked
    from . import live_preview as lp
    from .config import write_world_config
    from .manifest import atomic_write_json

    def say(text: str) -> None:
        if log_callback is not None:
            log_callback(text)

    def progress(fraction: float, label: str) -> None:
        if progress_callback is not None:
            progress_callback(fraction, label)

    started = time.time()
    timings: Dict[str, float] = {}

    def lap(name: str, since: float) -> float:
        now = time.time()
        timings[name] = round(now - since, 3)
        return now

    out_dir = cfg.out_dir
    os.makedirs(out_dir, exist_ok=True)
    # The world as it stands, before anything is written: a rebuild holds
    # its places and their names (world/flat_publish.py).
    from . import flat_publish
    previous = flat_publish.before(out_dir)
    # The atlas the world had: its drawn plates and its choices carry on.
    from .manifest import read_json
    previous_summary = read_json(os.path.join(out_dir, "world_summary.json"), {}) or {}
    grid = planar_grid_for(cfg)
    # Pictures of the plane as it takes shape, drawn beside the build.
    emit_preview = lp.emitter(
        out_dir, preview_callback, fields=False,
        draw=lambda stage, values: lp.numbered_picture(out_dir, "flat",
                                                       live_picture(grid, stage, values)))
    kind = {"ring": "ringworld", "torus": "doughnut planet"}.get(grid.edge, "flat world (experimental)")
    sun_model = (cfg.ring_light_source if grid.edge == "ring" else "star" if grid.edge == "torus"
                 else flat_sun.clean_sun(cfg.flat_sun))
    say(f"{kind}: {grid.w}x{grid.h} cells of {grid.cell_km:.1f} km, "
        f"{grid.edge} edge, {sun_model} sun")
    progress(0.05, "plates")
    t = time.time()
    from .workshop_shape import read, apply_sheet
    edits = read(out_dir, required=bool(previous_summary.get("workshop_shape")))
    # A later saved brush stroke belongs on top of the accepted card.
    # It must not enter the card hash at the next rebuild.
    ground = prepare_ground(cfg, grid, globe_source=globe_source, say=say, progress=progress,
                            marks=[] if edits else None)
    tec, marks, as_supplied = ground.tec, ground.marks, ground.as_supplied
    family = None
    if edits:
        family = apply_sheet(cfg, ground, edits['sheet']).family
        marks = sculpt_marks(out_dir)
        later = [mark for mark in marks if not baked(mark)]
        if later:
            tec.elevation = apply_sculpt(grid, tec.elevation, later)
            tec.land = (tec.elevation > 0.0) & grid.inside
        as_supplied = True
    del ground
    # Replay the World Sculptor after card marks, on the same grid as the
    # saved elevation. A rebuild always starts with fresh, unedited relief.
    nudges = (read_json(os.path.join(out_dir, "overrides.json"), {}) or {}).get("elevation_nudges")
    active_nudges = [op for op in (nudges or [])
                     if isinstance(op, dict) and op.get("enabled", True) and not baked(op)]
    if active_nudges:
        from .override import apply_elevation_nudges
        from .flat_hydrology import settle_hollows
        # The field sent to the brush already includes sediment. Settle
        # once before replay, so a fresh basin is not filled straight up.
        from . import held_lakes
        base = settle_hollows(grid, tec.elevation, tec.land,
                              held=held_lakes.for_build(cfg, grid)).filled_ground
        edited = apply_elevation_nudges(grid, base, active_nudges, gravity_ms2=cfg.gravity, family=family)
        tec.elevation = np.where(grid.inside, edited, tec.elevation)
        tec.land = (tec.elevation > 0.0) & grid.inside
    t = lap("tectonics", t)
    emit_preview("relief", elevation=tec.elevation, land=tec.land)
    say(f"  {len(tec.plates)} plates; land {tec.land[grid.inside].mean():.1%}, "
        f"relief {tec.elevation[grid.inside].min():.0f} m to {tec.elevation.max():.0f} m")
    progress(0.35, "sunlight")
    ring_system_lighting = None
    if grid.edge == "ring":
        from .ring_system import lighting_context_for_ring_dir
        ring_system_lighting = lighting_context_for_ring_dir(out_dir)
    sun = flat_sun.sunlight(grid, cfg, ring_system_lighting=ring_system_lighting)
    t = lap("sunlight", t)
    progress(0.45, "climate")
    climate_timings: Dict[str, float] = {}
    if terrain is not None:
        clim = terrain(grid, cfg, tec, sun,
                       step=lambda share, label: progress(0.45 + 0.27 * share, label))
    else:
        clim = flat_climate.simulate(grid, cfg, sun, tec.elevation, tec.land,
                                     timings=climate_timings, globe_biomes=tec.globe_biomes,
                                     authored_ground=bool(active_nudges) or as_supplied)
    # The hollows the rivers fill are plains in the saved ground too.
    tec.elevation = clim.ground_m.astype(tec.elevation.dtype)
    t = lap("climate", t)
    emit_preview("climate", elevation=tec.elevation, land=tec.land,
                 precipitation=clim.precipitation_mm)
    emit_preview("biomes", elevation=tec.elevation, land=tec.land, biome=clim.biome,
                 rivers=clim.river | clim.lake)
    say(f"  climate: land {clim.measures['temperature_land_c']['mean']:.1f} °C, "
        f"rain on land {clim.measures['rain_land_mm']['mean']:.0f} mm, "
        f"winds {clim.measures['wind_ms']['mean']:.1f} m/s")
    progress(0.72, "soils and resources")
    # The ground the peoples read: soils, resources, canopy, wild crops and
    # aquifers, by the globe's stages on the plane (world/flat_ground.py).
    from . import flat_ground
    ground = flat_ground.build(grid, cfg, tec, clim)
    ground_reports = flat_ground.reports(ground)
    t = lap("ground", t)
    say(f"  ground: soil fertility {float(ground.surface.fertility[tec.land].mean()):.2f}, "
        f"{len(ground.aquifers.get('aquifers') or [])} aquifers, farming possible on "
        f"{float((ground.domestication['farming_potential'][tec.land] > 0.05).mean()):.0%} "
        f"of the land")
    progress(0.8, "maps")
    write_world_config(out_dir, cfg)
    np.savez_compressed(
        os.path.join(out_dir, "flat_world.npz"),
        elevation=tec.elevation.astype(np.float32), land=tec.land, inside=grid.inside,
        plate_id=tec.plate_id.astype(np.int16), boundary=tec.btype,
        continental=tec.continental,
        insolation_monthly=np.round(sun.monthly, 1).astype(np.float16),
        temperature_c=clim.temperature_c.astype(np.float32),
        wind_e=clim.wind_e.astype(np.float32), wind_n=clim.wind_n.astype(np.float32),
        precipitation_mm=clim.precipitation_mm.astype(np.float32),
        current_e=clim.current_e.astype(np.float32), current_n=clim.current_n.astype(np.float32),
        koppen=clim.koppen, aridity=clim.aridity.astype(np.float32),
        snow_share=clim.snow_share.astype(np.float32), growing_months=clim.growing_months,
        sea_ice_months=clim.sea_ice_months,
        discharge_m3s=clim.discharge_m3s.astype(np.float32), river=clim.river,
        lake=clim.lake, downstream=clim.downstream.astype(np.int32),
        biome=clim.biome)
    continent_land = tec.land
    if grid.edge == "ring":
        from .ringworld import continent_floor
        continent_land = continent_floor(grid, cfg, tec.land)
    landmass_id, landmasses = label_landmasses(grid, continent_land)
    # The world's fields under the globe archive's names: what the readers
    # of saved worlds and the peoples (world/flat_peoples.py) read.
    fields = world_fields(grid, tec, sun, clim, landmass_id)
    fields.update(flat_ground.archive_fields(ground))
    t = lap("archive", t)
    # The natural regions on the sheet (world/flat_regions.py), named with
    # the peoples' names below.
    from . import flat_regions
    physiography = flat_regions.build(grid, fields)
    say(f"  {physiography['region_count']} natural regions")
    t = lap("regions", t)
    progress(0.84, "peoples")
    # The peoples on the plane (world/flat_peoples.py), named in the
    # author's own tongues, and saved with the rest of the world's fields.
    from . import flat_peoples
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    with installed_tongues(specs_from_world_dir(out_dir)):
        peoples = flat_peoples.flat_civilisation(grid, fields, cfg, log=say, before=previous,
                                                 physiography=physiography, out_dir=out_dir)
    fields.update(flat_publish.archive_fields(peoples))
    fields.update(flat_regions.archive_fields(physiography))
    if family is not None and len(family.names) > 1:
        import json
        members = family.built(tec.land, active_nudges, wrap_x=grid.wraps, wrap_y=grid.wraps_y)
        fields['island_families'] = np.frombuffer(json.dumps(members).encode(), dtype=np.uint8)
    _save_world_data(out_dir, fields)
    # The rivers, places and routes the atlas plates draw (world/flat_atlas.py).
    from . import flat_atlas
    flat_atlas.write_source(out_dir, fields, peoples, grid=grid, cfg=cfg)
    t = lap("peoples", t)
    flat_regions.write(out_dir, physiography)
    atomic_write_json(os.path.join(out_dir, "aquifers.json"), ground_reports["aquifers"])
    atomic_write_json(os.path.join(out_dir, "domestication.json"),
                      ground_reports["domestication"])
    if ground_reports.get("biogeographic_realms") is not None:
        from .biogeography import REALM_FILE
        atomic_write_json(os.path.join(out_dir, REALM_FILE), ground_reports["biogeographic_realms"])
    os.makedirs(os.path.join(out_dir, "maps"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "projection_sources"), exist_ok=True)
    for name, image in draw_maps(grid, tec, sun, clim, peoples=peoples).items():
        image.save(os.path.join(out_dir, "maps", f"{name}.png"), optimize=True)
        if name == "relief" and grid.edge == "ring":
            from .ringworld import portrait
            portrait(image, cfg).save(os.path.join(out_dir, "maps", "ringworld.png"))
        if name == "relief" and grid.edge == "torus":
            from .torus_world import portrait as torus_portrait
            torus_portrait(image, cfg).save(os.path.join(out_dir, "maps", "torus.png"))
        if name in CARD_SHEETS:
            image.save(os.path.join(out_dir, CARD_SHEETS[name]), optimize=True)
            # The clean copy the players' handout, the interactive page and
            # the tabletop's world picture are built on (the globe's
            # projection_sources): the sheet itself, unlettered.
            image.save(os.path.join(out_dir, "projection_sources", CARD_SHEETS[name]),
                       optimize=True)
    t = lap("maps", t)
    summary = _summary(cfg, grid, tec, sun, clim)
    if grid.edge == "ring":
        from .ringworld import properties
        summary["ringworld"] = properties(cfg)
        if ring_system_lighting and "planet_ring" in ring_system_lighting:
            from .planet_ring import physics_summary
            phys = physics_summary(ring_system_lighting["planet_ring"])
            summary["ring_system_lighting"] = {
                "planet": phys["planet_name"],
                **phys,
            }
        elif ring_system_lighting:
            ecl_ctx = ring_system_lighting.get("eclipse")
            seas_ctx = ring_system_lighting.get("orbital_season")
            lighting_info: Dict[str, Any] = {
                "syzygy_days": ring_system_lighting["syzygy_days"],
                "precession_enabled": ring_system_lighting["precession_enabled"],
            }
            if ecl_ctx:
                from .ring_system import eclipse_monthly_transmission
                trans = eclipse_monthly_transmission(
                    grid, ecl_ctx, months=sun.monthly.shape[0],
                    year_days=float(getattr(cfg, "year_length_days", 365.25) or 365.25),
                )
                loss = 1.0 - trans
                lighting_info["eclipses"] = {
                    "casters": [c["name"] for c in ecl_ctx["casters"]],
                    "caster_ids": [c["id"] for c in ecl_ctx["casters"]],
                    "mean_loss_percent": round(float(loss[:, grid.inside].mean()) * 100.0, 2),
                    "peak_loss_percent": round(float(loss[:, grid.inside].max()) * 100.0, 2),
                }
            if seas_ctx:
                lighting_info["orbital_seasons"] = {
                    "tilt_deg": seas_ctx["tilt_deg"],
                    "node_deg": seas_ctx["node_deg"],
                    "seasonal_swing_deg": seas_ctx["seasonal_swing_deg"],
                }
            summary["ring_system_lighting"] = lighting_info
    if grid.edge == "torus":
        from .torus_world import properties as torus_properties
        summary["torus"] = torus_properties(cfg)
    summary["sculpt_marks"] = len(marks)
    if edits:
        summary["workshop_shape"] = edits['sheet']['digest']
    summary["ground"] = flat_ground.measures(ground)
    summary["peoples"] = {"counts": peoples.summary["counts"], "named": peoples.summary["named"]}
    world_summary = library_summary(summary, grid, tec, landmasses)
    if edits:
        world_summary["workshop_shape"] = summary["workshop_shape"]
    if getattr(ground, "biogeography", None) is not None:
        from .biogeography import published as published_realms
        world_summary["biogeographic_realms"] = published_realms(ground.biogeography)
    progress(0.9, "names and lore")
    # The places, realms, routes, names and lore into the world's files
    # (world/flat_publish.py), in the author's own tongues.
    with installed_tongues(specs_from_world_dir(out_dir)):
        flat_publish.publish(out_dir, grid, cfg, peoples, world_summary, before=previous, log=say)
    t = lap("publish", t)
    # The summary is the world summary's ``flat_world`` too: timed once.
    summary["timings_s"] = dict(timings, total=round(time.time() - started, 3),
                                climate_parts=climate_timings)
    atomic_write_json(os.path.join(out_dir, "flat_world.json"), summary)
    atomic_write_json(os.path.join(out_dir, "world_summary.json"), world_summary)
    # The atlas plates framed on the sheet, waiting to be drawn: framed from
    # the world as just saved, so the summary is written again with them.
    progress(0.96, "atlas plan")
    world_summary.update(flat_atlas.plan(out_dir, previous_summary))
    atomic_write_json(os.path.join(out_dir, "world_summary.json"), world_summary)
    if previous and previous["places"] is not None and peoples.kept:
        from .rebuild_follow import publish_links
        publish_links(out_dir, previous["places"], peoples.kept["pairs"], world_summary["names"], log=say)
    progress(1.0, "done")
    say(f"  done in {summary['timings_s']['total']:.1f} s")
    return world_summary


def redraw_preserved(cfg, log_callback: Optional[Callable[[str], None]] = None,
                     progress_callback: Optional[Callable[[float, str], None]] = None) -> Dict[str, Any]:
    """Redraw a flat/ring/torus world's maps, codex and handbooks from its
    exact saved fields, rivers, settlements, names and lore without rerolling
    simulation."""
    from types import SimpleNamespace
    from .build_stamp import current_stamp
    from .codex import build_codex_vault
    from .dams import saved_reservoir_mask
    from .handbook import build_handbooks
    from .manifest import atomic_write_json, read_json
    from .planar_grid import saved_planar_grid
    from .ui_text import Text
    from .upsample import invalidate_scaled_cache
    from . import world_reproduction

    out_dir = cfg.out_dir
    log = log_callback or (lambda *_: None)
    progress = progress_callback or (lambda *_: None)

    summary = read_json(os.path.join(out_dir, "world_summary.json"), None)
    lore = read_json(os.path.join(out_dir, "world_lore.json"), None)
    if not isinstance(summary, dict) or not isinstance(lore, dict):
        raise ValueError("This world has no saved lore to preserve")
    flat_archive = os.path.join(out_dir, "flat_world.npz")
    world_archive = os.path.join(out_dir, "world_data.npz")
    if not os.path.isfile(flat_archive) or not os.path.isfile(world_archive):
        raise ValueError("This world lacks saved numerical fields to preserve")

    log("[rebuild] preserving saved rivers, settlements, names and lore; redrawing maps and books")
    progress(0.15, Text("Recreating the saved world…"))

    with np.load(flat_archive, allow_pickle=False) as fw, np.load(world_archive, allow_pickle=False) as wd:
        elevation = np.asarray(fw["elevation"], dtype=np.float32)
        land = np.asarray(fw["land"], dtype=bool)
        inside = np.asarray(fw["inside"], dtype=bool)
        config_dict = read_json(os.path.join(out_dir, "world_config.json"), {}) or {}
        grid = saved_planar_grid(config_dict, land.shape[1], land.shape[0], inside=inside)
        tec = SimpleNamespace(
            elevation=elevation,
            land=land,
            plate_id=np.asarray(fw["plate_id"]),
            btype=np.asarray(fw["boundary"]),
        )
        sun = SimpleNamespace(
            annual=np.asarray(fw["insolation_monthly"], dtype=np.float32).mean(axis=0),
        )
        airless = None
        if grid.edge == "ring":
            from .ringworld import airless as ring_airless
            space = ring_airless(grid, cfg)
            airless = space if space.any() else None
        water = None
        if {"channel_regime_id", "discharge_mean_m3s", "lake_regime_id"} <= set(wd.files):
            water = SimpleNamespace(
                channel_regime_id=np.asarray(wd["channel_regime_id"]),
                discharge_mean_m3s=np.asarray(wd["discharge_mean_m3s"]),
                lake_regime_id=np.asarray(wd["lake_regime_id"]),
            )
        clim = SimpleNamespace(
            temperature_c=np.asarray(fw["temperature_c"]),
            wind_e=np.asarray(fw["wind_e"]),
            wind_n=np.asarray(fw["wind_n"]),
            precipitation_mm=np.asarray(fw["precipitation_mm"]),
            current_e=np.asarray(fw["current_e"]) if "current_e" in fw.files else None,
            current_n=np.asarray(fw["current_n"]) if "current_n" in fw.files else None,
            koppen=np.asarray(fw["koppen"]) if "koppen" in fw.files else None,
            river=np.asarray(fw["river"], dtype=bool),
            lake=np.asarray(fw["lake"], dtype=bool),
            biome=np.asarray(fw["biome"]),
            airless=airless,
            water=water,
        )
        peoples = None
        source = read_json(os.path.join(out_dir, "atlas_source.json"), None)
        if isinstance(source, dict) and "realm_id" in wd.files:
            reservoir = saved_reservoir_mask(out_dir, land.shape)
            settle_data = dict(source.get("settlement") or {})
            civ_data = dict(source.get("civilization") or {})
            civ_data.setdefault("cradles", [])
            civ_data.setdefault("secondary", [])
            civ_data.setdefault("towns", [])
            peoples = SimpleNamespace(
                settle=SimpleNamespace(realm=np.asarray(wd["realm_id"]),
                                       reservoir_mask=reservoir, **settle_data),
                civ=SimpleNamespace(**civ_data),
                names=summary.get("names"),
                dam_works=SimpleNamespace(mask=reservoir) if reservoir is not None else None,
            )

    progress(0.45, Text("Redrawing saved rivers and settlements…"))
    os.makedirs(os.path.join(out_dir, "maps"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "projection_sources"), exist_ok=True)
    for name, image in draw_maps(grid, tec, sun, clim, peoples=peoples).items():
        image.save(os.path.join(out_dir, "maps", f"{name}.png"), optimize=True)
        if name == "relief" and grid.edge == "ring":
            from .ringworld import portrait
            portrait(image, cfg).save(os.path.join(out_dir, "maps", "ringworld.png"))
        if name == "relief" and grid.edge == "torus":
            from .torus_world import portrait as torus_portrait
            torus_portrait(image, cfg).save(os.path.join(out_dir, "maps", "torus.png"))
        if name in CARD_SHEETS:
            image.save(os.path.join(out_dir, CARD_SHEETS[name]), optimize=True)
            image.save(os.path.join(out_dir, "projection_sources", CARD_SHEETS[name]),
                       optimize=True)

    progress(0.75, Text("Rebuilding the saved lore and handbooks…"))
    build_codex_vault(out_dir, lore, summary)
    build_handbooks(out_dir, lore, summary)
    invalidate_scaled_cache(out_dir)

    marker_path = os.path.join(out_dir, world_reproduction.MARKER)
    marker = read_json(marker_path, {}) or {}
    marker["redrawn_with"] = current_stamp()
    atomic_write_json(marker_path, marker)
    progress(1.0, Text("Saved world recreated"))
    return summary


def _summary(cfg, grid, tec, sun, clim) -> Dict[str, Any]:
    from .biomes import GENERATED_BIOMES
    inside = grid.inside
    land = tec.land
    area = grid.cell_km ** 2
    # A doughnut's cells differ in size: its land is measured cell by cell.
    land_km2 = (float(grid.cell_area_km2[land].sum()) if grid.torus is not None
                else float(land.sum()) * area)

    def stat(values):
        values = np.asarray(values)
        if not values.size:
            return None
        return {"min": round(float(values.min()), 1), "mean": round(float(values.mean()), 1),
                "max": round(float(values.max()), 1)}

    biomes = {}
    for index, count in zip(*np.unique(clim.biome[land], return_counts=True)):
        biomes[GENERATED_BIOMES[int(index)][0]] = round(float(count) / max(int(land.sum()), 1), 4)
    return {
        "schema_version": SCHEMA_VERSION,
        "experimental": True,
        "world_shape": "flat",
        "seed": int(cfg.seed),
        "grid": {"width": grid.w, "height": grid.h, "cell_km": round(grid.cell_km, 3)},
        "sheet_km": [round(grid.width_km, 1), round(grid.height_km, 1)],
        "outline": str(cfg.flat_outline),
        "edge": grid.edge,
        "sun": sun.model,
        "sun_path_km": list(sun.path_km),
        "world_area_km2": round(grid.world_area_km2),
        "land_share": round(land_km2 / grid.world_area_km2 if grid.torus is not None
                            else float(land[inside].mean()), 4),
        "land_area_km2": round(land_km2),
        "plates": len(tec.plates),
        "elevation_m": stat(tec.elevation[inside]),
        "insolation_wm2": stat(sun.annual[inside]),
        "temperature_c": stat(clim.temperature_c[land]),
        "rain_mm": stat(clim.precipitation_mm[land]),
        "wind_ms": stat(np.hypot(clim.wind_e, clim.wind_n)[inside]),
        "river_cells": int(clim.river.sum()),
        "lake_cells": int(clim.lake.sum()),
        "largest_discharge_m3s": round(float(clim.discharge_m3s.max()), 1),
        "biome_shares": biomes,
        "koppen_shares": _koppen_shares(clim.koppen, land),
        "climate": clim.measures,
        "maps": [f"maps/{name}.png" for name in MAPS],
    }


def _koppen_shares(koppen, land) -> Dict[str, float]:
    """Each Köppen class's share of the land, largest first."""
    from .koppen import KOPPEN_CLASSES
    values = np.asarray(koppen)[np.asarray(land, dtype=bool)]
    values = values[values >= 0]
    if not values.size:
        return {}
    shares = {}
    for index, count in sorted(zip(*np.unique(values, return_counts=True)),
                               key=lambda pair: -pair[1]):
        shares[KOPPEN_CLASSES[int(index)][0]] = round(float(count) / values.size, 4)
    return shares


# ---------------------------------------------------------------------------
# Sculpt marks
# ---------------------------------------------------------------------------

def clean_mark(raw) -> Dict[str, Any]:
    """One Sculpt mark as it is kept, or ValueError.

    ``x_km``/``y_km`` are the brush's middle on the sheet (east and north of
    its middle), ``radius_km`` its reach and ``amount_m`` how far a raise or
    lower moves the ground at the middle.
    """
    from .ui_text import Text
    if not isinstance(raw, dict):
        raise ValueError(Text("A sculpt mark must be an object"))
    mode = str(raw.get("mode") or "")
    if mode not in SCULPT_MODES:
        raise ValueError(Text("A sculpt mark raises, lowers, paints land or paints sea"))
    if mode in ("landform", "island_outline"):
        from .landform_stamps import clean_flat_mark
        cleaned = clean_flat_mark(raw)
        if isinstance(raw.get("baked_terrain"), str) and raw["baked_terrain"]:
            cleaned["baked_terrain"] = raw["baked_terrain"]
        return cleaned
    try:
        x_km = float(raw["x_km"])
        y_km = float(raw["y_km"])
        radius_km = float(raw.get("radius_km", 300.0))
        amount_m = float(raw.get("amount_m", SCULPT_DEFAULT_AMOUNT_M))
    except (KeyError, TypeError, ValueError):
        raise ValueError(Text("A sculpt mark needs a place and a size")) from None
    if not all(math.isfinite(value) for value in (x_km, y_km, radius_km, amount_m)):
        raise ValueError(Text("A sculpt mark needs a place and a size"))
    from .sculpt_height import target_fields
    cleaned = {"mode": mode, "x_km": round(x_km, 3), "y_km": round(y_km, 3),
               "radius_km": round(float(np.clip(radius_km, *SCULPT_RADIUS_KM)), 3),
               "amount_m": round(float(np.clip(amount_m, *SCULPT_AMOUNT_M)), 1),
               **target_fields(raw, mode)}
    if isinstance(raw.get("baked_terrain"), str) and raw["baked_terrain"]:
        cleaned["baked_terrain"] = raw["baked_terrain"]
    return cleaned


def sculpt_marks(world_dir: str) -> list:
    """The Sculpt marks saved with a flat world (``overrides.json``)."""
    from .manifest import read_json
    overrides = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    marks = []
    for raw in (overrides.get("flat_sculpt") or [])[:SCULPT_LIMIT]:
        try:
            marks.append(clean_mark(raw))
        except ValueError:
            continue
    return marks


def submitted_marks(world_dir, raw, *, append=False):
    """Resolve map clicks on the saved sheet and validate the whole edit list."""
    from collections.abc import Mapping
    from .flat_library import saved_grid
    from .ui_text import Text
    if not isinstance(raw, list):
        raise ValueError(Text("Send the Sculpt marks as a list"))
    marks = sculpt_marks(world_dir) if append else []
    if len(marks) + len(raw) > SCULPT_LIMIT:
        raise ValueError(Text("A flat world keeps at most {count} Sculpt marks", count=SCULPT_LIMIT))
    grid = saved_grid(world_dir)
    for item in raw:
        if isinstance(item, Mapping):
            item = dict(item)
            if "x_km" not in item and "lat" in item:
                x, y = grid.frame_point(float(item["lat"]), float(item["lon"]))
                item.update(x_km=float(x), y_km=float(y))
        marks.append(clean_mark(item))
    return marks


def apply_sculpt(grid, elevation, marks) -> np.ndarray:
    """The ground with the marks pressed into it, in order.

    Each mark's weight falls smoothly from 1 at its middle to 0 at its
    reach. A raise or lower moves the ground by ``amount_m`` times the
    weight; painted land is lifted to at least a low plain and painted sea
    sunk to at least a shallow sea, more toward the middle, so the coast
    follows the brush's edge. Outside the outline nothing moves.
    """
    from .sculpt_height import height_gap
    from .sculpt_sheet import sheet_grid
    grid = sheet_grid(grid)
    out = np.asarray(elevation, dtype=np.float64).copy()
    for mark in marks:
        if mark["mode"] in ("landform", "island_outline"):
            from .landform_stamps import apply_flat
            apply_flat(grid, out, mark)
            continue
        east, north = grid.offsets_km(mark["x_km"], mark["y_km"])
        reach = np.clip(1.0 - np.hypot(east, north) / mark["radius_km"], 0.0, 1.0)
        weight = reach * reach * (3.0 - 2.0 * reach)
        touched = (weight > 0.0) & grid.inside
        if not touched.any():
            continue
        if mark.get("height_mode"):
            ground = out[touched]
            out[touched] = ground + height_gap(ground, mark["height_mode"], mark["target_m"]) * weight[touched]
        elif mark["mode"] == "raise":
            out[touched] += mark["amount_m"] * weight[touched]
        elif mark["mode"] == "lower":
            out[touched] -= mark["amount_m"] * weight[touched]
        elif mark["mode"] == "land":
            low, high = PAINT_LAND_M
            out[touched] = np.maximum(out[touched], low + (high - low) * weight[touched])
        else:
            low, high = PAINT_SEA_M
            out[touched] = np.minimum(out[touched], -(low + (high - low) * weight[touched]))
    return out


# ---------------------------------------------------------------------------
# The Library world's files
# ---------------------------------------------------------------------------

def label_landmasses(grid, land):
    """Each land cell's landmass (1 is the largest, 0 is sea) and their rows.

    Four-connected, with both pairs of edges joined on a torus. A row is ``{"id", "area_km2", "cells", "centroid_lat",
    "centroid_lon", "x_km", "y_km", "extent_km"}``, the centroid in frame
    degrees and km.
    """
    from .analysis import label_components
    from .planar_grid import PlanarGrid
    land = np.asarray(land, dtype=bool)
    h, w = land.shape
    if grid.wraps:
        from .planar_grid import torus_parts
        rows = torus_parts(grid, land)
    else:
        # The labeller joins the east and west columns; a sea column on the
        # east keeps a sheet that does not wrap from joining them.
        padded = np.zeros((h, w + 1), dtype=bool)
        padded[:, :w] = land
        _, rows = label_components(PlanarGrid(w + 1, h, grid.cell_km, edge="sea"), padded)
    landmass_id = np.zeros((h, w), dtype=np.int32)
    listed = []
    area = grid.cell_km ** 2
    for rank, row in enumerate(rows, 1):
        area_km2 = float(len(row["cells"])) * area
        cells = row["cells"]
        landmass_id[cells[:, 0], cells[:, 1]] = rank
        x = grid.x_km[cells[:, 1]]
        y = grid.y_km[cells[:, 0]]
        x_mid, y_mid = float(x.mean()), float(y.mean())
        if grid.wraps:
            lat, lon = row["centroid_lat"], row["centroid_lon"]
            x_mid, y_mid = grid.frame_point(lat, lon)
            span = np.linalg.norm(row["span_cells"]) * grid.cell_km
            if grid.torus is not None:
                area_km2 = row["area_km2"]
        else:
            lat, lon = grid.frame_degrees(x_mid, y_mid)
            span = math.hypot(x.max() - x.min(), y.max() - y.min())
        listed.append({
            "id": rank, "label": f"L{rank}",
            "area_km2": round(area_km2, 1),
            "n_cells": int(len(cells)),
            "centroid_lat": round(float(lat), 4), "centroid_lon": round(float(lon), 4),
            "x_km": round(x_mid, 1), "y_km": round(y_mid, 1),
            "extent_km": round(float(span) + grid.cell_km, 1),
        })
    return landmass_id, listed


def globe_boundary_codes(tec) -> np.ndarray:
    """The plates' boundaries in the globe archive's classes
    (world/tectonics.py): closing is a collision on continental crust and
    subduction under the sea, opening a rift on land and a ridge at sea."""
    from . import flat_tectonics as ft
    from .tectonics import COLLIDE, NONE, RIDGE, RIFT, SUBDUCT, TRANSFORM
    crust = np.asarray(tec.continental, dtype=bool)
    codes = np.full(tec.btype.shape, NONE, dtype=np.int8)
    closing = tec.btype == ft.CONVERGENT
    opening = tec.btype == ft.DIVERGENT
    codes[closing & crust] = COLLIDE
    codes[closing & ~crust] = SUBDUCT
    codes[opening & crust] = RIFT
    codes[opening & ~crust] = RIDGE
    codes[tec.btype == ft.TRANSFORM] = TRANSFORM
    return codes


def _save_world_data(out_dir, fields) -> None:
    """``world_data.npz``: the flat world's fields (:func:`world_fields` and
    the ground world/flat_ground.py adds)."""
    from .windows_safe import atomic_write_bytes
    buffer = io.BytesIO()
    np.savez_compressed(buffer, **fields)
    # Whole or not at all: a reader never meets half an archive.
    atomic_write_bytes(os.path.join(out_dir, "world_data.npz"), buffer.getvalue())


def world_fields(grid, tec, sun, clim, landmass_id) -> Dict[str, np.ndarray]:
    """The flat world's fields under the globe archive's names
    (world/field_schema.py), and its own beside them (``flat_*``)."""
    land = tec.land
    biome = np.where(clim.biome >= 0, clim.biome, -1).astype(np.int16)
    return dict(
        **seasonal_fields(grid, clim),
        current_u=clim.current_e.astype(np.float32),
        current_v=clim.current_n.astype(np.float32),
        aridity=np.where(land, clim.aridity, 0.0).astype(np.float32),
        flat_koppen=clim.koppen.astype(np.int16),
        # The twelve months, to a tenth (°C, mm), and each month's share of
        # the day some sun is up, in 250ths.
        flat_temp_monthly=np.round(clim.monthly_c, 1).astype(np.float16),
        flat_precip_monthly=np.round(clim.rain_monthly_mm, 1).astype(np.float16),
        flat_daylight_monthly=np.round(sun.daylight * 250.0).astype(np.uint8),
        flat_snow_share=clim.snow_share.astype(np.float32),
        flat_growing_months=clim.growing_months.astype(np.int8),
        flat_sea_ice_months=clim.sea_ice_months.astype(np.int8),
        elevation=tec.elevation.astype(np.float32), land=land,
        landmass_id=landmass_id,
        plate_id=tec.plate_id.astype(np.int16),
        boundary_type=globe_boundary_codes(tec),
        continental_crust=tec.continental,
        temp_annual=clim.temperature_c.astype(np.float32),
        temp_warmest=clim.monthly_c.max(axis=0).astype(np.float32),
        temp_coldest=clim.monthly_c.min(axis=0).astype(np.float32),
        precip_annual=clim.precipitation_mm.astype(np.float32),
        wind_u=clim.wind_e.astype(np.float32), wind_v=clim.wind_n.astype(np.float32),
        is_river=clim.river & land, lake=clim.lake,
        # A flat world's closed lakes are lakes; none is a dry pan.
        salt_pan=np.zeros(land.shape, dtype=bool),
        discharge_mean_m3s=clim.discharge_m3s.astype(np.float32),
        **river_fields(clim.water),
        biome_id=biome,
        flat_inside=grid.inside,
        flat_insolation_wm2=sun.annual.astype(np.float32),
        flat_daylight=sun.daylight.mean(axis=0).astype(np.float32),
        flat_x_km=grid.x_km.astype(np.float32), flat_y_km=grid.y_km.astype(np.float32))


def river_fields(water) -> Dict[str, np.ndarray]:
    """The rivers' and lakes' months under the globe archive's names
    (world/hydrology.py ``fields``): the river readers (the cell inspector,
    irrigation and reliable water, the regimes map) read them as a globe's."""
    out = {
        "discharge_min_m3s": water.discharge_min_m3s.astype(np.float32),
        "discharge_peak_m3s": water.discharge_peak_m3s.astype(np.float32),
        "permanence_index": water.permanence_index.astype(np.float32),
        "channel_regime_id": water.channel_regime_id.astype(np.int8),
        "drainage_km2": water.drainage_km2.astype(np.float32),
        "channel_receiver": water.downstream.astype(np.int32),
        "lake_regime_id": water.lake_regime_id.astype(np.int8),
        "lake_depth_m": water.lake_depth_m.astype(np.float32),
        "runoff_annual_mm": water.runoff_annual_mm.astype(np.float32),
        "snowmelt_fraction": water.snowmelt_fraction.astype(np.float32),
        "snowpack_mm": water.snowpack_mm.astype(np.float32),
        # The twelve months' flow beside the globe's four seasons.
        "flat_discharge_monthly_m3s": water.discharge_monthly_m3s.astype(np.float32),
    }
    if getattr(water, "channel_morphology_id", None) is not None:
        out["channel_morphology_id"] = water.channel_morphology_id.astype(np.int8)
    if getattr(water, "channel_width_m", None) is not None:
        out["channel_width_m"] = water.channel_width_m.astype(np.float32)
    if getattr(water, "floodplain_width_km", None) is not None:
        out["floodplain_width_km"] = water.floodplain_width_km.astype(np.float32)
    out.update({name: values.astype(np.float32) for name, values in water.seasonal().items()})
    return out


def seasonal_fields(grid, clim) -> Dict[str, np.ndarray]:
    """The four seasons under the globe archive's names
    (world/field_schema.py ``SEASONAL_FIELDS``), each the mean of its two
    months (:data:`SEASON_MONTHS`), at the archive's compact frame size, so
    the climograph, the Climate Lab and the Weather year read a flat world as
    they read a globe. ``precip_raw`` is the season's rain as a yearly rate
    (mm a year), which the readers scale to the year's own total. The void
    takes the world's mean, so every frame is finite."""
    from .grid_sampling import box_grid, compact_shape
    inside = grid.inside
    frame = compact_shape(inside.shape)
    fields: Dict[str, np.ndarray] = {"seasonal_frame_version": np.asarray(2, dtype=np.int64)}
    monthly = {
        "temperature": clim.monthly_c,
        "pressure": clim.pressure_monthly_hpa,
        "wind_u": clim.wind_monthly_e,
        "wind_v": clim.wind_monthly_n,
        "precip_raw": clim.rain_monthly_mm * 12.0,
    }
    for season, months in SEASON_MONTHS.items():
        for name, values in monthly.items():
            mean = np.asarray(values)[list(months)].mean(axis=0)
            fill = float(mean[inside].mean()) if inside.any() else 0.0
            mean = np.where(inside, mean, fill)
            if name == "precip_raw":
                # Every cell with a year's rain keeps a pattern to scale.
                mean = np.maximum(mean, 1e-3)
            fields[f"season_{season}_{name}"] = box_grid(mean, frame).astype(np.float32)
    return fields


def library_summary(flat: Dict[str, Any], grid, tec, landmasses) -> Dict[str, Any]:
    """``world_summary.json`` for a flat world: what the Library and the
    World map read of any world (``planet``, ``landmasses``, ``names``),
    with the flat world's own summary as ``flat_world``."""
    inside = grid.inside
    land = tec.land
    elevation = tec.elevation
    return {
        "world_shape": "flat",
        "experimental": True,
        "seed": flat["seed"],
        "flat_world": flat,
        "names": {},
        "planet": {
            "land_area_km2": flat["land_area_km2"],
            "land_fraction": flat["land_share"],
            "world_area_km2": flat["world_area_km2"],
            "highest_point_m": round(float(elevation[inside].max()), 1),
            "deepest_point_m": round(float(elevation[inside].min()), 1),
            "sheet_km": flat["sheet_km"],
            "cell_km": flat["grid"]["cell_km"],
            # Not the radius of anything: the one whose rows give the sheet's
            # cells (world/planar_grid.py), which the readers that size a
            # cell as pi * radius / rows read here, as the routes' record does.
            "radius_km": float(grid.radius_km),
        },
        # The Library lists landmasses down to the globe's smallest listed size.
        # Each with its middle as the gazetteer reads a ``centroid``.
        "landmasses": [dict(row, centroid={"lat": row["centroid_lat"], "lon": row["centroid_lon"]})
                       for row in landmasses if row["area_km2"] >= 8.0e3 or row["id"] <= 3],
        "land_cells": int(land.sum()),
    }


# ---------------------------------------------------------------------------
# The maps
# ---------------------------------------------------------------------------

def _ramp(values, stops):
    """Colours along a ramp of (value, (r, g, b)) stops."""
    values = np.asarray(values, dtype=float)
    xs = np.array([s[0] for s in stops], dtype=float)
    out = np.empty(values.shape + (3,))
    for k in range(3):
        out[..., k] = np.interp(values, xs, [s[1][k] for s in stops])
    return out


def hillshade(grid, elevation):
    """Light from the north-west, 0 to 1 (0.5 on the flat)."""
    de, dn = grid.gradient(np.maximum(elevation, 0.0) / 1000.0)
    # Exaggerated so a sketch-sized cell still shows its ranges.
    de, dn = de * 40.0, dn * 40.0
    light = np.array([-1.0, 1.0, 1.4])
    light /= np.linalg.norm(light)
    normal = np.stack([-de, -dn, np.ones_like(de)], axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    return np.clip(normal @ light, 0.0, 1.0)


SEA_RAMP = ((-7000.0, (14, 34, 70)), (-3500.0, (24, 52, 98)), (-200.0, (46, 96, 152)),
            (0.0, (78, 134, 190)))
LAND_RAMP = ((0.0, (92, 140, 84)), (300.0, (128, 160, 96)), (900.0, (190, 178, 120)),
             (1800.0, (168, 132, 96)), (3000.0, (140, 120, 112)), (4500.0, (236, 236, 240)))
SUN_RAMP = ((0.0, (12, 14, 30)), (150.0, (70, 46, 110)), (300.0, (196, 92, 70)),
            (450.0, (246, 196, 92)), (650.0, (255, 248, 214)))
TEMP_RAMP = ((-30.0, (60, 70, 160)), (-10.0, (110, 150, 214)), (0.0, (214, 230, 240)),
             (10.0, (156, 206, 146)), (20.0, (246, 214, 110)), (30.0, (214, 86, 50)))
RAIN_RAMP = ((0.0, (232, 208, 160)), (250.0, (214, 196, 120)), (750.0, (140, 190, 110)),
             (1500.0, (60, 150, 140)), (3000.0, (30, 70, 150)))


def _finish(grid, rgb, *, shade=None, rivers=None, smooth=True):
    from PIL import Image
    rgb = np.asarray(rgb, dtype=float)
    if shade is not None:
        rgb = rgb * (0.55 + 0.75 * shade[..., None])
    if rivers is not None:
        rgb[rivers] = RIVER_RGB
    rgb[~grid.inside] = VOID_RGB
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    scale = max(1, int(round(MAP_LONG_SIDE_PX / max(grid.w, grid.h))))
    resample = Image.Resampling.BILINEAR if smooth else Image.Resampling.NEAREST
    image = image.resize((grid.w * scale, grid.h * scale), resample)
    if grid.edge == "walled":
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        thick = max(3, scale * 2)
        draw.rectangle([0, 0, image.width - 1, image.height - 1], outline=WALL_RGB, width=thick)
    return image


def draw_maps(grid, tec, sun, clim, peoples=None) -> Dict[str, Any]:
    """The flat world's maps, as PIL images by name (:data:`MAPS`); the
    realms and roads only with ``peoples`` (world/flat_peoples.py)."""
    from .biomes import BIOME_COLORS, BIOME_INDEX
    elev = tec.elevation
    land = tec.land
    shade = hillshade(grid, elev)
    reservoir = getattr(getattr(peoples, "dam_works", None), "mask", None)
    lakes = clim.lake if reservoir is None else clim.lake | reservoir
    water = clim.river | lakes
    relief = np.where(land[..., None], _ramp(elev, LAND_RAMP), _ramp(elev, SEA_RAMP))
    relief[lakes] = RIVER_RGB
    colours = np.asarray(BIOME_COLORS, dtype=float)
    # A ring's sea beyond its field is frozen through (world/flat_climate.py).
    space = getattr(clim, "airless", None)
    frozen = None if space is None else space & ~land
    if space is not None:
        # And its ground is bare rock, not the lowlands' green.
        relief[frozen] = colours[BIOME_INDEX["ice_cap"]]
        relief[space & land] = colours[BIOME_INDEX["polar_desert"]]
    maps = {"relief": _finish(grid, relief, shade=np.where(land, shade, 0.36), rivers=water)}
    biome = np.where(clim.biome >= 0, clim.biome, BIOME_INDEX["ocean"])
    biome_rgb = colours[biome]
    if frozen is not None:
        biome_rgb[frozen] = colours[BIOME_INDEX["ice_cap"]]
    ground = land if frozen is None else land | frozen
    maps["biomes"] = _finish(grid, biome_rgb, shade=np.where(ground, shade, 0.36),
                             rivers=clim.river, smooth=False)
    coast = land != grid.roll_x(land, 1)
    coast |= land != grid.roll_y(land, 1)

    def with_coast(rgb):
        rgb = np.asarray(rgb, dtype=float).copy()
        rgb[coast] = rgb[coast] * 0.35
        return rgb

    maps["sunlight"] = _finish(grid, with_coast(_ramp(sun.annual, SUN_RAMP)))
    maps["temperature"] = _finish(grid, with_coast(_ramp(clim.temperature_c, TEMP_RAMP)))
    maps["rain"] = _finish(grid, with_coast(_ramp(clim.precipitation_mm, RAIN_RAMP)))
    maps["winds"] = _draw_winds(grid, with_coast(_ramp(clim.temperature_c, TEMP_RAMP) * 0.55
                                                 + 0.45 * 200.0), clim.wind_e, clim.wind_n)
    if clim.current_e is not None:
        # The sea's surface currents over its warmth; the land greyed.
        sea_rgb = _ramp(clim.temperature_c, TEMP_RAMP) * 0.6 + 0.4 * 200.0
        sea_rgb[land] = (168, 164, 156)
        maps["currents"] = _draw_winds(grid, with_coast(sea_rgb), clim.current_e,
                                       clim.current_n, where=~land)
    if clim.koppen is not None:
        from .koppen import KOPPEN_CLASSES
        palette = np.array([row[2] for row in KOPPEN_CLASSES] + [(70, 96, 140)], dtype=float)
        koppen_rgb = palette[np.where(clim.koppen >= 0, clim.koppen, len(KOPPEN_CLASSES))]
        maps["koppen"] = _finish(grid, with_coast(koppen_rgb), shade=np.where(land, shade, 0.5),
                                 smooth=False)
    if clim.water is not None:
        maps["rivers"] = _draw_rivers(grid, land, shade, clim.water, reservoir)
    plates = _plate_colours(tec.plate_id)
    plates[tec.btype == 1] = (214, 64, 52)
    plates[tec.btype == 2] = (64, 120, 214)
    plates[tec.btype == 3] = (236, 236, 236)
    maps["plates"] = _finish(grid, with_coast(plates), smooth=False)
    if peoples is not None:
        maps["realms"] = _draw_realms(grid, land, shade, clim, peoples)
    return maps


#: The realms map's inks: a border, the roads by class, the sea lanes, and
#: the places (capital, regional centre, town).
BORDER_RGB = (60, 44, 36)
SEA_RGB = (176, 198, 214)
ROAD_RGB = {"trunk": (92, 54, 30), "spur": (128, 84, 52), "track": (150, 116, 84)}
SEA_LANE_RGB = (40, 88, 150)
PLACE_RGB = {"capital": (150, 28, 36), "centre": (40, 30, 28), "town": (70, 60, 56)}


def _realm_colours(count: int) -> np.ndarray:
    """A soft colour for each realm, the same for its number every time."""
    rng = np.random.default_rng(23)
    hues = (np.arange(count) * 0.618034 + rng.uniform(0, 1)) % 1.0
    out = np.empty((count, 3))
    for index, hue in enumerate(hues):
        # Pastel: high value, low saturation, so the relief shows through.
        k = (np.array([5.0, 3.0, 1.0]) + hue * 6.0) % 6.0
        rgb = 1.0 - 0.34 * np.clip(np.minimum(k, 4.0 - k), 0.0, 1.0)
        out[index] = rgb * 236.0
    return out


def _draw_realms(grid, land, shade, clim, peoples, *, palette=None, author=None):
    """Each realm in its colour over the shaded land, its borders, the roads
    by class, the sea lanes, and the places: capitals as squares, regional
    centres as rings, towns as dots."""
    realm = np.asarray(peoples.settle.realm)
    held = land & (realm >= 0)
    colours = _realm_colours(int(realm.max()) + 1 if held.any() else 1)
    rgb = np.where(land[..., None], np.array([214.0, 210.0, 200.0]), np.array(SEA_RGB))
    if palette or author:
        from .styles import realm_colour
        colours = np.array([realm_colour(index, author, palette) for index in range(len(colours))])
    rgb[held] = colours[realm[held]]
    rgb = rgb * (0.8 + 0.3 * np.where(land, shade, 0.5)[..., None])
    rgb[clim.lake] = OPEN_LAKE_RGB
    reservoir = getattr(peoples.settle, "reservoir_mask", None)
    if reservoir is not None:
        rgb[reservoir] = OPEN_LAKE_RGB
    # A border is drawn on both realms' sides, half-strength, so it reads as
    # a line between them rather than a cell of its own.
    border = held & ((realm != grid.roll_x(realm, 1)) | (realm != grid.roll_y(realm, 1))
                     | (realm != grid.roll_x(realm, -1)) | (realm != grid.roll_y(realm, -1)))
    rgb[border] = 0.45 * rgb[border] + 0.55 * np.asarray(BORDER_RGB, dtype=float)
    return _draw_transport(grid, _finish(grid, rgb, smooth=False), peoples.settle, peoples.civ,
                           getattr(peoples, "names", None))


def saved_settlement_map(world_dir):
    """The Settlement plate for a saved sheet, including worlds built before the view."""
    from types import SimpleNamespace
    from .manifest import load_json
    from .planar_grid import saved_planar_grid
    from .render import suitability_colours
    from .sheet_style import SHEET_SEA

    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        land = np.asarray(data["land"], bool)
        config = load_json(os.path.join(world_dir, "world_config.json"))
        grid = saved_planar_grid(config, land.shape[1], land.shape[0], inside=data["flat_inside"])
        ramp = suitability_colours(data["suitability"])
        rgb = np.where(land[..., None], ramp, np.asarray(SHEET_SEA, dtype=float))
        from .dams import saved_reservoir_mask
        reservoir = saved_reservoir_mask(world_dir, land.shape)
        if reservoir is not None:
            rgb[reservoir] = OPEN_LAKE_RGB
        image = _finish(grid, rgb, smooth=False)
    source = load_json(os.path.join(world_dir, "atlas_source.json"))
    summary_path = os.path.join(world_dir, "world_summary.json")
    names = (load_json(summary_path) or {}).get("names") if os.path.exists(summary_path) else None
    return _draw_transport(grid, image, SimpleNamespace(**source["settlement"]),
                           SimpleNamespace(**source["civilization"]), names)


def _draw_transport(grid, image, settle, civ, names=None):
    from PIL import ImageDraw
    from .planar_grid import sheet_line_runs
    draw = ImageDraw.Draw(image)
    scale = image.width / grid.w

    def lines(path):
        centres = np.asarray(path, dtype=float).reshape(-1, 2)[:, ::-1] + 0.5
        if not grid.wraps:
            return [[tuple(point) for point in centres * scale]] if len(centres) > 1 else []
        return [[tuple(point) for point in run * scale]
                for run in sheet_line_runs(centres, (grid.w, grid.h), (0, 0, grid.w, grid.h), True, grid.wraps_y)
                if len(run) > 1]

    for path in getattr(settle, "sea_lanes", []) or []:
        for run in lines(path):
            draw.line(run, fill=SEA_LANE_RGB, width=max(1, int(scale * 0.25)))
    classes = list(getattr(settle, "road_class", []) or [])
    for index, path in enumerate(getattr(settle, "roads", []) or []):
        rank = classes[index] if index < len(classes) else "spur"
        width = {"trunk": 0.5, "spur": 0.35}.get(rank, 0.25)
        for run in lines(path):
            draw.line(run, fill=ROAD_RGB.get(rank, ROAD_RGB["spur"]), width=max(1, int(scale * width)))
    service_dirs = list(getattr(settle, "river_service_direction", []) or [])
    services = list(getattr(settle, "river_services", []) or [])
    if services:
        from .route_kinds import pil_river_service
        for index, path in enumerate(services):
            direction = service_dirs[index] if index < len(service_dirs) else "both"
            for run in lines(path):
                pil_river_service(draw, run, max(4.0, scale * 2.2), direction=direction)
    from .nations import settlement_roles
    roles = settlement_roles(names or {})
    for default, prefix, rows in (("town", "t", getattr(civ, "towns", []) or []),
                                  ("centre", "s", civ.secondary), ("capital", "C", civ.cradles)):
        for index, rec in enumerate(rows, 1):
            tier = {"Capital": "capital", "City": "centre"}.get(roles.get(f"{prefix}{index}"), default)
            size = {"town": 0.35, "centre": 0.6, "capital": 0.8}[tier] * scale
            x, y = (int(rec["col"]) + 0.5) * scale, (int(rec["row"]) + 0.5) * scale
            box = [x - size, y - size, x + size, y + size]
            if tier == "capital":
                draw.rectangle(box, fill=PLACE_RGB[tier], outline=(250, 244, 232))
            elif tier == "centre":
                draw.ellipse(box, fill=(250, 244, 232), outline=PLACE_RGB[tier],
                             width=max(1, int(scale * 0.2)))
            else:
                draw.ellipse(box, fill=PLACE_RGB[tier])
    return image


#: The river regimes map: each regime's ink (world/flat_hydrology.py), and
#: the open and closed lakes'.
REGIME_RGB = {1: (28, 78, 168), 2: (92, 150, 214), 3: (176, 140, 92)}
OPEN_LAKE_RGB = (52, 110, 184)
CLOSED_LAKE_RGB = (96, 170, 160)


def _draw_rivers(grid, land, shade, water, reservoir=None):
    """The rivers by their regime over pale ground: perennial deep blue,
    seasonal light blue, ephemeral sand; open lakes blue, closed lakes teal.
    The wider a river's mean flow, the darker its ink."""
    pale = np.where(land[..., None], 226.0, 186.0) * np.ones(land.shape + (3,))
    rgb = pale * (0.82 + 0.25 * np.where(land, shade, 0.5)[..., None])
    for code, ink in REGIME_RGB.items():
        cells = water.channel_regime_id == code
        strength = np.clip(np.log10(np.maximum(water.discharge_mean_m3s[cells], 1.0)) / 4.0, 0.35, 1.0)
        rgb[cells] = (np.asarray(ink, dtype=float)[None] * (1.25 - 0.35 * strength[:, None])
                      ).clip(0, 255)
    rgb[(water.lake_regime_id == 1) | (water.lake_regime_id == 2)] = OPEN_LAKE_RGB
    rgb[water.lake_regime_id == 3] = CLOSED_LAKE_RGB
    if reservoir is not None:
        rgb[reservoir] = OPEN_LAKE_RGB
    return _finish(grid, rgb, smooth=False)


def _plate_colours(plate_id):
    rng = np.random.default_rng(7)
    palette = rng.uniform(90, 200, size=(int(plate_id.max()) + 1, 3))
    return palette[plate_id]


def _draw_winds(grid, rgb, east, north, where=None):
    """Arrows along a flow (a wind or a current) over a faded map, as long
    as the flow is fast against its fastest; ``where`` limits them."""
    from PIL import ImageDraw
    image = _finish(grid, rgb)
    draw = ImageDraw.Draw(image)
    scale = image.width / grid.w
    step = max(4, int(round(max(grid.w, grid.h) / 36)))
    shown = grid.inside if where is None else grid.inside & where
    speed = np.hypot(east, north)
    peak = max(float(np.percentile(speed[shown], 99)) if shown.any() else 0.0, 1e-9)
    for row in range(step // 2, grid.h, step):
        for col in range(step // 2, grid.w, step):
            if not shown[row, col]:
                continue
            u = float(east[row, col])
            v = float(north[row, col])
            length = step * scale * 0.45 * min(math.hypot(u, v) / peak, 1.0)
            if length < 2.0:
                continue
            angle = math.atan2(-v, u)
            x0 = (col + 0.5) * scale
            y0 = (row + 0.5) * scale
            x1 = x0 + math.cos(angle) * length
            y1 = y0 + math.sin(angle) * length
            draw.line([(x0, y0), (x1, y1)], fill=(24, 28, 40), width=2)
            # The arrow's head: two strokes back from its tip.
            for side in (0.5, -0.5):
                draw.line([(x1, y1), (x1 - 6.0 * math.cos(angle + side),
                                      y1 - 6.0 * math.sin(angle + side))],
                          fill=(24, 28, 40), width=2)
    return image


def map_png(out_dir: str, name: str) -> bytes:
    """A saved map's PNG bytes."""
    if name not in MAPS:
        raise KeyError(name)
    with open(os.path.join(out_dir, "maps", f"{name}.png"), "rb") as handle:
        return handle.read()


def png_bytes(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
