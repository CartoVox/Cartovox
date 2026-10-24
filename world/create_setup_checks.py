"""Explain coupled Create settings without changing or vetoing author choices."""
from dataclasses import replace

OCEAN_PROFILE = ("abyssal_floor_m", "oceanic_base_m", "slope_depth_m",
                 "shelf_depth_outer_m", "shelf_depth_inner_m")
MAGIC = {"n_themes", "power_radius_km", "leyline_max_km", "magic_source", "magic_cost", "draw_leylines"}
TIDAL = {"moon_mass_lunar", "moon_distance_km", "moon_orbital_period_days", "moon_inclination_deg",
         "tidal_amplification", "max_tidal_range_m"}


def _checks(cfg, authored):
    rows = []

    def add(code, message, fields, level="warning"):
        rows.append(dict(code=code, message=message, fields=list(fields), level=level))

    if cfg.plate_speed_min > cfg.plate_speed_max:
        add("plate_motion_order", "Minimum plate motion exceeds the maximum. Review both motion rates.",
            ("plate_speed_min", "plate_speed_max"))
    depths = [getattr(cfg, key) for key in OCEAN_PROFILE]
    if any(a > b for a, b in zip(depths, depths[1:])):
        add("ocean_profile_order", "Ocean elevations are out of depth order. Review the abyssal floor, "
            "oceanic base, slope and shelves together.", OCEAN_PROFILE)
    if cfg.climate_samples_per_year not in (4, 8, 12):
        add("climate_sample_groups", "Climate sampling needs 4, 8 or 12 samples to form equal seasonal groups.",
            ("climate_samples_per_year",))
    if "terrain_sea_level_fraction" in authored and cfg.terrain_sea_level_auto:
        add("automatic_waterline", "The foundation water threshold is inactive while automatic waterline is on.",
            ("terrain_sea_level_auto", "terrain_sea_level_fraction"), "info")
    if "terrain_guide_strength" in authored and "guide" not in (cfg.terrain_land_heights, cfg.terrain_sea_floor):
        add("foundation_guide_mode", "Foundation guidance strength needs Guide mode for land heights or "
            "seafloor heights.", ("terrain_land_heights", "terrain_sea_floor", "terrain_guide_strength"), "info")
    if authored & MAGIC and not cfg.fantasy_enabled:
        add("fantasy_disabled", "Magic and leyline settings depend on the fantasy layer, which is off.",
            ("fantasy_enabled",), "info")
    if authored & TIDAL and not cfg.tides_enabled:
        add("tides_disabled", "Moon facts are retained, but tidal simulation is off.", ("tides_enabled",), "info")
    from .exomoon import HOST_SETTINGS, describe as describe_exomoon, derived_fields
    if authored & HOST_SETTINGS and not cfg.exomoon_enabled:
        add("exomoon_off", "Giant host settings are kept, but this world does not orbit a giant "
            "planet.", ("exomoon_enabled",), "info")
    if cfg.exomoon_enabled:
        # The host decides these (world/exomoon.py); what was typed is replaced.
        replaced = sorted(authored & (set(derived_fields(cfg)) - {"rotation_direction",
                                                                  "illumination_mode"}))
        if replaced:
            add("exomoon_sets", "The giant host sets the day, year, tilt and moon of a world "
                "that orbits it; the values typed for them are replaced.", replaced, "info")
        plausibility = describe_exomoon(cfg)["plausibility"]
        if not plausibility["plausible"]:
            add("exomoon_orbit", plausibility["note"], ("exomoon_distance_km",))
    if "atlas_memory_guard" in authored and not cfg.atlas_memory_guard:
        add("atlas_memory_guard", "Atlas memory protection is off. Large output settings can exceed "
            "available memory.", ("atlas_memory_guard",))
    return rows


def review(cfg, authored=(), proposed=None):
    """Current effective settings plus the explicit pending Advanced changes.

    Proposed checks deliberately leave unapplied planet/brief suggestions out;
    the UI labels their scope. They are guidance, never a build refusal.
    """
    authored = set(authored)
    current = _checks(cfg, authored)
    changes = dict(proposed or {})
    after = _checks(replace(cfg, **changes), authored | changes.keys()) if changes else current
    after_codes = {row["code"] for row in after}
    rows = [dict(row, scope="current", resolved_by_suggestions=row["code"] not in after_codes)
            for row in current]
    current_codes = {row["code"] for row in current}
    rows.extend(dict(row, scope="proposed", resolved_by_suggestions=False)
                for row in after if row["code"] not in current_codes)
    return rows
