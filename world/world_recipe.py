"""A world recipe: everything a world was built from, in one shareable file.

A saved world already keeps its full resolved configuration, its World
Brief, the overrides its author changed, its realm roster, its tectonic
intent and the map it was imported or drawn from. What it did not have was
one document an author could hand to someone else and say "build this".

It carries the inputs to generation: seed, preset, changed settings, the World
Brief, realm roster, authored plates and output options. A recipe saved from the
Create sheet also carries the Candidates step's variation choices; a saved
world never recorded them, so its recipe has none. A current-world
export embeds the saved simulation and canon so rivers, settlements and lore
can be recreated exactly; an input recipe keeps the original foundation map.
Anything that cannot travel — a deep-time history, a foundation
larger than the embed limit — is named in `notes` rather than silently
dropped, so the person opening the recipe knows what they will and will not
get back.

Two rules keep it honest on the way back in:

* the import side re-validates every part with the same normalisers the
  studio uses for live input, so a hand-edited or hostile file can lose a
  field, never take the session with it;
* an embedded map returns as an *unconfirmed* upload, so the coastline check
  runs again on the machine that will simulate it.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import io
import json
import os
import time
from typing import Any, Dict, List, Mapping, Optional

from .low_memory import saved as saved_memory_profile
from .manifest import atomic_write_json, load_manifest, load_world_brief, read_json

RECIPE_KIND = "cartovox-world-recipe"
RECIPE_SCHEMA_VERSION = 1
RECIPE_FILE = "world_recipe.json"

#: The largest foundation map a recipe will carry inline. A drawn world is a
#: few hundred kilobytes; a scanned atlas can be tens of megabytes, and past
#: this it belongs in a project backup, not a text file.
MAX_EMBEDDED_TERRAIN_BYTES = 256 * 1024 * 1024

TERRAIN_MIME = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".webp": "image/webp",
    ".bmp": "image/bmp", ".gif": "image/gif",
    ".npy": "application/octet-stream", ".npz": "application/octet-stream",
    ".csv": "text/csv", ".tsv": "text/tab-separated-values",
    ".txt": "text/plain", ".asc": "text/plain",
}

TERRAIN_KINDS = (
    "heightfield", "land-water", "colour-map", "elevation-metres",
    "transparent-mask", "hypsometric-map", "contour-map",
)

ATLAS_QUALITIES = ('draft', 'publication')
ATLAS_LABEL_OUTPUTS = ('named', 'unlabelled', 'both')
ATLAS_LABEL_PROFILES = ('quiet', 'balanced', 'reference')
LAKE_PROFILES = ('scientific', 'balanced', 'major')

MAX_WORLD_NAME = 120
MAX_NOTE = 400


# ---------------------------------------------------------------------------
# Building a recipe from a saved world
# ---------------------------------------------------------------------------

def _generation_revision(manifest: Mapping[str, Any]) -> Dict[str, Any]:
    """The revision that made the world, or the first one with metadata."""
    revisions = [row for row in manifest.get("revisions") or []
                 if isinstance(row, Mapping)]
    for row in revisions:
        if row.get("kind") == "generation":
            return dict(row)
    return dict(revisions[0]) if revisions else {}


def _find_file(world_dir: str, stem: str) -> Optional[str]:
    try:
        names = sorted(os.listdir(world_dir))
    except OSError:
        return None
    for name in names:
        base, extension = os.path.splitext(name)
        if base == stem and extension.lower() in TERRAIN_MIME:
            return os.path.join(world_dir, name)
    return None


def _data_url(path: str) -> Optional[str]:
    extension = os.path.splitext(path)[1].lower()
    mime = TERRAIN_MIME.get(extension)
    if not mime:
        return None
    with open(path, "rb") as handle:
        payload = handle.read()
    return f"data:{mime};base64,{base64.b64encode(payload).decode('ascii')}"


def _drawn_paint(prepared: Optional[str], drawn: Mapping[str, Any],
                 completion: Mapping[str, Any]) -> Dict[str, Any]:
    """The cover and biomes painted on the canvas, as the canvas sends them.

    They live in the class raster beside the prepared foundation
    (world/map_intent.py), placed on the world's sheet; a drawing that was
    placed gets back only the part that was the drawing.
    """
    if not prepared or not (drawn.get("cover") or drawn.get("biomes")):
        return {}
    import numpy as np
    from PIL import Image

    from .drawn_rivers import COVER_CLASSES
    from .map_intent import NO_READING, load_sidecar, sidecar_path
    kept = load_sidecar(sidecar_path(prepared))
    if kept is None:
        return {}

    def picture(raster: Any) -> Dict[str, Any]:
        if completion.get("enabled") and completion.get("placed_bounds_pixels"):
            top, left, bottom, right = completion["placed_bounds_pixels"]
            raster = raster[top:bottom, left:right]
        buffer = io.BytesIO()
        Image.fromarray(raster).save(buffer, "PNG", optimize=True)
        return {"data_url": "data:image/png;base64,"
                            + base64.b64encode(buffer.getvalue()).decode("ascii")}

    out: Dict[str, Any] = {}
    if drawn.get("cover"):
        lookup = np.full(256, 255, dtype=np.uint8)
        for index, class_id in enumerate(COVER_CLASSES):
            if class_id in kept["class_ids"]:
                lookup[kept["class_ids"].index(class_id)] = index
        lookup[NO_READING] = 255
        out["cover"] = {**picture(lookup[kept["class_index"]]), "classes": list(COVER_CLASSES)}
    if drawn.get("biomes") and kept.get("biome_author") is not None:
        out["biome_paint"] = picture(kept["biome_author"])
    return out


def _terrain_from_world(world_dir: str, revision: Mapping[str, Any],
                        notes: List[str], *, embed: bool) -> Optional[Dict[str, Any]]:
    """The foundation map as the upload the studio would need to rebuild it."""
    report = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), None)
    if not isinstance(report, Mapping):
        report = revision.get("metadata", {}).get("terrain_import") \
            if isinstance(revision.get("metadata"), Mapping) else None
    if not isinstance(report, Mapping):
        return None
    completion = report.get("world_completion") or {}
    complete_world = bool(completion.get("enabled"))
    interpretation: Dict[str, Any] = {
        "kind": str(report.get("using_kind") or ""),
        "crop_frame": (report.get("source_frame") or {}).get("applied", True),
        "sea_level": float(report.get("sea_level", 0.5) or 0.5),
        "ocean_sensitivity": float(
            (report.get("interpretation") or {}).get("ocean_sensitivity")
            or 0.22),
        "operations": [dict(step) for step in report.get("operations") or []
                       if isinstance(step, Mapping)],
        "complete_world": complete_world,
        "coverage_fraction": float(
            completion.get("requested_longitude_fraction") or 0.68),
        "centre_latitude": float(completion.get("centre_latitude") or 0.0),
        "completion_fill": str(completion.get("fill") or "generated"),
        "ocean_margin": float(
            (completion.get("ocean_trim") or {}).get("ocean_margin", 1.0)),
        # Whose rivers the world was built with; see import_workshop.RIVER_MODES.
        "import_rivers": str((report.get("map_rivers") or {}).get("mode")
                             or "author"),
        "confirmed": False,
    }
    placement = report.get("shape_placement")
    outcome = report.get("outcome")
    if isinstance(outcome, Mapping) and outcome.get("choice"):
        # What the author wanted from the map (world/import_outcomes.py);
        # absent for a rebuild, which is what a recipe without it means.
        interpretation["outcome"] = str(outcome["choice"])
    # The names the author accepted off the picture travel with the picture
    # they were read from, as the review left them (world/map_text.py).
    read_names = report.get("map_labels")
    if isinstance(read_names, Mapping) and read_names.get("accepted"):
        from .map_text import normalise_accepted
        accepted = normalise_accepted(read_names["accepted"])
        if accepted:
            interpretation["map_labels"] = accepted
    interview = report.get("interview")
    if isinstance(interview, Mapping) and isinstance(interview.get("answers"), Mapping):
        interpretation["answers"] = {
            str(k): str(v) for k, v in interview["answers"].items()
            if isinstance(k, str) and isinstance(v, str)}
    original = _find_file(world_dir, "source_map_original")
    if original and isinstance(placement, Mapping):
        interpretation["shape"] = placement.get("shape")
    prepared = _find_file(world_dir, "source_heightfield")
    source = original or prepared
    if source is None:
        notes.append("The foundation map this world was built on is not in "
                     "the world folder, so the recipe carries its "
                     "interpretation but not the map itself.")
        return {"name": str(report.get("source_filename") or ""),
                "data_url": "", "interpretation": interpretation,
                "available": False}
    if source is prepared and original is None:
        from .tectonic_guide import sidecar_path as plate_sidecar
        if ("tectonic" in ((report.get("guides") or {}).get("layers") or {})
                or os.path.isfile(plate_sidecar(prepared))):
            reason = ("This guided world's original main map is missing. A recipe cannot "
                      "fit the original tectonic PNG to its already-placed foundation without "
                      "changing the plate geometry. Restore the original map or share a project backup.")
            if embed:
                raise ValueError(reason)
            notes.append(reason)
            return {"name": os.path.basename(prepared), "data_url": "",
                    "interpretation": interpretation, "available": False}
        # The prepared foundation is the exact mask or surface generation
        # used, already placed on the world canvas. Reading it back is a
        # plain mask or heightfield read, without a second placement.
        interpretation["complete_world"] = False
        interpretation["crop_frame"] = False
        if interpretation["kind"] in ("colour-map", "hypsometric-map",
                                      "contour-map", "transparent-mask"):
            interpretation["kind"] = "land-water"
        interpretation["operations"] = []
        notes.append("Only the prepared foundation survived, so it is "
                     "carried as-is rather than as the original picture.")
        if interpretation.pop("map_labels", None):
            # They were placed on the original picture, which is gone.
            notes.append("The names read off the original picture are not "
                         "carried, because the picture they were read from is gone.")
    terrain: Dict[str, Any] = {
        "name": os.path.basename(source),
        "source_name": str(report.get("source_filename") or ""),
        "interpretation": interpretation,
        "available": True,
    }
    drawn = report.get("drawn_canvas")
    if isinstance(drawn, Mapping):
        geometry = drawn.get("source_geometry") if original else None
        if not isinstance(geometry, Mapping):
            geometry = drawn
        terrain["drawn"] = {
            "width": drawn.get("canvas_width"),
            "height": drawn.get("canvas_height"),
            "strokes": drawn.get("strokes"),
            "tools": list(drawn.get("tools_used") or []),
            "starter_seed": drawn.get("starter_seed"),
            "land_share": drawn.get("land_share"),
            # Whose rivers the drawing asked for; rebuilding it without this
            # would carve valleys the author had chosen not to have.
            "rivers_mode": ("generated"
                            if str(drawn.get("rivers_mode")) == "generated"
                            else "author"),
            **{key: list(geometry.get(key) or []) for key in
               ("rivers", "labels", "realms", "cities", "roads", "sea_lanes")},
            **({"river_sources": list(geometry.get("river_sources", drawn.get("river_sources")) or [])}
               if geometry.get("river_sources") or drawn.get("river_sources") else {}),
            # Its Exact shape coasts, which the new world's first build makes
            # its crisp islands again (world/recipe_coasts.py).
            **({"exact_coasts": list(geometry.get("exact_coasts", drawn.get("exact_coasts")) or [])}
               if geometry.get("exact_coasts") or drawn.get("exact_coasts") else {}),
            **_drawn_paint(prepared, drawn, completion if original else {}),
            # Where the geometry came from: the author's drawing, or the
            # GeoJSON or Azgaar map it was imported from, so a replicated
            # world's roads still say where they came from.
            **({"source": str(drawn["source"])}
               if drawn.get("source") in ("geojson", "azgaar", "merak") else {}),
        }
    traced = report.get("traced_outline")
    if isinstance(traced, Mapping):
        terrain["traced"] = {
            "source": traced.get("source"),
            "land_outlines": traced.get("land_outlines"),
            "water_outlines": traced.get("water_outlines"),
            "width": traced.get("mask_width"),
            "height": traced.get("mask_height"),
        }
    size = os.path.getsize(source)
    terrain["size_bytes"] = int(size)
    guides = _guides_from_world(world_dir, report, notes, embed=embed,
                                room=MAX_EMBEDDED_TERRAIN_BYTES - size)
    from .tectonic_guide import sidecar_path as plate_sidecar
    required_tectonic = ("tectonic" in ((report.get("guides") or {}).get("layers") or {})
                         or bool(prepared and os.path.isfile(plate_sidecar(prepared))))
    if required_tectonic and "tectonic" not in (guides or {}):
        reason = "This recipe cannot carry its confirmed tectonic guide; restore the original guide or share a project backup."
        if embed:
            raise ValueError(reason)
        notes.append(reason)
        terrain["available"] = False
    if guides:
        terrain["guides"] = guides
    mosaic = _mosaic_from_world(world_dir, report, embed=embed,
                                room=MAX_EMBEDDED_TERRAIN_BYTES - size - sum(
                                    int(entry.get("size_bytes") or 0)
                                    for entry in (guides or {}).values()
                                    if isinstance(entry, Mapping)))
    if mosaic:
        terrain["mosaic"] = mosaic
    if not embed:
        terrain["data_url"] = ""
        terrain["file"] = os.path.basename(source)
        return terrain
    if size > MAX_EMBEDDED_TERRAIN_BYTES:
        notes.append(
            f"The foundation map is {size / 1024 / 1024:.1f} MB, above the "
            f"{MAX_EMBEDDED_TERRAIN_BYTES // 1024 // 1024} MB a recipe "
            "embeds. Share a project backup alongside it to rebuild the "
            "same coastline.")
        terrain["data_url"] = ""
        terrain["available"] = False
        return terrain
    terrain["data_url"] = _data_url(source) or ""
    if not terrain["data_url"]:
        terrain["available"] = False
    return terrain


def _mosaic_from_world(world_dir: str, report: Mapping[str, Any], *,
                       embed: bool, room: int) -> Optional[Dict[str, Any]]:
    """A combined foundation's arrangement (world/import_mosaic.py), with the
    files kept beside it embedded while they fit ``room``."""
    record = report.get("mosaic")
    if not isinstance(record, Mapping) or not isinstance(record.get("sections"), list):
        return None
    sections = []
    for part in record["sections"]:
        if not isinstance(part, Mapping):
            continue
        entry: Dict[str, Any] = {key: part[key] for key in
                                 ("name", "width", "height", "transform", "bounds", "share")
                                 if key in part}
        filename = os.path.basename(str(part.get("file") or ""))
        path = os.path.join(world_dir, filename) if filename.startswith("source_section_") else ""
        if path and os.path.isfile(path):
            size = os.path.getsize(path)
            if not embed:
                entry["file"] = filename
            elif size <= room:
                entry["data_url"] = _data_url(path) or ""
                room -= size
        sections.append(entry)
    return {"sections": sections,
            "options": {"gaps": record.get("gaps", "unknown"),
                        "blend": record.get("blend", "feather"),
                        "trim_margins": record.get("trim_margins", True) is not False},
            **({"extent": dict(record["extent"])} if isinstance(record.get("extent"), Mapping) else {}),
            **({"known_share": record["known_share"]} if "known_share" in record else {})}


def _guides_from_world(world_dir: str, report: Mapping[str, Any], notes: List[str], *,
                       embed: bool, room: int) -> Optional[Dict[str, Any]]:
    """The guide layers (world/import_guides.py) the foundation was built
    with, as the upload carries them, within ``room`` bytes of embedding."""
    from .import_guides import GUIDE_KINDS, GUIDE_LABELS, label_in_sentence
    guides: Dict[str, Any] = {}
    recorded = report.get("guides") if isinstance(report.get("guides"), Mapping) else {}
    layers = recorded.get("layers") if isinstance(recorded.get("layers"), Mapping) else {}
    for kind in GUIDE_KINDS:
        if kind == "tectonic" and kind not in layers:
            # Unlike older guide formats this opt-in layer always has a
            # reviewed record. An orphan original must not add constraints
            # that the world's latest foundation was built without.
            continue
        path = _find_file(world_dir, f"source_guide_{kind}")
        if path is None:
            if kind in layers:
                notes.append(f"The {label_in_sentence(GUIDE_LABELS[kind])} guide this world was built "
                             "with is no longer in its folder, so the recipe leaves it out.")
            continue
        size = os.path.getsize(path)
        name = str((layers.get(kind) or {}).get("filename") or os.path.basename(path))
        entry: Dict[str, Any] = {"name": name, "size_bytes": int(size)}
        if kind == "tectonic":
            entry["format"] = str((layers.get(kind) or {}).get("format") or "boundary-lines")
            painted = (layers.get(kind) or {}).get("painted")
            if entry["format"] == "painted-lines" and isinstance(painted, Mapping):
                # As it was read, so a rebuild never detects or places it anew.
                from .tectonic_painted import options
                entry.update(options(painted))
        if not embed:
            entry["data_url"] = ""
            entry["file"] = os.path.basename(path)
        elif size > room:
            notes.append(f"The {label_in_sentence(GUIDE_LABELS[kind])} guide is too large to embed "
                         "beside the foundation map; share a project backup to carry it.")
            continue
        else:
            if kind == "tectonic":
                expected = str((layers.get(kind) or {}).get("source_sha256") or "")
                if expected:
                    import hashlib
                    with open(path, "rb") as stream:
                        actual = hashlib.sha256(stream.read()).hexdigest()
                    if actual != expected:
                        raise ValueError("The original tectonic guide changed after review; review it again or share a project backup of the confirmed inputs.")
            entry["data_url"] = _data_url(path) or ""
            room -= size
        guides[kind] = entry
    if not guides:
        return None
    guides["follow_biomes"] = bool(recorded.get("follow_biomes", True))
    return guides


def build_recipe(world_dir: str, *, embed_terrain: bool = True, current_terrain: bool = False, preserve_world: bool = True) -> Dict[str, Any]:
    """Everything needed to build this world again, as one document."""
    manifest = load_manifest(world_dir)
    if not manifest:
        raise FileNotFoundError("This world has no manifest to read a recipe from")
    revision = _generation_revision(manifest)
    metadata = revision.get("metadata") if isinstance(revision.get("metadata"), Mapping) else {}
    saved_config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    notes: List[str] = []

    seed = manifest.get("seed")
    if seed is None and isinstance(saved_config, Mapping):
        seed = saved_config.get("seed")
    overrides = dict(manifest.get("setup_advanced", metadata.get("overrides")) or {})
    for key in ("custom_biomes", "custom_species", "ecosystem_mode"):
        if key in saved_config:
            overrides[key] = saved_config[key]
    brief = load_world_brief(world_dir)
    # Initial placement records become durable sculpt edits on creation.
    # Export their current shapes/text, including removals, rather than
    # resurrecting the original source-brief copy in a newly built world.
    if (brief and brief.get("region_briefs")
            and os.path.exists(os.path.join(world_dir, "overrides.json"))):
        from .override import get_world_overrides
        from .thesis_places import normalise_places
        initial_ids = {row.get("id") for row in brief["region_briefs"]
                       if isinstance(row, Mapping)}
        current = get_world_overrides(world_dir).get("region_briefs") or []
        brief = dict(brief, region_briefs=normalise_places(
            [row for row in current if row.get("id") in initial_ids]))
    nation_brief = read_json(os.path.join(world_dir, "nation_brief.json"), None)
    if not (isinstance(nation_brief, Mapping) and nation_brief.get("realms")):
        nation_brief = None
    tectonic_intent = read_json(os.path.join(world_dir, "tectonic_intent.json"), None)
    if isinstance(tectonic_intent, Mapping):
        from .tectonic_intent import is_empty
        if is_empty(tectonic_intent):
            tectonic_intent = None
    else:
        tectonic_intent = None
    terrain = None if current_terrain else _terrain_from_world(world_dir, revision, notes, embed=embed_terrain)
    if current_terrain:
        interpretation = {"kind": "elevation-metres", "sea_level": 0.0,
                          "operations": [], "crop_frame": False, "complete_world": False,
                          "outcome": "as_supplied", "import_rivers": "none", "preserve_world": preserve_world}
        if embed_terrain:
            from .terrain_snapshot import capture
            payload = capture(world_dir, preserve_world=preserve_world)
            if len(payload) > MAX_EMBEDDED_TERRAIN_BYTES:
                raise ValueError("This terrain exceeds the recipe limit; export the Rebuild map separately.")
            terrain = {"name": "rebuild-map.npz", "size": len(payload),
                       "data_url": "data:application/octet-stream;base64," + base64.b64encode(payload).decode(),
                       "interpretation": interpretation}
        else:
            # Recreating a world on this machine: the recipe names the world
            # and the studio reads its ground itself when the copy is checked
            # and built. Carried through the browser, even a Sketch world's
            # ground is larger than a request may be. It is read here once
            # (and kept) so a world that cannot be copied says so now.
            from .terrain_snapshot import world_source
            try:
                payload = world_source(world_dir, preserve_world=preserve_world)
            except ValueError as exc:
                if not preserve_world:
                    raise
                # Ground without the records that keep it whole: the copy
                # simulates its rivers, settlements and lore again.
                payload = world_source(world_dir, preserve_world=False)
                interpretation["preserve_world"] = preserve_world = False
                notes.append(f"{exc} This copy keeps the terrain and simulates its rivers, "
                             "settlements and lore again.")
            terrain = {"name": "rebuild-map.npz", "size": len(payload), "data_url": "",
                       "source_world": os.path.basename(os.path.normpath(world_dir)),
                       "interpretation": interpretation}
        overrides = _normalise_overrides(saved_config, [])
        tectonic_intent = None
        if brief:
            brief = dict(brief, region_briefs=[])
        notes.append("The saved world includes exact terrain, rivers, settlements, names and lore. Recreate the saved world to preserve them; choose terrain-only import to simulate new features. Manuscripts, campaigns and scenes still need a project backup." if preserve_world else "This recipe keeps current terrain only. Rivers, settlements and generated lore are simulated again.")
    history_id = metadata.get("geologic_history_id") or None
    if history_id:
        notes.append("This world was promoted from a deep-time history. A "
                     "recipe cannot carry that history, so a rebuild from it "
                     "starts from the seed and settings alone.")
    atlas_options = metadata.get("atlas_options") \
        if isinstance(metadata.get("atlas_options"), Mapping) else {}

    recipe = {
        "kind": RECIPE_KIND,
        "schema_version": RECIPE_SCHEMA_VERSION,
        "exported_at": int(time.time()),
        "source_world": {
            "id": str(manifest.get("world_id") or os.path.basename(world_dir)),
            "name": str(manifest.get("name") or ""),
            "created_at": manifest.get("created_at"),
            "revision": revision.get("id"),
        },
        "world_name": str(manifest.get("name") or "")[:MAX_WORLD_NAME],
        "seed": int(seed) if isinstance(seed, (int, float)) else None,
        "preset": str(manifest.get("preset") or "balanced"),
        "tier": str(metadata.get("tier") or "full"),
        "memory_profile": saved_memory_profile(metadata.get('memory_profile')),
        "atlas": bool(metadata.get("atlas", True)),
        "atlas_options": {
            key: value for key, value in atlas_options.items()
            if isinstance(value, (str, bool, int, float)) or value is None
        },
        "overrides": overrides,
        # The overrides are the Advanced changes alone: the planet type is
        # composed under the brief, so it travels as itself.
        "planet_profile": _planet_profile(manifest.get("planet_profile", metadata.get("planet_profile")), []),
        "brief": dict(brief) if brief else None,
        "nation_brief": dict(nation_brief) if nation_brief else None,
        "tectonic_intent": dict(tectonic_intent) if tectonic_intent else None,
        "terrain_import": terrain,
        "geologic_history_id": history_id,
        "resolved_config": dict(saved_config) if isinstance(saved_config, Mapping) else {},
        "notes": notes,
    }
    if not current_terrain:
        # A flattened rebuild snapshot already contains the shaped coastline.
        # A seed recipe needs the exact original inputs, before compilation
        # supplied defaults or assigned random IDs to a tectonic drawing.
        from .candidate_build import read as read_shape
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        from .workshop_shape import recipe_setup
        setup = recipe_setup(world_dir, manifest, bool(summary.get("workshop_shape")))
        if setup:
            recipe["workshop_shape"] = setup
        data = read_shape(world_dir, required=bool(summary.get("candidate_shape")))
        if data:
            setup = data["setup"]
            if setup:
                recipe.update(seed=setup["seed"], preset=setup["preset"],
                              candidate=dict(seed=setup["seed"], choice_id=setup["choice_id"]))
                for key in ("brief", "planet_profile", "overrides", "tectonic_intent"):
                    recipe[key] = setup["inputs"][key]
                if "foundation" in setup:
                    recipe.update(own_map="copy", own_stamp=setup["foundation"]["stamp"])
                    if terrain:
                        # The import card includes the original report, including
                        # the file label and requested (possibly auto) river mode.
                        report = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), {}) or {}
                        terrain["name"] = terrain.get("source_name") or terrain["name"]
                        mode = (report.get("map_rivers") or {}).get("chosen")
                        if mode:
                            terrain["interpretation"]["import_rivers"] = mode
                if "fit_budget_bytes" in setup:
                    recipe.update(fit=True, fit_budget_bytes=setup["fit_budget_bytes"])
            recipe["candidate_shape"] = data["shape"]
    return recipe


def write_world_recipe(world_dir: str) -> str:
    """Write the world's own recipe beside it, referencing its files."""
    recipe = build_recipe(world_dir, embed_terrain=False)
    path = os.path.join(world_dir, RECIPE_FILE)
    atomic_write_json(path, recipe)
    return path


# ---------------------------------------------------------------------------
# Reading a recipe back in
# ---------------------------------------------------------------------------

def _planet_profile(raw: Any, notes: List[str]) -> Optional[str]:
    """The planet type a recipe names, or None for an Earth-like planet."""
    if raw in (None, "", "earthlike"):
        return None
    from .planet_classes import PROFILE_IDS
    if isinstance(raw, str) and raw in PROFILE_IDS:
        return raw
    notes.append(f"Its planet type {str(raw)[:40]!r} is not one this CartoVox "
                 "has, so the planet is Earth-like.")
    return None


def _scalar(value: Any) -> bool:
    return isinstance(value, (str, bool, int, float)) and not (
        isinstance(value, float) and value != value)


def _normalise_overrides(raw: Any, notes: List[str]) -> Dict[str, Any]:
    from .config import PlanetConfig
    known = {field.name: field for field in dataclasses.fields(PlanetConfig)}
    overrides: Dict[str, Any] = {}
    if not isinstance(raw, Mapping):
        if raw not in (None, {}):
            notes.append("The settings block was not an object and was ignored.")
        return overrides
    dropped: List[str] = []
    for name, value in raw.items():
        key = str(name)
        if key not in known or key in ("seed", "out_dir") or key.endswith("_path"):
            dropped.append(key)
            continue
        if key == "custom_biomes":
            # An author's biomes are records, not a scalar list
            # (world/custom_biomes.py), checked whole here.
            from .custom_biomes import normalise as _custom_biomes
            overrides[key] = _custom_biomes(value)
            continue
        if key in {"custom_species", "ecosystem_mode"}:
            from . import author_species
            overrides[key] = (author_species.normalise(value) if key == "custom_species"
                              else author_species.mode(value))
            continue
        if _scalar(value):
            overrides[key] = value
        elif isinstance(value, (list, tuple)) and all(_scalar(v) for v in value):
            overrides[key] = list(value)
        else:
            dropped.append(key)
    if dropped:
        shown = ", ".join(sorted(dropped)[:6])
        more = len(dropped) - min(len(dropped), 6)
        notes.append(f"{len(dropped)} setting{'s' if len(dropped) != 1 else ''} "
                     f"this CartoVox does not have ({shown}"
                     f"{f' and {more} more' if more > 0 else ''}) were left out.")
    return overrides


def source_world_reference(value: Any) -> str:
    """A saved world's folder name, as a recipe may name it, or ''.

    Only a plain name is accepted; the studio still resolves it inside its
    own library (studio_routes.request.resolve_world_directory)."""
    name = value if isinstance(value, str) else ""
    if not name or len(name) > 200 or name in (".", "..") \
            or any(mark in name for mark in ("/", "\\", "\0")):
        return ""
    return name


def _normalise_terrain(raw: Any, notes: List[str], problems: List[str],
                       max_bytes: int) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    data_url = str(raw.get("data_url") or "")
    # A saved world on this machine, named rather than carried (build_recipe's
    # recreate): the studio reads its ground when the copy is checked and built.
    source_world = "" if data_url else source_world_reference(raw.get("source_world"))
    if not data_url and not source_world:
        if raw.get("interpretation"):
            notes.append("The recipe describes a foundation map but does not "
                         "carry it. Import that map by hand, or generate "
                         "without it.")
        return None
    header, _, encoded = data_url.partition(",")
    if data_url and (not header.startswith("data:") or not header.endswith(";base64")):
        problems.append("The embedded foundation map is not a base64 data URL.")
        return None
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        problems.append("The embedded foundation map could not be decoded.")
        return None
    if len(payload) > max_bytes:
        problems.append(f"The embedded foundation map is larger than the "
                        f"{max_bytes // 1024 // 1024} MB limit.")
        return None
    interpretation_raw = raw.get("interpretation") \
        if isinstance(raw.get("interpretation"), Mapping) else {}
    kind = str(interpretation_raw.get("kind") or "")
    if kind and kind not in TERRAIN_KINDS:
        notes.append(f"The map interpretation {kind!r} is unknown here; CartoVox "
                     "will detect the kind instead.")
        kind = ""
    try:
        sea_level = float(interpretation_raw.get("sea_level", 0.5))
    except (TypeError, ValueError):
        sea_level = 0.5
    try:
        ocean = float(interpretation_raw.get("ocean_sensitivity", 0.22))
    except (TypeError, ValueError):
        ocean = 0.22
    try:
        coverage = float(interpretation_raw.get("coverage_fraction", 0.68))
    except (TypeError, ValueError):
        coverage = 0.68
    try:
        latitude = float(interpretation_raw.get("centre_latitude", 0.0))
    except (TypeError, ValueError):
        latitude = 0.0
    try:
        margin = float(interpretation_raw.get("ocean_margin", 1.0))
    except (TypeError, ValueError):
        margin = 1.0
    from .import_workshop import river_mode
    operations = [dict(step) for step in interpretation_raw.get("operations") or []
                  if isinstance(step, Mapping) and isinstance(step.get("op"), str)]
    terrain: Dict[str, Any] = {
        "name": str(raw.get("name") or "recipe-foundation.png")[:160],
        "size": len(payload),
        "data_url": data_url,
        **({"source_world": source_world} if source_world else {}),
        "interpretation": {
            "kind": kind,
            "preserve_world": interpretation_raw.get("preserve_world") is True,
            "crop_frame": interpretation_raw.get("crop_frame") is not False,
            "sea_level": 0.0 if kind == "elevation-metres" else min(0.99, max(0.01, sea_level)),
            "ocean_sensitivity": min(0.45, max(0.08, ocean)),
            "operations": operations,
            "complete_world": bool(interpretation_raw.get("complete_world", False)),
            "coverage_fraction": min(0.9, max(0.05, coverage)),
            "centre_latitude": min(60.0, max(-60.0, latitude)),
            "ocean_margin": min(1.0, max(0.0, margin)),
            "import_rivers": river_mode(
                interpretation_raw.get("import_rivers")),
            "completion_fill": "ocean" if interpretation_raw.get("completion_fill") == "ocean" else "generated",
            # The person building this world confirms the coastline again.
            "confirmed": False,
        },
    }
    from .shape_import import SHAPES
    if interpretation_raw.get("shape") in SHAPES:
        terrain["interpretation"]["shape"] = interpretation_raw["shape"]
    from .import_outcomes import DEFAULT as DEFAULT_OUTCOME, OUTCOMES
    if interpretation_raw.get("outcome") in OUTCOMES \
            and interpretation_raw.get("outcome") != DEFAULT_OUTCOME:
        terrain["interpretation"]["outcome"] = str(interpretation_raw["outcome"])
    # Names read off the picture and accepted in the review travel with the
    # picture they were read from (world/map_text.py).
    from .map_text import normalise_accepted
    names = normalise_accepted(interpretation_raw.get("map_labels"))
    if names:
        terrain["interpretation"]["map_labels"] = names
    answers_raw = interpretation_raw.get("answers")
    if isinstance(answers_raw, Mapping):
        answers = {str(k)[:40]: str(v)[:40] for k, v in list(answers_raw.items())[:16]
                   if isinstance(k, str) and isinstance(v, str)}
        if answers:
            terrain["interpretation"]["answers"] = answers
    for key in ("drawn", "traced"):
        if isinstance(raw.get(key), Mapping):
            terrain[key] = dict(raw[key])
    guides = _normalise_guides(raw.get("guides"), problems, max_bytes)
    if guides:
        terrain["guides"] = guides
    # The files share what the foundation and its guides leave of the allowance.
    mosaic = _normalise_mosaic(raw.get("mosaic"), notes, max_bytes - len(payload) - sum(
        int(entry.get("size") or 0) for entry in (guides or {}).values()
        if isinstance(entry, Mapping)))
    if mosaic:
        terrain["mosaic"] = mosaic
    return terrain


def _normalise_mosaic(raw: Any, notes: List[str], max_bytes: int) -> Optional[Dict[str, Any]]:
    """The arrangement of the files a combined foundation was made from
    (world/import_mosaic.py): placements always, the files themselves while
    they fit ``max_bytes`` together. The foundation is the combined picture
    either way, so a rebuild never depends on them."""
    from .import_mosaic import BLEND_MODES, MAX_SECTIONS, normalise_bounds, normalise_transform
    if not isinstance(raw, Mapping) or not isinstance(raw.get("sections"), list):
        return None
    room = int(max_bytes)
    sections: List[Dict[str, Any]] = []
    dropped = False
    for entry in raw["sections"][:MAX_SECTIONS]:
        if not isinstance(entry, Mapping):
            continue
        part: Dict[str, Any] = {
            "name": str(entry.get("name") or "section.png")[:160],
            "transform": normalise_transform(entry.get("transform")),
            "include": entry.get("include") is not False,
        }
        for key in ("width", "height"):
            if isinstance(entry.get(key), (int, float)) and entry[key] > 0:
                part[key] = int(entry[key])
        bounds = normalise_bounds(entry.get("bounds"))
        if bounds:
            part["bounds"] = bounds
        url = str(entry.get("data_url") or "")
        header, _, encoded = url.partition(",")
        if url and header.startswith("data:") and header.endswith(";base64"):
            size = len(encoded) * 3 // 4
            if size <= room:
                part["data_url"] = url
                part["size"] = size
                room -= size
            else:
                dropped = True
        sections.append(part)
    if not sections:
        return None
    if dropped:
        notes.append("Some of the map files the foundation was combined from are too large "
                     "to carry; the combined map is kept, so the world rebuilds the same.")
    options = raw.get("options") if isinstance(raw.get("options"), Mapping) else {}
    blend = options.get("blend") or raw.get("blend")
    return {
        "sections": sections,
        "options": {"gaps": "sea" if (options.get("gaps") or raw.get("gaps")) == "sea" else "unknown",
                    "blend": blend if blend in BLEND_MODES else "feather",
                    "trim_margins": (options.get("trim_margins", raw.get("trim_margins")) is not False)},
        **({"extent": normalise_bounds(raw.get("extent"))} if normalise_bounds(raw.get("extent")) else {}),
        **({"known_share": float(raw["known_share"])}
           if isinstance(raw.get("known_share"), (int, float)) else {}),
    }


def _normalise_guides(raw: Any, problems: List[str], max_bytes: int
                      ) -> Optional[Dict[str, Any]]:
    """Guide layers a recipe carries, each a checked base64 data URL."""
    from .import_guides import GUIDE_KINDS, GUIDE_LABELS, label_in_sentence
    if not isinstance(raw, Mapping):
        return None
    guides: Dict[str, Any] = {}
    for kind in GUIDE_KINDS:
        entry = raw.get(kind)
        if not isinstance(entry, Mapping) or not entry.get("data_url"):
            continue
        label = label_in_sentence(GUIDE_LABELS[kind])
        data_url = str(entry["data_url"])
        header, _, encoded = data_url.partition(",")
        if not header.startswith("data:") or not header.endswith(";base64"):
            problems.append(f"The embedded {label} guide is not a base64 data URL.")
            continue
        try:
            payload = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            problems.append(f"The embedded {label} guide could not be decoded.")
            continue
        if len(payload) > max_bytes:
            problems.append(f"The embedded {label} guide is larger than the "
                            f"{max_bytes // 1024 // 1024} MB limit.")
            continue
        guides[kind] = {"name": str(entry.get("name") or f"{kind}-guide.png")[:160],
                        "size": len(payload), "data_url": data_url}
        if kind == "tectonic":
            from .import_guides import tectonic_settings
            from .tectonic_guide import FORMATS
            format = str(entry.get("format") or "boundary-lines")
            if format not in FORMATS:
                problems.append("The tectonic guide format must be boundary-lines, plate-colors "
                                "or painted-lines.")
                del guides[kind]
                continue
            guides[kind].update(tectonic_settings(entry))
    if not guides:
        return None
    guides["follow_biomes"] = raw.get("follow_biomes") is not False
    return guides


def _normalise_atlas_options(raw: Any) -> Dict[str, Any]:
    source = raw if isinstance(raw, Mapping) else {}
    quality = str(source.get("quality") or "publication")
    label_output = str(source.get("label_output") or "both")
    label_profile = str(source.get("label_profile") or "balanced")
    lake_profile = str(source.get("lake_profile") or "balanced")
    from .atlas_edition import normalise_edition
    from .plates import region_framing_choice
    from .presentation import normalise_projection
    return {
        "projection": normalise_projection(source.get("projection")),
        "quality": quality if quality in ATLAS_QUALITIES else "publication",
        "include_world": bool(source.get("include_world", True)),
        "include_continents": bool(source.get("include_continents", True)),
        "include_regions": bool(source.get("include_regions", True)),
        **({"city_maps": source["city_maps"]} if isinstance(source.get("city_maps"), bool) else {}),
        # Kept only when chosen, like the build's own record of it.
        **({"region_plates": "mine"} if source.get("region_plates") == "mine" else {}),
        **region_framing_choice(source),
        "label_output": (label_output if label_output in ATLAS_LABEL_OUTPUTS
                         else "both"),
        "label_profile": (label_profile if label_profile in ATLAS_LABEL_PROFILES
                          else "balanced"),
        "lake_profile": (lake_profile if lake_profile in LAKE_PROFILES
                         else "balanced"),
        "edition": normalise_edition(source.get("edition")),
    }


def normalise_recipe(raw: Any, *,
                     max_terrain_bytes: int = MAX_EMBEDDED_TERRAIN_BYTES
                     ) -> Dict[str, Any]:
    """Validate a recipe file; return what can be applied and what could not."""
    notes: List[str] = []
    problems: List[str] = []
    if isinstance(raw, (str, bytes)):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {"recipe": None, "notes": notes,
                    "problems": ["That file is not valid JSON."], "summary": {}}
    if not isinstance(raw, Mapping):
        return {"recipe": None, "notes": notes,
                "problems": ["A world recipe must be a JSON object."], "summary": {}}
    if raw.get("kind") != RECIPE_KIND:
        if isinstance(raw.get("overrides"), Mapping) and "seed" not in raw:
            problems.append("This is a settings recipe, not a world recipe. "
                            "Use Import recipe for it.")
        else:
            problems.append("This file is not a CartoVox world recipe.")
    try:
        schema = int(raw.get("schema_version", 0))
    except (TypeError, ValueError):
        schema = 0
    if schema > RECIPE_SCHEMA_VERSION:
        notes.append(f"This recipe was written by a newer CartoVox (schema "
                     f"{schema}); parts it added are ignored.")

    from .presets import PRESETS
    preset = str(raw.get("preset") or "balanced")
    if preset not in PRESETS:
        notes.append(f"Its preset {preset!r} is not one this CartoVox has, so "
                     "Balanced is used instead.")
        preset = "balanced"
    seed = raw.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, (int, float)):
        seed = None
        notes.append("The recipe has no seed; a rebuild uses a new one.")
    else:
        seed = int(seed)

    overrides = _normalise_overrides(raw.get("overrides"), notes)
    planet_profile = _planet_profile(raw.get("planet_profile"), notes)

    brief = None
    if isinstance(raw.get("brief"), Mapping):
        from .brief import read_brief, validate_brief
        # Read through the brief's schema: a field of the wrong type or a
        # choice no menu offers falls back to its default, and each one that
        # did is named here, with anything the build would refuse.
        brief, unread = read_brief(raw["brief"])
        notes.extend(f"World Brief: {message['message']}" for message in unread)
        notes.extend(f"World Brief: {message['message']}"
                     for message in validate_brief(brief)
                     if message["level"] == "error")
    elif raw.get("brief") is not None:
        notes.append("Its World Brief could not be read, so it was left out.")

    nation_brief = None
    if isinstance(raw.get("nation_brief"), Mapping):
        from .nation_brief import normalise as normalise_nations, validate_governments
        try:
            validate_governments(raw["nation_brief"])
        except ValueError as exc:
            problems.append(str(exc))
        candidate = normalise_nations(dict(raw["nation_brief"]))
        if candidate["realms"]:
            nation_brief = candidate
            skipped = candidate.get("skipped_records")
            skipped_count = (skipped if isinstance(skipped, int)
                             else len(skipped) if isinstance(skipped, (list, tuple))
                             else 0)
            if skipped_count:
                notes.append(f"{skipped_count} realm"
                             f"{'s' if skipped_count != 1 else ''} on its realm "
                             "roster could not be read and were left out.")

    tectonic_intent = None
    if isinstance(raw.get("tectonic_intent"), Mapping):
        from .tectonic_intent import is_empty, normalise as normalise_intent
        candidate = normalise_intent(dict(raw["tectonic_intent"]))
        if not is_empty(candidate):
            tectonic_intent = candidate

    terrain = _normalise_terrain(raw.get("terrain_import"), notes, problems,
                                 max_terrain_bytes)
    variation = None
    if raw.get("variation_choices") is not None:
        from .variation_controls import choices as variation_choices
        try:
            variation = variation_choices(raw["variation_choices"])
        except (TypeError, ValueError, OverflowError) as error:
            notes.append(f"Its variation choices could not be read ({error}), "
                         "so the Candidates step keeps its own.")
    if raw.get("geologic_history_id"):
        notes.append("The source world came from a deep-time history that a "
                     "recipe cannot carry; this rebuild starts from the seed "
                     "and settings.")
    carried = raw.get("notes")
    carried = ([carried] if isinstance(carried, str)
               else carried if isinstance(carried, (list, tuple)) else [])
    for note in carried:
        if isinstance(note, str) and note.strip() and len(notes) < 12:
            notes.append(note.strip()[:MAX_NOTE])

    from .low_memory import validate_run
    memory_profile = saved_memory_profile(raw.get('memory_profile'))
    try:
        validate_run(memory_profile, tier=str(raw.get('tier') or 'full'), atlas=bool(raw.get('atlas', True)))
    except ValueError as error:
        problems.append(str(error))
    recipe = None if problems else {
        "kind": RECIPE_KIND,
        "schema_version": RECIPE_SCHEMA_VERSION,
        "world_name": str(raw.get("world_name") or "").strip()[:MAX_WORLD_NAME],
        "source_world": (dict(raw["source_world"])
                         if isinstance(raw.get("source_world"), Mapping) else {}),
        "seed": seed,
        "preset": preset,
        "tier": str(raw.get("tier") or "full"),
        "memory_profile": memory_profile,
        "atlas": bool(raw.get("atlas", True)),
        "atlas_options": _normalise_atlas_options(raw.get("atlas_options")),
        "overrides": overrides,
        "planet_profile": planet_profile,
        "brief": brief,
        "nation_brief": nation_brief,
        "tectonic_intent": tectonic_intent,
        "terrain_import": terrain,
        "variation_choices": variation,
    }
    if recipe and raw.get("workshop_shape") is not None:
        from .workshop_shape import restore_setup
        from .ui_text import Text
        try:
            if terrain or raw.get("candidate_shape") or raw.get("fit") or recipe["atlas"]:
                raise ValueError("source")
            restore_setup(raw["workshop_shape"], seed, recipe["overrides"])
            recipe["workshop_shape"] = raw["workshop_shape"]
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
            problems.append(Text("The world or edits changed after review. Review again."))
            recipe = None
    if recipe and raw.get("candidate_shape") is not None:
        from .candidate_build import from_request
        from .generation_inputs import inputs_hash, structural_inputs
        from .ui_text import Text
        try:
            # An intent's original drawing, not the generated IDs in the
            # normalised copy, is part of the accepted card's fingerprint.
            if tectonic_intent:
                recipe["tectonic_intent"] = dict(raw["tectonic_intent"])
            stamp = inputs_hash(structural_inputs(recipe))
            if terrain:
                # Generation verifies this fingerprint again against the actual upload.
                stamp = raw.get("own_stamp")
                if raw.get("own_map") != "copy" or not isinstance(stamp, str) or len(stamp) != 64:
                    raise ValueError("source")
                recipe.update(own_map="copy", own_stamp=stamp)
            shape = from_request(raw, seed, preset, stamp,
                                 unsupported=raw.get("geologic_history_id"))
            if raw.get("fit"):
                budget = raw.get("fit_budget_bytes")
                if (type(budget) is not int or not 0 < budget < 2**53 or recipe["atlas"]
                        or memory_profile != "standard"):
                    raise ValueError("fit")
                recipe.update(fit=True, fit_budget_bytes=budget)
            recipe["candidate_shape"] = shape
            recipe["candidate"] = dict(seed=seed, choice_id=(raw.get("candidate") or {}).get("choice_id", seed))
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
            problems.append(Text("The world or edits changed after review. Review again."))
            recipe = None
    return {
        "recipe": recipe,
        "notes": notes,
        "problems": problems,
        "summary": summarise(recipe) if recipe else {},
    }


def summarise(recipe: Mapping[str, Any]) -> Dict[str, Any]:
    """Counts and one-line facts a confirmation dialog can show."""
    terrain = recipe.get("terrain_import") or {}
    drawn = terrain.get("drawn") if isinstance(terrain, Mapping) else None
    parts: List[str] = []
    parts.append(f"seed {recipe['seed']}" if recipe.get("seed") is not None
                 else "no seed")
    parts.append(f"{recipe.get('preset', 'balanced')} preset")
    if recipe.get("planet_profile"):
        from .planet_classes import planet_profile
        parts.append(f"the {planet_profile(recipe['planet_profile'])['name']} planet")
    count = len(recipe.get("overrides") or {})
    if count:
        parts.append(f"{count} changed setting{'s' if count != 1 else ''}")
    if recipe.get("brief"):
        thesis = str(recipe["brief"].get("thesis") or "").strip()
        parts.append("a World Brief with a thesis" if thesis else "a World Brief")
    realms = len((recipe.get("nation_brief") or {}).get("realms") or [])
    if realms:
        parts.append(f"a realm roster of {realms} realm{'s' if realms != 1 else ''}")
    if recipe.get("tectonic_intent"):
        parts.append("a tectonic intent")
    if terrain:
        parts.append("a hand-drawn foundation" if drawn
                     else "an imported foundation map")
    if recipe.get("variation_choices"):
        parts.append("variation choices")
    return {
        "seed": recipe.get("seed"),
        "preset": recipe.get("preset"),
        "planet_profile": recipe.get("planet_profile"),
        "override_count": count,
        "has_brief": bool(recipe.get("brief")),
        "has_thesis": bool(str((recipe.get("brief") or {}).get("thesis") or "").strip()),
        "realm_count": realms,
        "has_tectonic_intent": bool(recipe.get("tectonic_intent")),
        "has_terrain": bool(terrain),
        "terrain_drawn": bool(drawn),
        "has_variation_choices": bool(recipe.get("variation_choices")),
        "tier": str(recipe.get("tier") or "full"),
        "memory_profile": saved_memory_profile(recipe.get('memory_profile')),
        "atlas": bool(recipe.get("atlas", True)),
        "world_name": recipe.get("world_name") or "",
        "line": ", ".join(parts),
    }
