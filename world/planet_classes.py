"""A planetary classification, and an honest account of what CartoVox can build.

Why a taxonomy before more presets
----------------------------------

CartoVox has fourteen presets, seven of which vary the planet rather than its
continental arrangement, and the configuration already exposes radius, gravity,
rotation, year length, obliquity, eccentricity, stellar luminosity, pressure,
greenhouse forcing, salinity and tides. That is a strong *terrestrial*
foundation. It is not a universal planet engine, and the difference matters
because the failure mode is specific and seductive: turn a few sliders to their
limits, call the result an alien world, and quietly imply a simulation that was
never run.

So this module builds the classification and the **capability boundaries**
first, and adds no physics at all. It records:

* which classes CartoVox has a model for, and which are documented concepts with
  no Generate button;
* for each class, which pipeline stages are required, optional or simply
  inapplicable, with a plain reason for each exclusion; and
* the standing limits of the terrestrial model, stated in the class rather
  than in a footnote nobody reads.

What this taxonomy is
---------------------

**A scientifically informed worldbuilding ontology, not an official
astrophysical standard.** Nothing here is an IAU or exoplanet-survey
classification. It exists so an author and a collaborator can name what kind
of planet they mean, and so CartoVox can say plainly what it will and will not
simulate about it.

The split the author sees
-------------------------

`planet profile + geography preset + seed + advanced overrides`

Two decisions that were always separate: what kind of world this is, and how
its land is arranged. Encoding both into one growing preset name is what made
"Thin Air / Cold Desert World" impossible to combine with "Shattered
Archipelago" — which is a perfectly coherent planet.

Stability
---------

Existing preset ids remain compatibility aliases, and at this stage the
classification is **derived**, never a simulation input: it is read from a
world's own resolved configuration. No saved world changes, and nothing needs
a config migration until these identities start driving the pipeline.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .ui_text import Figure, Text

CLASSIFICATION_SCHEMA_VERSION = 1

ONTOLOGY_NOTE = (
    "A scientifically informed worldbuilding ontology, not an official "
    "astrophysical standard. It names what kind of planet you mean and what "
    "CartoVox will and will not simulate about it.")


# ---------------------------------------------------------------------------
# Capabilities: the pipeline stages a class may or may not need
# ---------------------------------------------------------------------------

CAPABILITIES: Tuple[Dict[str, str], ...] = (
    {"id": "tectonics", "label": Text("Tectonics and terrain"),
     "note": Text("Plates, orogeny, a solid surface with elevation.")},
    {"id": "orbit", "label": Text("Orbit and seasons"),
     "note": Text("Obliquity, eccentricity, stellar forcing, a diurnal cycle.")},
    {"id": "atmosphere", "label": Text("Atmosphere and climate"),
     "note": Text("Circulation, temperature, precipitation. A compact pressure "
                  "response — not composition, chemistry or radiative transfer.")},
    {"id": "hydrosphere", "label": Text("Water and rivers"),
     "note": Text("Oceans, drainage, lakes. Water specifically: the solvent is "
                  "not a parameter.")},
    {"id": "glaciation", "label": Text("Glacial history"),
     "note": Text("A bounded cold-phase reconstruction.")},
    {"id": "tides", "label": Text("Tides"),
     "note": Text("Equilibrium forcing from a satellite, amplified by shelf shape.")},
    {"id": "ecology", "label": Text("Biomes"),
     "note": Text("A fixed Earth/Köppen vocabulary, consumed by settlement, "
                  "resources, travel and rendering.")},
    {"id": "settlement", "label": Text("Peoples and settlement"),
     "note": Text("Habitability, cradles, realms, routes, names, lore.")},
)

CAPABILITY_IDS = tuple(entry["id"] for entry in CAPABILITIES)


#: Limits that hold for every world CartoVox builds, whatever its class. These are
#: the specific things the model does not do, listed where an author reads the
#: classification rather than buried in a design note.
STANDING_LIMITS: Tuple[str, ...] = (
    Text("Atmospheric pressure is a compact response, not composition, chemistry "
         "or radiative transfer."),
    Text("Gravity has limited downstream influence: it does not yet consistently "
         "affect climate, erosion and terrain limits."),
    Text("Hydrology assumes water, and biomes use a fixed Earth/Köppen vocabulary."),
    Text("Stellar luminosity is modelled; spectrum is not, so albedo and "
         "photosynthetic energy do not respond to the colour of the star."),
    Text("Volatile inventory is not represented — requested land share stands in "
         "for the whole hydrosphere."),
)


# ---------------------------------------------------------------------------
# The classes
# ---------------------------------------------------------------------------

def _range(low: Optional[float], high: Optional[float]) -> Dict[str, Any]:
    return {"min": low, "max": high}


#: Stable machine identities. The compact code is for display and for talking
#: to a collaborator; it is deliberately *not* the only identity, so the
#: letters can be revised without silently changing what a saved world is.
CLASSES: Tuple[Dict[str, Any], ...] = (
    {
        "class_id": "terrestrial_habitable",
        "code": "T",
        "name": Text("Habitable terrestrial"),
        "familiar": Text("Earth-like"),
        "summary": Text("A rocky world with a substantial atmosphere and standing "
                        "liquid water. The regime CartoVox was built for."),
        "supported": True,
        "model_profile_id": "atlas.terrestrial.v1",
        "model_profile_version": 1,
        "ranges": {
            "surface_pressure_bar": _range(0.4, 5.0),
            "gravity": _range(3.0, 20.0),
            "day_length_hours": _range(4.0, 2000.0),
            "star_luminosity_solar": _range(0.2, 3.0),
            "target_land_fraction": _range(0.02, 1.0),
        },
        "capabilities": {
            "required": ("tectonics", "orbit", "atmosphere", "hydrosphere",
                         "ecology", "settlement"),
            "optional": ("glaciation", "tides"),
            "inapplicable": {},
        },
        "limits": (
            Text("Two worlds in this class may still resolve oceanic, arid, "
                 "glaciated or mixed — the class sets the regime, not the map."),
        ),
        "confidence": "high",
        "references": ("Köppen–Geiger climate classification",
                       "Standard plate-tectonic and stream-power terrain models"),
    },
    {
        "class_id": "terrestrial_greenhouse",
        "code": "Tg",
        "name": Text("Greenhouse terrestrial"),
        "familiar": Text("Hothouse ocean world"),
        "summary": Text("A warm, ice-free, ocean-dominated rocky world under a "
                        "thicker atmosphere."),
        "supported": True,
        "model_profile_id": "atlas.terrestrial.v1",
        "model_profile_version": 1,
        "ranges": {
            "surface_pressure_bar": _range(1.2, 8.0),
            "atmospheric_greenhouse_c": _range(3.0, 30.0),
            "target_land_fraction": _range(0.02, 0.35),
        },
        "capabilities": {
            "required": ("tectonics", "orbit", "atmosphere", "hydrosphere",
                         "ecology", "settlement"),
            "optional": ("tides",),
            "inapplicable": {
                "glaciation": Text("There is no persistent ice to reconstruct a "
                                   "cold phase from."),
            },
        },
        "limits": (
            Text("The greenhouse effect is an explicit temperature offset rather "
                 "than a radiative balance, so it cannot run away or recover on "
                 "its own."),
        ),
        "confidence": "medium",
        "references": ("Palaeocene–Eocene thermal maximum as a loose analogue",),
    },
    {
        "class_id": "terrestrial_marginal",
        "code": "Tm",
        "name": Text("Marginal terrestrial"),
        "familiar": Text("Cold desert world"),
        "summary": Text("A small rocky world holding a thin atmosphere, with water "
                        "present but scarce."),
        "supported": True,
        "model_profile_id": "atlas.terrestrial.v1",
        "model_profile_version": 1,
        "ranges": {
            "surface_pressure_bar": _range(0.1, 0.6),
            "radius_km": _range(2000.0, 5200.0),
            "gravity": _range(2.5, 8.0),
        },
        "capabilities": {
            "required": ("tectonics", "orbit", "atmosphere", "hydrosphere",
                         "ecology", "settlement"),
            "optional": ("glaciation", "tides"),
            "inapplicable": {},
        },
        "limits": (
            Text("CartoVox still gives this world rivers, biomes and cities. Whether "
                 "0.26 bar could sustain them is a question the model does not ask."),
            Text("Low gravity does not thin the atmosphere or steepen the terrain "
                 "limits here; it is carried as a number, not as a cause."),
        ),
        "confidence": "low",
        "references": ("Mars as a loose analogue for pressure and radius",),
    },
    # ---- documented concepts, with no Generate button ----
    {
        "class_id": "tidally_locked_terrestrial",
        "code": "Tl",
        "name": Text("Tidally locked terrestrial"),
        "familiar": Text("Eyeball world"),
        "summary": Text("A rocky world with one face permanently lit: a substellar "
                        "ocean or desert, a terminator ring, a frozen night side."),
        "supported": False,
        "unsupported_reason": Text(
            "The permanent day/night control offers stationary stellar forcing "
            "with an approximate climate response. A fully synchronous planet "
            "class requires coupled circulation and rotation physics beyond this model."),
        "model_profile_id": None,
        "ranges": {"day_length_hours": _range(None, None)},
        "capabilities": {
            "required": ("tectonics", "hydrosphere"),
            "optional": (),
            "inapplicable": {
                "orbit": Text("There are no seasons to resolve; illumination is "
                              "fixed in longitude."),
                "atmosphere": Text("The circulation is substellar-to-antistellar, "
                                   "not zonal, so the existing solver does not "
                                   "apply."),
            },
        },
        "limits": (),
        "confidence": "concept",
        "references": ("Proxima Centauri b as the familiar example",),
    },
    {
        "class_id": "airless_body",
        "code": "A",
        "name": Text("Airless body"),
        "familiar": Text("Moon or large asteroid"),
        "summary": Text("A rocky or icy surface with no meaningful atmosphere."),
        "supported": False,
        "unsupported_reason": Text(
            "With no atmosphere there are no winds, no rain, no rivers and no "
            "biomes. Almost every stage after tectonics would have to be "
            "switched off rather than parameterised."),
        "model_profile_id": None,
        "ranges": {"surface_pressure_bar": _range(0.0, 0.01)},
        "capabilities": {
            "required": ("tectonics",),
            "optional": ("tides",),
            "inapplicable": {
                "atmosphere": Text("There is no atmosphere to circulate."),
                "hydrosphere": Text("No liquid is stable at the surface."),
                "glaciation": Text("Ice does not flow without an atmosphere to "
                                   "deliver it."),
                "ecology": Text("The biome vocabulary describes a wet, lit "
                                "biosphere."),
                "settlement": Text("Habitability is scored from climate and water."),
            },
        },
        "limits": (),
        "confidence": "concept",
        "references": (),
    },
    {
        "class_id": "subsurface_ocean",
        "code": "So",
        "name": Text("Subsurface ocean world"),
        "familiar": Text("Europa-like"),
        "summary": Text("A global ocean beneath an ice shell, with no exposed "
                        "coastline at all."),
        "supported": False,
        "unsupported_reason": Text(
            "The interesting surface is the ice shell — ridges, chaos "
            "terrain, cryovolcanism — and the interesting water is under it. "
            "CartoVox draws coastlines between land and sea, which this world "
            "does not have."),
        "model_profile_id": None,
        "ranges": {},
        "capabilities": {
            "required": (),
            "optional": ("tides",),
            "inapplicable": {
                "tectonics": Text("An ice shell fractures; it does not subduct "
                                  "into orogens."),
                "atmosphere": Text("There is no substantial atmosphere."),
                "hydrosphere": Text("The ocean has no shore and no drainage "
                                    "network."),
                "ecology": Text("Any biosphere would be chemosynthetic and "
                                "unlit."),
                "settlement": Text("Nothing in the settlement model applies under "
                                   "ten kilometres of ice."),
            },
        },
        "limits": (),
        "confidence": "concept",
        "references": ("Europa and Enceladus as the familiar examples",),
    },
    {
        "class_id": "gas_giant",
        "code": "G",
        "name": Text("Gas giant"),
        "familiar": Text("Jupiter-like"),
        "summary": Text("A deep hydrogen–helium envelope with no solid surface."),
        "supported": False,
        "unsupported_reason": Text(
            "There is no surface to put terrain on. Bands, storms and "
            "vertical structure are a different model family, not unusual "
            "values passed through the terrestrial pipeline."),
        "model_profile_id": None,
        "ranges": {"radius_km": _range(24000.0, None)},
        "capabilities": {
            "required": (),
            "optional": (),
            "inapplicable": {
                "tectonics": Text("There is no solid surface."),
                "hydrosphere": Text("There is no surface for liquid to stand on."),
                "glaciation": Text("There is no surface to scour."),
                "ecology": Text("There is no surface biosphere to classify."),
                "settlement": Text("There is nowhere to settle."),
                "atmosphere": Text("The circulation is banded and deep; the "
                                   "surface-climate solver does not describe it."),
            },
        },
        "limits": (),
        "confidence": "concept",
        "references": (),
    },
    {
        "class_id": "non_aqueous",
        "code": "X",
        "name": Text("Non-aqueous surface liquid"),
        "familiar": Text("Titan-like"),
        "summary": Text("Rivers, lakes and rain of something other than water."),
        "supported": False,
        "unsupported_reason": Text(
            "Hydrology assumes water throughout — its phase diagram, its "
            "density, its erosive behaviour — and the biome vocabulary "
            "describes a water-based biosphere. The solvent is not a "
            "parameter."),
        "model_profile_id": None,
        "ranges": {},
        "capabilities": {
            "required": ("tectonics", "orbit"),
            "optional": ("tides",),
            "inapplicable": {
                "hydrosphere": Text("The solvent is not a parameter of this "
                                    "model."),
                "ecology": Text("Köppen classes describe water-based climate and "
                                "life."),
                "settlement": Text("Habitability is scored for water-based life."),
            },
        },
        "limits": (),
        "confidence": "concept",
        "references": ("Titan's methane hydrology as the familiar example",),
    },
)

CLASS_IDS = tuple(entry["class_id"] for entry in CLASSES)
SUPPORTED_CLASS_IDS = tuple(entry["class_id"] for entry in CLASSES
                            if entry["supported"])


def planet_class(class_id: str) -> Dict[str, Any]:
    for entry in CLASSES:
        if entry["class_id"] == class_id:
            return entry
    raise ValueError(f"no planet class named {class_id}")


# ---------------------------------------------------------------------------
# Profiles and geographies: the two decisions, separated
# ---------------------------------------------------------------------------

#: Which existing presets describe the *planet*. Each names its class and its
#: subclass, and keeps the preset id as a compatibility alias so every saved
#: world and every shared link still resolves.
PLANET_PROFILES: Tuple[Dict[str, Any], ...] = (
    {"profile_id": "earthlike", "preset": None,
     "class_id": "terrestrial_habitable", "subclass_id": "temperate",
     "name": Text("Earth-like"), "summary": Text("Nothing unusual about the planet."),
     # No preset stands behind the default planet, so it says itself.
     "tip": Text("A planet like ours: Earth's sun, moon, day, year and seasons.")},
    {"profile_id": "glaciated", "preset": "ice_age",
     "class_id": "terrestrial_habitable", "subclass_id": "glaciated",
     "name": Text("Ice age"), "summary": Text("A cold phase with wide ice sheets.")},
    {"profile_id": "tropical", "preset": "tropical",
     "class_id": "terrestrial_habitable", "subclass_id": "tropical",
     "name": Text("Lush and warm"), "summary": Text("Low tilt, wet, forested.")},
    {"profile_id": "high_obliquity", "preset": "high_obliquity",
     "class_id": "terrestrial_habitable", "subclass_id": "high_obliquity",
     "name": Text("Tilted world"), "summary": Text("Obliquity past 60°: the poles are "
                                        "the warm places in summer.")},
    {"profile_id": "slow_rotator", "preset": "slow_rotator",
     "class_id": "terrestrial_habitable", "subclass_id": "slow_rotator",
     "name": Text("The long day"), "summary": Text("A month-long day and weak Coriolis.")},
    {"profile_id": "eccentric", "preset": "eccentric_orbit",
     "class_id": "terrestrial_habitable", "subclass_id": "eccentric",
     "name": Text("The long winter"), "summary": Text("A strongly elliptical orbit.")},
    {"profile_id": "macrotidal", "preset": "great_moon",
     "class_id": "terrestrial_habitable", "subclass_id": "macrotidal",
     "name": Text("Great moon"), "summary": Text("A heavy satellite and enormous tides.")},
    {"profile_id": "young_violent", "preset": "young_violent",
     "class_id": "terrestrial_habitable", "subclass_id": "young",
     "name": Text("Young and violent"), "summary": Text("Fast plates, high relief, "
                                             "abundant volcanism.")},
    {"profile_id": "greenhouse", "preset": "greenhouse_ocean",
     "class_id": "terrestrial_greenhouse", "subclass_id": "hothouse_ocean",
     "name": Text("Greenhouse ocean"), "summary": Text("Ice-free and ocean-dominated.")},
    {"profile_id": "thin_cold", "preset": "thin_cold",
     "class_id": "terrestrial_marginal", "subclass_id": "cold_desert",
     "name": Text("Thin air, cold desert"), "summary": Text("A small world holding a "
                                                 "thin atmosphere.")},
    {"profile_id": "dim_star", "preset": "dim_star",
     "class_id": "terrestrial_habitable", "subclass_id": "dim_star",
     "name": Text("Dim star"), "summary": Text("A small red star, a close orbit and a "
                                    "year that lasts a season.")},
)

PROFILE_IDS = tuple(entry["profile_id"] for entry in PLANET_PROFILES)


def _geography_presets() -> Tuple[str, ...]:
    """Which presets describe the *land*, and nothing about the planet.

    Derived from each preset's own ``family`` rather than listed again here.
    The hand-written copy this replaces had drifted from the presets module's
    own prose, and a geography added to one list and not the other is
    unreachable from half the studio.
    """
    from .presets import PRESETS, GEOGRAPHY_FAMILY

    return tuple(key for key, entry in PRESETS.items()
                 if entry["family"] == GEOGRAPHY_FAMILY)


#: Which existing presets describe the *land*, and nothing about the planet.
GEOGRAPHY_PRESETS: Tuple[str, ...] = _geography_presets()


def planet_profile(profile_id: str) -> Dict[str, Any]:
    for entry in PLANET_PROFILES:
        if entry["profile_id"] == profile_id:
            return entry
    raise ValueError(f"no planet profile named {profile_id}")


def alias_for(preset_id: str) -> Optional[Dict[str, str]]:
    """The profile or geography an existing preset id now means.

    Every preset id keeps working: a saved world, a shared link and the CLI
    all name presets, and a taxonomy that broke them would be a migration
    pretending to be a classification.
    """
    for entry in PLANET_PROFILES:
        if entry["preset"] == preset_id:
            return {"kind": "planet_profile", "id": entry["profile_id"],
                    "class_id": entry["class_id"]}
    if preset_id in GEOGRAPHY_PRESETS:
        return {"kind": "geography", "id": preset_id,
                "class_id": "terrestrial_habitable"}
    return None


# ---------------------------------------------------------------------------
# Composing the two decisions
# ---------------------------------------------------------------------------

#: The fields that describe *how the land is arranged*. A geography owns
#: these; everything else — climate, orbit, body, hydrology, erosion — belongs
#: to the planet.
#:
#: This table exists because "the planet always wins" quietly destroyed the
#: author's geography. Choosing Pangaea and an ice age used to move
#: ``craton_max_latitude_deg`` from 50 to 89, which is the single field that
#: makes a supercontinent a supercontinent: the author asked for one landmass
#: and got cratons scattered to both poles. Of the fifty profile-by-geography
#: pairs, thirty-eight fired at least one such override.
GEOGRAPHY_FIELDS: frozenset = frozenset({
    # Where the cratons are, how many, and how they cluster.
    "n_cratons", "n_assemblies", "lone_craton_chance", "craton_radius_km",
    "craton_warp", "craton_max_latitude_deg", "n_microcontinents",
    "continental_crust_fraction", "target_land_fraction",
    # What one continent's silhouette looks like.
    "craton_lobe_reach", "craton_lobe_taper", "craton_gulf_warp",
    "craton_gulf_scale", "craton_shape_spread",
    # The plate mosaic and the things that ride on it.
    "n_plates", "n_hotspots", "hotspot_chain_length",
    # Rifts, interior basins and the margin profile: structure, not weather.
    "rift_reach_km", "rift_floor_m", "rift_shoulder_m", "rift_segment_share",
    "rift_segment_scale", "rift_flood_share", "rift_flood_gain",
    "n_interior_basins", "interior_basin_km", "interior_basin_depth_m",
    "interior_basin_flood_chance", "interior_basin_lobes",
    "interior_basin_wobble",
    "shelf_outer_km", "coastal_plain_m", "coastal_transition_km",
    "land_break_m", "land_break_reach_km",
})

#: Geography-owned fields a planet profile may still claim, because on that
#: planet the land arrangement really is a planetary consequence. Each one is
#: an argument, not a convenience, and it is reported to the author when it
#: fires.
FORCED_FIELDS: Dict[str, Dict[str, str]] = {
    "high_obliquity": {
        "craton_max_latitude_deg":
            Text("past about 54° of tilt the poles collect more sunlight across "
                 "the year than the equator does, so polar ground is where this "
                 "planet is habitable at all"),
    },
    "macrotidal": {
        "coastal_plain_m":
            Text("a forty-metre tidal range floods and drains a belt of coast "
                 "that no ordinary margin profile describes"),
        "coastal_transition_km":
            Text("the intertidal belt reaches far inland on every low shore"),
    },
}


def forced_fields(profile_id: str) -> Dict[str, str]:
    """Geography fields this planet legitimately claims, and why."""
    return dict(FORCED_FIELDS.get(profile_id, {}))


def field_owner(field: str) -> str:
    """Which axis decides this config field."""
    return "geography" if field in GEOGRAPHY_FIELDS else "planet"


def _setting_name(field: str) -> str:
    """The label Advanced settings shows for a field."""
    from .setting_help import option_label, unit_for
    try:
        return option_label(field, unit_for(field, 0))
    except Exception:  # a label is a courtesy; the note still stands
        return field


def _shown(value: Any) -> Any:
    """A config value as the note writes it: a number in the reader's figures."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return Figure(value)
    return value


def resolve(profile_id: str = "earthlike", geography_id: str = "balanced"
            ) -> Dict[str, Any]:
    """Merge a planet profile with a geography, and report where they disagree.

    Both are ordinary config dictionaries, so a field only one of them sets is
    simply applied. Where *both* set the same field, the axis that owns the
    field wins: the geography decides how the land is arranged, the planet
    decides everything else. A planet that genuinely needs a land field says
    so in ``FORCED_FIELDS`` and the claim is reported.

    Every disagreement is reported either way, naming the winner — an author
    who picked two things that fight should be told which one they got.
    """
    from .presets import PRESETS

    if geography_id not in GEOGRAPHY_PRESETS:
        raise ValueError(f"no geography preset named {geography_id}")
    profile = planet_profile(profile_id)
    entry = planet_class(profile["class_id"])
    if not entry["supported"]:
        raise ValueError(Text(
            "{name} is a documented concept, not a buildable class: {reason}",
            name=entry["name"], reason=entry["unsupported_reason"]))

    geography = dict(PRESETS[geography_id]["config"])
    planetary = dict(PRESETS[profile["preset"]]["config"]) if profile["preset"] else {}
    forced = forced_fields(profile["profile_id"])

    overridden = []
    merged = dict(geography)
    for field, value in planetary.items():
        if field not in geography or geography[field] == value:
            merged[field] = value
            continue
        owner = field_owner(field)
        reason = forced.get(field)
        planet_wins = owner == "planet" or reason is not None
        # The setting is named, by the name the settings sheet shows -- not
        # its machine id ("target_land_fraction" reached the brief). "asked
        # for 0.23; sets 0.52" is two numbers about nothing, and an author
        # cannot judge whether they mind losing a value they cannot identify.
        head = Text("{setting}: {geography} asks {wanted}, {planet} sets {value}.",
                    setting=Text(_setting_name(field)),
                    geography=PRESETS[geography_id]["name"],
                    wanted=_shown(geography[field]), planet=profile["name"],
                    value=_shown(value))
        if reason is not None:
            note = Text("{head} The planet wins — {reason}.", head=head, reason=reason)
        elif planet_wins:
            note = Text("{head} The planet wins.", head=head)
        else:
            note = Text("{head} Your geography wins.", head=head)
        overridden.append({
            "field": field,
            "owner": owner,
            "forced": reason is not None,
            "winner": "planet" if planet_wins else "geography",
            "geography_wanted": geography[field],
            "planet_set": value,
            "note": note,
        })
        if planet_wins:
            merged[field] = value

    # What a build applies on top of the geography preset, under the brief's
    # choices (world/composition.py). It must be what the planet *won*, not
    # everything it asked for: applying the raw profile would re-apply the
    # values the geography just kept and undo the whole composition on the
    # way to the generator.
    planet_applied = {field: value for field, value in planetary.items()
                      if merged.get(field) == value}

    return {
        "schema_version": CLASSIFICATION_SCHEMA_VERSION,
        "planet_profile": profile["profile_id"],
        "geography": geography_id,
        "class_id": profile["class_id"],
        "subclass_id": profile["subclass_id"],
        "code": entry["code"],
        "model_profile_id": entry["model_profile_id"],
        "model_profile_version": entry["model_profile_version"],
        "config": merged,
        # The planet's own contribution, separately: a build starts from the
        # geography preset and composes this on it, with the brief's choices
        # on top (world/composition.py).
        "planet_config": planet_applied,
        # Everything the profile asked for, including what it lost, so the
        # card can explain a claim the geography turned down.
        "planet_requested": planetary,
        "geography_config": geography,
        "overridden": overridden,
        "capabilities": capability_report(profile["class_id"]),
        "limits": list(entry["limits"]) + list(STANDING_LIMITS),
        "ontology_note": ONTOLOGY_NOTE,
    }


def capability_report(class_id: str) -> Dict[str, Any]:
    """Which pipeline stages this class needs, and which do not apply to it."""
    entry = planet_class(class_id)
    capabilities = entry["capabilities"]
    inapplicable = dict(capabilities["inapplicable"])
    rows = []
    for capability in CAPABILITIES:
        key = capability["id"]
        if key in inapplicable:
            state, reason = "inapplicable", inapplicable[key]
        elif key in capabilities["required"]:
            state, reason = "required", ""
        elif key in capabilities["optional"]:
            state, reason = "optional", ""
        else:
            state, reason = "not used", ""
        rows.append({**capability, "state": state, "reason": reason})
    return {"stages": rows,
            "disabled": [row["id"] for row in rows
                         if row["state"] == "inapplicable"]}


# ---------------------------------------------------------------------------
# Reading a class back off a finished world
# ---------------------------------------------------------------------------

def _in_range(value: Optional[float], bounds: Mapping[str, Any]) -> bool:
    if value is None:
        return False
    low, high = bounds.get("min"), bounds.get("max")
    if low is not None and value < low:
        return False
    if high is not None and value > high:
        return False
    return True


def classify_planet(config: Mapping[str, Any]) -> Dict[str, Any]:
    """Which class a saved world's own configuration puts it in.

    Named `classify_planet` rather than `classify` because CartoVox already has a
    classifier — `biomes.classify` — which must *never* run on a read path,
    and a test guards that by name. Two different classifiers in one codebase
    is reason enough for the longer name; sharing it would either weaken that
    guard or make this function look like a violation of it.

    Derived, never stored as an input: a world built before this taxonomy
    existed is classified by reading what it actually is. That is what keeps
    every existing world reproducible — the classification cannot change a
    single number in a run.

    Marginal and greenhouse are tested before habitable, because their ranges
    sit inside the habitable class's wider bounds and the more specific answer
    is the useful one.
    """
    config = config or {}
    order = ("terrestrial_marginal", "terrestrial_greenhouse",
             "terrestrial_habitable")
    matched: List[Tuple[str, int, int]] = []
    for class_id in order:
        entry = planet_class(class_id)
        ranges = entry["ranges"]
        if not ranges:
            continue
        hits = sum(1 for field, bounds in ranges.items()
                   if _in_range(_number(config.get(field)), bounds))
        matched.append((class_id, hits, len(ranges)))
        if hits == len(ranges):
            return _classification(entry, config, "every defining range",
                                   "high")

    # Nothing matched completely. Report the closest, and say it is a guess.
    matched.sort(key=lambda row: (row[1] / max(row[2], 1), row[1]), reverse=True)
    best, hits, total = matched[0] if matched else ("terrestrial_habitable", 0, 1)
    entry = planet_class(best)
    return _classification(
        entry, config, f"{hits} of {total} defining ranges",
        "high" if hits == total else ("medium" if hits else "low"))


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _classification(entry: Mapping[str, Any], config: Mapping[str, Any],
                    basis: str, confidence: str) -> Dict[str, Any]:
    measured = {field: _number(config.get(field))
                for field in entry["ranges"]}
    return {
        "schema_version": CLASSIFICATION_SCHEMA_VERSION,
        "class_id": entry["class_id"],
        "code": entry["code"],
        "name": entry["name"],
        "familiar": entry["familiar"],
        "summary": entry["summary"],
        "model_profile_id": entry["model_profile_id"],
        "model_profile_version": entry.get("model_profile_version"),
        "matched_on": basis,
        "confidence": confidence,
        "measured": measured,
        "ranges": {field: dict(bounds) for field, bounds in entry["ranges"].items()},
        "capabilities": capability_report(entry["class_id"]),
        "limits": list(entry["limits"]) + list(STANDING_LIMITS),
        "ontology_note": ONTOLOGY_NOTE,
    }


def describe(classification: Mapping[str, Any]) -> str:
    """One line for the dossier and the run log."""
    if not classification:
        return ""
    return (f"{classification['name']} ({classification['code']}) — "
            f"{classification['summary']} Classified on "
            f"{classification['matched_on']}; confidence "
            f"{classification['confidence']}. {ONTOLOGY_NOTE}")


# ---------------------------------------------------------------------------
# The catalogue, for the UI and the export
# ---------------------------------------------------------------------------

def catalog() -> Dict[str, Any]:
    """Everything an author can choose, and everything they cannot yet."""
    from .presets import PRESETS

    return {
        "schema_version": CLASSIFICATION_SCHEMA_VERSION,
        "ontology_note": ONTOLOGY_NOTE,
        "capabilities": [dict(entry) for entry in CAPABILITIES],
        "standing_limits": list(STANDING_LIMITS),
        "classes": [
            {**{key: value for key, value in entry.items()
                if key != "capabilities"},
             "ranges": {field: dict(bounds)
                        for field, bounds in entry["ranges"].items()},
             "limits": list(entry["limits"]),
             "references": list(entry["references"]),
             "capabilities": capability_report(entry["class_id"]),
             # The one thing the interface must honour: a documented concept
             # is shown and explained, and cannot be generated.
             "can_generate": bool(entry["supported"]),
             }
            for entry in CLASSES
        ],
        "planet_profiles": [
            {**entry, "class_code": planet_class(entry["class_id"])["code"],
             "can_generate": planet_class(entry["class_id"])["supported"],
             # The pill's hover line comes from the preset the profile is
             # built from, so it describes the planet that is actually made.
             "tip": entry.get("tip") or PRESETS[entry["preset"]]["tip"]}
            for entry in PLANET_PROFILES
        ],
        "geographies": [
            {"id": key, "name": PRESETS[key]["name"],
             "description": PRESETS[key]["description"],
             "tip": PRESETS[key]["tip"]}
            for key in GEOGRAPHY_PRESETS
        ],
    }
