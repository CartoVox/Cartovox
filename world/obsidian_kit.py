"""The Obsidian fantasy kit in the Compendium's vault: the pages and files
the Javalent plugins read, beside the generated pages (world/codex.py).

* ``World map.md``: the relief map as an Obsidian Leaflet image map, its
  bounds the world's latitude and longitude, so every page with a
  ``location`` property (settlements, places of power, landmarks, realms'
  capitals, lands) shows as a pin, found by its ``cartovox/<type>`` tag.
* ``Calendars/<calendar>.fantasy-calendar.json``: each culture's calendar as
  a fantasy-calendar.com file, which Calendarium imports
  (world/calendar_export.py ``fantasy_calendar``).
* ``Bestiary/<creature>.md``: each of the author's creatures with its
  description and a Fantasy Statblocks ``statblock`` block
  (world/bestiary.py ``vault_page``).

Drawn when the vault is (``build_codex_vault``) and again as it is packed,
when the calendars or the bestiary changed since: a page whose drawing did
not change is left as it is, with any edits the author's vault laid on it.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict

#: Where the kit's files go, inside ``codex/_generated``.
MAP_PAGE = "World map.md"
CALENDAR_DIR = "Calendars"
BESTIARY_DIR = "Bestiary"
#: The relief picture the vault already carries (world/codex.py media).
RELIEF = "assets/01_relief.png"
#: The tags whose pages are pinned on the map (world/codex.py
#: ``_page_properties``).
MARKER_TAGS = ("cartovox/settlement", "cartovox/place-of-power", "cartovox/landmark",
               "cartovox/land")
#: What the kit last drew, kept outside the vault with the packed vault
#: itself (world/codex.py ``VAULT_CACHE``): lost, the kit draws every file
#: again.
STATE = os.path.join(".export-cache", "obsidian-kit.json")


def _safe(name: str, fallback: str) -> str:
    from .windows_safe import windows_safe_name
    text = "".join(ch for ch in str(name or "") if ch not in '\\/:*?"<>|#^[]').strip()
    return windows_safe_name(text or fallback)


def map_page(world_name: str, radius_km: float) -> str:
    """The Leaflet map note: the equirectangular relief laid on the world's
    degrees (top-left 90° N 180° W, bottom-right 90° S 180° E), distances in
    km along a meridian."""
    from .codex import properties_lines
    km_per_degree = 2.0 * 3.141592653589793 * float(radius_km) / 360.0
    slug = "".join(ch if ch.isalnum() else "-" for ch in str(world_name).lower()).strip("-") or "world"
    lines = properties_lines({"type": "map", "tags": ["cartovox/map"]})
    lines += ["", f"# {world_name or 'World'}: map", "",
              "Every page with a location is a pin on this map. It needs the Leaflet plugin "
              "for Obsidian.", "",
              "```leaflet",
              f"id: cartovox-{slug}",
              "image: [[01_relief.png]]",
              # The plugin's documented list form; an image map's lat and
              # long are percentages from the top left, so the default
              # (the middle) is left to it.
              "bounds:",
              "    - [90, -180]",
              "    - [-90, 180]",
              "height: 640px",
              "minZoom: -2",
              "maxZoom: 4",
              "defaultZoom: -1",
              "zoomDelta: 0.5",
              "unit: km",
              f"scale: {km_per_degree:.4f}",
              *(f"markerTag: {tag}" for tag in MARKER_TAGS),
              "```", ""]
    return "\n".join(lines)


def kit_files(world_dir: str, generated_dir: str) -> Dict[str, bytes]:
    """The kit's files (path inside ``_generated`` to bytes), from what the
    world holds now. A part the world cannot give is left out."""
    from .manifest import read_json
    files: Dict[str, bytes] = {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    world_name = str((summary.get("names") or {}).get("world") or "")
    if os.path.isfile(os.path.join(generated_dir, *RELIEF.split("/"))):
        radius = float((summary.get("planet") or {}).get("radius_km") or 6371.0)
        files[MAP_PAGE] = map_page(world_name, radius).encode("utf-8")
    try:
        from .calendar_designer import list_calendars, world_calendar
        from .calendar_export import fantasy_calendar
        from .manifest import shared_reads
        world_cal = world_calendar(world_dir)
        # Each culture's calendar reads the summary, the lore and the
        # Chronicle again (a second of a lore save at Quick): parse them once.
        with shared_reads():
            designs = list_calendars(world_dir)["calendars"] if world_cal else []
    except (OSError, LookupError, ValueError, TypeError):
        world_cal, designs = None, []
    for design in designs:
        name = _safe(design.get("name"), str(design.get("id") or "Calendar"))
        body = json.dumps(fantasy_calendar(design, world_cal, world_name), ensure_ascii=False, indent=2)
        files[f"{CALENDAR_DIR}/{name}.fantasy-calendar.json"] = body.encode("utf-8")
    try:
        from .bestiary import describe, vault_page
        creatures = describe(world_dir)["creatures"]
    except (OSError, LookupError, ValueError, TypeError):
        creatures = []
    taken: set = set()
    for creature in creatures:
        name = _safe(creature["name"], "Creature")
        stem, number = name, 2
        while stem.casefold() in taken:
            stem, number = f"{name} {number}", number + 1
        taken.add(stem.casefold())
        files[f"{BESTIARY_DIR}/{stem}.md"] = vault_page(creature).encode("utf-8")
    return files


def _same(path: str, body: bytes) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read() == body
    except OSError:
        return False


def _digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def write_kit(world_dir: str, *, fresh: bool = False) -> Dict[str, Any]:
    """Draw the kit into ``codex/_generated``. ``fresh`` (the vault was just
    drawn) writes every file; otherwise a file is written only when its
    drawing changed since the kit last drew it, and a file the kit drew
    before and no longer draws (a deleted creature) is taken away."""
    from .manifest import atomic_write_json, read_json
    from .windows_safe import atomic_write_bytes
    codex_dir = os.path.join(world_dir, "codex")
    generated_dir = os.path.join(codex_dir, "_generated")
    if not os.path.isdir(generated_dir):
        return {"written": [], "removed": [], "files": []}
    state_path = os.path.join(world_dir, STATE)
    before: Dict[str, str] = {} if fresh else dict((read_json(state_path, {}) or {}).get("files") or {})
    files = kit_files(world_dir, generated_dir)
    written, removed = [], []
    for relative, body in files.items():
        target = os.path.join(generated_dir, *relative.split("/"))
        digest = _digest(body)
        if not fresh and before.get(relative) == digest and os.path.isfile(target):
            continue
        if fresh and _same(target, body):
            # Drawn as it was: the file keeps its stamp (world/codex.py ``_page``).
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        atomic_write_bytes(target, body)
        written.append(relative)
    for relative in sorted(set(before) - set(files)):
        target = os.path.join(generated_dir, *relative.split("/"))
        if os.path.isfile(target):
            os.unlink(target)
            removed.append(relative)
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    atomic_write_json(state_path, {"version": 1, "files": {key: _digest(body) for key, body in files.items()}})
    return {"written": written, "removed": removed, "files": sorted(files)}

