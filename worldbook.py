"""
Writes WORLDBOOK.md: every measurement of the finished world, in the form a
worldbuilder actually needs it -- named-place-shaped entries with coordinates,
sizes and climate, but no names.
"""

import numpy as np

from world.analysis import (CONTINENT_MIN_AREA_KM2, LANDMASS_LIST_MIN_AREA_KM2, label_by_id, label_components, numbered, span_km, latitude_band_summary,
                            biome_areas)
from world.biomes import BIOME_NAMES, BIOME_INDEX
from world.built_ground import DESIGN_STORM_MM_H, URBAN_LOSS_FRACTION, summary_records as built_records
from world.measurements import MEASUREMENT_VERSION, area_mean, land_outside_lakes
from world.labels import component_interior_points
from world.names import resolve_hearth_display_names
from world.political_presentation import NO_REALMS_YET
from world.river_courses import (course_numbers, drawn_mouth, ends_in as course_end, numbered_courses,
                                 rank_area, ranked as ranked_rivers, upper_courses)
from world.settlement import (PASS_BYPASS_APPROACH_RADII, PASS_BYPASS_EASY_EXTRA,
                              PASS_FLANK_REACH_KM, PASS_FLANK_RISE_M)
from world.tectonics import (BOUNDARY_NAMES, COLLIDE, SUBDUCT, ARC, RIFT,
                             RIDGE, TRANSFORM)


def fmt_coord(lat, lon):
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.1f}°{ns} {abs(lon):.1f}°{ew}"


def river_end(grid, hyd, course, rec):
    """Write where a course ends into its summary row ``rec`` and return
    ``(ends_in, end lake id)``.

    Where the river ends: the sea, a lake (which may overflow on as another
    river, whose tributary this is) or a closed basin. The mouth is where the
    drawn river ends (QA116S turn 5): the coast cell its line reaches, not the
    sea cell beyond, or the shore of the lake it enters when that lake carries
    its water on to the sea with no river drawn; that lake's outlet is kept
    beside it as ``lake_outlet``."""
    ends, end_lake = course_end(course)
    mouth, outlet = drawn_mouth(hyd, course)
    j, k = divmod(int(mouth), grid.w)
    rec["mouth"] = fmt_coord(float(grid.lat2d_deg[j, k]), float(grid.lon2d_deg[j, k]))
    if outlet is not None:
        oj, ok = divmod(int(course["mouth"]), grid.w)
        rec["lake_outlet"] = {"to": ends, "at": fmt_coord(float(grid.lat2d_deg[oj, ok]),
                                                         float(grid.lon2d_deg[oj, ok]))}
        ends, end_lake = "lake", int(outlet)
    rec["ends_in"] = ends
    return ends, end_lake


def _turned_over_words(cfg, tilt):
    """What a tilt past 90 degrees means, said once in the orbital note.

    Empty for every other world, so their worldbook reads as it did.
    """
    from world.config import rotation_sign
    from world.orbit import effective_obliquity, is_turned_over
    if not is_turned_over(tilt):
        return ""
    spin = ("it spins against its orbit, as Uranus does, so the sun rises in "
            "the west and the wind belts mirror; "
            if rotation_sign(cfg) < 0 else
            "the Retrograde spin direction turns it back, so it spins with its "
            "orbit; ")
    return (f"past 90° the planet lies turned over, with the seasons of a "
            f"{effective_obliquity(tilt):.2f}° tilt, and {spin}")


def _table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out) + "\n"


def _hearth_display_name(names, index):
    """Reader-facing name for a stable internal cradle index."""
    cities = (names or {}).get("cities") or {}
    return str(cities.get(f"C{index}") or f"Hearth {index}")


def _band_share(grid, area, land, pick):
    """Share of the land area whose absolute latitude satisfies `pick`."""
    lat = np.abs(grid.lat2d_deg)
    total = float(area[land].sum())
    if total <= 0:
        return 0.0
    return float(area[land & pick(lat)].sum() / total)


#: Words a lake's own name may already carry, so "lake" is not said twice.
_LAKE_WORDS = ("lake", "mere", "tarn", "pool", "water", "loch", "mirror", "sea", "lagoon", "pond")


def _lake_label(name):
    """A named lake as a river's end: its name, with "lake" where it lacks one."""
    if not name:
        return "a lake"
    return name if any(word in name.lower() for word in _LAKE_WORDS) else f"lake {name}"


def lakes_crossed(lake_ids, lake_names):
    """The lakes a river runs through, in order: named ones by name, the
    rest counted ("Lake Vel and 2 smaller lakes"); "" for none."""
    named = [_lake_label(lake_names[lake]) for lake in lake_ids if lake_names.get(lake)]
    unnamed = sum(1 for lake in lake_ids if not lake_names.get(lake))
    if not named:
        return ("a lake" if unnamed == 1 else f"{unnamed} lakes") if unnamed else ""
    text = ", ".join(named)
    if unnamed:
        text += f" and {unnamed} smaller lake" + ("s" if unnamed > 1 else "")
    return text


def _lake_ids(grid, hyd):
    """Each lake cell's settled lake identity (connected pieces of the lake
    mask for a hydrology without lake ids)."""
    lake = np.asarray(hyd.lake, dtype=bool)
    ids = getattr(hyd, "lake_id", None)
    if ids is None:
        ids, _ = label_components(grid, lake)
    return np.where(lake, np.asarray(ids), -1)


#: How many of the largest rivers a world names (the rivers whose valleys the
#: sea drowned are named as well).
RIVERS_NAMED = 60
#: And the largest of each of these.
RANGES_NAMED = 40
LAKES_NAMED = 40
DESERTS_NAMED = 20


def measure_only(grid, cfg, tec, clim, hyd, civ, elev, land, biome_id,
                 aridity, fantasy=None, drowned=()):
    """
    The measurements the name forge needs, without writing anything.

    Names have to exist before the atlas is drawn, but the dossier is written
    after; this runs the component labelling once so both stages see the same
    numbered features and a name never drifts between map and text.
    ``drowned`` is the traced rivers whose valleys the sea drowned
    (world/coastal_forms.drowned_rivers): each is named, however small.

    Only the largest ranges, lakes and deserts are named. The rest are listed
    under ``spare``, for a rebuild to find a place it already named that has
    since shrunk past them (world/name_continuity.keep_features).
    """
    area = grid.cell_area_km2
    out = {"landmasses": [], "mountain_ranges": [], "rivers": [], "deserts": []}
    spare = out["spare"] = {"mountain_ranges": [], "lakes": [], "deserts": []}

    def _rc(lat, lon):
        r = int(np.clip((90.0 - lat) / 180.0 * grid.h, 0, grid.h - 1))
        c = int(np.clip((lon + 180.0) / 360.0 * grid.w, 0, grid.w - 1))
        return r, c

    _, comps = label_components(grid, land, min_area_km2=LANDMASS_LIST_MIN_AREA_KM2)
    for c in comps:
        r, col = _rc(c["centroid_lat"], c["centroid_lon"])
        out["landmasses"].append({
            "area_km2": c["area_km2"],
            "lat_range": [c["lat_min"], c["lat_max"]],
            "centroid_lat": c["centroid_lat"], "centroid_lon": c["centroid_lon"],
            "row": r, "col": col, "cells": np.asarray(c["cells"], dtype=np.int32),
        })

        if getattr(cfg,"real_earth","") == "observed":
            out["landmasses"][-1]["_earth_cells"]=c["cells"]

    # Named generously: a regional plate frames a range the world sheet never
    # had room for, and an unnamed feature on a regional plate is a hole.
    _, rcomps = label_components(grid, land & (elev > 1800.0), min_area_km2=25000.0)
    for place, c in enumerate(rcomps):
        rows = out["mountain_ranges"] if place < RANGES_NAMED else spare["mountain_ranges"]
        r, col = _rc(c["centroid_lat"], c["centroid_lon"])
        # The range's highest cell: its summit, which is named after it
        # (world/names.py name_world).
        cells = np.asarray(c["cells"])
        heights = elev[cells[:, 0], cells[:, 1]]
        top = cells[int(np.argmax(heights))]
        rows.append({
            "area_km2": c["area_km2"],
            "centroid_lat": c["centroid_lat"], "centroid_lon": c["centroid_lon"],
            "row": r, "col": col,
            "max_elev_m": float(heights.max()),
            "summit": {"row": int(top[0]), "col": int(top[1])},
            "cells": np.asarray(cells, dtype=np.int32),
        })

        if getattr(cfg,"real_earth","") == "observed":
            rows[-1]["_earth_cells"]=c["cells"]

    # Rivers are numbered by their traced rivers' ranks, a river through a
    # lake by its whole basin (world/river_courses.ranked). A traced river
    # that is the upper course of a river running through a lake keeps its
    # place but not a name of its own: the river leaving the lake is the same
    # river, named under the lowest one's number.
    upper = upper_courses(hyd)
    ranked = ranked_rivers(hyd.rivers)
    # The largest sixty are named; past them, only a river whose valley the
    # sea drowned, so a firth or a ria carries its river's name. The list
    # runs on to the last of those, every rank holding its number, and the
    # rest of it names nothing.
    reach = max([RIVERS_NAMED] + [place + 1 for place, index in enumerate(ranked) if index in drowned])
    observed = getattr(cfg, "real_earth", "") == "observed"
    if observed:
        reach = len(ranked)
    for place, index in enumerate(ranked[:reach]):
        riv = hyd.rivers[index]
        path = riv.get("path")
        if path is not None and len(path):
            mid = int(path[len(path) // 2])
            jr, jc = divmod(mid, grid.w)
        else:
            jr, jc = divmod(int(riv.get("mouth", 0)), grid.w)
        row = {"basin_km2": rank_area(riv), "row": jr, "col": jc}
        if getattr(cfg,"real_earth", "") == "observed":
            row["_earth_river_index"]=index
        if index in upper:
            row["upper_course"] = True
        if place >= RIVERS_NAMED:
            row["drowned" if index in drowned and index not in upper else "unnamed"] = True
        out["rivers"].append(row)

    # Lakes, so they can be named and therefore labelled. An unnamed lake is an
    # invisible one: the atlas draws water it has no word for, and the reader
    # gets a blue shape with nothing to call it. The anchor is the pole of
    # inaccessibility rather than the centroid, so a name on a bent lake still
    # lands in water.
    out["lakes"] = []
    # One record per settled lake: its cells may touch only diagonally.
    kcomps = label_by_id(grid, _lake_ids(grid, hyd), min_area_km2=0.0 if observed else 6000.0)
    if observed:
        from world.observed_names import lake_labels
        lake_names = lake_labels()
        survey_ids = {node.id: node.routing["source_index"] for node in hyd.lake_nodes}
    for place, c in enumerate(kcomps):
        rows = out["lakes"] if observed or place < LAKES_NAMED else spare["lakes"]
        pts = component_interior_points(c["cells"], land.shape)
        r, col = (pts[0][0], pts[0][1]) if pts else \
            _rc(c["centroid_lat"], c["centroid_lon"])
        rows.append({
            "area_km2": c["area_km2"],
            "centroid_lat": c["centroid_lat"], "centroid_lon": c["centroid_lon"],
            "row": int(r), "col": int(col), "lake_id": int(c["id"]),
            "cells": np.asarray(c["cells"], dtype=np.int32),
        })

        if observed:
            # The navigation cell belongs to one specific HydroLAKES polygon.
            lake_index = survey_ids[c["id"]]
            rows[-1]["source_name"] = lake_names[lake_index]

    desert_ids = [BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"],
                  BIOME_INDEX["polar_desert"]]
    _, dcomps = label_components(grid, land & np.isin(biome_id, desert_ids),
                                 min_area_km2=60000.0)
    for place, c in enumerate(dcomps):
        rows = out["deserts"] if place < DESERTS_NAMED else spare["deserts"]
        r, col = _rc(c["centroid_lat"], c["centroid_lon"])
        rows.append({
            "area_km2": c["area_km2"],
            "centroid_lat": c["centroid_lat"], "centroid_lon": c["centroid_lon"],
            "row": r, "col": col, "cells": np.asarray(c["cells"], dtype=np.int32),
        })

        if getattr(cfg,"real_earth","") == "observed":
            rows[-1]["_earth_cells"]=c["cells"]

    # Open-water sites for ocean names: the points furthest from any shore, one
    # per basin, so a name lands in open sea rather than in a bay.
    from world.sphere import jump_flood_distance
    d_shore, _ = jump_flood_distance(grid, land)
    sea = ~land
    if getattr(cfg, "real_earth", "") in ("named", "observed"):
        from world.real_earth import ocean_sites
        out["ocean_sites"] = ocean_sites(d_shore, sea)
    else:
        work = np.where(sea, d_shore, -1.0)
        out["ocean_sites"] = []
        for _ in range(4):
            idx = int(np.argmax(work))
            r, c = divmod(idx, grid.w)
            if work[r, c] < 900.0:
                break
            # How far this open water lies from any shore: the site's measure.
            out["ocean_sites"].append({"row": r, "col": c,
                                       "shore_distance_km": float(work[r, c])})
            p3 = grid.xyz[r, c]
            far = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, p3), -1, 1)) * grid.radius_km
            work = np.where(far < 4200.0, -1.0, work)

    if observed:
        from world.observed_names import marine_sites
        out["water_bodies"] = marine_sites(grid, land)
    else:
        out["water_bodies"] = measure_water_bodies(grid, land, d_shore, with_cells=True)
    return out


def measure_water_bodies(grid, land, d_shore=None, closing_km=760.0, *, with_cells=False):
    """
    The waters a coast encloses: inland seas, gulfs, bays and straits.

    One ocean name on a whole plate is why the sea reads as a flat wash. Real
    plates name the water the way they name the land, and the enclosed waters
    are the ones a reader can actually point at.

    Found by morphological closing of the land at `closing_km`: dilate the
    coast by that distance, erode it back, and whatever sea is swallowed lies
    inside a concavity of the coastline. It is a measurement, not a guess — a
    body appears here because the shore really does wrap around it.

    Each body is classified from its own geometry: how much water, and how long
    it is against how wide. A strait is the shape that is much longer than it
    is broad.
    """
    from world.sphere import jump_flood_distance
    from world.analysis import label_components, span_km

    sea = ~land
    if d_shore is None:
        d_shore, _ = jump_flood_distance(grid, land)
    dilated = d_shore <= closing_km
    d_out, _ = jump_flood_distance(grid, ~dilated)
    enclosed = (d_out > closing_km) & sea

    # A sea basin that never reaches the world ocean is an inland sea however
    # wide it is, so it is found separately rather than by the closing radius.
    _, basins = label_components(grid, sea, min_area_km2=0.0, describe=False)
    inland = np.zeros_like(sea)
    from world.sea_basins import INLAND_SEA_MIN_AREA_KM2
    for b in basins[1:]:                      # [0] is the world ocean
        if b["area_km2"] >= INLAND_SEA_MIN_AREA_KM2:
            cells = b["cells"]
            inland[cells[:, 0], cells[:, 1]] = True

    out = []
    seen = np.zeros_like(sea)
    for mask, forced in ((inland, "sea"), (enclosed, None)):
        _, comps = label_components(grid, mask & ~seen, min_area_km2=110000.0)
        for c in comps[:14]:
            cells = c["cells"]
            seen[cells[:, 0], cells[:, 1]] = True
            area = c["area_km2"]
            length = span_km(grid, cells)
            # Mean width of a ribbon is its area over its length; a strait is
            # the body where that ratio is small.
            width = area / max(length, 1.0)
            if forced:
                kind = "sea"
            elif length > 3.6 * width and width < 340.0:
                kind = "strait"
            elif area > 2.2e6:
                kind = "sea"
            elif area > 5.0e5:
                kind = "gulf"
            else:
                kind = "bay"
            # The name goes at the deepest point of the body, which for a
            # crescent-shaped gulf is nowhere near its centroid.
            sub_r0, sub_r1 = int(cells[:, 0].min()), int(cells[:, 0].max()) + 1
            sub_c0, sub_c1 = int(cells[:, 1].min()), int(cells[:, 1].max()) + 1
            if sub_c1 - sub_c0 > grid.w * 0.75:      # wraps the seam; use centroid
                r = int(np.clip((90.0 - c["centroid_lat"]) / 180.0 * grid.h,
                                0, grid.h - 1))
                col = int(np.clip((c["centroid_lon"] + 180.0) / 360.0 * grid.w,
                                  0, grid.w - 1))
            else:
                sub = np.zeros((sub_r1 - sub_r0, sub_c1 - sub_c0), bool)
                sub[cells[:, 0] - sub_r0, cells[:, 1] - sub_c0] = True
                from world.labels import interior_points
                ip = interior_points(sub, n=1)
                if not ip:
                    continue
                r, col = ip[0][0] + sub_r0, ip[0][1] + sub_c0
            record = {"row": int(r), "col": int(col), "kind": kind,
                      "area_km2": float(area), "length_km": float(length),
                      "lat": float(grid.lat2d_deg[r, col]),
                      "lon": float(grid.lon2d_deg[r, col])}
            if with_cells:
                record["cells"] = np.asarray(cells, dtype=np.int32)
            out.append(record)
    out.sort(key=lambda b: -b["area_km2"])
    return out[:12]


def write_worldbook(grid, cfg, tec, clim, hyd, civ, elev, land,
                    biome_id, canopy, aridity, path, fantasy=None, settle=None,
                    names=None, dunes=None):
    area = grid.cell_area_km2
    total = grid.total_area_km2
    L = land
    stats = {"measurements": {"version": MEASUREMENT_VERSION,
                              "regional_weighting": "spherical cell area"}}
    s = []
    # Which measured rank each feature number names, when a rebuild kept the
    # numbers of features that moved down the ranking (world/analysis.numbered).
    order = (names or {}).get("feature_order") or {}

    # ------------------------------------------------------------------
    world_name = (names or {}).get("world")
    s.append(f"# {world_name}\n" if world_name else "# World Dossier\n")
    if getattr(cfg, "real_earth", ""):
        from world.real_earth import DOSSIER, credit
        if cfg.real_earth == "observed":
            from world.real_earth import OBSERVED_DOSSIER, observed_sources
            s.append(f"> **Observed Earth.** {OBSERVED_DOSSIER}\n")
            s.append("## Sources\n")
            s.extend("- " + credit for credit in observed_sources())
            s.append("")
        else:
            s.append(f"> **Simulated Earth.** {DOSSIER}\n")
        if cfg.real_earth == "named":
            s.append(f"> {credit(names)}\n")
    else:
        s.append("Every figure below is measured from the simulation, not invented. "
                 "Names come from the language-family forge: deterministic from the "
                 "seed, so map and dossier always agree — rename anything you like, "
                 "the world underneath is yours.\n")

    # ---- planet -------------------------------------------------------
    circ = 2 * np.pi * cfg.radius_km
    s.append("## 1. The planet\n")
    planet = {
        "seed": cfg.seed,
        "radius_km": cfg.radius_km,
        "circumference_km": round(circ),
        "surface_area_km2": round(total),
        "gravity_ms2": cfg.gravity,
        "axial_tilt_deg": float(clim.orbital_state["obliquity_deg"]),
        "day_length_hours": cfg.day_length_hours,
        "year_length_local_days": cfg.year_length_days,
        "orbital_state": dict(clim.orbital_state),
        "radiative_temperature_offset_c": float(
            clim.radiative_temperature_offset_c),
        # The air the climate was solved under: the author's, unless a
        # runaway greenhouse left another (world/runaway_greenhouse.py).
        "surface_pressure_bar": float(getattr(clim, "cfg", cfg).surface_pressure_bar),
        "atmospheric_greenhouse_c": float(getattr(clim, "cfg", cfg).atmospheric_greenhouse_c),
        "ocean_salinity_ppt": float(cfg.ocean_salinity_ppt),
        "target_ice_fraction": (
            None if cfg.target_ice_fraction < 0 else float(cfg.target_ice_fraction)),
        "realized_ice_fraction": float(clim.realized_ice_fraction),
        "ice_target_temperature_offset_c": float(
            clim.ice_target_temperature_offset_c),
        # Ground lying under an ice sheet; the heightmap offers its bed
        # ("Under the ice") only when there is some.
        "ice_sheet_area_km2": round(float(area[
            np.asarray(clim.ice_thickness_m) > 0.0].sum())),
        "land_fraction": float(area[L].sum() / total),
        "land_area_km2": float(area[L].sum()),
        "ocean_area_km2": float(area[~L].sum()),
        "highest_point_m": float(elev.max()),
        "deepest_point_m": float(elev.min()),
        "mean_land_elevation_m": float(np.average(elev[L], weights=area[L])),
        "map_scale_km_per_px_equator": circ / cfg.width,
        # How the land is distributed in latitude. The studio used to show these
        # as a hard 0% because nothing measured them; a figure that reads as
        # measured and is not is worse than no figure at all. "Usable" is the
        # 8°-to-58° belt, the same definition seedscan.py quotes.
        "polar_land_fraction": _band_share(grid, area, L, lambda a: a > 66.0),
        "usable_land_fraction": _band_share(grid, area, L,
                                            lambda a: (a >= 8.0) & (a <= 58.0)),
        "northern_land_fraction": float(area[L & (grid.lat2d_deg > 0)].sum()
                                        / max(float(area[L].sum()), 1e-9)),
    }
    tides = getattr(hyd, "tides", None)
    tide_stats = dict(tides.stats) if tides is not None else {
        "enabled": False,
        "model": "not calculated",
    }
    planet["tides"] = tide_stats
    # What "Let the seas boil away" did, in plain words, with the climate
    # it left as measured; absent with the switch off.
    from world.runaway_greenhouse import describe as _describe_runaway
    measured_mean = float(np.average(clim.temp_annual, weights=area))
    runaway = _describe_runaway(cfg, measured_mean_c=measured_mean)
    if runaway is not None:
        runaway["measured_mean_c"] = round(measured_mean, 1)
        runaway["measured_mean_rain_mm"] = round(float(np.average(clim.precip_annual, weights=area)), 1)
        from world.ui_text import messages as _messages
        runaway["i18n"] = _messages(runaway, ("note", "outcome", "peoples"))
        planet["runaway_greenhouse"] = runaway

    # What kind of planet this is, and what CartoVox did not simulate about it.
    # Derived from the configuration rather than stored as an input, so a
    # world built before the taxonomy existed is classified by reading what it
    # actually is, and nothing in the run changes.
    import dataclasses as _dataclasses

    from world.planet_classes import classify_planet as _classify_planet
    classification = _classify_planet(
        {f.name: getattr(cfg, f.name) for f in _dataclasses.fields(cfg)})
    planet["classification"] = classification
    stats["planet"] = planet
    stats["classification"] = classification
    stats["tides"] = tide_stats
    orbit = clim.orbital_state
    s.append(_table(
        ["property", "value"],
        [
            ["radius", f"{cfg.radius_km:,.0f} km (Earth 6,371)"],
            ["equatorial circumference", f"{circ:,.0f} km"],
            ["surface area", f"{total/1e6:,.1f} million km²"],
            ["surface gravity", f"{cfg.gravity} m/s² (0.98 g)"],
            ["axial tilt", f"{orbit['obliquity_deg']:.2f}° "
             "(Earth currently 23.4°)"],
            ["day", f"{cfg.day_length_hours} hours"],
            ["year", f"{cfg.year_length_days:.0f} local days"],
            ["star", f"{orbit['star_mass_solar']:.2f} solar masses, "
             f"{orbit['star_luminosity_solar']:.2f} solar luminosities"],
            ["orbit", f"a={orbit['semi_major_axis_au']:.3f} AU, "
             f"e={orbit['eccentricity']:.4f}"],
            ["periapsis / apoapsis", f"{orbit['periapsis_distance_au']:.3f} / "
             f"{orbit['apoapsis_distance_au']:.3f} AU"],
            ["mean stellar flux", f"{orbit['annual_mean_stellar_flux_wm2']:,.0f} W/m²"],
            ["atmosphere", f"{cfg.surface_pressure_bar:g} bar; explicit greenhouse "
             f"forcing {cfg.atmospheric_greenhouse_c:+g} °C"],
            ["ocean salinity", f"{cfg.ocean_salinity_ppt:g} ppt"],
            ["global ice cover", f"{clim.realized_ice_fraction:.1%}" + (
                f" (target {cfg.target_ice_fraction:.1%}; required "
                f"{clim.ice_target_temperature_offset_c:+.1f} °C adjustment)"
                if cfg.target_ice_fraction >= 0 else " (emergent)")],
            ["coastal tides", (
                f"median {tide_stats.get('median_coastal_range_m', 0):.1f} m, "
                f"maximum {tide_stats.get('maximum_coastal_range_m', 0):.1f} m"
                if tide_stats.get("enabled") else "disabled")],
            ["land", f"{planet['land_fraction']:.1%} — {planet['land_area_km2']/1e6:,.1f} M km²"],
            ["highest point", f"{planet['highest_point_m']:,.0f} m"],
            ["deepest trench", f"{planet['deepest_point_m']:,.0f} m"],
            ["mean land elevation", f"{planet['mean_land_elevation_m']:,.0f} m"],
            ["map scale", f"{planet['map_scale_km_per_px_equator']:.1f} km per pixel at the equator"],
        ]))
    s.append(
        f"\n> **Orbital forcing.** A {cfg.day_length_hours:g}-hour rotation sets "
        "the Coriolis scale for winds and gyres. "
        f"A {orbit['obliquity_deg']:.2f}° tilt sets the seasonal geometry; "
        + _turned_over_words(cfg, orbit['obliquity_deg']) +
        "stellar luminosity, orbital distance and eccentricity set the energy "
        "received through the year. The tide layer derives the astronomical "
        "forcing from the star and moon, then applies shelf and coastal-funnel "
        "amplification. It reports a typical range and intertidal footprint, not "
        "an hourly hydrodynamic tide table.\n")
    s.append(
        f"> **Atmosphere and ice.** Surface pressure is {cfg.surface_pressure_bar:g} bar "
        f"and ocean salinity is {cfg.ocean_salinity_ppt:g} ppt. Pressure changes "
        "the wind-density scale and applies a compact temperature response; the "
        "greenhouse control is an explicit offset, not a chemical atmosphere "
        "solver. " + (
            f"Ice was targeted at {cfg.target_ice_fraction:.1%}, requiring a "
            f"reported {clim.ice_target_temperature_offset_c:+.1f} °C climate adjustment.\n"
            if cfg.target_ice_fraction >= 0 else
            f"Ice cover emerged from the temperature and salinity fields at "
            f"{clim.realized_ice_fraction:.1%} of the planet.\n"))

    s.append("\n### What kind of planet this is\n")
    s.append(f"**{classification['name']} ({classification['code']})** — "
             f"{classification['summary']}")
    s.append(f"\nClassified on {classification['matched_on']}; confidence "
             f"{classification['confidence']}.")
    _disabled = [row for row in classification["capabilities"]["stages"]
                 if row["state"] == "inapplicable"]
    if _disabled:
        s.append("\nStages that do not apply to this class:\n")
        for row in _disabled:
            s.append(f"- **{row['label']}** — {row['reason']}")
    s.append("\nWhat this model does *not* do:\n")
    for _limit in classification["limits"]:
        s.append(f"- {_limit}")
    s.append(f"\n_{classification['ontology_note']}_\n")

    # ---- tectonics ----------------------------------------------------
    s.append("\n## 2. Tectonics — the layer everything else obeys\n")
    imported_terrain = getattr(tec, "terrain_import", None)
    if imported_terrain and not getattr(cfg, "real_earth", ""):
        s.append(
            f"> **Terrain foundation.** This world uses an author-supplied "
            f"{(imported_terrain.get('mapping') or {}).get('applied_image_mode', 'heightfield')} "
            "source. " + str(imported_terrain.get("tectonic_scope", ""))
            + " The source checksum and elevation mapping are recorded in "
            "`terrain_import.json`.\n")
    seg = np.hypot(grid.dlat_km, grid.dlon_km)
    bstats = []
    for bt in (COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM):
        m = tec.btype == bt
        if not m.any():
            continue
        bstats.append([BOUNDARY_NAMES[bt], f"{seg[m].sum():,.0f} km",
                       f"{int(m.sum()):,}"])
    s.append(f"{cfg.n_plates} lithospheric plates carry {cfg.n_cratons} cratons. "
             "Continental crust is seeded independently of the plate mosaic, which "
             "is why the continents are collages rather than one welded "
             "supercontinent.\n")
    s.append(_table(["boundary type", "total length", "cells"], bstats))
    stats["boundaries"] = {BOUNDARY_NAMES[bt]: float(seg[tec.btype == bt].sum())
                           for bt in (COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM)
                           if (tec.btype == bt).any()}
    s.append(
        "\n**How to read the tectonic map.** Red seams are continent-against-continent "
        "collisions: they raise the highest, widest ranges and have no trench. Orange "
        "seams are subduction: a trench offshore, then a volcanic cordillera 100–250 km "
        "inland on the overriding plate — always asymmetric, always with the mountains "
        "on the continental side. Blue seams are spreading ridges, where new seafloor "
        "is made; the ocean deepens away from them as the crust cools, which is why the "
        "abyssal plains sit at their particular depth. Purple seams are continental "
        "rifts — the valleys that become seas if they keep opening.\n")

    # ---- continents ---------------------------------------------------
    s.append("## 3. Landmasses\n")
    _, comps = label_components(grid, L, min_area_km2=LANDMASS_LIST_MIN_AREA_KM2)
    cont_rows, island_rows = [], []
    stats["landmasses"] = []
    # The label each landmass's cells carry in the saved landmass_id
    # (world/continents.py): its place in the area ranking, plus one.
    labels = {id(c): rank + 1 for rank, c in enumerate(comps)}
    for i, c in numbered(comps, order.get("continents")):
        cells = c["cells"]
        e = elev[cells[:, 0], cells[:, 1]]
        t = clim.temp_annual[cells[:, 0], cells[:, 1]]
        p = clim.precip_annual[cells[:, 0], cells[:, 1]]
        weights = area[cells[:, 0], cells[:, 1]]
        rec = {
            "rank": i,
            "label": labels[id(c)],
            "area_km2": c["area_km2"],
            "centroid": fmt_coord(c["centroid_lat"], c["centroid_lon"]),
            "lat_range": [c["lat_min"], c["lat_max"]],
            "extent_km": c["extent_km"],
            "max_elev_m": float(e.max()),
            "mean_elev_m": area_mean(e, weights),
            "mean_temp_c": area_mean(t, weights),
            "mean_precip_mm": area_mean(p, weights),
        }
        stats["landmasses"].append(rec)
        nm = (names or {}).get("continents", {}).get(f"L{i}")
        row = [f"L{i}" + (f" — **{nm}**" if nm else ""),
               f"{c['area_km2']/1e6:,.2f} M km²",
               f"{c['extent_km']:,.0f} km", fmt_coord(c["centroid_lat"], c["centroid_lon"]),
               f"{c['lat_min']:+.0f}° to {c['lat_max']:+.0f}°",
               f"{e.max():,.0f} m", f"{rec['mean_temp_c']:.1f} °C", f"{rec['mean_precip_mm']:,.0f} mm"]
        (cont_rows if c["area_km2"] >= CONTINENT_MIN_AREA_KM2 else island_rows).append(row)

    hdr = ["#", "area", "greatest extent", "centroid", "latitude span",
           "highest point", "mean temp", "mean rainfall"]
    s.append(f"**Continents** (≥ 2 million km²) — {len(cont_rows)} of them:\n")
    s.append(_table(hdr, cont_rows))
    if island_rows:
        shown = island_rows[:22]
        s.append(f"\n**Major islands and microcontinents** — {len(island_rows)}"
                 + (f"; the {len(shown)} largest are listed" if len(shown) < len(island_rows) else "")
                 + ":\n")
        s.append(_table(hdr, shown))

    # ---- the named waters ---------------------------------------------
    # Every figure here is the same measurement the plate labelled, so a reader
    # who finds a gulf on the map can look up why it is a gulf and not a bay.
    observed = getattr(cfg, "real_earth", "") == "observed"
    if observed:
        from world.observed_names import marine_sites
        bodies = marine_sites(grid, L)
    else:
        bodies = measure_water_bodies(grid, L)
    stats["water_bodies"] = bodies
    if bodies:
        s.append("\n### Enclosed waters\n")
        if observed:
            s.append("These named waters follow Natural Earth marine polygons. Area and extent use the water cells inside each boundary. The table lists the twelve largest.\n")
        else:
            s.append("Found by closing the coastline at 760 km and keeping the sea "
                 "that the land wraps around; classified from each body's own "
                 "area and its length against its mean width. A body is called "
                 "a strait because it is more than three and a half times longer "
                 "than it is broad, not because it looked like one.\n")
        wrows = []
        for i, b in numbered(bodies, order.get("waters"), 12 if observed else None):
            nm = (names or {}).get("waters", {}).get(f"W{i}")
            wrows.append([f"W{i}" + (f" — **{nm}**" if nm else ""),
                          b["kind"],
                          f"{b['area_km2']/1e6:,.2f} M km²",
                          f"{b['length_km']:,.0f} km",
                          f"{b['area_km2']/max(b['length_km'], 1.0):,.0f} km",
                          fmt_coord(b["lat"], b["lon"])])
        s.append(_table(["#", "kind", "area", "greatest extent",
                         "mean width", "centre"], wrows))

    # ---- mountains ----------------------------------------------------
    s.append("\n## 4. Mountain systems\n")
    ranges = L & (elev > 1800.0)
    _, rcomps = label_components(grid, ranges, min_area_km2=25000.0)
    rrows = []
    stats["mountain_ranges"] = []
    range_cells = {}
    for i, c in numbered(rcomps, order.get("ranges"), 16):
        cells = c["cells"]
        range_cells[f"M{i}"] = cells
        e = elev[cells[:, 0], cells[:, 1]]
        bt = tec.btype[cells[:, 0], cells[:, 1]]
        # What built it: the dominant nearby boundary class
        origin = "interior uplift / old shield"
        d_col = _near(tec, grid, cells, COLLIDE)
        d_sub = _near(tec, grid, cells, SUBDUCT)
        if d_col < 700 and d_col <= d_sub:
            origin = "continental collision"
        elif d_sub < 700:
            origin = "subduction cordillera"
        top = cells[int(np.argmax(e))]
        rec = {"rank": i, "length_km": c["extent_km"], "area_km2": c["area_km2"],
               "max_elev_m": float(e.max()),
               "summit": {"row": int(top[0]), "col": int(top[1])},
               "mean_elev_m": area_mean(e, area[cells[:, 0], cells[:, 1]]),
               "centroid": fmt_coord(c["centroid_lat"], c["centroid_lon"]),
               "origin": origin}
        stats["mountain_ranges"].append(rec)
        nm = (names or {}).get("ranges", {}).get(f"M{i}")
        rrows.append([f"M{i}" + (f" — **{nm}**" if nm else ""),
                      f"{c['extent_km']:,.0f} km",
                      f"{c['area_km2']/1e3:,.0f} k km²", f"{e.max():,.0f} m",
                      f"{rec['mean_elev_m']:,.0f} m",
                      fmt_coord(c["centroid_lat"], c["centroid_lon"]), origin])
    s.append("Contiguous land above 1,800 m, largest area first. 'Length' is the greatest "
             "great-circle distance across the system.\n")
    s.append(_table(["#", "length", "area", "highest", "mean elevation",
                     "centroid", "how it formed"], rrows))

    # ---- rivers -------------------------------------------------------
    s.append("\n## 5. Rivers\n")
    # A named river is a course (world/river_courses): the river leaving a
    # lake it runs through is the same river, measured from its farthest
    # source. Each row is read from the course traced at generation.
    rrows = []
    stats["rivers"] = []
    stats["river_diagnostics"] = dict(
        getattr(hyd, "river_diagnostics", {}))
    river_order = order.get("rivers")
    river_names = (names or {}).get("rivers") or {}
    lake_names = {site.get("lake_id"): site.get("name")
                  for site in (names or {}).get("lake_sites") or []
                  if isinstance(site, dict) and site.get("lake_id") is not None}
    seconds_per_year = cfg.year_length_days * cfg.day_length_hours * 3600.0
    number_of = course_numbers(hyd, river_order)
    for i, r in numbered_courses(hyd, river_order, count=20):
        cumecs = r["discharge_m3yr"] / seconds_per_year
        rec = {"rank": i, "length_km": r["length_km"],
               "basin_km2": r["drainage_km2"], "discharge_m3s": cumecs}
        ends, end_lake = river_end(grid, hyd, r, rec)
        if ends == "lake":
            rec["end_lake_id"] = end_lake
        source = r.get("source_cell")
        if source is not None and int(source) >= 0:
            sj, sk = divmod(int(source), grid.w)
            rec["source"] = fmt_coord(float(grid.lat2d_deg[sj, sk]), float(grid.lon2d_deg[sj, sk]))
        through = [int(value) for value in r.get("through_lakes") or [] if int(value) != end_lake]
        if through:
            rec["through_lake_ids"] = through
        rec["traced_rivers"] = len(r.get("members") or ()) or 1
        receiving = number_of.get(int(r.get("flows_into", -1)))
        if receiving is not None:
            rec["flows_into"] = f"R{receiving}"
        stats["rivers"].append(rec)
        nm = river_names.get(f"R{i}")
        end = ("the sea" if ends == "sea" else
               _lake_label(lake_names.get(end_lake)) if ends == "lake"
               else "a closed basin") + f", {rec['mouth']}"
        if rec.get("lake_outlet"):
            outlet = rec["lake_outlet"]
            end += (f" (the lake drains to the sea at {outlet['at']})" if outlet["to"] == "sea"
                    else f" (the lake drains on to a closed basin at {outlet['at']})")
        if receiving is not None and river_names.get(f"R{receiving}"):
            end += f" (drains on as R{receiving} — {river_names[f'R{receiving}']})"
        rrows.append([f"R{i}" + (f" — **{nm}**" if nm else ""),
                      f"{r['length_km']:,.0f} km",
                      f"{r['drainage_km2']/1e3:,.0f} k km²",
                      f"{cumecs:,.0f} m³/s",
                      lakes_crossed(through, lake_names) or "—",
                      end])
    s.append("Twenty largest rivers by basin area, each measured from its farthest "
             "source to where it ends: the sea, a lake that does not overflow, or a "
             "closed basin. Where a river runs into a lake that overflows, the river "
             "leaving the lake on its main stem is the same river under the same "
             "name, and its length runs on through the lake; it keeps the number of "
             "its lowest stretch, and the stretches above its lakes have no row of "
             "their own. A river that ends in a "
             "lake off another river's main stem is that river's tributary: its "
             "basin sits inside the larger river's. Hydrology V2 routes "
             "seasonal rain, snowmelt, infiltration and groundwater baseflow "
             "across the conditioned terrain, so both mean discharge and river "
             "permanence respond to climate, substrate, glaciation and relief.\n")
    diag = stats["river_diagnostics"]
    if diag:
        s.append(
            f"The routed network contains {diag.get('headwater_branches', 0):,} "
            f"headwater branches gathered into {diag.get('river_courses', 0):,} "
            f"named-scale rivers, {diag.get('courses_through_lakes', 0):,} of which "
            f"run through lakes, in {diag.get('river_systems', 0):,} systems; "
            f"{diag.get('ocean_outlet_share', 0):.1%} of "
            "traced branches reach the ocean, "
            f"{diag.get('direct_ocean_outlet_share', 0):.1%} directly and the rest "
            "through lakes that overflow to the sea. Distributed D-infinity hillslope "
            "flow converges into one directed channel graph. Rendered reaches "
            "follow continuous flow tangents and stop at lake shores; open lake "
            "nodes release water through one solved outlet.\n")
    s.append(_table(["#", "length", "basin", "mean discharge", "runs through", "ends in"], rrows))

    # The deltas the simulation built (Hydrology.find_deltas), recorded so the
    # maps, the dossier, the inspector and the calibration all read one list.
    from world.deltas import records as delta_records
    stats["deltas"] = delta_records(grid, hyd, elev, land, names=names)
    if stats["deltas"]:
        named_deltas = [row["river"] for row in stats["deltas"] if row.get("river")]
        s.append(
            f"\n**Deltas.** {len(stats['deltas'])} rivers arrive at the sea with "
            "almost no gradient left, over a shelf shallow enough to build on, "
            "and spread into distributaries."
            + (f" The largest rivers among them are {', '.join(named_deltas[:5])}."
               if named_deltas else "")
            + " Every other river that reaches the sea ends in an estuary.\n")

    # Built ground the author described (world/built_ground.py): the rivers
    # that run under it in culverts, and whether its drains keep up.
    built = built_records(hyd, number_of)
    if built:
        stats["built_ground"] = built
        lines = []
        for row in built:
            def label(key):
                return f"{key} — {river_names[key]}" if river_names.get(key) else key
            carried = [label(key) for key in row["rivers"]]
            beside = [label(key) for key in row["drained_rivers"]]
            text = (f"{row['area_km2']:,.0f} km² of built ground"
                    + (f" carries {', '.join(carried)} in culverts for up to {row['culvert_km']:,.0f} km"
                       if carried else
                       f" takes {row['mean_load_m3s']:,.0f} m³/s of {', '.join(beside)} through its drains on average"
                       if beside else " drains its own rain")
                    + f"; its drains, built for a {DESIGN_STORM_MM_H:.0f} mm/h storm, carry "
                    f"{row['capacity_m3s']:,.0f} m³/s")
            if row["overflow_seasons"]:
                text += (f" and overflow in {' and '.join(row['overflow_seasons'])}, by up to "
                         f"{row['overflow_m3s']:,.0f} m³/s in {row['wettest_season']}")
            else:
                text += f", enough even in {row['wettest_season']}"
            lines.append(text + ".")
        s.append("\n**Built ground.** " + " ".join(lines[:8])
                 + f" {URBAN_LOSS_FRACTION:.0%} of the rain on the streets is lost to puddles that dry and "
                 "leaking pipes; the rest reaches the drains. Overflow is a flooding risk read "
                 "from season averages, not a forecast; the water stays in the river.\n")

    lake_area = float(area[hyd.lake].sum())
    pan_area = float(area[hyd.salt_pan].sum())
    # A salt pan is either a lake that dries to salt (it has a lake id) or
    # the floor of a dry desert hollow that only ever holds a film of water.
    pan_lake = np.asarray(hyd.salt_pan, dtype=bool) & (
        np.asarray(getattr(hyd, "lake_id", np.full(hyd.salt_pan.shape, -1))) >= 0)
    playa_area = float(area[np.asarray(hyd.salt_pan, dtype=bool) & ~pan_lake].sum())
    lcomps = label_by_id(grid, _lake_ids(grid, hyd), min_area_km2=4000.0)
    s.append(f"\n**Standing water.** {lake_area/1e3:,.0f} k km² of lake water "
             f"and {pan_area/1e3:,.0f} k km² of salt pan"
             + (f" ({(pan_area - playa_area)/1e3:,.0f} k km² in lakes that dry to salt, "
                f"{playa_area/1e3:,.0f} k km² on the floors of dry desert hollows)"
                if pan_area > 0 else "")
             + f". {len(lcomps)} lakes exceed 4,000 km².\n")
    if lcomps:
        s.append(_table(
            ["#", "area", "greatest extent", "centroid"],
            [[f"K{i}", f"{c['area_km2']/1e3:,.1f} k km²", f"{c['extent_km']:,.0f} km",
              fmt_coord(c["centroid_lat"], c["centroid_lon"])]
             for i, c in numbered(lcomps, order.get("lakes"), 10)]))
    lake_regimes = {}
    lake_nodes = []
    for node in getattr(hyd, "lake_nodes", []):
        lake_regimes[node.regime] = lake_regimes.get(node.regime, 0) + 1
        lake_nodes.append({
            "id": int(node.id), "basin_id": int(node.basin_id),
            "regime": str(node.regime), "area_km2": float(node.area_km2),
            "hydrologically_open": bool(node.hydrologically_open),
            "volume_km3": float(node.volume_km3),
            "maximum_depth_m": float(node.maximum_depth_m),
            "outlet_cell": int(node.outlet_cell),
            "outflow_m3yr": float(node.outflow_m3yr),
            "residence_time_years": float(node.residence_time_years),
        })
    morphology_counts = {}
    maximum_order = 0
    for reach in getattr(hyd, "river_reaches", []):
        morphology = str(reach.get("morphology", "unknown"))
        morphology_counts[morphology] = morphology_counts.get(morphology, 0) + 1
        maximum_order = max(maximum_order, int(reach.get("stream_order", 0)))
    regime_ids = np.asarray(getattr(
        hyd, "channel_regime_id", np.zeros_like(land, dtype=np.int8)))
    stats["standing_water"] = {
        "lake_km2": lake_area,
        "salt_pan_km2": pan_area,
        "regime_counts": lake_regimes,
        "nodes": lake_nodes,
    }
    stats["hydrology_v2"] = {
        "model_version": int(getattr(cfg, "hydrology_model_version", 1)),
        "drainage_basin_count": len(getattr(hyd, "drainage_basins", [])),
        "depression_count": len(getattr(hyd, "depression_basins", [])),
        "lake_node_count": len(lake_nodes),
        "lake_routing": dict(getattr(hyd, "lake_routing", {})),
        "river_reach_count": len(getattr(hyd, "river_reaches", [])),
        "maximum_strahler_order": maximum_order,
        "channel_morphologies": morphology_counts,
        "river_regime_cells": {
            "perennial": int((regime_ids == 1).sum()),
            "seasonal": int((regime_ids == 2).sum()),
            "ephemeral": int((regime_ids == 3).sum()),
        },
        "conditioning": dict(getattr(hyd, "conditioning_diagnostics", {})),
        "geometry": dict(getattr(hyd, "river_geometry_diagnostics", {})),
    }

    # ---- climate ------------------------------------------------------
    s.append("\n## 6. Climate\n")
    bands = latitude_band_summary(grid, L, clim, biome_id)
    stats["latitude_bands"] = bands
    s.append(_table(
        ["latitude band", "land area", "land share of band", "mean temp",
         "seasonal swing", "mean rainfall"],
        [[b["band"], f"{b['land_km2']/1e6:,.1f} M km²", f"{b.get('land_share',0):.0%}",
          f"{b.get('temp_c',0):.1f} °C", f"{b.get('temp_range_c',0):.1f} °C",
          f"{b.get('precip_mm',0):,.0f} mm"] for b in bands if b["land_km2"] > 0]))

    s.append(
        "\n**The circulation, in words.** Air rises at the heat equator and sheds its "
        "moisture there — that band is the wettest ground on the planet. It descends "
        f"near ±{cfg.hadley_edge_deg:.0f}°, warming and drying as it falls, and that "
        "descending limb is where every hot desert on this world sits. Between "
        f"±{cfg.hadley_edge_deg:.0f}° and ±{cfg.ferrel_edge_deg:.0f}° the westerlies "
        "carry weather off the oceans onto west-facing coasts. Poleward of "
        f"±{cfg.ferrel_edge_deg:.0f}° the polar easterlies take over and precipitation "
        "collapses, because cold air simply cannot hold water.\n")
    s.append(
        f"\nThe heat equator itself migrates about ±{cfg.itcz_shift_deg:.0f}° with the "
        "seasons, and further over land, which heats faster than sea. Wherever that "
        "migration crosses a coast you get a monsoon: soaking wet in one half of the "
        "year, bone dry in the other. Look for those on the seasonal precipitation "
        "panel — they are the strongest wet/dry contrasts on the map.\n")
    from world.climate import SEASONAL_FRAME_DIVISOR as divisor
    from world.grid_sampling import compact_shape
    season_count = len(getattr(clim, "seasons", None) or {})
    if season_count:
        frame_h, frame_w = compact_shape((grid.h, grid.w), divisor)
        frame_km = 2 * np.pi * cfg.radius_km / max(frame_w, 1)
        s.append(
            f"\nThe year is also kept as {season_count} seasonal frames of temperature, "
            "pressure, wind and rainfall, which the Climate Lab and the weather year "
            f"play back. They cover the globe on a {frame_w} × {frame_h} grid, "
            f"about {frame_km:,.0f} km a cell at the equator. These compact samples "
            f"summarize seasonal patterns; annual fields retain the {grid.w} × "
            f"{grid.h} simulation grid. A finer display does not add climate detail.\n")

    # ---- deserts ------------------------------------------------------
    desert_ids = [BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"],
                  BIOME_INDEX["polar_desert"]]
    dmask = L & np.isin(biome_id, desert_ids)
    _, dcomps = label_components(grid, dmask, min_area_km2=60000.0)
    s.append("\n### Deserts\n")
    s.append("Each of these is here for a reason the simulation can point to: "
             "subtropical subsidence, a rain shadow behind a range, distance from any "
             "ocean, a cold offshore current, or polar cold.\n")
    drows = []
    sand_rows = []
    stats["deserts"] = []
    for i, c in numbered(dcomps, order.get("deserts"), 12):
        cells = c["cells"]
        ys, xs = cells.T
        weights = area[ys, xs]
        latm = area_mean(np.abs(grid.lat2d_deg[ys, xs]), weights)
        p = area_mean(clim.precip_annual[ys, xs], weights)
        t = area_mean(clim.temp_annual[ys, xs], weights)
        sst = clim.sst_anomaly
        cause = _desert_cause(grid, cfg, clim, hyd, elev, cells, latm)
        stats["deserts"].append({"rank": i, "area_km2": c["area_km2"],
                                 "centroid": fmt_coord(c["centroid_lat"], c["centroid_lon"]),
                                 "cause": cause, "precip_mm": float(p)})
        drows.append([f"D{i}", f"{c['area_km2']/1e6:,.2f} M km²",
                      fmt_coord(c["centroid_lat"], c["centroid_lon"]),
                      f"{p:,.0f} mm", f"{t:.1f} °C", cause])
        # Its sand seas (world/dune_fields.py), when it has any.
        if dunes is not None:
            from world.dune_fields import field_summary
            inside = np.zeros(dmask.shape, dtype=bool)
            inside[ys, xs] = True
            sand = field_summary(dunes["dune_type_id"], dunes["dune_drift_deg"], inside, area,
                                 dunes.get("dune_height_m"))
            if sand is not None:
                stats["deserts"][-1]["sand_sea"] = sand
                sand_rows.append(f"D{i}: {sand['share']:.0%} sand sea. {sand['text']}")
    s.append(_table(["#", "area", "centroid", "rainfall", "mean temp", "cause"], drows))
    if sand_rows:
        s.append("\nSand seas lie where the seasonal winds carry loose sand from dry river "
                 "beds, playas, dry coasts and soft sandstone onto open, dry ground; the "
                 "dune type follows how steady the winds are and how much sand there is.\n")
        s.append("\n".join(f"- {row}" for row in sand_rows) + "\n")

    # ---- biomes -------------------------------------------------------
    s.append("\n## 7. Biomes and forests\n")
    ba = biome_areas(grid, biome_id, BIOME_NAMES)
    land_ba = [b for b in ba if b["biome"] not in
               ("Open ocean", "Shelf sea", "Warm reef shallows")]
    stats["biome_areas"] = ba
    s.append(_table(
        ["biome", "area", "share of land"],
        [[b["biome"], f"{b['area_km2']/1e6:,.2f} M km²",
          f"{b['area_km2']/max(float(area[L].sum()),1):.1%}"] for b in land_ba]))

    forest_ids = [BIOME_INDEX[k] for k in
                  ("taiga", "temperate_forest", "temperate_rain", "monsoon_forest",
                   "tropical_rain", "mangrove", "swamp")]
    fmask = np.isin(biome_id, forest_ids) & L
    # A world can have no forest at all (open country, or a planet with no
    # ocean to rain on it); say so rather than print a mean of nothing.
    closure = (f"Mean canopy closure over forested land is {area_mean(canopy, area, fmask):.0%}."
               if fmask.any() else "No ground on this world carries forest.")
    s.append(
        f"\n**Forest cover:** {area[fmask].sum()/1e6:,.1f} M km², "
        f"{area[fmask].sum()/float(area[L].sum()):.0%} of land. {closure}\n")
    s.append(
        "\n**What the forests look like.** Canopy closure is modelled separately from "
        "biome label, so the same biome thins out as it approaches its limits. "
        "Equatorial forest is closed, multi-storey and evergreen because it is never "
        "water-stressed or cold. Monsoon forest carries the same structure but sheds "
        "its leaves in the dry season — it is the seasonality, not the total rainfall, "
        "that makes it deciduous. On mid-latitude west-facing coasts, where the "
        "westerlies hit high ground, temperate rainforest forms: cool, enormous, "
        "moss-heavy, and narrow, because it lives in the first hundred kilometres of "
        "upslope. Boreal forest thins toward the tree line into open lichen woodland "
        "rather than stopping at a hard edge. Along the leeward flanks of every "
        "cordillera the canopy opens into woodland and then grassland within a few "
        "hundred kilometres, which is where the rain shadow bites.\n")

    # ---- civilisation -------------------------------------------------
    s.append("\n## 8. Where civilisation begins\n")
    s.append(
        "Sites are scored on growing season, soil (alluvial floodplain and young "
        "volcanic ground beat old shield), water — including the irrigation term that "
        "rewards a large river crossing dry warm country — workable terrain, sheltered "
        "harbours, and access to highland ore and timber. Dense jungle and marsh carry "
        "a penalty. Cradles are then chosen greedily with a "
        f"{cfg.cradle_min_separation_km:,.0f} km minimum separation so they do not all "
        "land in one valley.\n")
    crows = []
    stats["cradles"] = civ.cradles
    stats["secondary_centres"] = civ.secondary
    for i, c in enumerate(civ.cradles, 1):
        nm = _hearth_display_name(names, i)
        crows.append([f"**{nm}**",
                      fmt_coord(c["lat"], c["lon"]), c["kind"],
                      c["biome"], f"{c['temp_annual_c']:.1f} °C",
                      f"{c['precip_mm']:,.0f} mm",
                      f"{c['drainage_km2']/1e3:,.0f} k km²",
                      f"{c['elevation_m']:,.0f} m",
                      f"{c['coast_distance_km']:,.0f} km"])
    if crows:
        s.append(_table(["#", "position", "character", "biome", "mean temp", "rainfall",
                         "river basin", "elevation", "to coast"], crows))
    else:
        # "Only the realms I draw" steps every chosen hearth down to a
        # secondary centre (feature_edits.apply_realm_source); an empty table
        # would read as a failed step rather than the author's choice.
        s.append("\n" + NO_REALMS_YET
                 + (" The sites the model scored best stand among the secondary "
                    "centres below, as towns under no flag."
                    if civ.secondary else "") + "\n")

    s.append("\n**Secondary centres** — smaller hearths and likely colonial or "
             "trade-founded cities:\n")
    srows = []
    for i, c in enumerate(civ.secondary, 1):
        srows.append([f"s{i}", fmt_coord(c["lat"], c["lon"]), c["kind"], c["biome"],
                      f"{c['precip_mm']:,.0f} mm", f"{c['elevation_m']:,.0f} m"])
    s.append(_table(["#", "position", "character", "biome", "rainfall", "elevation"], srows))

    # The third tier is too numerous to list, but the plates draw it, so the
    # dossier has to account for it or the map is asserting something the book
    # cannot back up.
    towns = list(getattr(civ, "towns", []) or [])
    if towns:
        stats["towns"] = towns
        ports = [c for c in (list(civ.cradles) + list(civ.secondary) + towns)
                 if c.get("port")]
        by_kind = {}
        for c in towns:
            by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
        s.append(f"\n**Towns** — a third tier of {len(towns)} places, chosen the same "
                 f"way at a {cfg.town_min_separation_km:,.0f} km separation. They are "
                 "drawn on the continental and regional plates only; on a world sheet "
                 "they would be a rash of specks. By character: "
                 + ", ".join(f"{k} {v}" for k, v in sorted(by_kind.items(),
                                                           key=lambda t: -t[1]))
                 + ".\n")
        s.append(f"\n**Ports** — {len(ports)} of the settlements lie within "
                 f"{cfg.port_max_coast_km:,.0f} km of the sea and sit on the "
                 "better-sheltered half of those coasts, so they carry the harbour "
                 "symbol.\n")
    forts = list(getattr(settle, "forts", []) or []) if settle is not None else []
    if forts:
        from world.held_passes import (BYPASSED, DEARER_CROSSING, ONLY_CROSSING,
                                       attribute_passes, crossing, crossing_text,
                                       detour_limit)
        attribute_passes(forts, range_cells, grid)
        stats["passes"] = forts
        reach_km = max(PASS_FLANK_REACH_KM, 2.0 * float(grid.dlat_km))
        tally = {kind: sum(crossing(f) == kind for f in forts)
                 for kind in (ONLY_CROSSING, DEARER_CROSSING, BYPASSED, None)}
        shared = sum(len(f.get("roads") or []) > 1 for f in forts)
        s.append(f"\n**Held passes** — {len(forts)} places where a road crosses between "
                 "higher ground. Each is a high point of a solved least-cost route that "
                 f"tops {cfg.pass_min_elev_m:,.0f} m, climbs at least "
                 f"{cfg.pass_min_climb_m:,.0f} m from its lower approach, and has land "
                 f"rising at least {PASS_FLANK_RISE_M:,.0f} m on both sides within "
                 f"{PASS_FLANK_REACH_KM:,.0f} km; the plates put a keep on each one. "
                 "Each pass was then closed, with the ground across the road out to "
                 f"{reach_km:,.0f} km either side of the col, and for every road that "
                 "crosses the col the cheapest overland route between that road's "
                 f"approaches (the road {PASS_BYPASS_APPROACH_RADII * reach_km:,.0f} km "
                 "either side of the col, or its ends where nearer) solved on the terrain "
                 "cost the roads were built on"
                 + (f"; {shared} of the passes {'carries' if shared == 1 else 'carry'} more than "
                    "one road, and a pass reads as the road closing it costs most" if shared else "")
                 + f": {tally[ONLY_CROSSING]} {'is' if tally[ONLY_CROSSING] == 1 else 'are'} "
                 "the only practical crossing, with no route round for less than "
                 f"{detour_limit()} the cost; {tally[DEARER_CROSSING]} "
                 f"{'has' if tally[DEARER_CROSSING] == 1 else 'have'} a dearer alternative; "
                 f"and {tally[BYPASSED]} {'is' if tally[BYPASSED] == 1 else 'are'} easily "
                 f"bypassed, with another crossing for at most {PASS_BYPASS_EASY_EXTRA:.0%} more"
                 + (f"; {tally[None]} could not be measured" if tally[None] else "")
                 + ".\n")
        frows = [[f"P{i}", fmt_coord(float(grid.lat2d_deg[f['row'], f['col']]),
                                     float(grid.lon2d_deg[f['row'], f['col']])),
                  f"{f['elev_m']:,.0f} m", f"{f['climb_m']:,.0f} m",
                  ((names or {}).get("ranges") or {}).get(f.get("range")) or f.get("range") or "—",
                  crossing_text(f, brief=True)]
                 for i, f in enumerate(forts, 1)]
        s.append(_table(["#", "position", "summit", "climb from the lower approach", "range",
                         "if it is closed"], frows))

    s.append(
        "\n**Reading the pattern for lore.** River-valley irrigation sites produce "
        "early, centralised, bureaucratic states: the flood has to be measured and the "
        "canals maintained, which requires records and a class of people who keep them. "
        "Maritime sites produce trading confederations and colonies rather than "
        "empires — their wealth is in routes, not in land, and they expand along "
        "coasts. Rain-fed agrarian heartlands support the largest populations but "
        "fragment politically, because no single choke point controls the water. "
        "Highland basins stay independent far longer than their size warrants and are "
        "where refuges and holdout cultures survive. Steppe margins are the friction "
        "line: they generate mobile pastoralists whose relationship with the "
        "neighbouring farming states is the engine of most of the world's history.\n")

    # ---- realms and roads ---------------------------------------------
    if settle is not None and getattr(settle, "realm", None) is not None:
        realm = settle.realm
        if (realm >= 0).any():
            s.append("\n### Realms and roads\n")
            s.append(
                "Each realm is grown outward from its hearth by *travel cost*, not by "
                "straight-line distance, so the frontiers settle onto the ranges and "
                "the straits — which is where real borders end up. Roads take the "
                "cheapest ground between neighbouring centres: they pay for slope, "
                "altitude, marsh and river crossings, so they hug the valleys and "
                "find the pass instead of climbing the peak.\n")
            rows = []
            # Territory is the realm's land outside lakes and its share is of
            # the world's, as the lore's territory shares and Living History
            # count them (measurements.LAND_BASIS).
            dry = land_outside_lakes(land, getattr(hyd, "lake", None))
            for i, c in enumerate(civ.cradles, 1):
                m = realm == (i - 1)
                if not m.any():
                    continue
                held = float(area[m & dry].sum())
                rows.append([f"**{_hearth_display_name(names, i)}**",
                             fmt_coord(c["lat"], c["lon"]), c["kind"],
                             f"{held/1e6:,.2f} M km²",
                             f"{held/max(float(area[dry].sum()),1):.1%}"])
            s.append(_table(["seat", "position", "character", "territory outside lakes",
                             "share of land outside lakes"], rows))
            classes = getattr(settle, "road_class", []) or []
            tally = {c: classes.count(c) for c in ("trunk", "spur", "track")}
            s.append(f"\n{len(getattr(settle, 'roads', []))} roads link the centres "
                     f"({tally['trunk']} trunk, {tally['spur']} spur, "
                     f"{tally['track']} track — drawn at three weights, and a route "
                     f"detours rather than crossing above "
                     f"{cfg.road_wall_elev_m:,.0f} m). "
                     f"{100*float(area[realm >= 0].sum())/max(float(area[land].sum()),1):.0f}% "
                     "of the land falls inside some realm's reach; the rest is beyond "
                     "anyone's writ.\n")
            reach = getattr(settle, "realm_reach", None) or {}
            if reach.get("drawn_border_mode") == "fixed":
                s.append(
                    f"\n{reach.get('drawn_realms', 0)} authored realm borders are "
                    "fixed on land: enclosed water does not count, and ordinary "
                    "ruling reach or wilderness cannot punch holes through an "
                    f"author's territory. {reach.get('seats', 0)} seats raised a "
                    f"flag in total; on a traced political map the "
                    f"`n_minor_realms` setting is an exact limit. Ground outside "
                    "the traced borders still follows travel cost and the "
                    "wilderness setting.\n")
            else:
                s.append(
                    f"\nNeither that share nor the size of a country is declared. "
                    f"A capital's writ runs about {cfg.realm_reach_km:,.0f} km across "
                    "ordinary ground, spent faster over broken highland and slower "
                    f"along a river plain, and {reach.get('seats', 0)} of them raised "
                    f"a flag — {reach.get('cradles', 0)} founding hearths and the "
                    "strongest cities and towns after them, as many as it took to "
                    f"rule the {1 - float(cfg.wilderness_share):.0%} of the land the "
                    "wilderness setting asked for. Counting a fixed number of "
                    "capitals instead, and giving each an unbounded reach, is what "
                    "used to divide a planet between seven empires.\n")
            stats["realm_reach"] = dict(reach)
        elif getattr(settle, "roads", None):
            # No realm holds any ground (the author's realms are not drawn
            # yet), but the towns are still linked; the roads keep their
            # paragraph so the book accounts for the lines the plates draw.
            classes = getattr(settle, "road_class", []) or []
            tally = {c: classes.count(c) for c in ("trunk", "spur", "track")}
            s.append("\n### Realms and roads\n")
            s.append(
                "No realm holds any ground yet, so every centre stands under "
                f"no flag. {len(settle.roads)} roads link the centres "
                f"({tally['trunk']} trunk, {tally['spur']} spur, "
                f"{tally['track']} track): they take the cheapest ground between "
                "neighbouring centres, paying for slope, altitude, marsh and river "
                f"crossings, and detour rather than cross above "
                f"{cfg.road_wall_elev_m:,.0f} m.\n")

    # ---- the impossible layer ------------------------------------------
    if fantasy is not None and getattr(fantasy, "regions", None):
        s.append("\n## 9. Places of power\n")
        s.append(
            "The one layer that is *not* derived from physics — but its placement "
            "is. Each kind knows what ground it wants, so a reader who asks why the "
            "blight is here gets the same sort of answer the deserts give.\n")
        rows = []
        for i, r in enumerate(fantasy.regions, 1):
            nm = (names or {}).get("powers", {}).get(f"P{i}")
            rows.append([f"P{i}" + (f" — **{nm}**" if nm else ""), r["name"],
                         fmt_coord(r["lat"], r["lon"]),
                         # A story pin's size is its own only when the author gave one.
                         (f"{r['area_km2']/1e3:,.0f} k km²" if r.get("area_set", True)
                          else "not set"),
                         r.get("why", "an author-placed story pin")])
        s.append(_table(["#", "kind", "position", "extent", "why it is there"], rows))
        stats["places_of_power"] = fantasy.regions
        s.append(f"\n{len(getattr(fantasy, 'leylines', []))} leyline arcs connect them, "
                 "laid out as a minimum spanning tree so the network links every site "
                 "without redundant crossings.\n")
        s.append(
            "\nTo remove the magic entirely and keep the same physical world, set "
            "`fantasy_enabled = false`. To keep some kinds and not others, set that "
            "theme off — for example `--set theme_ocean=false` — or disable the "
            "entire impossible layer with `--set fantasy_enabled=false`.\n")

    # ---- the tongues ---------------------------------------------------
    s.extend(_lexicon_section(names))

    # ---- how to iterate -----------------------------------------------
    s.append("\n## 11. Levers for the next iteration\n")
    s.append(_table(
        ["want", "change in `world/config.py`"],
        [["no continents on the poles", "lower `craton_max_latitude_deg` (90 = off)"],
         ["more, smaller continents", "raise `n_cratons`, lower `craton_radius_km`"],
         ["one supercontinent", "lower `n_assemblies` to 2 and `lone_craton_chance` to 0.1"],
         ["more coastline and islands", "raise `craton_warp` and `n_microcontinents`"],
         ["a wetter world", "raise `global_mean_precip_mm` or `evaporation_rate`"],
         ["harsher seasons", "raise `axial_tilt_deg`"],
         ["tighter wind belts / stronger storms", "lower `day_length_hours`"],
         ["bigger deserts", "raise `hadley_edge_deg` toward 35, lower `evaporation_rate`"],
         ["higher mountains", "raise `max_orogeny_m` and `summit_soft_ceiling_m`"],
         ["more rivers drawn", "lower `river_threshold_km2`"],
         ["more perennial rivers", "raise `groundwater_baseflow_fraction` or lower `river_perennial_min_fraction`"],
         ["more seasonal / flash channels", "lower `river_min_peak_discharge_m3s`"],
         ["more braided channels", "raise `sediment_supply_scale` or lower `channel_braiding_threshold`"],
         ["more mature meanders", "raise `landscape_erosional_age_myr` and `channel_meander_scale`"],
         ["more closed saline lakes", "raise `lake_evaporation_scale` and `lake_seepage_mm_yr`"],
         ["an ice age", "lower `equator_sst_c` and `polar_sst_c` by 6–8 °C"],
         ["more/fewer hearths", "`n_cradles`, `n_secondary`, `cradle_min_separation_km`"],
         ["a different world entirely", "`--seed N` on the command line"]]))

    # Never inherit the host locale here.  Windows commonly defaults text
    # files to cp1252, which cannot represent symbols used throughout the
    # dossier (for example >=, written as a single mathematical glyph).  This
    # writer runs at the very end of generation, so an implicit encoding can
    # otherwise discard an entire long-running world at the finish line.
    from world.manifest import atomic_write_text_if_changed
    atomic_write_text_if_changed(path, "\n".join(s))
    return stats


# How many entries of one tongue the lexicon prints before it stops. A full
# gazetteer of every named cell would be longer than the rest of the dossier
# and would not be read; what is cut is stated rather than silently dropped.
_LEXICON_ROWS = 16

_BUCKET_LABEL = {
    "world": "the world", "continents": "continent", "oceans": "ocean",
    "waters": "enclosed water", "ranges": "range", "rivers": "river",
    "rivers_far": "river (far bank)", "lakes": "lake", "deserts": "desert",
    "cities": "settlement", "realms": "realm", "powers": "place of power",
}


def _lexicon_section(names):
    """
    The tongues, and what the names on the plates are built from.

    The point of naming a world in language families rather than from one pool
    is that the names then *mean* things, and a meaning nobody can look up is
    the same as no meaning at all. This is where a reader who wondered why a
    glacier and the river below it share a syllable finds out that they do.
    """
    names = names or {}
    tongues = names.get("tongues") or {}
    etym = names.get("etymology") or {}
    if not tongues or not etym:
        return []

    # Regroup every named feature under the tongue that named it.
    by_lang = {}
    for bucket, entries in etym.items():
        if not isinstance(entries, dict):
            continue
        for fid, rec in entries.items():
            if not isinstance(rec, dict) or not rec.get("lang"):
                continue
            by_lang.setdefault(rec["lang"], []).append((bucket, fid, rec))

    s = ["\n## 10. Tongues and names\n"]
    s.append(
        "Every name on the plates is assembled from a dictionary, not from a bag "
        "of syllables. Each tongue holds a few dozen morphemes, each with a gloss "
        "and a set of semantic domains; each kind of feature declares the domains "
        "it wants, and a candidate name whose roots say nothing about the thing "
        "being named is thrown away and drawn again. That is why the deserts here "
        "are built from words for sand, sun and thirst and the glaciers from words "
        "for ice — and why the etymology below is a record of how the name was "
        "made rather than a story told about it afterwards.\n")
    s.append(
        "A feature takes the tongue of the nearest hearth, so the language "
        "boundaries on the map are the settlement pattern, not a decision. "
        "Hearths close enough to share a stock share a dictionary and hold a few "
        "loanwords from a neighbour, which is why two realms a thousand "
        "kilometres apart sound related and two on opposite coasts do not.\n")

    for key, meta in tongues.items():
        rows_all = by_lang.get(key, [])
        hearths = resolve_hearth_display_names(names, meta)
        who = (", ".join(hearths) if hearths
               else "no living hearth — the old tongue, kept for places of power")
        s.append(f"\n### {key.capitalize()}\n")
        s.append(f"*{meta.get('blurb', '')}*\n")
        bits = [f"**Spoken at**: {who}",
                f"**Stress**: {meta.get('stress', 'penultimate')}"]
        if meta.get("loans"):
            bits.append("**Loanwords from**: " + ", ".join(meta["loans"]))
        bits.append(f"**Names on the plates**: {len(rows_all)}")
        s.append("  \n".join(bits) + "\n")
        if not rows_all:
            continue
        rows = []
        for bucket, fid, rec in rows_all[:_LEXICON_ROWS]:
            roots = " + ".join(f"*{r['form']}* “{r['meaning']}”"
                               for r in rec.get("roots", []) if r.get("form"))
            # A name a neighbour can already say comes back unchanged; printing
            # it twice suggests a difference that is not there.
            exo = rec.get("exonym") or ""
            if exo.lower() in str(rec.get("name", "")).lower():
                exo = "—"
            rows.append([f"**{rec['name']}**",
                         _BUCKET_LABEL.get(bucket, bucket),
                         roots or "—",
                         rec.get("gloss", "—"),
                         rec.get("say", "—"),
                         exo])
        s.append(_table(["name", "what it is", "roots", "so the name means",
                         "said", "as neighbours say it"], rows))
        if len(rows_all) > _LEXICON_ROWS:
            s.append(f"\n…and {len(rows_all) - _LEXICON_ROWS} more names in this "
                     "tongue, listed by feature in the sections above.\n")
    return s


def _near(tec, grid, cells, bt):
    """Mean distance from a region to the nearest boundary of a given class."""
    m = tec.btype == bt
    if not m.any():
        return 1e9
    by, bx = np.nonzero(m)
    if len(by) > 2500:
        pick = np.linspace(0, len(by) - 1, 2500).astype(int)
        by, bx = by[pick], bx[pick]
    bxyz = grid.xyz[by, bx]
    sample = cells[np.linspace(0, len(cells) - 1, min(len(cells), 150)).astype(int)]
    cxyz = grid.xyz[sample[:, 0], sample[:, 1]]
    dots = np.clip(cxyz @ bxyz.T, -1, 1)
    return area_mean(np.arccos(dots).min(axis=1) * grid.radius_km,
                     grid.cell_area_km2[sample[:, 0], sample[:, 1]])


def _desert_cause(grid, cfg, clim, hyd, elev, cells, latm):
    """Attribute a desert to the mechanism that actually dried it out."""
    ys, xs = cells[:, 0], cells[:, 1]
    weights = grid.cell_area_km2[ys, xs]
    t = area_mean(clim.temp_annual[ys, xs], weights)
    if t < -5.0 or latm > 66:
        return "polar — air too cold to hold moisture"

    dsea = area_mean(clim.dist_to_sea[ys, xs], weights)
    subtropical = abs(latm - cfg.hadley_edge_deg) < 13.0

    u = area_mean(clim.wind_u_annual[ys, xs], weights)
    v = area_mean(clim.wind_v_annual[ys, xs], weights)
    shadowed, upwind_high = _upwind_relief(grid, elev, cells, u, v)

    # Order matters. Subtropical subsidence is the single largest desert-making
    # mechanism on any rotating wet planet, so it is tested before orography;
    # a rain shadow is only credited when most of the region genuinely has high
    # ground upwind of it, not merely when a mountain exists somewhere nearby.
    if subtropical and shadowed < 0.45:
        if dsea < 700:
            return "subtropical subsidence, reinforced by a cold offshore current"
        return "subtropical subsidence (descending Hadley limb)"
    if shadowed > 0.45:
        return f"rain shadow — {upwind_high:,.0f} m of upwind relief"
    if dsea > 1100:
        return f"continental interior — {dsea:,.0f} km from the sea"
    if subtropical:
        return "subtropical subsidence (descending Hadley limb)"
    return "distance from any moisture source"


def _upwind_relief(grid, elev, cells, u, v, reach_cells=30):
    """
    Returns (fraction of the region that has high ground upwind, typical height).

    Taking a single maximum over the whole region instead would report a rain
    shadow for any desert with one mountain anywhere upwind of any of its
    cells -- which is nearly all of them.
    """
    if abs(u) < 1e-6 and abs(v) < 1e-6:
        return 0.0, 0.0
    n = np.hypot(u, v)
    du, dv = u / n, v / n
    sample = cells[np.linspace(0, len(cells) - 1, min(len(cells), 400)).astype(int)]
    h, w = grid.h, grid.w
    per_cell = np.zeros(len(sample))
    for step in range(3, reach_cells, 3):
        ys = np.clip(sample[:, 0] + int(round(dv * step)), 0, h - 1)
        xs = (sample[:, 1] - int(round(du * step))) % w
        per_cell = np.maximum(per_cell, elev[ys, xs])
    shadowed = area_mean(per_cell > 1200.0,
                         grid.cell_area_km2[sample[:, 0], sample[:, 1]])
    typical = float(np.median(per_cell[per_cell > 1200.0])) if shadowed > 0 else 0.0
    return shadowed, typical
