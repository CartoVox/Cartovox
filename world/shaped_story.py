"""Translate the globe story reader's cues into fields a shaped workshop owns."""
import re

from world.brief import DISC_WORLD_WORDS, THESIS_UNSUPPORTED, read_thesis


def _fields(shape, field, value, words):
    if field == "settings.target_land_fraction":
        return value
    if field == "settings.year_length_days" and shape != "ringworld":
        key = "torus_year_earth_days" if shape == "torus" else "year_length_days"
        return {key: value["year_length_days"]}
    if field == "settings.day_length_hours" and shape == "torus":
        # A linked doughnut already turns in a few hours. The globe's
        # qualitative fast-spin preset (15 h) would slow this world down.
        hours = value["day_length_hours"]
        if hours == 15 and not re.search(r"\d", words):
            hours = 2
        return {"controls": "advanced", "torus_spin": "override", "torus_spin_hours": hours}
    if field == "settings.star_system" and shape == "flat" and value.get("star_system") == "circumbinary":
        return {"flat_sun": "twin"}
    if field == "climate.wetness" and shape == "flat":
        return {"global_mean_precip_mm": {"arid": 350, "lush": 1800}[value]} if value in ("arid", "lush") else {}
    if field == "topology.archetype" and value == "archipelago" and shape != "flat":
        return {("ring_landform" if shape == "ringworld" else "torus_landform"): "archipelago"}
    if field == "climate.temperature" and value in ("cold", "warm"):
        if shape == "flat":
            return {"atmospheric_greenhouse_c": -10 if value == "cold" else 10}
        if shape == "ringworld":
            return {"brightness": "400" if value == "cold" else "1000"}
        return {"torus_star": "custom", "stellar_irradiance_wm2": 950 if value == "cold" else 1550}
    if field == "settings.orbital_distance_au+star_luminosity_solar" and value.get("star_luminosity_solar", 1) < 1:
        if shape == "ringworld":
            return {"brightness": "400"}
        return ({"torus_star": "custom"} if shape == "torus" else {}) | {"stellar_irradiance_wm2": 950}
    return {}


def read_workshop_story(shape, story):
    reading = read_thesis(story)
    proposals, unavailable = [], []
    for cue in reading["cues"]:
        words = cue["evidence"]
        if shape == "flat" and words.lower() in ("flat world", "flat planet"):
            continue
        fields = _fields(shape, cue["field"], cue["value"], words)
        if fields and not cue.get("dismissed"):
            proposals.append({"words": words, "fields": fields})
        else:
            unavailable.append(words)

    for pattern, _note in THESIS_UNSUPPORTED:
        match = re.search(pattern, story, re.I)
        if match:
            if shape == "flat" and pattern == DISC_WORLD_WORDS and match[0].lower() == "flat world":
                continue
            unavailable.append(match[0])
    if shape == "flat":
        wall = re.search(r"\b(wall of (ice)|ice wall|walled edge)\b", story, re.I)
        if wall and not re.search(r"\b(?:no|without|without a|not a)\s+$", story[:wall.start()], re.I):
            proposals.append({"words": wall[0], "fields": {"flat_edge": "walled"}})
            if "ice" in wall[0].lower():
                unavailable.append(re.search("ice", wall[0], re.I)[0])
    # Two phrases may imply different positions on the same physical control.
    # Leave that choice to the author, independently of the order of the words.
    values = {}
    for proposal in proposals:
        for key, value in proposal["fields"].items():
            values.setdefault(key, set()).add(value)
    actionable = []
    for proposal in proposals:
        if any(len(values[key]) > 1 for key in proposal["fields"]):
            unavailable.append(proposal["words"])
        else:
            actionable.append(proposal)
    return {"proposals": actionable, "unavailable": list(dict.fromkeys(unavailable))}
