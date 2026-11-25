"""Every drawn sheet across the library, as one list.

The Atlas tab shows one world's plates. A worldbuilder with twenty worlds
has twenty tabs' worth of twenty-minute drawings and no wall to hang them
on. This module assembles that wall from what is already on disk: the
plate, style and city-plan records each world's own route reports, plus
the file's modification time and whether the world was edited or renamed
after the sheet was drawn.

It reads JSON and directory listings only. It never opens an image, and it
never draws one; thumbnails are the Atlas tab's own preview cache.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import quote

from .manifest import load_manifest
from .ui_text import Text

GALLERY_SCHEMA_VERSION = 1

#: Revision kinds after which a drawn sheet no longer shows the world as it
#: is. A generation revision is the sheet's own birth and never makes it
#: stale; a favourite toggle or a note is not a revision at all.
EDIT_KINDS = {
    "sculpt": "the terrain was edited",
    "erosion": "erosion settings were applied",
    "climate": "a climate change was applied",
    "coast": "coast settings were applied",
    "generated_lore": "generated lore was turned off or back on",
    # Realms & settlements, a cleared or drawn realm: the borders moved.
    "civilisation": "the realms and settlements were rebuilt",
    "restore": "an earlier revision was restored",
    "reseed": "the world was reseeded",
    "canon_edit": "the canon was edited",
    "name_choice": "names were changed",
}

KIND_ORDER = ("world", "continent", "region", "city", "style")

_TITLE_SUFFIX = re.compile(r"\s+—\s+(?:named|labeled|no labels)$", re.IGNORECASE)


def stale_since(drawn_at: float, revisions: Sequence[Mapping[str, Any]]) -> dict | None:
    """The newest editing revision recorded after ``drawn_at``, or None."""
    later = []
    for revision in revisions or ():
        if not isinstance(revision, Mapping):
            continue
        kind = str(revision.get("kind") or "")
        if kind not in EDIT_KINDS:
            continue
        try:
            created = float(revision.get("created_at") or 0)
        except (TypeError, ValueError):
            continue
        # A second of slack: the sheet is written moments before the revision
        # that records the run which drew it.
        if created > drawn_at + 1.0:
            later.append((created, revision))
    if not later:
        return None
    created, newest = max(later, key=lambda pair: pair[0])
    # The reason is said in the reader's language (world/ui_text.py).
    reason = Text(EDIT_KINDS[str(newest.get("kind"))])
    return {
        "revision": str(newest.get("id") or ""),
        "kind": str(newest.get("kind")),
        "reason": reason,
        "label": str(newest.get("label") or ""),
        "at": int(created),
        "i18n": {"reason": reason.message()},
    }


def _drawn_at(world_dir: str, relative: str) -> int:
    try:
        return int(os.path.getmtime(os.path.join(world_dir, relative)))
    except OSError:
        return 0


def _style_title(style: Mapping[str, Any]) -> str:
    """The style's own display name, as the Atlas tab and map viewer show it."""
    title = str(style.get("title") or "").strip()
    if title:
        return title
    return str(style.get("key") or "").replace("_", " ").strip().capitalize() + " style"


def _own_map(world: Mapping[str, Any], world_dir: str, world_shape: str,
             base: Mapping[str, Any]) -> dict[str, Any] | None:
    """A disc, region or flat world's own map, whole, as its first sheet.

    Such a world's atlas, if any, is its hidden host planet's; the map the
    author made is the disc, region or sheet itself (the Library card's
    picture, world/region_worlds.py ``save_card``, and the title picture,
    world/title_picture.py). A region world shows it once its region has a
    picture; None for a globe."""
    world_id = str(world.get("id") or "")
    quoted = quote(world_id, safe="")
    sharp = f"/api/worlds/{quoted}/title-picture?size=1600"
    if world_shape in ("disc", "region"):
        region = world.get("region_world")
        if not isinstance(region, Mapping) or not region.get("picture"):
            return None
        preview = str(region["picture"])
        drawn = 0
        try:
            from .region_worlds import card_paths
            drawn = int(os.path.getmtime(card_paths(world_dir, str(region.get("region")))[0]))
        except (KeyError, OSError, TypeError, ValueError):
            drawn = 0
    elif world_shape == "flat":
        relative = "maps/relief.png" if os.path.isfile(
            os.path.join(world_dir, "maps", "relief.png")) else "01_relief.png"
        drawn = _drawn_at(world_dir, relative)
        if not drawn:
            return None
        preview = f"/api/worlds/{quoted}/file/{relative}"
    else:
        return None
    title = Text("Whole map")
    return {
        **base,
        "kind": "world",
        "own_map": True,
        "title": str(title),
        "variant": "named",
        "file": "whole-map",
        "sheet": f"{world_id}:map:whole",
        "url": sharp,
        "preview_url": preview,
        "drawn_at": drawn,
        "stale": None,
        "i18n": {"title": title.message()},
    }


def world_gallery_items(world: Mapping[str, Any], world_dir: str,
                        records: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flatten one world's records into gallery items."""
    manifest = load_manifest(world_dir) or {}
    revisions = manifest.get("revisions") or []
    world_id = str(world.get("id") or "")
    region = world.get("region_world")
    if not isinstance(region, Mapping):
        region = manifest.get("region_world")
    if isinstance(region, Mapping):
        world_shape = "disc" if (
            region.get("shape") == "disc" or isinstance(region.get("disc"), Mapping)
        ) else "region"
    elif world.get("flat_world") or manifest.get("flat_world"):
        world_shape = "flat"
    else:
        world_shape = "globe"
    base = {
        "world_id": world_id,
        "world_name": str(world.get("name") or world_id),
        "world_shape": world_shape,
        "seed": world.get("seed"),
        "revision": world.get("active_revision") or manifest.get("active_revision"),
    }
    items: list[dict[str, Any]] = []
    own = _own_map(world, world_dir, world_shape, base)
    if own is not None:
        items.append(own)
    for plate in records.get("plates") or ():
        if not isinstance(plate, Mapping):
            continue
        kind = str(plate.get("kind") or "region")
        folder = "city_plans" if kind == "city" else "plates"
        relative = f"{folder}/{plate.get('file')}"
        drawn = _drawn_at(world_dir, relative)
        title = str(plate.get("title") or plate.get("file") or "")
        if kind != "city":
            title = _TITLE_SUFFIX.sub("", title)
        items.append({
            **base,
            "kind": kind,
            "title": title,
            "variant": str(plate.get("variant") or "named"),
            "file": str(plate.get("file") or ""),
            "sheet": f"{world_id}:{folder}:{plate.get('source_file') or plate.get('file')}",
            "url": str(plate.get("url") or ""),
            "preview_url": str(plate.get("preview_url") or plate.get("url") or ""),
            "drawn_at": drawn,
            "stale": stale_since(drawn, revisions),
        })
    for style in records.get("styles") or ():
        if not isinstance(style, Mapping):
            continue
        relative = f"styles/{style.get('file')}"
        drawn = _drawn_at(world_dir, relative)
        items.append({
            **base,
            "kind": "style",
            "title": _style_title(style),
            "variant": "named",
            "file": str(style.get("file") or ""),
            "sheet": f"{world_id}:styles:{style.get('key')}",
            "url": str(style.get("url") or ""),
            "preview_url": str(style.get("preview_url") or style.get("url") or ""),
            "drawn_at": drawn,
            "stale": stale_since(drawn, revisions),
        })
    return items


def build_gallery(worlds: Sequence[Mapping[str, Any]], worlds_root: str,
                  records_for: Callable[[str, str], Mapping[str, Any]]) -> dict[str, Any]:
    """The gallery payload: worlds that have sheets, and every sheet.

    ``worlds`` is the library listing; only committed, openable worlds are
    walked, so a half-built or trashed project never shows a sheet the
    author cannot reach. ``records_for`` is the per-world record builder.
    """
    world_rows = []
    items: list[dict[str, Any]] = []
    for world in worlds:
        if not isinstance(world, Mapping) or world.get("ready") is False:
            continue
        world_id = str(world.get("id") or "")
        if not world_id:
            continue
        world_dir = os.path.join(worlds_root, world_id)
        if not os.path.isdir(world_dir):
            continue
        try:
            records = records_for(world_id, world_dir)
        except OSError:
            continue
        world_items = world_gallery_items(world, world_dir, records)
        if not world_items:
            continue
        items.extend(world_items)
        world_rows.append({
            "id": world_id,
            "name": str(world.get("name") or world_id),
            "seed": world.get("seed"),
            "preset": world.get("preset"),
            "updated_at": world.get("updated_at"),
            "active_revision": world.get("active_revision"),
            "item_count": len(world_items),
        })
    items.sort(key=lambda row: (-int(row.get("drawn_at") or 0),
                                row["world_name"], KIND_ORDER.index(row["kind"])
                                if row["kind"] in KIND_ORDER else len(KIND_ORDER),
                                row["title"], row["variant"]))
    by_kind: dict[str, int] = {}
    for row in items:
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
    return {
        "schema_version": GALLERY_SCHEMA_VERSION,
        "worlds": world_rows,
        "items": items,
        "counts": {"worlds": len(world_rows), "items": len(items),
                   "by_kind": by_kind},
        "kinds": list(KIND_ORDER),
    }
