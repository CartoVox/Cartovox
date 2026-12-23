"""How a world's settings are composed, and who set each one.

A world is built from four layers, applied in this order:

``land shape``  the geography preset (``topology.archetype``);
``planet``      the planet type, composed with the land shape by
                ``planet_classes.resolve`` -- the land shape keeps the fields
                that arrange land, the planet takes the rest;
``brief``       the World Brief's choices, on top of both: a graded choice
                left on its middle sets nothing, any other is a step from
                what the land shape and planet made (``brief.GRADED_STEPS``),
                and a Land coverage band is a target that wins;
``advanced``    the author's own Advanced changes, which win last.

The planet used to come last but one, after the brief, so it silently undid
the author's explicit choices: a thin, cold planet turned Lush 1500 mm into
340 mm, and in nine of the eleven planet types it beat at least one of Land,
Climate, Seasons or Rainfall. The brief's choices were absolutes too, so on
the tropical preset "Warm" cooled the poles.

:func:`compose` is the one place this happens. The build
(``brief.compile_brief``), the candidate search, every preview
(``generation_inputs.compiled_overrides``), the thesis reading
(``brief._resolved_config``) and the Advanced sheet's starting values
(``POST /api/config``) all read it, and it records, for every field it sets,
which layer set it -- which is what the reading on Describe and the Advanced
sheet say back to the author.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from .config import PlanetConfig, apply_dict_overrides
from .presets import PLANET_FAMILY, PRESETS, get_preset_config
from .ui_text import Figure, Text

#: The layers, in the order they are applied; a later one wins.
LAYERS = ("default", "preset", "planet", "brief", "advanced")

_KNOWN_FIELDS = frozenset(PlanetConfig.__dataclass_fields__)

#: What each graded control shows as its value in the reading: the config
#: fields that carry it, in the order they are said.
HEADLINES: Dict[str, Tuple[str, ...]] = {
    "topology.land_fraction": ("target_land_fraction",),
    "climate.temperature": ("equator_sst_c", "polar_sst_c"),
    "climate.wetness": ("global_mean_precip_mm",),
    "climate.seasonality": ("axial_tilt_deg", "season_strength", "season_hold"),
    "climate.forests": ("forest_cover",),
    "geology.mountains": ("relief_scale",),
    "geology.age": ("volcanism", "erosion_strength"),
    "geology.coasts": ("land_break_m", "shelf_outer_km"),
    "hydrology.great_rivers": ("river_threshold_km2",),
}


def _profile(profile_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The planet profile a request names, or None for Earth-like or unknown.

    An unknown id is no planet rather than an error: the reading, the
    previews and the build all take the planet from the same request field,
    and refusing one of them would only make them disagree.
    """
    from .planet_classes import PLANET_PROFILES
    if not isinstance(profile_id, str) or not profile_id:
        return None
    profile = next((entry for entry in PLANET_PROFILES
                    if entry["profile_id"] == profile_id), None)
    if profile is None or not profile.get("preset"):
        return None
    return profile


def planet_layer(profile_id: Optional[str], archetype: str
                 ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """The planet type's settings on this land shape, and the profile.

    On a geography preset the two are composed by ``planet_classes.resolve``,
    the same composition the planet card reports. A saved world or a CLI
    brief can still name a planet-family preset as its land shape; the
    planet chosen on top of it then takes every field it sets.
    """
    from .planet_classes import GEOGRAPHY_PRESETS, resolve
    profile = _profile(profile_id)
    if profile is None:
        return {}, None
    if archetype in GEOGRAPHY_PRESETS:
        try:
            return dict(resolve(profile["profile_id"], archetype)["planet_config"]), profile
        except ValueError:
            return {}, None
    return dict(PRESETS[profile["preset"]]["config"]), profile


def _preset_name(archetype: str) -> str:
    # The preset's name is a Text, so the reading says it in the reader's language.
    return PRESETS.get(archetype, PRESETS["balanced"])["name"]


def compose(raw_brief: Any = None, planet_profile: Optional[str] = None,
            advanced: Optional[Mapping[str, Any]] = None, *,
            preset: Optional[str] = None) -> Dict[str, Any]:
    """The four layers of one world, composed, with who set each field.

    ``raw_brief`` None means no brief at all (a bare preset request), and
    ``preset`` then names the land shape. Returns:

    ``archetype``   the land shape preset the run starts from;
    ``overrides``   everything on top of that preset (planet, brief,
                    Advanced), as ``apply_dict_overrides`` takes it;
    ``config``      the composed PlanetConfig;
    ``baseline``    the land shape and planet alone, which the brief steps
                    from;
    ``sources``     per config field, the layer that set it last:
                    ``{"layer", "by", "control", "choice", "over"}``.
    """
    from .brief import GRADED_STEPS, _stepped, compile_choices, normalize_brief, relief_factor
    brief = normalize_brief(raw_brief) if raw_brief is not None else None
    if brief is not None:
        archetype = brief["topology"]["archetype"]
    else:
        archetype = preset if preset in PRESETS else "balanced"
    sources: Dict[str, Dict[str, Any]] = {}

    def mark(name: str, layer: str, **record: Any) -> None:
        sources[name] = {"layer": layer, "over": sources.get(name), **record}

    family = PRESETS[archetype].get("family")
    for name in PRESETS[archetype]["config"]:
        mark(name, "preset", by=_preset_name(archetype), id=archetype,
             family=family)

    planet, profile = planet_layer(planet_profile, archetype)
    for name in planet:
        mark(name, "planet", by=profile["name"], id=profile["profile_id"])
    overrides: Dict[str, Any] = dict(planet)
    baseline = apply_dict_overrides(get_preset_config(archetype), planet)

    if brief is not None:
        compiled, origin = compile_choices(brief, baseline)
        for name in compiled:
            path = origin.get(name, "")
            effect = None
            choice = _choice(brief, path)
            step = GRADED_STEPS.get(path, {}).get(str(choice), {}).get(name)
            if name == "relief_scale":
                step = ("scale", relief_factor(brief["geology"].get("age"),
                                                brief["geology"].get("mountains")))
            if name in {"relief_scale", "equator_sst_c", "polar_sst_c"} and step:
                if compiled[name] != _stepped(baseline, name, *step):
                    effect = ("supplied" if compiled[name] == getattr(baseline, name)
                              else "completed")
            mark(name, "brief", control=path, choice=choice,
                 **({"grade_effect": effect} if effect else {}))
        overrides.update(compiled)

    for name, value in (advanced or {}).items():
        if name not in _KNOWN_FIELDS:
            continue
        mark(name, "advanced")
        overrides[name] = value

    config = apply_dict_overrides(get_preset_config(archetype), overrides)
    # A moon's host decides its day, year and tilt, over every layer: the
    # orbit is what makes them (world/exomoon.py). Nothing for a planet.
    from .exomoon import derived_fields
    derived = derived_fields(config)
    if derived:
        overrides.update(derived)
        config = apply_dict_overrides(config, derived)

    return {
        "archetype": archetype,
        "planet_profile": profile["profile_id"] if profile else None,
        "planet_name": profile["name"] if profile else None,
        "overrides": overrides,
        "config": config,
        "baseline": baseline,
        "sources": sources,
        "brief": brief,
    }


def _choice(brief: Mapping[str, Any], path: str) -> Any:
    """The choice a brief field holds, as it was compiled.

    Rainfall is read as the compiler reads it, after the author's rules.
    """
    from .brief import _land_band, effective_wetness
    if path == "climate.wetness":
        return effective_wetness(brief)
    if path == "topology.land_fraction":
        return _land_band((brief.get("topology") or {}).get("land_fraction"))
    if "." not in path:
        return brief.get(path)
    section, key = path.split(".", 1)
    return (brief.get(section) or {}).get(key)


# --- saying it back -----------------------------------------------------------
#
# Interface text (world/ui_text.py): the English the reading and the sheet
# always wrote, with the message the client says in the reader's language.

def _words(label: Any) -> Any:
    """A brief control's or option's own words, as a catalogue message."""
    return label if isinstance(label, Text) or not label else Text(str(label))


def _origin_text(record: Optional[Mapping[str, Any]]) -> Any:
    """Who a value belongs to before the brief moved it."""
    if not record:
        return Text("CartoVox's default")
    if record["layer"] == "planet":
        return record["by"]
    if record["layer"] == "preset":
        if record.get("family") == PLANET_FAMILY:
            return Text("the {name} preset", name=record["by"])
        return record["by"]
    return _origin_text(record.get("over"))


def source_text(record: Optional[Mapping[str, Any]], *, named: bool = False) -> Any:
    """One field's source, in the words the reading and the sheet use.

    ``named`` puts the brief control's name first, for the Advanced sheet,
    where the row is a setting rather than the control.
    """
    if not record:
        return Text("CartoVox's default")
    layer = record["layer"]
    if layer == "advanced":
        return Text("set in Advanced")
    if layer != "brief":
        return Text("set by {origin}", origin=_origin_text(record))
    from .brief import BRIEF_FIELDS
    field = BRIEF_FIELDS.get(record.get("control") or "")
    if field is None:
        return Text("set in your brief")
    if field.kind == "rules":
        return Text("from your {label} words", label=_words(field.label))
    choice = record.get("choice")
    words = (field.option_label(choice)
             if field.kind in ("enum", "land_range") and choice is not None
             else "")
    lead = (Text("{label}: {choice}", label=_words(field.label), choice=_words(words))
            if named and words else _words(words or field.label))
    origin = _origin_text(record.get("over"))
    if record.get("grade_effect") == "supplied":
        return Text("{choice}, already supplied by {origin}", choice=lead, origin=origin)
    if record.get("grade_effect") == "completed":
        return Text("{choice}, completes the grade from {origin}", choice=lead, origin=origin)
    if field.graded and field.path != "topology.land_fraction":
        return Text("{choice}, on top of {origin}", choice=lead, origin=origin)
    return Text("{choice}, set in your brief", choice=lead)


def setting_sources(composed: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Every field a layer set, with who set it, for the Advanced sheet."""
    return {name: {"layer": record["layer"],
                   "text": source_text(record, named=True)}
            for name, record in composed["sources"].items()}


def _number(value: float, digits: int = 1) -> Figure:
    text = f"{value:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return Figure(value, text=text.replace("-", "−"))


def _headline(path: str, cfg: Any) -> Any:
    if path == "topology.land_fraction":
        return Text("Land {percent}% of the surface",
                    percent=Figure(round(cfg.target_land_fraction * 100), ".0f"))
    if path == "climate.temperature":
        return Text("Climate: seas {equator} °C at the equator, {poles} °C at the poles",
                    equator=_number(cfg.equator_sst_c), poles=_number(cfg.polar_sst_c))
    if path == "climate.wetness":
        return Text("Rainfall {amount} mm a year", amount=_number(cfg.global_mean_precip_mm, 0))
    if path == "climate.seasonality":
        from . import author_seasons
        if author_seasons.changed(cfg):
            preset = author_seasons.preset_of(cfg)
            if preset != "own":
                return Text("Seasons: {choice}, axial tilt {degrees}°",
                            choice=author_seasons.LABELS[preset], degrees=_number(cfg.axial_tilt_deg))
            return Text("Seasons: {percent}% strength, axial tilt {degrees}°",
                        percent=_number(cfg.season_strength * 100, 0), degrees=_number(cfg.axial_tilt_deg))
        return Text("Seasons: axial tilt {degrees}°", degrees=_number(cfg.axial_tilt_deg))
    if path == "climate.forests":
        return Text("Forests: cover ×{factor}", factor=_number(cfg.forest_cover, 2))
    if path == "geology.mountains":
        if getattr(cfg, "land_relief", "") == "flat":
            return Text("Mountains: none, flat land")
        return Text("Mountains: relief ×{factor}", factor=_number(cfg.relief_scale, 2))
    if path == "geology.age":
        return Text("Geological age: volcanism ×{volcanism}, erosion ×{erosion}",
                    volcanism=_number(cfg.volcanism, 2), erosion=_number(cfg.erosion_strength, 2))
    if path == "geology.coasts":
        return Text("Coasts: {metres} m coastline break, {km} km shelf",
                    metres=_number(cfg.land_break_m, 0), km=_number(cfg.shelf_outer_km, 0))
    if path == "hydrology.great_rivers":
        return Text("Great rivers: a river from {area} km² of drainage",
                    area=_number(cfg.river_threshold_km2, 0))
    return path


_RANK = {layer: index for index, layer in enumerate(LAYERS)}


def describe(composed: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """One line per graded control: its value, and which layer set it.

    "Rainfall 340 mm a year — set by Thin air, cold desert", "Climate: … —
    Warm, on top of the Lush Tropical World preset", "… — set in Advanced".
    The reading on Describe shows these, so an author who chose a planet
    can see which of their choices it filled and which they made.
    """
    from .brief import BRIEF_FIELDS
    brief = composed.get("brief") or {}
    cfg = composed["config"]
    sources = composed["sources"]
    rows = []
    for path, names in HEADLINES.items():
        field = BRIEF_FIELDS[path]
        records = [sources.get(name) for name in names]
        if path == "geology.mountains" and "land_relief" in sources:
            records.append(sources["land_relief"])
        # The latest layer that touched any of them speaks for the row.
        record = max(records, key=lambda row: (
            _RANK[row["layer"]] if row else 0,
            bool(row and row.get("grade_effect") == "completed")))
        layer = record["layer"] if record else "default"
        if layer == "advanced":
            # What the Advanced change replaced still matters to the author.
            under = record.get("over")
            text = (Text("set in Advanced, over {origin}", origin=source_text(under))
                    if under else Text("set in Advanced"))
        else:
            text = source_text(record)
        choice = _choice(brief, path) if brief else None
        rows.append({
            "field": path,
            "control": field.control,
            "label": _words(field.label),
            "choice": choice,
            "choice_label": _words(field.option_label(choice)) if choice is not None else "",
            "layer": layer,
            "values": {name: getattr(cfg, name) for name in names},
            "source": text,
            "text": Text("{reading} — {source}", reading=_headline(path, cfg), source=text),
        })
    return rows


def reading(raw_brief: Any = None, planet_profile: Optional[str] = None,
            advanced: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What the Describe reading shows of the composition."""
    composed = compose(raw_brief, planet_profile, advanced)
    rows = describe(composed)
    counts: Dict[str, int] = {}
    for row in rows:
        counts[row["layer"]] = counts.get(row["layer"], 0) + 1
    return {
        "order": ["land shape", "planet type", "your brief", "Advanced"],
        "land_shape": _preset_name(composed["archetype"]),
        "planet": composed["planet_name"],
        "rows": rows,
        "counts": counts,
    }


__all__ = ["LAYERS", "HEADLINES", "compose", "describe", "planet_layer",
           "reading", "setting_sources", "source_text"]
