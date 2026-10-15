"""Saved political map layers and one-time completion of missing divisions."""
from __future__ import annotations

import colorsys
import copy
import hashlib
import os
import threading
import zipfile

import numpy as np

from . import divisions, provinces

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_ATTEMPTED: dict[str, object] = {}
# Worlds divided here whose lore, summary and Compendium still wait to be
# extended with those divisions; the value says whether the provinces in the
# lore are replaced (they were divided just now) or only filled when absent.
_PENDING: dict[str, bool] = {}
_WATCHED = ("world_data.npz", "world_summary.json", "world_lore.json", "lore_overrides.json",
            provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER)

#: Roots whose political data has already been computed and could not be
#: written. A read-only world is read, not retried: the second attempt would
#: recompute exactly what the first one did.
_UNWRITABLE: set[str] = set()


def _writable(root: str) -> bool:
    """Whether this world's folder currently accepts writes."""
    return root not in _UNWRITABLE


def _keep(root: str, write) -> bool:
    """Persist optional data; a folder that refuses is read, not failed.

    The geometry a build computes in memory is the answer a reader asked for.
    Writing it beside the world is a cache of that answer, so a read-only
    library, a full disk or a denied permission costs the cache and never the
    read. Once a root refuses, the rest of its writes are skipped rather than
    attempted one file at a time.
    """
    if not _writable(root):
        return False
    try:
        write()
    except OSError as exc:
        _UNWRITABLE.add(root)
        print(f"[divisions] {os.path.basename(root)}: computed data is in use "
              f"but could not be saved beside the world ({exc}); this world is "
              f"being read, not written.", flush=True)
        return False
    return True


def _divide(root: str, division, *args):
    """Divide a world whose geometry is missing, keeping what it computes.

    `provinces.geometry_for` and `divisions.geometry_for` compute the geometry
    in memory and then write it beside the world. On a folder that refuses
    writes the write raises; the geometry the reader asked for has already been
    computed, so it is returned anyway and the folder is remembered as
    unwritable rather than attempted again file by file.
    """
    if not _writable(root):
        return None
    try:
        return division(*args)
    except OSError as exc:
        _UNWRITABLE.add(root)
        print(f"[divisions] {os.path.basename(root)}: divisions are in use but "
              f"could not be saved beside the world ({exc}); this world is "
              f"being read, not written.", flush=True)
        return None


def ensure_saved(world_dir: str, *, prepare: bool = True) -> None:
    """Fill missing political data once; reuse existing generated divisions.

    Initial worlds and legacy worlds without a chosen depth get two levels.
    An explicit one-level hierarchy remains an author's choice. Empty realms
    or tiny territories can legitimately have nothing to subdivide.

    Dividing is slow and writes only the division files, so it runs outside
    the project's document lock. The lore, the summary and the Compendium are
    the documents an author's rename or lore edit saves under that lock, so
    they are read again and extended under it: an edit saved while the world
    was being divided is what gains the divisions, never overwritten by the
    copy read before dividing.

    A snapshot reader prepares before taking its document lock, then calls
    with ``prepare=False`` to finish any pending document publication without
    starting a slow geometry calculation while that lock is held.
    """
    root = os.path.realpath(world_dir)
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(root, threading.RLock())
    with lock:
        if prepare and root not in _PENDING:
            _divide_missing(root)
        if root not in _PENDING:
            return
    # Never wait for the document lock while holding this world's own lock:
    # an edit that holds the document lock may be waiting for it here.
    from .document_lock import DocumentBusy, document_lock
    try:
        with document_lock(root), lock:
            if root in _PENDING:
                try:
                    _extend_documents(root, _PENDING[root])
                finally:
                    _PENDING.pop(root, None)
    except DocumentBusy:
        return  # still pending: the next read finishes it


def _divide_missing(root: str) -> None:
    if not all(os.path.isfile(os.path.join(root, name)) for name in
               ("world_data.npz", "world_summary.json", "world_lore.json")):
        return
    publication = provinces._read(os.path.join(root, "publication_state.json"), {}) or {}
    if publication.get("phase") in {"preparing", "writing"}:
        return  # the active build publishes its own matching divisions
    first = provinces.read(root)
    first_saved = first is not None and os.path.isfile(os.path.join(root, provinces.RASTER))
    deeper = divisions.read(root)
    deeper_saved = deeper is not None and os.path.isfile(os.path.join(root, divisions.RASTER))
    if first_saved and deeper_saved:
        return
    from .freshness import input_stamp
    stamp = input_stamp(root, _WATCHED)
    if _ATTEMPTED.get(root) == stamp:
        return
    from .lore_override import get_lore_overrides
    settings = get_lore_overrides(root)["provinces"]
    if first_saved and (divisions.deepest(settings) <= 1 or not first.get("provinces")):
        _ATTEMPTED[root] = stamp
        return
    lore = provinces._read(os.path.join(root, "world_lore.json"), None)
    summary = provinces._read(os.path.join(root, "world_summary.json"), None)
    if not isinstance(lore, dict) or not isinstance(summary, dict):
        return  # never replace an unreadable saved document with defaults
    try:
        with np.load(os.path.join(root, "world_data.npz"), allow_pickle=False) as data:
            if not {"realm", "elevation"}.issubset(data.files):
                return
            if data["realm"].ndim != 2 or data["realm"].shape != data["elevation"].shape:
                return
            if not np.any(data["realm"] >= 0):
                _ATTEMPTED[root] = stamp
                return
    except (EOFError, OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile):
        return
    if not first_saved:
        first = _divide(root, provinces.geometry_for, root, lore, settings)
    if not first:
        _ATTEMPTED[root] = input_stamp(root, _WATCHED)
        return
    if not deeper_saved or not first_saved:
        _divide(root, divisions.geometry_for, root, settings, first)
    _PENDING[root] = not first_saved


def _extend_documents(root: str, replace: bool) -> None:
    """Add the saved divisions to the lore as it is now, under the lock."""
    from .freshness import input_stamp
    from .lore_override import get_lore_overrides
    lore = provinces._read(os.path.join(root, "world_lore.json"), None)
    summary = provinces._read(os.path.join(root, "world_summary.json"), None)
    if not isinstance(lore, dict) or not isinstance(summary, dict):
        return  # never replace an unreadable saved document with defaults
    settings = get_lore_overrides(root)["provinces"]
    # The division on disk: an edit saved meanwhile may have divided again.
    first = provinces.read(root)
    if first is None:
        return  # gone meanwhile; the next read divides the world again
    # Add the generated provinces to applied lore without starting again
    # from the immutable lore baseline. Existing names and prose survive.
    if replace or (not lore.get("provinces") and first.get("provinces")):
        from .manifest import atomic_write_json
        lore["provinces"] = copy.deepcopy(first.get("provinces") or [])
        provinces.apply(lore, settings, summary.get("names") or {})
        wrote_lore = _keep(root, lambda: atomic_write_json(
            os.path.join(root, "world_lore.json"), lore))
        if wrote_lore and isinstance(summary.get("lore"), dict):
            summary["lore"]["provinces"] = copy.deepcopy(lore["provinces"])
            _keep(root, lambda: atomic_write_json(
                os.path.join(root, "world_summary.json"), summary))
    # Saved readers and exported political pages use these same divisions.
    from .codex import build_codex_vault
    from .handbook import build_handbooks
    _keep(root, lambda: build_codex_vault(root, lore, summary))
    _keep(root, lambda: build_handbooks(root, lore, summary))
    _ATTEMPTED[root] = input_stamp(root, _WATCHED)


def regions(world_dir: str, view_id: str, land: np.ndarray) -> dict | None:
    """Pair saved ownership indices with current names, without re-dividing.

    Raster indices refer to the geometry's row order, not the order of names
    in applied lore. Keep that pairing when an author renames a division.
    """
    if view_id not in {"states", "counties"}:
        raise ValueError("political view must be states or counties")
    geometry = provinces.read(world_dir)
    if not geometry:
        return None
    summary = provinces._read(os.path.join(world_dir, "world_summary.json"), {}) or {}
    lore = provinces._read(os.path.join(world_dir, "world_lore.json"), {}) or {}
    settings = (provinces._read(os.path.join(world_dir, "lore_overrides.json"), {}) or {}).get("provinces") or {}
    lore["provinces"] = [dict(row) for row in geometry.get("provinces") or []]
    named = provinces.apply(lore, settings, summary.get("names") or {})
    rows = geometry.get("provinces") or []
    filename, field = provinces.RASTER, "province"
    if view_id == "counties":
        deeper = divisions.read(world_dir)
        rows = next((entry.get("divisions") or [] for entry in (deeper or {}).get("levels") or []
                     if entry.get("level") == 2), [])
        named = divisions.apply(rows, settings, summary.get("names") or {}, lore)
        filename, field = divisions.RASTER, "level2"
    try:
        with np.load(os.path.join(world_dir, filename), allow_pickle=False) as archive:
            grid = np.asarray(archive[field])
    except (OSError, ValueError, KeyError):
        return None
    land = np.asarray(land, dtype=bool)
    if (not rows or grid.shape != land.shape or grid.dtype.kind not in "iu"
            or np.any(grid < -1) or np.any(grid >= len(rows))):
        return None
    grid = np.where(land, grid, -1).astype(np.int32)
    present = set(int(value) for value in np.unique(grid[land]) if value >= 0)
    if not present:
        return None
    by_id = {row["id"]: row for row in named}
    categories = [{"key": "undivided", "label": "Undivided land",
                   "color": "#707869", "value": -1}]
    for index, source in enumerate(rows):
        if index not in present:
            continue
        row = by_id[source["id"]]
        parent = row.get("parent_name") if view_id == "counties" else row.get("realm_name")
        label = str(row["name"]) + (f" · {parent}" if parent else "")
        # Stable colours follow the division's id through renames and changes
        # to other realms, instead of shifting with its place in the key.
        hue = int.from_bytes(hashlib.blake2s(str(row["id"]).encode(), digest_size=4).digest(), "big") / 2**32
        rgb = colorsys.hls_to_rgb(hue, 0.62, 0.55)
        color = "#" + "".join(f"{round(value * 255):02x}" for value in rgb)
        categories.append({"key": str(row["id"]), "label": label,
                           "color": color, "value": index})
    return {"grid": grid, "categories": categories}
