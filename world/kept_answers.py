"""Read answers kept on disk by the saved files they are drawn from.

Opening a world asked for its map catalogue first, and the World map waited
for it: 1.4-1.7 s in a new session on a Quick world, almost all of it the
first imports and parses of the hundred readers behind it, for an answer
that is a pure function of the world's saved files and the running code.
Kept here, a new session reads it back in a few milliseconds.

The default key is every saved file's name, size and content digest under the world
folder, less the folders a read itself writes (hidden caches at any depth,
:data:`SAVED_HIDDEN_FOLDERS` apart, and the projection warps) and ``sky_names.json``, plus the code revision (in an
installed build, a product's own version where it names one:
:data:`PRODUCT_VERSIONS`) and the request's own parts. A save of any file the answer could have read is a new
key, so an answer can be stale only if its reader reads something outside
the world folder; such a reader names it in ``roots``.

A file's digest is read again only when its stamp (size, modification and
change times, inode) moves, and the digests are kept beside the answers by
those stamps. A world copied, restored from a backup or merely touched has
new stamps and the same bytes: its files are read once, and every kept
answer still holds. The key used to be the stamps themselves, so a copied
world rebuilt every answer, its map tiles' river courses among them, and
its first tile waited for them (YT14: 0.9 s of a 1.9 s first tile on an M5
for a Quick world, several times that on a slow CPU-only PC).

The answer is stored as the text the server sends, and parsed back to the
same object: ``json.dumps`` gives back the same bytes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from typing import Any, Callable, Iterable

#: Where the answers are kept: hidden, so the stamp does not see them, and a
#: cache of the world (world/storage.py CACHE_DIRS).
KEPT_DIR = ".kept-answers"
#: Bump to drop every kept answer after a change to how they are kept.
#: 2: keyed by the saved files' contents, not their stamps.
VERSION = 2
#: Written by reads (the Library's search names), never read by a kept
#: answer's reader.
UNSTAMPED_FILES = frozenset({"sky_names.json"})
#: The hidden folders that hold saved work, not a cache: an imported lore
#: batch keeps its pins, edits and relationships here (world/lore_import.py),
#: and the map and the gazetteer read them. Skipped, a note placed on the map
#: stayed off it until some other file of the world was saved.
SAVED_HIDDEN_FOLDERS = frozenset({".import"})

#: ``01_relief@2x.png`` and its record, drawn from the saved fields by a read.
DENSITY_FILE = re.compile(r"@\d+x\.[a-z]+(\.cache\.json)?$")

#: How often a finished build's warm-up tries, and how long it lets the
#: job's last writes settle between tries.
WARM_ATTEMPTS = 4
WARM_SETTLE_SECONDS = 1.0

_LOCK = threading.Lock()
_BUILDING: dict[str, threading.Lock] = {}


#: The content digests of a world's saved files, by stamp: kept with its
#: answers, so a new session (and each map tile worker) reads a copied
#: world's files once between them, not once each.
DIGESTS_FILE = "file-digests.json"
#: Digests this process has read, by path and stamp; cleared when it grows
#: past this many (a library of large worlds opened in one session).
_DIGEST_LIMIT = 200_000
_DIGESTS: dict[tuple, str] = {}
#: Each world's kept digests as last read, by the file's own stamp.
_KEPT_DIGESTS: dict[str, tuple] = {}


def _stamp(stat: os.stat_result) -> tuple:
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino


def _content_digest(path: str, stamp: tuple) -> str:
    """The digest of a file's bytes, read again only when its stamp moves.
    A file that changes while it is read is named by its stamp instead,
    which a later stamp of the settled file never equals."""
    known = _DIGESTS.get((path, stamp))
    if known is not None:
        return known
    try:
        with open(path, "rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        after = _stamp(os.stat(path))
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable:" + ":".join(map(str, stamp))
    if after != stamp:
        return "unsettled:" + ":".join(map(str, after))
    if len(_DIGESTS) >= _DIGEST_LIMIT:
        _DIGESTS.clear()
    _DIGESTS[(path, stamp)] = digest
    return digest


def _digests_path(base: str) -> str:
    return os.path.join(base, KEPT_DIR, DIGESTS_FILE)


def _load_kept_digests(base: str) -> dict:
    """``{relative path: [size, mtime, ctime, inode, digest]}`` kept for a
    world, or nothing."""
    path = _digests_path(base)
    try:
        stamp = _stamp(os.stat(path))
    except OSError:
        return {}
    held = _KEPT_DIGESTS.get(base)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        with open(path, "r", encoding="utf-8") as handle:
            rows = json.load(handle)
    except (OSError, ValueError):
        rows = {}
    if not isinstance(rows, dict):
        rows = {}
    _KEPT_DIGESTS[base] = (stamp, rows)
    return rows


def _keep_digests(base: str, rows: dict) -> None:
    from .windows_safe import atomic_write_text
    path = _digests_path(base)
    # Only beside answers already kept: they are what the digests serve, and
    # a world moved or put in the Trash meanwhile gets no folder back.
    if not os.path.isdir(os.path.dirname(path)):
        return
    try:
        atomic_write_text(path, json.dumps(rows, separators=(",", ":"), sort_keys=True))
        _KEPT_DIGESTS[base] = (_stamp(os.stat(path)), rows)
    except OSError:
        pass


def _content_rows(base: str, rows: list, *, complete: bool = True) -> list:
    """Each stamped file of a world as its name, size and content digest,
    reusing the digests kept for the world where a file's stamp still
    matches, and keeping any read afresh."""
    kept_rows = _load_kept_digests(base)
    fresh = {}
    out = []
    for path, size, mtime, ctime, inode in rows:
        name = os.path.relpath(path, base)
        stamp = (size, mtime, ctime, inode)
        known = kept_rows.get(name)
        if isinstance(known, list) and len(known) == 5 and tuple(known[:4]) == stamp:
            digest = known[4]
            _DIGESTS.setdefault((path, stamp), digest)
        else:
            digest = _content_digest(path, stamp)
            if len(digest) == 64:
                fresh[name] = [*stamp, digest]
        out.append((name, size, digest))
    # A renderer can reuse the digest index, but a partial inventory must
    # neither prune unrelated entries nor write during a speculative build.
    if fresh and complete:
        present = {row[0] for row in out}
        merged = {name: row for name, row in kept_rows.items() if name in present}
        merged.update(fresh)
        _keep_digests(base, merged)
    return out


def _tree(path: str, top: bool, rows: list) -> None:
    try:
        entries = sorted(os.scandir(path), key=lambda entry: entry.name)
    except FileNotFoundError:
        return
    # The viewer's warped copies of saved sheets (world/presentation.py
    # ``projected_cache_path``): written by the reads that open a world.
    warps = os.path.basename(os.path.dirname(path)) == "projections"
    # The sheets drawn for a screen's density (world/upsample.py
    # ``ScaledSource``, world/sheet_density.py):
    # drawn by the first open, they were a change to the world, so the map
    # catalogue built beside them was thrown away and built again next time.
    densities = os.path.basename(path) == "projection_sources"
    for entry in entries:
        name = entry.name
        # Hidden names are caches and work in progress at any depth: a
        # continent's drawn tiles (continents/<n>/.tile_cache), its Trash,
        # a save's temporary file. A tile drawn used to be a new key for
        # every kept answer of the world, its map catalogue among them.
        if (name.startswith(".") and name not in SAVED_HIDDEN_FOLDERS) \
                or (top and name in UNSTAMPED_FILES):
            continue
        if warps and name.startswith("presentation"):
            continue
        if densities and DENSITY_FILE.search(name):
            continue
        try:
            # Files only: a folder a read makes for its own output (a
            # projection's warps) is not a change to the world.
            if entry.is_dir(follow_symlinks=False):
                _tree(entry.path, False, rows)
                continue
            stat = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        rows.append((entry.path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino))


def files_stamp(world_dir: str, roots: Iterable[str] = (), *,
                inputs: tuple[str, ...] | None = None) -> str:
    """One digest of every saved file's name, size and content under
    ``world_dir`` (and of each of ``roots``: a file, or a folder whole), as
    described above. A renderer with a closed set of inputs can restrict
    the world scan to those files. Only files whose stamps moved are read."""
    base = os.path.realpath(world_dir)
    found: list = []
    if inputs is None:
        _tree(base, True, found)
    else:
        for name in inputs:
            path = os.path.join(base, name)
            try:
                found.append((path, *_stamp(os.stat(path))))
            except FileNotFoundError:
                continue
    rows: list = _content_rows(base, found, complete=inputs is None)
    for root in roots:
        rows.append((root, "root"))
        outside: list = []
        if os.path.isdir(root):
            _tree(os.path.realpath(root), False, outside)
        else:
            try:
                stat = os.stat(root)
                outside.append((root, *_stamp(stat)))
            except FileNotFoundError:
                pass
        for path, size, mtime, ctime, inode in outside:
            rows.append((os.path.relpath(path, base), size,
                         _content_digest(path, (size, mtime, ctime, inode))))
    text = json.dumps(rows, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_settings() -> str:
    """The compute settings beside the library (world/performance.py), a
    root of every answer whose reader runs the compiled kernels."""
    from .paths import data_root
    from .performance import FILENAME
    return os.path.join(data_root(), FILENAME)


def _code_revision() -> str:
    from .render_cache import app_revision
    return app_revision()


#: Answers that name the version of what makes them. An installed build
#: keys these on their version and the release line instead of the whole
#: code revision, which every update changes: the first map after each
#: update made the catalogue and the tile source again, about 6 s against
#: 1.6 s (docs/PERFORMANCE.md). A source checkout keeps the code revision,
#: where code changes between commits without a bump.
#:
#: Bump a product's last number in a patch release whose change alters the
#: answer for the same saved files. A new release line (1.3 -> 1.4) drops
#: them all. The catalogue's first two numbers are world/map_catalog.py's
#: schema versions (a test holds them together); the tile source's own
#: version (world/map_tiles.py ``SOURCE_PARTS_VERSION``) is in its parts.
PRODUCT_VERSIONS: dict[str, tuple] = {
    "maps": (42, 2, 1),
    "map-tile-source": (1,),
    "map-tile-ground": (1,),
}


def _revision(name: str) -> Any:
    """What of the running code an answer's key holds (above)."""
    version = PRODUCT_VERSIONS.get(name)
    if version is None or not getattr(sys, "frozen", False):
        return _code_revision()
    from .build_stamp import release_line
    return ["product-v1", list(version), release_line()]


def _path(world_dir: str, name: str, parts: Any) -> str:
    request = hashlib.sha256(json.dumps([name, parts], sort_keys=True,
                                        default=str).encode("utf-8")).hexdigest()[:16]
    return os.path.join(world_dir, KEPT_DIR, f"{name}-{request}.json")


def _key(stamp: str, name: str, parts: Any) -> str:
    return hashlib.sha256(json.dumps([VERSION, _revision(name), name, parts, stamp],
                                     sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _read(path: str, key: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            if handle.readline().rstrip("\n") != key:
                return None
            return json.loads(handle.read())
    except (OSError, ValueError):
        return None


def _write(path: str, key: str, text: str) -> None:
    from .windows_safe import atomic_write_text
    try:
        # Never makedirs: a world moved or put in the Trash meanwhile must
        # not be made again as a folder holding only this.
        try:
            os.mkdir(os.path.dirname(path))
        except FileExistsError:
            pass
        atomic_write_text(path, f"{key}\n{text}")
    except OSError:
        # A world on a read-only disk is answered as before, just not kept.
        pass


def kept(world_dir: str, name: str, build: Callable[[], Any], *, parts: Any = None,
         roots: Iterable[str] = ()) -> Any:
    """``build()``, or the answer it gave for the same saved files.

    ``name`` and ``parts`` (anything JSON names: the world id, a query)
    say which answer; ``roots`` are files and folders outside the world its
    reader also reads. Two requests for an answer not yet kept build it once: the
    second waits for the first. An answer the files moved under while it
    was built is handed out but not kept. A kept answer comes back as
    JSON parsed it: lists for tuples, string keys, null for non-finite
    numbers, which the server sends as the same text.
    """
    from .manifest import json_safe
    roots = tuple(str(root) for root in roots)
    path = _path(world_dir, name, parts)
    with _LOCK:
        building = _BUILDING.setdefault(path, threading.Lock())
    with building:
        stamp = files_stamp(world_dir, roots)
        key = _key(stamp, name, parts)
        answer = _read(path, key)
        if answer is not None:
            return answer
        answer = build()
        # The text the server sends (studio.py ``_send_json``).
        text = json.dumps(json_safe(answer), allow_nan=False)
        if files_stamp(world_dir, roots) == stamp:
            _write(path, key, text)
        return answer


def read_kept(world_dir: str, name: str, *, parts: Any = None,
              roots: Iterable[str] = ()) -> Any:
    """The answer ``kept`` would read back now, or None when none is kept;
    never builds one."""
    roots = tuple(str(root) for root in roots)
    path = _path(world_dir, name, parts)
    if not os.path.isfile(path):
        return None
    return _read(path, _key(files_stamp(world_dir, roots), name, parts))


def held(world_dir: str, name: str, *, parts: Any = None, roots: Iterable[str] = ()) -> bool:
    """Whether the answer ``kept`` would read back now is kept."""
    roots = tuple(str(root) for root in roots)
    path = _path(world_dir, name, parts)
    key = _key(files_stamp(world_dir, roots), name, parts)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.readline().rstrip("\n") == key
    except OSError:
        return False


#: The entry of a kept array bundle that holds its key.
ARRAYS_KEY = "__kept_key__"


def _arrays_path(world_dir: str, name: str, parts: Any) -> str:
    return _path(world_dir, name, parts)[:-len(".json")] + ".npz"


def _read_arrays(path: str, key: str) -> dict | None:
    import numpy as np
    try:
        with np.load(path, allow_pickle=False) as data:
            if ARRAYS_KEY not in data.files or str(data[ARRAYS_KEY]) != key:
                return None
            return {name: data[name] for name in data.files if name != ARRAYS_KEY}
    except (OSError, ValueError, KeyError, EOFError):
        return None


def _write_arrays(path: str, key: str, arrays: dict) -> None:
    import io
    import numpy as np
    from .windows_safe import atomic_write_bytes
    buffer = io.BytesIO()
    # Deflated: half the disk (3.6 MB against 7.6 MB for a Quick world's
    # tile source) for 7 ms more a read.
    np.savez_compressed(buffer, **{ARRAYS_KEY: np.asarray(key)}, **arrays)
    try:
        # Never makedirs, as ``_write``.
        try:
            os.mkdir(os.path.dirname(path))
        except FileExistsError:
            pass
        atomic_write_bytes(path, buffer.getvalue())
    except OSError:
        pass


def read_input_arrays(world_dir: str, name: str, inputs: tuple[str, ...]) -> dict | None:
    """Read a renderer's kept grids without writing on a miss.

    A speculative rebuild can render against unpublished inputs. Only its
    successful warm-up may replace the previous world's answer.
    """
    path = _arrays_path(world_dir, name, None)
    if not os.path.isfile(path):
        return None
    return _read_arrays(path, _key(files_stamp(world_dir, inputs=inputs), name, None))


def _arrays_key(world_dir: str, name: str, parts: Any, roots: tuple,
                inputs: tuple[str, ...] | None, also: Callable[[], Any] | None) -> str:
    stamp = files_stamp(world_dir, roots, inputs=inputs)
    if also is not None:
        stamp = json.dumps([stamp, also()], sort_keys=True, default=str)
    return _key(stamp, name, parts)


def kept_arrays(world_dir: str, name: str, build: Callable[[], dict], *, parts: Any = None,
                roots: Iterable[str] = (), inputs: tuple[str, ...] | None = None,
                also: Callable[[], Any] | None = None) -> dict:
    """``build()``'s named arrays, or the ones it gave for the same saved files.

    As ``kept``, for an answer that is arrays rather than JSON (a drawing's
    working fields): kept as an ``.npz`` beside the JSON answers, under
    the same key, and read back with the same dtypes and values. ``also``
    names an input that is part of a file, beside whole ``inputs``.
    """
    import numpy as np
    roots = tuple(str(root) for root in roots)
    path = _arrays_path(world_dir, name, parts)
    with _LOCK:
        building = _BUILDING.setdefault(path, threading.Lock())
    with building:
        key = _arrays_key(world_dir, name, parts, roots, inputs, also)
        arrays = _read_arrays(path, key)
        if arrays is not None:
            return arrays
        arrays = {field: np.asarray(value) for field, value in build().items()}
        if _arrays_key(world_dir, name, parts, roots, inputs, also) == key:
            _write_arrays(path, key, arrays)
        return arrays


def arrays_held(world_dir: str, name: str, *, parts: Any = None,
                roots: Iterable[str] = (), inputs: tuple[str, ...] | None = None,
                also: Callable[[], Any] | None = None) -> bool:
    """Whether the bundle ``kept_arrays`` would read back now is kept.

    Only the bundle's key is read, not its arrays: asking used to decode
    the whole of a Quick world's tile source (about 100 MB at its peak)
    to say yes."""
    import numpy as np
    roots = tuple(str(root) for root in roots)
    key = _arrays_key(world_dir, name, parts, roots, inputs, also)
    try:
        with np.load(_arrays_path(world_dir, name, parts), allow_pickle=False) as data:
            return ARRAYS_KEY in data.files and str(data[ARRAYS_KEY]) == key
    except (OSError, ValueError, KeyError, EOFError):
        return False


def map_catalog(world_id: str, world_dir: str, *, opening: bool = False) -> dict:
    """The World map's catalogue (world/map_catalog.py), kept."""

    def build() -> dict:
        # Imported only to make it: the catalogue's readers bring Matplotlib
        # and the render stack, which a kept answer read back needs none of
        # (a new session's first open spent 0.2 s importing them).
        from .manifest import shared_reads
        from .map_catalog import build_map_catalog

        # Its readers ask for the same saved files again and again.
        with shared_reads():
            return build_map_catalog(world_id, world_dir)

    if opening:
        path = _path(world_dir, "maps", world_id)
        if os.path.isfile(path):
            key = _key(files_stamp(world_dir), "maps", world_id)
            answer = _read(path, key)
            if answer is not None:
                return answer

        from .manifest import shared_reads
        from .map_catalog import build_opening_map_catalog

        # A partial record never occupies the slot for the complete catalogue.
        with shared_reads():
            answer = build_opening_map_catalog(world_id, world_dir)
        if answer is not None:
            return answer

    return kept(world_dir, "maps", build, parts=world_id)


def _keep_settled(world_id: str, world_dir: str,
                  log: Callable[[str], None] | None = None) -> None:
    """Keep the catalogue and the tiles' source of a world written whole."""
    from .map_tiles import keep_source
    # The job's last writes (its record, the Library's card and index) can
    # land while the catalogue is made, and an answer the files moved under
    # is not kept: it is made again, from warm readers, once they settle.
    for attempt in range(WARM_ATTEMPTS):
        try:
            map_catalog(world_id, world_dir)
        except Exception as exc:  # noqa: BLE001 - a warm-up never fails a build
            if log:
                log(f"[open] the map catalogue was not kept ahead of the first open: {exc}")
            return
        # The source the World map's tiles are drawn from, which a
        # session's first tile waited for (world/map_tiles.py).
        try:
            tiles = keep_source(world_dir)
        except Exception as exc:  # noqa: BLE001
            if log:
                log(f"[open] the map tiles' source was not kept ahead of the first open: {exc}")
            tiles = True
        if not os.path.isdir(world_dir):
            return
        if held(world_dir, "maps", parts=world_id) and tiles:
            break
        time.sleep(WARM_SETTLE_SECONDS)


def keep_catalogue_when_quiet(world_dir: str) -> threading.Thread:
    """Keep the map catalogue of a world whose library has just been written,
    on a thread, once the server is quiet: its next open reads it back.
    Before, a new world's second open made it again, and a refined one's."""

    def keep() -> None:
        world_id = os.path.basename(os.path.realpath(world_dir))
        for _attempt in range(WARM_ATTEMPTS):
            # The job that wrote the library lets go of its memory just after.
            if _idle_open(world_dir):
                break
            time.sleep(WARM_SETTLE_SECONDS)
        else:
            return
        try:
            map_catalog(world_id, world_dir)
        except Exception as exc:  # noqa: BLE001 - the next open makes it itself
            print(f"[open] the map catalogue was not kept for the next open: {exc}")

    thread = threading.Thread(target=keep, name="cartovox-catalogue", daemon=True)
    thread.start()
    return thread


def warm(world_id: str, world_dir: str, log: Callable[[str], None] | None = None) -> None:
    """Keep the answers a world's first open waits for, once it is built.

    Run on a thread beside the finished job: an open that asks meanwhile
    waits for this answer rather than building it again.
    """
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return
    from .map_tiles import keep_source
    from .publication_work import writing
    if writing(world_dir):
        # The library's writer moves the world's files until it is done, so
        # no catalogue made now is kept: up to four were, 3 s of one core
        # each on a Quick world, beside the author's first look at the map.
        # The server keeps one after it (keep_catalogue_when_quiet). What
        # the tiles are drawn from is final.
        try:
            keep_source(world_dir)
        except Exception as exc:  # noqa: BLE001 - the first tile makes it itself
            if log:
                log(f"[open] the map tiles' source was not kept ahead of the first open: {exc}")
    else:
        _keep_settled(world_id, world_dir, log)
    if not os.path.isdir(world_dir):
        return
    # The World map's tile workers take the new world while the author reads
    # the finished notice: its first zoom finds the source loaded and its
    # opening view drawn (world/map_tile_pool.py).
    from .map_tile_pool import target
    target(world_dir)
    # The first Gazetteer index needs named surface and underground places.
    # Both have fingerprinted on-disk answers. Keep them in the existing
    # post-build job, after the opening map has been handed to its workers.
    from .document_lock import document_lock
    from .manifest import shared_reads
    from .underworld import world_underworld
    from . import hazard_maps
    import numpy as np
    try:
        with document_lock(world_dir, timeout=0, shared=True), shared_reads():
            if os.path.isfile(os.path.join(world_dir, "world_data.npz")):
                world_underworld(world_dir)
                # A capital or sea dossier also reports storm passages. Older
                # and planar worlds can lack the saved seasonal inputs.
                with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
                    has_cyclones = hazard_maps.available(data.files, "tropical_cyclones")
                if has_cyclones:
                    hazard_maps.keep_cyclones(world_dir)
    except Exception as exc:  # noqa: BLE001 - the Gazetteer can measure these on demand
        if log:
            log(f"[open] Gazetteer readings were not kept ahead of the first open: {exc}")


def warm_in_background(world_id: str, world_dir: str,
                       log: Callable[[str], None] | None = None) -> threading.Thread:
    thread = threading.Thread(target=warm, args=(world_id, world_dir, log),
                              name=f"kept-answers-{world_id}", daemon=True)
    thread.start()
    return thread


#: How long the server is quiet after an open before the tile source is
#: kept, and the longest it waits for that.
OPEN_QUIET_SECONDS = 1.0
OPEN_QUIET_LIMIT_SECONDS = 30.0


def _idle_open(world_dir: str, limit: float = OPEN_QUIET_LIMIT_SECONDS) -> bool:
    from .low_memory import PROFILE, saved_profile
    from .server_activity import wait_for_quiet
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return False
    if saved_profile(world_dir) == PROFILE:
        return False
    if not wait_for_quiet(OPEN_QUIET_SECONDS, limit):
        return False
    # Not beside a build, an export or a render: they want the memory.
    from .jobs import MEMORY_GATE, REGISTRY
    if MEMORY_GATE.occupant() is not None or REGISTRY.active_snapshot():
        return False
    return True


def warm_dossiers_when_quiet(world_dir: str, log: Callable[[str], None] | None = None) -> None:
    """Prime shared readers, never individual pages, after the map settles.

    Reuse the readers' own file stamps and eviction limits. Release the shared
    lock between readings so an edit can proceed, and yield to new work.
    """
    # A busy first open can still be serving the map at 30 seconds.
    # Give that first quiet interval longer, without starting beside it.
    if not _idle_open(world_dir, limit=90.0):
        return
    from .field_source import WorldFieldSource
    from . import food_web, foodways, gazetteer, hazard_maps
    from .document_lock import document_lock
    from .manifest import shared_reads

    try:
        # Read just the headers. A large world's global grids belong to an
        # explicit request, as do the grids on a Low memory build.
        fields = WorldFieldSource(world_dir).shapes()
        land = fields.get("land", ())
        if len(land) != 2 or land[0] * land[1] > 1_000_000:
            return
        readers = [lambda folder: food_web.presence(folder, only=foodways.WILD_IDS),
                   lambda folder: gazetteer._World(folder).chronicle_events,
                   lambda folder: gazetteer._World(folder).routes_by_endpoint,
                   gazetteer.warm_place_cells]
        for view, read in (("storm_climate", hazard_maps.storms),
                           ("tropical_cyclones", hazard_maps.keep_cyclones),
                           ("seismic_hazard", hazard_maps.seismic),
                           ("tsunami_exposure", hazard_maps.tsunami),
                           ("snow_depth", hazard_maps.snow),
                           ("monsoon", hazard_maps.monsoon)):
            if hazard_maps.available(fields, view):
                readers.append(read)
        for read in readers:
            if not _idle_open(world_dir):
                break
            with document_lock(world_dir, timeout=0, shared=True), shared_reads():
                read(world_dir)
    except Exception as exc:  # noqa: BLE001 - the first page can read on demand
        if log:
            log(f"[open] dossier readings were not primed: {exc}")


def keep_tile_source_when_quiet(world_dir: str,
                                log: Callable[[str], None] | None = None,
                                *, load: bool = False) -> None:
    """Keep the tile source's drawn parts, if they are not, once the server
    has been quiet a moment after a world's open (studio_routes/library.py
    ``warm_open``).

    A finished build keeps them; a world first opened after an update (a
    new code revision) has none, and its first realms tile made them, about
    1.5 s on a Quick world. Never for a Low memory world: making them peaks
    near 100 MB at Quick. Nothing is held in memory afterwards, unless
    ``load``: the server draws the tiles itself (no tile workers,
    world/map_tile_pool.py) and loads the source now for the first tile.
    """
    if not _idle_open(world_dir):
        return
    from .map_tiles import keep_source, source_parts_held, warm_source
    try:
        if load and os.path.isdir(world_dir):
            from .map_tile_pool import PRIMED_LEVELS
            warm_source(world_dir, PRIMED_LEVELS)
        elif os.path.isdir(world_dir) and not source_parts_held(world_dir):
            keep_source(world_dir)
    except Exception as exc:  # noqa: BLE001 - the first tile makes them itself
        if log:
            log(f"[open] the map tiles' source was not kept after the open: {exc}")
