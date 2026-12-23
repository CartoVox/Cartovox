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
from pathlib import Path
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


#: Every file the kit is drawn from beside the world's summary and lore, and
#: the parts of those two it reads (``summary_part``, ``lore_part``):
#: ``tests/test_obsidian_kit.py`` records what a drawing reads and holds it
#: to these.
KIT_INPUTS = ("world_data.npz", "world_config.json", "world_brief.json", "calendars.json",
              "historical_map.json", "calendar_eras.json", "lexicon.json", "orbital_forcing.json", "bestiary.json")
SUMMARY_NAMES = ("cities", "cultures", "languages", "realms", "world")


def summary_part(summary: Any) -> Dict[str, Any]:
    """What the kit reads of a world summary."""
    summary = summary if isinstance(summary, dict) else {}
    names = summary.get("names") if isinstance(summary.get("names"), dict) else {}
    return {"names": {key: names.get(key) for key in SUMMARY_NAMES},
            **{key: summary.get(key) for key in ("cradles", "planet", "tides")}}


def lore_part(lore: Any) -> Dict[str, Any]:
    """What the kit reads of a world's lore: its realms' names and peoples,
    its faiths and its cultures' names."""
    lore = lore if isinstance(lore, dict) else {}

    def rows(key, fields):
        return [[row.get(field) for field in fields] if isinstance(row, dict) else None
                for row in lore.get(key) or []]
    return {"realms": rows("realms", ("name", "culture_name")),
            "religions": rows("religions", ("id", "name", "sacred_site")),
            "cultures": rows("cultures", ("id", "name"))}


def _part_digest(part: Any) -> str:
    text = json.dumps(part, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()


#: The part of a summary or lore file a writer just wrote, by path: (file
#: stamp, part digest, part). A lore save writes both again, and the kit and
#: the vault's Sky pages read little of them; this spares them parsing the
#: files (``document_written``, ``written_part``).
_WRITTEN: Dict[str, tuple] = {}
#: The kit as last drawn, by world: (inputs key, files).
_DRAWN: Dict[str, tuple] = {}


def document_written(path: str, data: Any) -> None:
    """Say that ``path`` (a world's summary or lore) was just written from
    ``data``, or holds exactly it, so the kit's next drawing knows what it
    would read there without parsing it. Call it only straight after."""
    from .freshness import stat_stamp
    name = os.path.basename(path)
    if name not in ("world_summary.json", "world_lore.json"):
        return
    part = summary_part(data) if name == "world_summary.json" else lore_part(data)
    # Through JSON as the file went, so the part is what a parse of it gives.
    part = json.loads(json.dumps(part, default=str))
    real = os.path.realpath(path)
    _WRITTEN.pop(real, None)
    _WRITTEN[real] = (stat_stamp(real), _part_digest(part), part)
    while len(_WRITTEN) > 8:
        _WRITTEN.pop(next(iter(_WRITTEN)))


def written_part(path: str) -> Any:
    """``summary_part`` or ``lore_part`` of the file at ``path`` as it now
    stands, when its writer said what it wrote (``document_written``) and the
    file is still as written; None when only a parse of it would tell. A
    copy: the caller may keep or change it."""
    import copy
    from .freshness import stat_stamp
    real = os.path.realpath(path)
    held = _WRITTEN.get(real)
    if held is None or held[0] != stat_stamp(real):
        return None
    return copy.deepcopy(held[2])


def _inputs_key(world_dir: str, generated_dir: str):
    """What the kit is drawn from, or None when a part of the summary or the
    lore is not known without parsing it."""
    from .freshness import stat_stamp
    key = [os.path.isfile(os.path.join(generated_dir, *RELIEF.split("/")))]
    key += [stat_stamp(os.path.join(world_dir, name)) for name in KIT_INPUTS]
    for name in ("world_summary.json", "world_lore.json"):
        real = os.path.realpath(os.path.join(world_dir, name))
        held = _WRITTEN.get(real)
        if held is None or held[0] != stat_stamp(real):
            return None
        key.append(held[1])
    return tuple(key)


def kit_files(world_dir: str, generated_dir: str) -> Dict[str, bytes]:
    """The kit's files (path inside ``_generated`` to bytes), from what the
    world holds now. A part the world cannot give is left out.

    Drawn again only when what it is drawn from changed (``_inputs_key``):
    a lore save that changed none of it is handed the last drawing."""
    world = os.path.realpath(world_dir)
    key = _inputs_key(world_dir, generated_dir)
    held = _DRAWN.get(world)
    if key is not None and held is not None and held[0] == key:
        return dict(held[1])
    files = _draw_kit(world_dir, generated_dir)
    if key is not None:
        _DRAWN.pop(world, None)
        _DRAWN[world] = (key, dict(files))
        while len(_DRAWN) > 4:
            _DRAWN.pop(next(iter(_DRAWN)))
    return files


def _draw_kit(world_dir: str, generated_dir: str) -> Dict[str, bytes]:
    from .manifest import read_json, shared_reads
    files: Dict[str, bytes] = {}
    # Each culture's calendar reads the summary, the lore and the Chronicle
    # again (a second of a lore save at Quick): they, and the summary read
    # here, are parsed once.
    with shared_reads():
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        world_name = str((summary.get("names") or {}).get("world") or "")
        if os.path.isfile(os.path.join(generated_dir, *RELIEF.split("/"))):
            radius = float((summary.get("planet") or {}).get("radius_km") or 6371.0)
            files[MAP_PAGE] = map_page(world_name, radius).encode("utf-8")
        try:
            from .calendar_designer import list_calendars, world_calendar
            world_cal = world_calendar(world_dir)
            designs = list_calendars(world_dir)["calendars"] if world_cal else []
        except (OSError, LookupError, ValueError, TypeError):
            world_cal, designs = None, []
    from .calendar_export import fantasy_calendar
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


def _saved_drawing_key(world_dir: str, generated_dir: str) -> str | None:
    import sys
    import numpy as np
    from .manifest import load_json
    from .stage_checkpoint import _process_code_identity

    for name in ("world_summary.json", "world_lore.json"):
        path = os.path.join(world_dir, name)
        if written_part(path) is None:
            try:
                document_written(path, load_json(path))
            except (OSError, ValueError):
                return None
    key = _inputs_key(world_dir, generated_dir)
    code = _process_code_identity()
    if key is None or code == "unavailable-bytes-v2":
        return None
    return _part_digest((2, code, sys.version_info[:3], np.__version__, key))


def _kit_path(generated_dir: str, relative: str) -> Path | None:
    root = Path(generated_dir).resolve()
    parts = relative.split("/")
    if relative != MAP_PAGE and (len(parts) != 2 or parts[1] in ("", ".", "..")
                                 or parts[0] not in (CALENDAR_DIR, BESTIARY_DIR)):
        return None
    path = root.joinpath(*parts)
    return path if path.resolve().is_relative_to(root) else None


def _drawing_on_disk(generated_dir: str, files: dict) -> bool:
    from .publication_reuse import file_hash

    for relative, digest in files.items():
        path = _kit_path(generated_dir, relative)
        if path is None or not isinstance(digest, str) or file_hash(path) != digest:
            return False
    return True


def write_kit(world_dir: str, *, fresh: bool = False) -> Dict[str, Any]:
    """Draw the kit into ``codex/_generated``. ``fresh`` (the vault was just
    drawn) writes every file; otherwise a file is written only when its
    drawing changed since the kit last drew it, and a file the kit drew
    before and no longer draws (a deleted creature) is taken away."""
    from .manifest import atomic_write_json_if_changed, read_json, shared_reads
    from .codex import finish_asset
    codex_dir = os.path.join(world_dir, "codex")
    generated_dir = os.path.join(codex_dir, "_generated")
    if not os.path.isdir(generated_dir):
        return {"written": [], "removed": [], "files": []}
    state_path = os.path.join(world_dir, STATE)
    state = read_json(state_path, {}) or {}
    state = state if isinstance(state, dict) else {}
    previous = state.get("files")
    previous = previous if isinstance(previous, dict) else {}
    with shared_reads():
        key = _saved_drawing_key(world_dir, generated_dir)
        if (key is not None and state.get("key") == key
                and state.get("receipt") == _part_digest((key, previous))
                and _drawing_on_disk(generated_dir, previous)):
            return {"written": [], "removed": [], "files": sorted(previous)}
        files = kit_files(world_dir, generated_dir)
    before = {} if fresh else previous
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
        finish_asset(target, body)
        written.append(relative)
    for relative in sorted(set(before) - set(files)):
        target = _kit_path(generated_dir, relative)
        if target is not None and target.is_file():
            target.unlink()
            removed.append(relative)
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    digests = {relative: _digest(body) for relative, body in files.items()}
    atomic_write_json_if_changed(state_path, {
        "version": 2, "key": key, "files": digests, "receipt": _part_digest((key, digests)),
    })
    return {"written": written, "removed": removed, "files": sorted(files)}

