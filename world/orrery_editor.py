"""The authored sky is a picture and a story, separate from the climate recipe.

The optional 'system' in sky_scenario.json owns the visual star pair. Siblings
remain in the Sky setup's planets array, so maps and charts retain their ids.
Only the orrery proposes siblings for an empty sky. Merely reading a world
never materialises that proposal or changes a build input.
"""
from dataclasses import replace
import math
import random

from .orbit import (AU_KM, EARTH_ORBIT_DAYS, EARTH_RADIUS_KM, LUNAR_MASS_EARTH,
                    SOLAR_MASS_EARTH, spectral_class, star_temperature_k)

PLANET_TYPES = ("rocky", "gas", "ice")
PLANET_KEYS = {"type", "mass_earth", "rings", "satellites"}
HOME_FIELDS = ("orbital_distance_au", "orbital_eccentricity", "year_length_days",
               "axial_tilt_deg", "moon_mass_lunar", "moon_distance_km",
               "moon_orbital_period_days", "moon_inclination_deg")


def _fields(row, allowed):
    if not isinstance(row, dict) or set(row) - set(allowed):
        raise ValueError("Unknown star system field")


def _star(row, companion=False):
    from .sky_observatory import _clean_name, number
    keys = {"name", "mass_solar", "luminosity_solar", "age_gyr", "temperature_k"}
    _fields(row, keys | ({"mode", "separation_au", "longitude_deg"} if companion else set()))
    star = {"name": _clean_name(row.get("name"))}
    for name, lo, hi in (("mass_solar", .01, 100), ("luminosity_solar", 0 if companion else .0001, 10000),
                         ("age_gyr", 0, 100), ("temperature_k", 1, 1000000)):
        star[name] = number(row.get(name), lo, hi, name)
    if companion:
        mode = row.get("mode")
        if mode not in ("circumbinary", "companion"):
            raise ValueError("Choose a close pair or a distant companion.")
        star.update(mode=mode, separation_au=number(row.get("separation_au"), .005, 100000, "separation_au"),
                    longitude_deg=number(row.get("longitude_deg", 120), 0, 360, "longitude_deg"))
    return star


def clean_system(value):
    _fields(value, {"primary", "companion"})
    result = {"primary": _star(value.get("primary"))}
    if value.get("companion") is not None:
        result["companion"] = _star(value["companion"], True)
    return result


def planet_details(row):
    from .sky_observatory import MOON_FIELDS, _clean_name, number
    kind = row.get("type", "rocky")
    if kind not in PLANET_TYPES or not isinstance(row.get("rings", False), bool):
        raise ValueError("Choose a planet type and whether it has rings.")
    moons = row.get("satellites", [])
    if not isinstance(moons, list) or len(moons) > 8:
        raise ValueError("A companion planet can have up to eight moons.")
    satellites = []
    for moon in moons:
        _fields(moon, {"name", *MOON_FIELDS})
        item = {"name": _clean_name(moon.get("name"))}
        for k, (low, high, default) in MOON_FIELDS.items():
            item[k] = number(moon.get(k, default), low, high, k)
        if item["distance_km"] <= row["radius_earth"]*EARTH_RADIUS_KM + item["radius_km"]:
            raise ValueError("Move the moon outside its planet.")
        satellites.append(item)
    return {"type": kind, "mass_earth": number(row.get("mass_earth", 1), .00001, 30000, "mass_earth"),
            "rings": row.get("rings", False), "satellites": satellites}


def _default_system(cfg, name):
    def star(name, mass, light):
        return dict(name=name, mass_solar=mass, luminosity_solar=light, age_gyr=4.6,
                    temperature_k=max(1, round(star_temperature_k(mass, light))))
    result = {"primary": star(name, cfg.star_mass_solar, cfg.star_luminosity_solar)}
    if cfg.star_system != "single":
        distance = cfg.binary_separation_au if cfg.star_system == "circumbinary" else cfg.companion_distance_au
        result["companion"] = dict(star(name+" B", cfg.companion_mass_solar, cfg.companion_luminosity_solar),
                                   mode=cfg.star_system, separation_au=distance,
                                   longitude_deg=cfg.companion_longitude_deg % 360)
    return result


def proposed_setup(cfg, setup):
    """Resolve the visual defaults for an orrery request only. An explicitly
    saved empty system remains empty, including after removing its last planet."""
    from .planetary_system import DEFAULT_PLANET_COLOURS
    rng = random.Random(f"orrery:{cfg.seed}")
    name = rng.choice(("Aster", "Bel", "Cor", "Dae", "Eri", "Ith", "Lys", "Ner", "Sol", "Var"))
    name += rng.choice(("ion", "ea", "os", "is", "eth", "an", "or", "ara", "iel", "us"))
    system = setup.get("system") or _default_system(cfg, name)
    rows = list(setup["planets"])
    if not rows and "system" not in setup:
        for ratio, kind, radius, mass in ((.42,"rocky",.55,.12), (.71,"rocky",.9,.78),
                                          (2.5,"gas",9.,170.), (5.3,"ice",3.9,16.)):
            distance = cfg.orbital_distance_au * ratio * rng.uniform(.9, 1.1)
            if not .01 <= distance <= 1000:
                continue
            designation = name+" "+("I","II","III","IV")[len(rows)]
            moons = []
            if kind != "rocky":
                moons.append(dict(name=designation+" a", distance_km=round(50000*radius),
                                  radius_km=1250, phase_deg=rng.randrange(360)))
            rows.append(dict(name=designation, type=kind,
                             distance_au=round(distance,5), phase_deg=rng.randrange(360),
                             albedo=.3, radius_earth=radius, mass_earth=mass,
                             rings=kind == "gas", satellites=moons))
    planets = []
    for i,row in enumerate(rows):
        colour = DEFAULT_PLANET_COLOURS[i % len(DEFAULT_PLANET_COLOURS)]
        planets.append({"colour": colour, **row, **planet_details(row)})
    return {**setup, "system": system, "planets": planets}


def visual_config(cfg, setup):
    """Never pass this copy to the build, calendar or home-world forcing."""
    system = setup.get("system")
    if not system:
        return cfg
    first, second = system["primary"], system.get("companion")
    changes = dict(star_mass_solar=first["mass_solar"], star_luminosity_solar=first["luminosity_solar"],
                   star_system=second["mode"] if second else "single")
    if second:
        changes.update(companion_mass_solar=second["mass_solar"], companion_luminosity_solar=second["luminosity_solar"],
                       companion_longitude_deg=second["longitude_deg"])
        key = "binary_separation_au" if second["mode"] == "circumbinary" else "companion_distance_au"
        changes[key] = second["separation_au"]
    return replace(cfg, **changes)


def habitable_zone(cfg):
    from .celestial import MAXIMUM_GREENHOUSE_FLUX_RATIO, RUNAWAY_FLUX_RATIO
    # Earth-like flux guide, not a habitability verdict. For a distant
    # companion take the mean background flux at the primary's position.
    light = cfg.star_luminosity_solar
    background = 0
    if cfg.star_system == "circumbinary":
        light += cfg.companion_luminosity_solar
    if cfg.star_system == "companion":
        background = cfg.companion_luminosity_solar / cfg.companion_distance_au**2
    def edge(flux):
        return math.sqrt(light/(flux-background)) if flux > background else None
    return {"inner_au":edge(RUNAWAY_FLUX_RATIO), "outer_au":edge(MAXIMUM_GREENHOUSE_FLUX_RATIO)}


def moon_period(moon, planet_mass, day_hours):
    solar = (planet_mass + moon["mass_lunar"]*LUNAR_MASS_EARTH)/SOLAR_MASS_EARTH
    return EARTH_ORBIT_DAYS * math.sqrt((moon["distance_km"]/AU_KM)**3/solar) * 24/day_hours


def editor_data(world_dir, cfg, setup, generated):
    from .config import LIMITS, load_saved_config
    from .manifest import read_json
    from .sky_observatory import revision
    from .orbit import periapsis_solar_longitude_deg, precessed_periapsis_phase_deg
    from .tides import planet_mass_earth
    from pathlib import Path
    saved, _ = load_saved_config(read_json(str(Path(world_dir)/"world_config.json")))
    return {"generated":generated, "revision":revision(world_dir), "system":setup["system"],
            "spectral_class":spectral_class(setup["system"]["primary"]["temperature_k"]),
            "planets":setup["planets"], "home":dict(
                {k:getattr(saved,k) for k in HOME_FIELDS}, moons=setup["moons"]),
            "home_mass_earth":planet_mass_earth(cfg), "home_radius_km":cfg.radius_km,
            "moon_radius_km":setup["primary_radius_km"], "moon_phase_deg":setup["primary_phase_deg"],
            "limits":{k:LIMITS[k] for k in HOME_FIELDS}, "exomoon":saved.exomoon_enabled,
            "periapsis_deg":periapsis_solar_longitude_deg(precessed_periapsis_phase_deg(cfg)), "year_days":EARTH_ORBIT_DAYS,
            "solar_mass_earth":SOLAR_MASS_EARTH, "lunar_mass_earth":LUNAR_MASS_EARTH,
            "au_km":AU_KM, "radius_km":EARTH_RADIUS_KM}


def home_plan(world_dir, changes):
    """Allow only the home controls through the confirmed climate rebuild."""
    from pathlib import Path
    from .config import LIMITS, load_saved_config
    from .manifest import read_json
    from .sky_observatory import clean, load, number
    from .ui_text import Text
    _fields(changes, (*HOME_FIELDS, "moons"))
    cfg, _ = load_saved_config(read_json(str(Path(world_dir)/"world_config.json")))
    if cfg.world_shape != "globe" or cfg.exomoon_enabled:
        raise ValueError("This orbit belongs to the host world.")
    fields = {k:number(v,*LIMITS[k],k) for k,v in changes.items() if k in HOME_FIELDS}
    fields = {k:v for k,v in fields.items() if getattr(cfg,k) != v}
    changed = {k:{"field":k, "from":getattr(cfg,k), "to":v} for k,v in fields.items()}
    plan = {"fields":fields, "label":Text("Home orbit, seasons and moons"), "changed":changed}
    # The extra moons belong to sky_scenario.json, never world_config.json.
    # Stage them with the config only inside the accepted rebuild job.
    if "moons" in changes:
        previous = load(world_dir)["moons"]
        moons = clean({"moons":changes["moons"]})["moons"]
        if moons != previous:
            for moon in moons:
                if moon not in previous and moon["distance_km"] <= cfg.radius_km + moon["radius_km"]:
                    raise ValueError("Move the moon outside its planet.")
            plan["sky_moons"] = moons
            changed["moons"] = {"field":"moons", "from":previous, "to":moons}
    if not changed:
        raise ValueError("Change a home-world setting first.")
    return plan
