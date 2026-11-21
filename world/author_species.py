"""World-scoped species records and the habitat overlay for their relationships."""

from __future__ import annotations

from collections.abc import Mapping
import math
from pathlib import Path
import re

import numpy as np

from .ui_text import Text

MAX_SPECIES = 64
MAX_LINKS = 16
MODES = ("realistic", "balanced", "flexible")
DEFAULT_MODE = "balanced"
KINDS = ("plant", "animal", "sea", "fungus", "parasite")
RELATIONS = ("eats", "eaten_by", "host", "hosts", "pollinated_by", "spread_by", "depends_on")
SPREAD = ("wind", "animal", "water", "runners")
SEASONS = ("spring", "summer", "autumn", "winter", "all")
WATER = ("needs", "oasis", "likes", "irrigated", "watered", "wetland")

LAND_BANDS = {
    "temp_annual": (-150, 150), "temp_coldest": (-150, 150), "temp_warmest": (-150, 150),
    "precip": (0, 25000), "elevation": (-20000, 40000), "canopy": (0, 1),
}
SEA_BANDS = {"sst": (-150, 150), "sst_coldest": (-150, 150),
             "depth": (0, 40000), "productivity": (0, 1)}
LAND_FACTORS = {"slope_min": (0.001, 5), "slope_max": (0.001, 5), "fertility": (0, 1)}
SEA_FACTORS = {"ice_max": (0, 1)}
ID_PATTERN = re.compile(r"author_[a-z0-9_]{1,48}\Z")


def mode(value):
    if value not in MODES:
        raise ValueError(Text("Choose Very realistic, Balanced or Very flexible."))
    return value


def _text(value, maximum):
    return " ".join(value.split())[:maximum] if isinstance(value, str) else ""


def _number(value, limits):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(Text("Habitat bounds must be numbers or blank."))
    if not limits[0] <= value <= limits[1] or not math.isfinite(value):
        raise ValueError(Text("A habitat bound is outside its allowed range."))
    return value


def _envelope(value, sea):
    if not isinstance(value, Mapping):
        raise ValueError(Text("Enter the species’ habitat requirements."))
    bands, factors = (SEA_BANDS, SEA_FACTORS) if sea else (LAND_BANDS, LAND_FACTORS)
    allowed = bands.keys() | factors.keys() | (set() if sea else {"water", "coast", "drainage"})
    if value.keys() - allowed:
        raise ValueError(Text("A habitat requirement does not apply to this habitat."))
    result = {}
    for key, limits in bands.items():
        if key not in value:
            continue
        pair = value[key]
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError(Text("Set a minimum and maximum for each habitat range."))
        low, high = (_number(bound, limits) for bound in pair)
        if low is not None and high is not None and low > high:
            raise ValueError(Text("The minimum habitat bound must come before the maximum."))
        if low is not None or high is not None:
            result[key] = [low, high]
    for key, limits in factors.items():
        number = _number(value.get(key), limits)
        if number is not None:
            result[key] = number
    if value.get("water"):
        if value["water"] not in WATER:
            raise ValueError(Text("Choose a supported water requirement."))
        result["water"] = value["water"]
    for key in ("coast", "drainage"):
        if value.get(key) is True:
            result[key] = True
    return result


def _links(raw, key):
    if not isinstance(raw, (tuple, list)) or len(raw) > MAX_LINKS:
        raise ValueError(Text("A species can have at most {count} relationships.", count=MAX_LINKS))
    result = []
    for link in raw:
        relation = link.get("relation") if isinstance(link, Mapping) else None
        target = link.get("target") if isinstance(link, Mapping) else None
        if relation not in RELATIONS or not isinstance(target, str) or target == key:
            raise ValueError(Text("Choose a relationship and another species."))
        item = {"relation": relation, "target": target}
        if item not in result:
            result.append(item)
    return result


def normalise(raw, builtins=None):
    """Validate the entire list so that deleting a referenced row cannot strand a rule."""
    if not isinstance(raw, (tuple, list)) or len(raw) > MAX_SPECIES:
        raise ValueError(Text("A world can have at most {count} author species.", count=MAX_SPECIES))
    if not raw:
        return []
    if builtins is None:
        from .species_ranges import MAP_SPECIES_BY_ID
        builtins = MAP_SPECIES_BY_ID
    rows = []
    ids = set()
    for record in raw:
        if not isinstance(record, Mapping):
            raise ValueError(Text("Each author species needs its own record."))
        key, kind, domain = record.get("id"), record.get("kind"), record.get("domain")
        name = _text(record.get("name"), 80)
        if not isinstance(key, str) or not ID_PATTERN.fullmatch(key) or key in ids or not name:
            raise ValueError(Text("Each author species needs a name and a unique ID."))
        if kind not in KINDS or domain not in ("land", "sea") or (kind == "sea" and domain != "sea"):
            raise ValueError(Text("Choose a kind and a land or sea habitat."))
        ids.add(key)
        uses = record.get("uses", ())
        if not isinstance(uses, (tuple, list)):
            raise ValueError(Text("List the species’ uses separately."))
        row = {
            "id": key, "name": name, "kind": kind, "domain": domain,
            "note": _text(record.get("note"), 600),
            "uses": list(dict.fromkeys(filter(None, (_text(item, 64) for item in uses[:12])))),
            "envelope": _envelope(record.get("envelope", {}), domain == "sea"),
            "links": _links(record.get("links", ()), key),
        }
        if kind == "plant":
            for trait, choices in (("spread", SPREAD), ("flowering", SEASONS), ("fruiting", SEASONS)):
                value = record.get(trait)
                if value:
                    if value not in choices:
                        raise ValueError(Text("Choose a supported plant trait."))
                    row[trait] = value
            if fruit := _text(record.get("fruit"), 80):
                row["fruit"] = fruit
        rows.append(row)
    names = {row["id"]: row["name"] for row in rows}
    for row in rows:
        for link in row["links"]:
            if link["target"] not in ids and link["target"] not in builtins:
                raise ValueError(Text("{name} refers to a species that is missing.", name=names[row["id"]]))
    return rows


def habitat_row(record):
    """Adapt a world record to the same envelope reader used by built-ins."""
    return {**record, **record["envelope"], "group": "author_species"}


def requirement_groups(rows):
    groups = {row["id"]: {} for row in rows}
    for row in rows:
        source = row["id"]
        if row["kind"] == "parasite":
            groups[source]["host"] = set()
        if row.get("spread") == "animal":
            groups[source]["spread_by"] = set()
    for row in rows:
        for link in row["links"]:
            kind = link["relation"]
            source, target = row["id"], link["target"]
            if kind in ("eaten_by", "hosts"):
                source, target = target, source
                kind = "eats" if kind == "eaten_by" else "host"
            if source in groups:
                group = target if kind == "depends_on" else kind
                groups[source].setdefault(group, set()).add(target)
    return {key: tuple(tuple(sorted(targets)) for targets in rules.values())
            for key, rules in groups.items()}


def relationship_notes(rows, names):
    """Display the sign of a relation from both ends without storing it twice."""
    inverse = {"eats": "eaten_by", "eaten_by": "eats", "host": "hosts", "hosts": "host",
               "pollinated_by": "pollinates", "spread_by": "spreads", "depends_on": "supports"}
    labels = {"eats": "Eats {name}", "eaten_by": "Eaten by {name}", "host": "Needs {name} as a host",
              "hosts": "Hosts {name}", "pollinated_by": "Pollinated by {name}", "pollinates": "Pollinates {name}",
              "spread_by": "Spread by {name}", "spreads": "Spreads {name}",
              "depends_on": "Depends on {name}", "supports": "Supports {name}"}
    notes = {}
    for row in rows:
        source = row["id"]
        for link in row["links"]:
            target, relation = link["target"], link["relation"]
            notes.setdefault(source, {}).setdefault((relation, target), None)
            notes.setdefault(target, {}).setdefault((inverse[relation], source), None)
    return {key: [Text(labels[relation], name=names[target]) for relation, target in items]
            for key, items in notes.items()}


class Ranges:
    """Resolve only the selected species and its relevant partners on bounded chunks."""

    def __init__(self, habitat, rows, ecosystem_mode, builtins, lives):
        self.habitat = habitat
        self.rows = {row["id"]: habitat_row(row) for row in rows}
        self.groups = requirement_groups(rows)
        self.mode = ecosystem_mode
        self.builtins = builtins
        self.lives = lives
        self._native_realms = {}

    def _closure(self, key):
        seen = {key}
        work = [key]
        while work:
            current = work.pop()
            for group in self.groups.get(current, ()):
                for target in group:
                    if target not in seen:
                        work.append(target)
                        seen.add(target)
        return sorted(seen)

    @staticmethod
    def _supported(groups, present, shape):
        supported = np.ones(shape, dtype=bool)
        for group in groups:
            available = np.zeros(shape, dtype=bool)
            for target in group:
                available |= present[target]
            supported &= available
        return supported

    def _resolved(self, sample, key, relevant):
        value = sample.suitability(self.rows[key])
        present = {}
        for partner in relevant:
            if partner in self.rows:
                potential = sample.suitability(self.rows[partner])
            else:
                row = self.builtins[partner]
                if partner not in self._native_realms:
                    self._native_realms[partner] = self.habitat.native_realms(row)
                    self.habitat._memo.pop(partner, None)
                potential = sample.suitability(row)
                realms = self._native_realms[partner]
                if realms is not None and sample.bio_realm is not None:
                    potential = np.where(np.isin(sample.bio_realm, realms), potential, 0.0)
            present[partner] = potential >= self.lives
            sample._memo.clear()
        groups = self.groups[key]
        if self.mode == "balanced":
            # Evaluate overlap once. Ideal habitat can reach the start of
            # the thriving band even where a required partner is scarce.
            return np.where(self._supported(groups, present, value.shape), value, 0.5 * value)
        active = [partner for partner in relevant if self.groups.get(partner)]
        # Each cell loses at least one species per changing round. No cell
        # can change more than the number of dependent species in this set.
        for _ in range(len(active) + 1):
            changed = False
            for partner in active:
                mask = present[partner]
                kept = mask & self._supported(self.groups[partner], present, value.shape)
                changed |= bool(np.any(kept != mask))
                present[partner] = kept
            if not changed:
                return np.where(self._supported(groups, present, value.shape), value, 0)
        raise RuntimeError("Author species occupancy did not settle")

    def field(self, key):
        row = self.rows[key]
        if self.mode == "flexible" or not self.groups[key]:
            value = self.habitat.suitability(row)
            self.habitat._memo.pop(key, None)
            return value
        relevant = (self._closure(key) if self.mode == "realistic"
                    else sorted({target for group in self.groups[key] for target in group}))
        height, width = self.habitat.shape
        output = np.empty(height * width, dtype=np.float32)
        for start in range(0, len(output), 65536):
            indices = np.arange(start, min(start + 65536, len(output)))
            sample = self.habitat.at_cells(*np.divmod(indices, width))
            output[indices] = self._resolved(sample, key, relevant)
        return output.reshape(height, width)


def configuration(world_dir):
    """Read the rules from the saved world, without installing global state."""
    if not world_dir:
        return (), DEFAULT_MODE
    from .manifest import read_json

    saved = read_json(Path(world_dir) / "world_config.json", {}) or {}
    if not isinstance(saved, Mapping):
        raise ValueError(Text("The world’s saved settings could not be read."))
    return normalise(saved.get("custom_species", ())), mode(saved.get("ecosystem_mode", DEFAULT_MODE))
