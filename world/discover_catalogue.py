"""Discover: a curated shelf of worlds that are built on this machine.

A world is deterministic: the same recipe and seed build the same world on
every machine with the same generator. So the catalogue ships recipes and a
few small pictures, never worlds. ``web/assets/discover/catalogue.json``
holds each entry: its recipe (world/world_recipe.py), the name the build gave
it, a pitch, tags, a curator's rarity, the build's measured traits, its
estimated time and disk, and the paths of its pictures beside the file.
``tools/build_discover_catalogue.py`` rebuilds every entry from its recipe
and rewrites the derived parts; it runs at each release, since a new
generator epoch can change what a recipe builds.

The rarity is the curator's, on the collection's scale (common to mythic,
world/world_collection.py ``EDITIONS``): how unusual the world is. It is not
an edition draw. A world built from Discover is a chosen seed and gets an
ordinary card, as every chosen seed does.

The catalogue is bundled and offline. :func:`load` is the one place it is
read: a future online feed would be verified (signed) and merged there, and
everything downstream already reads entries by id.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

CATALOGUE_KIND = "cartovox-discover-catalogue"
CATALOGUE_SCHEMA_VERSION = 1
#: Where the catalogue sits under web/ (and so inside web.pack).
CATALOGUE_PATH = "assets/discover/catalogue.json"
RARITIES = ("common", "uncommon", "rare", "legendary", "mythic")
PREVIEW_KINDS = ("globe", "map", "plate", "card")
#: The bundled previews share a single size budget.
#: Raised to 12 MiB in 1.1.2 when the shelves reached 10.4 MB, leaving room for
#: further entries without a new decision each time.
MAX_CATALOGUE_BYTES = 12 * 1024 * 1024
ENTRY_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,47}")
MAX_TAGS = 4
#: Every tag a world may carry; web/discover.js ``tagLabel`` names each one.
#: hot, cold, dry and wet are the world's climate; daynight is an extreme
#: day and night (a slow or locked spin, or a long polar day and night).
TAGS = ("continents", "islands", "ice", "desert", "ocean", "sky", "shape", "seasons",
        "tides", "mountains", "rivers", "tropics", "volcanic", "coasts", "forests",
        "lakes", "magic", "hot", "cold", "dry", "wet", "daynight")
MANIFEST_KEY = "discover_entry"
ROMAN = ("II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")


def load(assets: Any = None) -> Dict[str, Any]:
    """The bundled catalogue, from web/ or the sealed web.pack."""
    if assets is None:
        from .web_assets import WebAssets
        assets = WebAssets.default()
    found = assets.read(CATALOGUE_PATH)
    if not found:
        raise FileNotFoundError("The Discover catalogue is missing from this installation")
    catalogue = json.loads(found[0].decode("utf-8"))
    problems = validate(catalogue)
    if problems:
        raise ValueError(problems[0])
    return catalogue


def entry(catalogue: Mapping[str, Any], entry_id: Any) -> Dict[str, Any]:
    for row in [*catalogue.get("worlds", []), *catalogue.get("entries", [])]:
        if row.get("id") == entry_id:
            return dict(row)
    raise KeyError("No world in Discover has that id")


def validate(catalogue: Any) -> List[str]:
    """What is wrong with a catalogue document; empty when it is sound."""
    if not isinstance(catalogue, Mapping):
        return ["The Discover catalogue must be a JSON object"]
    problems: List[str] = []
    if catalogue.get("kind") != CATALOGUE_KIND:
        problems.append("The Discover catalogue has the wrong kind")
    if catalogue.get("schema_version") != CATALOGUE_SCHEMA_VERSION:
        problems.append("The Discover catalogue has an unknown schema version")
    if not isinstance(catalogue.get("generator_epoch"), int):
        problems.append("The Discover catalogue names no generator epoch")
    worlds = catalogue.get("worlds")
    if not isinstance(worlds, list) or not worlds:
        return problems + ["The Discover catalogue lists no worlds"]
    seen = set()
    for row in worlds:
        label = str(row.get("id") if isinstance(row, Mapping) else row)
        if not isinstance(row, Mapping) or not ENTRY_ID.fullmatch(str(row.get("id") or "")):
            problems.append(f"Discover entry {label!r} has no valid id")
            continue
        if row["id"] in seen:
            problems.append(f"Discover entry {label!r} is listed twice")
        seen.add(row["id"])
        for field in ("name", "pitch", "special"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                problems.append(f"Discover entry {label!r} has no {field}")
        tags = row.get("tags")
        if (not isinstance(tags, list) or not 2 <= len(tags) <= MAX_TAGS
                or not all(isinstance(tag, str) and tag for tag in tags)):
            problems.append(f"Discover entry {label!r} needs 2 to {MAX_TAGS} tags")
        elif len(set(tags)) != len(tags) or any(tag not in TAGS for tag in tags):
            problems.append(f"Discover entry {label!r} has a repeated or unknown tag")
        if row.get("rarity") not in RARITIES:
            problems.append(f"Discover entry {label!r} has no rarity")
        recipe = row.get("recipe")
        if not isinstance(recipe, Mapping) or not isinstance(recipe.get("seed"), int):
            problems.append(f"Discover entry {label!r} has no recipe with a seed")
        if "setup" in row:
            try:
                clean_setup(row["setup"])
            except ValueError as exc:
                problems.append(f"Discover entry {label!r}: {exc}")
        previews = row.get("previews")
        if not isinstance(previews, Mapping) or any(
                not isinstance(previews.get(kind), str) or not previews[kind].endswith(".webp")
                or ".." in previews[kind] for kind in PREVIEW_KINDS):
            problems.append(f"Discover entry {label!r} lacks its pictures")
        estimate = row.get("estimate")
        if not isinstance(estimate, Mapping) or not all(
                isinstance(estimate.get(key), list) and len(estimate[key]) == 2
                for key in ("seconds", "bytes")):
            problems.append(f"Discover entry {label!r} has no build estimate")
    from .discover_shelves import SHAPES, check_recipe
    for row in catalogue.get("entries", []):
        try:
            if not isinstance(row, Mapping) or not ENTRY_ID.fullmatch(row["id"]) or row["id"] in seen:
                raise ValueError("Invalid or repeated shelf entry id")
            seen.add(row["id"])
            # A built-in style says what it is in its pitch, and shows the
            # swatch of its map look (web/assets/map-looks), as the Style
            # packs window does; every other entry has a picture of its own.
            style = row["kind"] == "style" and "preset" in row["recipe"]
            texts = ("name", "pitch") if style else ("name", "pitch", "special")
            if not all(isinstance(row.get(k), str) and row[k].strip() for k in texts):
                raise ValueError(f"{row['id']} lacks its name, pitch or what makes it special")
            folder = f"assets/discover/{row['id']}"
            covers = {f"{folder}/map.webp"}
            if row["kind"] in SHAPES:
                covers.add(f"{folder}/plate.webp")
            if row["kind"] == "flat" and row["recipe"].get("kind") in ("ringworld", "torus"):
                covers.add(f"{folder}/globe.webp")
            if "style_file" in row and (row["kind"] != "style" or "manifest" not in row["recipe"]
                                        or row["style_file"] != f"assets/discover/{row['id']}/{row['id']}.cvxstyle"):
                raise ValueError(f"{row['id']} has an invalid style file")
            if row["picture"] not in covers and not (
                    style and re.fullmatch(r"assets/map-looks/[a-z0-9_-]+\.webp", row["picture"])):
                raise ValueError(f"{row['id']} has no picture of its own")
            if row["kind"] in SHAPES and row.get("previews") != {
                    kind: f"{row['id']}/{kind}.webp" for kind in ("map", "plate", "globe", "card")}:
                raise ValueError(f"{row['id']} lacks its map, plate, globe and card")
            check_recipe(row["kind"], row["recipe"])
        except (ValueError, TypeError, KeyError) as exc:
            problems.append(f"Invalid Discover entry: {exc}")
    return problems


def library_names(worlds_root: str) -> set:
    """Every world name in the Library, to keep a Discover build's apart."""
    from .manifest import load_manifest
    names = set()
    try:
        entries = os.listdir(worlds_root)
    except OSError:
        return names
    for name in entries:
        manifest = load_manifest(os.path.join(worlds_root, name)) or {}
        if manifest.get("name"):
            names.add(str(manifest["name"]))
    return names


def unique_name(name: str, taken: Iterable[str]) -> str:
    """The name itself, or the first of "Name II", "Name III" … that is free.

    A numeral rather than the Library's "(copy)": a Discover world is not a
    copy of another, and the name is also the planet's in its own lore.
    """
    taken = set(taken)
    if name not in taken:
        return name
    for numeral in ROMAN:
        candidate = f"{name} {numeral}"
        if candidate not in taken:
            return candidate
    number = len(ROMAN) + 2
    while f"{name} {number}" in taken:
        number += 1
    return f"{name} {number}"


def clean_setup(value: Any) -> dict:
    """Optional starting moons and a kept geological era for a seeded globe."""
    from .ui_text import Text
    if not isinstance(value, Mapping) or set(value) - {"moons", "era_myr"}:
        raise ValueError(Text("Unknown starting conditions for this Discover world."))
    result = {}
    if "moons" in value:
        from .sky_observatory import clean
        result["moons"] = clean({"moons": value["moons"]})["moons"]
    if "era_myr" in value:
        age = value["era_myr"]
        if type(age) is not int or age not in (100, 200, 400):
            raise ValueError(Text("Choose a Discover era of 100, 200 or 400 million years."))
        result["era_myr"] = age
    return result


def generation_body(row: Mapping[str, Any], *, name: Optional[str] = None) -> Dict[str, Any]:
    """``POST /api/generate``'s request for one entry's recipe.

    The recipe is read through the same normaliser an imported recipe file
    is (world/world_recipe.py), and its parts go to the build as Create's
    Build button sends them. ``name`` is given only to keep the world apart
    from one of the same name already in the Library: without it the
    simulation names the world, as it named the catalogue's own build.
    """
    from .world_recipe import normalise_recipe
    result = normalise_recipe(row.get("recipe"))
    recipe = result["recipe"]
    if recipe is None:
        raise ValueError((result["problems"] or ["This recipe could not be read"])[0])
    body = {
        "seed": recipe["seed"],
        "preset": recipe["preset"],
        "tier": recipe["tier"],
        "atlas": recipe["atlas"],
        "atlas_options": dict(recipe["atlas_options"]),
        "memory_profile": recipe["memory_profile"],
        "brief": recipe["brief"],
        "overrides": dict(recipe["overrides"]),
        "planet_profile": recipe["planet_profile"],
        "tectonic_intent": recipe["tectonic_intent"],
        "nation_brief": recipe["nation_brief"],
    }
    if row.get("setup"):
        body["discover_setup"] = clean_setup(row["setup"])
    if name:
        body["name"] = name
    return body


#: Generator epochs that change no recipe's world, so its pictures stay true:
#: they touch only maps an author imports or draws (build_stamp.GENERATOR_CHANGES).
#: Add an epoch here instead of drawing the catalogue again when that is so.
#: Epoch 256 changes only region maps; the region shelf was drawn again with it.
#: Epoch 257 sizes described regions by their planet; no recipe describes one.
PICTURES_UNCHANGED_BY = frozenset({254, 255, 256, 257})


def pictures_current(made: Any, epoch: int) -> bool:
    """Whether pictures made at generator epoch ``made`` show what ``epoch`` builds."""
    return isinstance(made, int) and made <= epoch and PICTURES_UNCHANGED_BY.issuperset(range(made + 1, epoch + 1))


def public(catalogue: Mapping[str, Any], *, current_epoch: Optional[int] = None) -> Dict[str, Any]:
    """The catalogue as the Discover page reads it: everything but the
    recipes' bulk, and whether it was made with this generator."""
    from .build_stamp import GENERATOR_EPOCH
    epoch = GENERATOR_EPOCH if current_epoch is None else current_epoch
    worlds = []
    for row in catalogue.get("worlds") or []:
        recipe = row.get("recipe") or {}
        worlds.append({key: value for key, value in row.items() if key not in ("recipe", "setup")}
                      | {"seed": recipe.get("seed"), "tier": recipe.get("tier"),
                         "planet_profile": recipe.get("planet_profile"),
                         "preset": recipe.get("preset")})
    from .discover_shelves import with_build_time
    return {"generator_epoch": catalogue.get("generator_epoch"),
            "current": pictures_current(catalogue.get("generator_epoch"), epoch),
            "worlds": worlds, "entries": [with_build_time(row) for row in catalogue.get("entries", [])]}
