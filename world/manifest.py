"""Durable identity, revision, and atomic-write helpers for saved worlds.

The rendered files at the root of a world directory remain the active working
copy for compatibility with the existing Studio.  ``world.json`` is the source
of truth, while ``revisions/`` records immutable metadata and the small
authoritative data files needed to understand or restore an earlier state.

Large raster exports are deliberately not copied into every revision.  They are
derived artifacts and can be rebuilt from a revision's config, seeds, overrides,
and canon.  This keeps revision creation fast enough to happen on every edit.

Each distinct file content is stored once, as ``revisions/objects/<sha256>``;
a revision folder holds only its ``revision.json``, which names the digest of
every file it captured. Most edits change one small file, and a revision used
to keep a fresh copy of the 13 MB world summary every time. Folders written
before the store still hold their files, and restore reads either layout.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import os
import re
import hashlib
import io
import shutil
import stat
import tempfile
import threading
import time
from collections.abc import Mapping
from typing import Any, Dict, Iterable, Optional

from .ui_text import Joined, Text
from .windows_safe import WINDOWS, files_equal, open_shared, replace_file


SCHEMA_VERSION = 1
MANIFEST_NAME = "world.json"
REVISION_DIR = "revisions"

# Files that define a world rather than merely render it.  These are copied into
# each revision so an edit can always be diagnosed and replayed.
AUTHORITATIVE_FILES = (
    "sky_scenario.json",
    # The author's own stars and constellations (world/sky_constellations.py).
    "sky_constellations.json",
    "stellar_neighbourhood.json",
    # The author's choices for the maps of moons and planets (world/body_maps.py).
    "body_maps.json",
    "world_config.json",
    "world_summary.json",
    "world_lore.generated.json",
    "world_names.generated.json",
    "name_sites.json",
    "world_naming_baseline.json",
    "world_name_reconciliation.json",
    "rebuild_place_history.json",
    "world_canon_reconciliation.json",
    "world_lore.json",
    "lore_overrides.json",
    "overrides.json", "rock_overrides.json",
    # The author's own deposits and kinds (world/deposit_edits.py).
    "deposit_edits.json",
    # The author's edits to the Underworld (world/underworld_edits.py).
    "underworld_edits.json",
    # Which island moves the saved places were last carried through
    # (world/island_moves.py).
    "island_moves.json",
    "world_brief.json",
    "workshop_shape.json",
    "name_choices.json",
    "lexicon.json",
    "name_registry.json",
    "entity_identities.json",
    "identity_review.json",
    "terrain_import.json",
    "terrain_datum_migration.json",
    "terrain_preservation.npz",
    "source_terrain_snapshot.npz",
    "source_terrain_snapshot.npz.tectonics.npz",
    "source_terrain_snapshot.npz.mountains.npz",
    "terrain_import_recipe.json",
    "world_reproduction.json",
    "simulation_health.json",
    "campaigns.json",
    "roll_tables.json",
    # The ties the author drew in the web of relations (world/author_relations.py).
    "relations.json",
    # The cultures' calendars (world/calendar_designer.py).
    "calendars.json",
    # The game master's hex key (world/hex_key.py) and bestiary (world/bestiary.py).
    "hex_keys.json",
    "dynasties.json",
    "timeline_links.json",
    "vector_edits.json",
    "tokens.json",
    "bestiary.json",
    "world_hotspots.json",
    "map_measurements.json",
    # The author's own regions and edits to the natural ones (world/own_regions.py).
    "own_regions.json",
    # The author's tour of saved views (world/world_tour.py).
    "world_tour.json",
    "map_sketches.json",
    # The author's story canvases (world/story_canvas.py).
    "story_canvases.json",
    "regional_projects.json",
    "historical_map.json",
    # A ruined or recovering home (world/home_fate.py). The saved ground stays
    # in world_data.npz; this file is the fate the pictures read.
    "home_fate.json",
    # The author's Living History pins (world/history_pins.py); the run itself
    # (history_run.json) is rebuildable and stays out.
    "history_pins.json",
    # How the history's years are written in the world's calendar
    # (world/calendar_eras.py); absent until the author sets one.
    "calendar_eras.json",
    # The author's lettering corrections on the atlas plates
    # (world/atlas_label_edits.py).
    "atlas_label_edits.json",
    # And to the plates themselves (world/atlas_plate_edits.py).
    "atlas_plate_edits.json",
    # The Empire Builder's committed runs (studio_routes/empire_sim.py); their
    # Compendium pages live under codex/Empire Chronicles/.
    "empire_vaults.json",
)


def saved_world_stamp(world_dir: str) -> tuple:
    """Invalidate derived climate views when saved arrays or config change."""
    from .freshness import input_stamp
    return input_stamp(world_dir, ("world_data.npz", "world_config.json"))


def utc_timestamp() -> int:
    return int(time.time())


def json_safe(value: Any) -> Any:
    """Replace non-finite floats with null, recursively.

    Python writes NaN and Infinity as bare tokens, which are not valid JSON.
    Python reads them back happily, so a corrupt number can round-trip through
    a saved world unnoticed and only fail in the browser, where ``JSON.parse``
    rejects the whole document rather than the one bad field.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


class UnreadableProjectFile(RuntimeError):
    """A project file exists but cannot be parsed.

    Raised instead of silently substituting an empty document: an unreadable
    overrides file that loads as "no edits" is one save away from erasing the
    real ones.  ``path`` names the file so a route can say which one.
    """

    def __init__(self, path: str, reason: str) -> None:
        self.path = str(path)
        self.reason = str(reason)
        name = os.path.basename(self.path)
        super().__init__(
            f"{name} could not be read ({self.reason}). CartoVox will not "
            f"replace it with an empty file; repair or remove {name} in the "
            "world folder, then try again.")


def preserve_unreadable_json(path: str) -> Optional[str]:
    """Move an unparseable JSON file aside and return its new name.

    Called before a save overwrites a project file.  A readable file, or a
    missing one, is left alone and ``None`` is returned.  The copy is kept
    beside the original with an ``.unreadable-<utc stamp>`` suffix so nothing
    an author wrote is destroyed by the write that follows.
    """
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            json.load(handle)
        return None
    except (OSError, ValueError):
        pass
    return set_aside(path)


def set_aside(path: str) -> str:
    """Move a project file aside, keeping it beside the original with an
    ``.unreadable-<utc stamp>`` suffix, and return its new name."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    aside = f"{path}.unreadable-{stamp}"
    counter = 1
    while os.path.exists(aside):
        counter += 1
        aside = f"{path}.unreadable-{stamp}-{counter}"
    replace_file(path, aside)
    return aside


class _MadeWhenRead(Mapping):
    """Archive members, each a value or a call that makes it, made when read.

    A world's archive is mostly float32 copies of float64 fields (150 MB at
    Quick, 600 at Full). Made all at once they sat beside the fields until
    the archive was written; made when read, one member's copy lives while
    it is checked, written or indexed, and the call makes the same array
    each time.
    """

    def __init__(self, members: Dict[str, Any]) -> None:
        self._members = members

    def __getitem__(self, key: str) -> Any:
        value = self._members[key]
        return value() if callable(value) else value

    def __iter__(self):
        return iter(self._members)

    def __len__(self) -> int:
        return len(self._members)


def atomic_savez_compressed(path: str, *, wait_for_readers: bool = False, **arrays: Any) -> None:
    """Write a ``.npz`` archive without ever truncating the one on disk.

    A member may be given as a call that makes it (``name=lambda: ...``):
    it is made each time it is read and let go after (``_MadeWhenRead``).

    ``np.savez_compressed`` on the live path opens it for writing first, so a
    ``MemoryError`` part-way through leaves a short archive whose central
    directory lists only the members that fit -- a file ``np.load`` opens
    happily and the health check then scores as a world.  The archive is
    written to a temporary file beside the target and renamed over it only
    once every member is on disk.
    """
    staged = StagedArchive(path, arrays)
    staged.publish(wait_for_readers=wait_for_readers)


STAGED_PREFIX = ".tmp-staged-"


def clear_staged(world_dir: str) -> None:
    """Take away the archives a build that was killed had staged there."""
    for name in os.listdir(world_dir):
        if name.startswith(STAGED_PREFIX):
            try:
                os.unlink(os.path.join(world_dir, name))
            except OSError:
                pass


class StagedArchive:
    """An archive written whole beside its target, not yet in its place.

    A local rebuild compresses its archive while it is still naming the
    world (world/override.py), and puts it in place at the commit point;
    everything else does both at once (:func:`atomic_savez_compressed`).
    ``checked=False`` leaves a generated world's validation to its caller,
    which must have it before the world is said to be finished.
    """

    def __init__(self, path: str, arrays: Dict[str, Any], *, checked: bool = True):
        if any(callable(value) for value in arrays.values()):
            arrays = _MadeWhenRead(arrays)
        self.path = path
        self._tmp = None
        self.index = None
        world_data = os.path.basename(path) == "world_data.npz"
        # New generation archives explicitly declare their complete field contract.
        # Validate before creating a temporary file or touching the previous save.
        # Other small NPZ files and unversioned legacy fixtures retain their format.
        if checked and world_data and "archive_schema_version" in arrays:
            from .scientific_validation import require_valid_generated_archive
            require_valid_generated_archive(arrays)

        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        fd, self._tmp = tempfile.mkstemp(prefix=".tmp-" if checked else STAGED_PREFIX,
                                         suffix=".npz", dir=parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                savez_compressed(handle, arrays)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            self.discard()
            raise
        if world_data:
            # The build's checkpoints index this archive; they take the index
            # from the arrays in hand rather than inflating the file again.
            from .stage_checkpoint import archive_index
            try:
                self.index = archive_index(arrays)
            except (MemoryError, ValueError, TypeError):
                pass

    def publish(self, *, wait_for_readers: bool = False) -> None:
        tmp, path = self._tmp, self.path
        try:
            if files_equal(tmp, path):
                os.unlink(tmp)
            elif wait_for_readers and WINDOWS:
                # A background rebuild swaps only after live HTTP readers have
                # released their handles, including file downloads in progress.
                from .folder_access import moving
                with moving(os.path.dirname(os.path.abspath(path))):
                    replace_file(tmp, path)
            else:
                replace_file(tmp, path)
        except BaseException:
            self.discard()
            raise
        self._tmp = None
        if self.index is not None:
            from .stage_checkpoint import remember_index
            remember_index(path, self.index)

    def discard(self) -> None:
        """Take away what was never put in place."""
        tmp, self._tmp = self._tmp, None
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


#: Members compressed at once beside the one being written (``write_deflated``),
#: at most; never more than the machine has cores.
DEFLATE_WORKERS = 8
#: What one of them may hold: two members raw and compressed, at Full.
DEFLATE_BYTES_PER_WORKER = 32 * 1024 ** 2


class _Recorded:
    """A member written to its own compressor on a worker thread: each write,
    what the compressor gave for it and what it gave at the end."""

    def __init__(self, compressor):
        self._compressor = compressor
        self.writes = []
        self.outputs = []
        self.tail = b""

    def write(self, data) -> int:
        data = bytes(data)
        self.writes.append(data)
        self.outputs.append(self._compressor.compress(data))
        return len(data)

    def __call__(self, sink) -> None:
        for data in self.writes:
            sink.write(data)

    @classmethod
    def verified(cls, data, compressed):
        record = cls(None)
        record.writes = [data]
        record.outputs = [compressed]
        return record

    def finish(self) -> "_Recorded":
        self.tail = self._compressor.flush()
        self._compressor = None
        return self


class _Replayed:
    """The compressor zipfile is handed for a member compressed beforehand:
    each write gets what the member's own compressor gave for it."""

    def __init__(self, recorded: _Recorded):
        self._outputs = iter(recorded.outputs)
        self._tail = recorded.tail

    def compress(self, _data) -> bytes:
        return next(self._outputs)

    def flush(self) -> bytes:
        return self._tail


def write_deflated(archive, members) -> None:
    """Write ``members`` to a deflating ``zipfile.ZipFile``, compressed side by side.

    ``members`` yields ``(open_member, fill)`` in archive order:
    ``open_member()`` opens the member's write handle on ``archive`` as the
    plain writer would, and ``fill(handle)`` writes its content. Each member
    is first filled into its own compressor (the one zipfile would make for
    it) on a worker thread, then written by its handle with each write given
    what that compressor gave it, so the archive is byte for byte the one
    filling each handle in turn writes. A few members are compressed ahead
    of the one being written. zlib lets go of the interpreter: a Full
    world's data and saved ground compress in a fraction of the time.
    """
    import zipfile
    from collections import deque
    from .generation_performance import SidePool

    from .generation_performance import current_limit

    make_compressor = getattr(zipfile, "_get_compressor", None)
    # Member by member with a zipfile without it, and in a Low memory build,
    # which does one thing at a time.
    if make_compressor is None or current_limit() <= 1:
        for open_member, fill in members:
            with open_member() as handle:
                fill(handle)
        return

    def record(fill):
        if isinstance(fill, _Recorded):
            return fill
        recorded = _Recorded(make_compressor(archive.compression, archive.compresslevel))
        fill(recorded)
        return recorded.finish()

    def write(open_member, recorded):
        recorded = recorded.result()
        with open_member() as handle:
            if getattr(handle, "_compressor", None) is None:
                for data in recorded.writes:
                    handle.write(data)
                return
            handle._compressor = _Replayed(recorded)
            for data in recorded.writes:
                handle.write(data)

    # Each worker has about two members in hand, raw and compressed: a Full
    # world's largest are 8 MB planes. A machine without that to spare
    # beyond the build's reserve compresses with fewer, or member by member.
    from .generation_performance import artwork_workers
    workers = artwork_workers(DEFLATE_WORKERS, DEFLATE_BYTES_PER_WORKER)
    if workers <= 1:
        for open_member, fill in members:
            with open_member() as handle:
                fill(handle)
        return
    with SidePool(max_workers=workers, thread_name_prefix="deflate") as pool:
        ahead: deque = deque()
        for open_member, fill in members:
            ahead.append((open_member, pool.submit(record, fill)))
            if len(ahead) > 2 * workers:
                write(*ahead.popleft())
        while ahead:
            write(*ahead.popleft())


def savez_compressed(handle, arrays: Dict[str, Any]) -> None:
    """``np.savez_compressed(handle, **arrays)``, byte for byte, with the
    members compressed side by side (:func:`write_deflated`)."""
    import zipfile
    import numpy as np
    from numpy.lib import format as npy_format

    def members(archive):
        for key, value in arrays.items():
            value = np.asanyarray(value)
            # As numpy writes each member: always zip64 (numpy gh-10776).
            yield ((lambda name=key + ".npy": archive.open(name, "w", force_zip64=True)),
                   (lambda sink, value=value: npy_format.write_array(sink, value, allow_pickle=True)))

    with zipfile.ZipFile(handle, mode="w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=1, allowZip64=True) as archive:
        write_deflated(archive, members(archive))


#: Levels of containers :func:`dump_json` lays out itself; everything
#: deeper is one call of the compiled encoder, except a list of at least
#: ``_JSON_PIECE_ITEMS`` dicts, which is laid out at any depth.
_JSON_PIECE_DEPTH = 2
_JSON_PIECE_ITEMS = 32


def _json_pieces(value: Any, encoder: json.JSONEncoder, indent: Optional[str], level: int, depth: int):
    """The text ``json.dump`` writes for ``value``, a piece at a time.

    The two outer levels of dicts and lists of containers, and any long list
    of dicts (a world's markets, a graph's reaches), are laid out here exactly
    as the encoder lays them out, and what they hold is encoded whole by the
    compiled encoder. ``json.dump`` itself always takes the pure-Python
    encoder, a generator step per value, which was most of the cost of writing
    a world summary; one ``dumps`` of the whole document is fast but holds the
    whole text at once, and so would a piece holding most of it.
    """
    if (type(value) in (dict, list, tuple) and value
            and (type(value) is dict and depth > 0 and all(type(key) is str for key in value)
                 or type(value) is not dict and (depth > 0 and type(value[0]) in (dict, list, tuple)
                                                 or len(value) >= _JSON_PIECE_ITEMS and type(value[0]) is dict))):
        is_dict = type(value) is dict
        inner = "\n" + indent * (level + 1) if indent is not None else ""
        yield "{" if is_dict else "["
        items = (sorted(value.items()) if encoder.sort_keys else value.items()) if is_dict else value
        for index, item in enumerate(items):
            separator = inner if not index else encoder.item_separator + inner
            if is_dict:
                yield separator + encoder.encode(item[0]) + encoder.key_separator
                item = item[1]
            else:
                yield separator
            yield from _json_pieces(item, encoder, indent, level + 1, depth - 1)
        yield ("\n" + indent * level if indent is not None else "") + ("}" if is_dict else "]")
        return
    text = encoder.encode(value)
    yield text.replace("\n", "\n" + indent * level) if indent is not None and level else text


def dump_json(handle, data: Any, **options: Any) -> None:
    """``json.dump(data, handle, **options)``, byte for byte, through the
    compiled encoder a piece at a time (see ``_json_pieces``)."""
    encoder = json.JSONEncoder(**options)
    indent = encoder.indent
    if indent is not None and not isinstance(indent, str):
        indent = " " * indent
    for piece in _json_pieces(data, encoder, indent, 0, _JSON_PIECE_DEPTH):
        handle.write(piece)


def write_json(handle, data: Any, *, compact: bool = False) -> None:
    """Write ``data`` as :func:`atomic_write_json` lays it out, byte for byte
    what ``json.dump(json_safe(data), ...)`` wrote.

    ``json_safe`` copies the whole document to turn non-finite floats into
    null; most documents hold none, so it runs only when the encoder, which
    refuses them, says one is there.
    """
    options = dict(separators=(",", ":"), ensure_ascii=False, default=str, allow_nan=False) if compact \
        else dict(indent=2, ensure_ascii=False, default=str, allow_nan=False)
    start = handle.tell()
    try:
        dump_json(handle, data, **options)
    except ValueError:
        handle.seek(start)
        handle.truncate()
        dump_json(handle, json_safe(data), **options)


class _Differs(Exception):
    """The document differs: nothing after this point need be encoded."""


class _SnapshotComparison:
    """Compare the manifest encoder's output to an existing snapshot in order."""

    def __init__(self, saved):
        self.saved = saved
        self.matches = True

    def write(self, text):
        if self.matches:
            piece = text.replace("\n", os.linesep).encode("utf-8")
            self.matches = self.saved.read(len(piece)) == piece
            if not self.matches:
                raise _Differs

    def tell(self):
        return self.saved.tell()

    def seek(self, offset):
        # The manifest encoder rewinds before retrying with nonfinite values stripped.
        self.saved.seek(offset)
        self.matches = True

    def truncate(self):
        # Rewind only the comparison. The saved snapshot is read-only.
        pass


def _matches_json(path: str, data: Any, compact: bool) -> bool:
    try:
        before = os.lstat(path)
        if not stat.S_ISREG(before.st_mode):
            return False
        with open(path, "rb") as saved:
            comparison = _SnapshotComparison(saved)
            write_json(comparison, data, compact=compact)
            comparison.write("\n")
            if not comparison.matches or saved.read(1):
                return False
            after = os.lstat(path)
            opened = os.fstat(saved.fileno())
            return (os.path.samestat(before, opened) and os.path.samestat(opened, after)
                    and before.st_size == opened.st_size == after.st_size
                    and before.st_mtime_ns == opened.st_mtime_ns == after.st_mtime_ns
                    and before.st_ctime_ns == opened.st_ctime_ns == after.st_ctime_ns)
    except (OSError, _Differs):
        return False


def atomic_write_json(path: str, data: Any, *, compact: bool = False,
                      before_replace=None) -> None:
    """Write JSON atomically without leaving a half-written project file.

    ``compact`` drops the indentation. It is for the machine-read sidecars
    that run to tens of megabytes -- the atlas source, the river graph, the
    vector features -- where whitespace was a third to a half of the file.
    The data is identical either way; only what a text editor sees changes.
    """
    # Compare in bounded pieces, so even very large unchanged documents
    # need neither an extra full-size string nor a temporary file.
    if _matches_json(path, data, compact):
        return
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            write_json(handle, data, compact=compact)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if before_replace is not None:
            before_replace()
        replace_file(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json_if_changed(path: str, data: Any) -> bool:
    """:func:`atomic_write_json`, unless the file already holds exactly that.

    A save that changed nothing in a large document (a lore save over the
    world summary and lore) used to write it again, and the new file stamp
    then sent every reader keyed by it back to the disk. Returns whether
    the file was written.

    The text is :func:`write_json`'s, byte for byte, made in one ``dumps``:
    it is held whole to be compared anyway, and the compiled encoder lays
    out the indentation itself (a third faster on a world summary).
    """
    return atomic_write_text_if_changed(path, _json_text(data, False))


def _json_text(data: Any, compact: bool) -> str:
    options = dict(ensure_ascii=False, default=str, allow_nan=False)
    if compact:
        options["separators"] = (",", ":")
    else:
        options["indent"] = 2
    try:
        text = json.dumps(data, **options) + "\n"
    except ValueError:
        text = json.dumps(json_safe(data), **options) + "\n"
    return text


def atomic_write_text_if_changed(path: str, text: str) -> bool:
    """Write ``text`` to ``path`` atomically, unless the file already holds
    exactly it (:func:`atomic_write_json_if_changed`). Returns whether the
    file was written."""
    real = os.path.realpath(path)
    held = _LAST_WRITTEN.get(real)
    if held is not None and held[0] == _text_stamp(real):
        # What this function last wrote there, and the file is as it left
        # it: the same text is not written again, and other text is written
        # without reading the file back to compare.
        if held[1] == text:
            return False
    else:
        try:
            if read_text(path) == text:
                _remember_written(real, text)
                return False
        except (OSError, UnicodeDecodeError):
            pass
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=parent)
    try:
        # Opened as atomic_write_json opens it, so the bytes are the same.
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _remember_written(real, text)
    return True


#: The text :func:`atomic_write_json_if_changed` last wrote or found in a
#: large file, by path: (file stamp, text). A lore save writes the world's
#: summary two or three times, most often as it already stands; comparing
#: against this spares reading 10 MB back each time. Three: a lore save
#: writes the summary, the lore and the name registry, and with two the
#: registry pushed the summary out every save.
_LAST_WRITTEN: Dict[str, tuple] = {}
LAST_WRITTEN_MIN_CHARS = 1 << 20


def _text_stamp(path: str) -> tuple:
    try:
        stat = os.stat(path)
    except OSError:
        return ("missing",)
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino


def _remember_written(real: str, text: str) -> None:
    _LAST_WRITTEN.pop(real, None)
    if len(text) < LAST_WRITTEN_MIN_CHARS:
        return
    _LAST_WRITTEN[real] = (_text_stamp(real), text)
    while len(_LAST_WRITTEN) > 3:
        _LAST_WRITTEN.pop(next(iter(_LAST_WRITTEN)))


#: Characters decoded per read by :func:`read_text`. Decoding a file of
#: several megabytes that is not pure ASCII in one call grows and trims one
#: large buffer, and the macOS allocator keeps a large block that was resized
#: resident after it is freed: every read of a 9 MB world summary kept another
#: 17.6 MiB, which is how opening a Low memory world crossed 4 GB. Pieces this
#: size stay in the allocator's reusable small regions, and joining them
#: allocates the whole text once, at its final size.
TEXT_PIECE_CHARS = 1 << 18


def read_text(path: str | os.PathLike, encoding: str = "utf-8") -> str:
    """A text file's contents, decoded in pieces (see ``TEXT_PIECE_CHARS``)."""
    # Shared for deletion on Windows, so a save replacing the file mid-read
    # is not refused (see world.windows_safe).
    with open_shared(path, "r", encoding=encoding) as handle:
        return "".join(iter(lambda: handle.read(TEXT_PIECE_CHARS), ""))


#: Within :func:`shared_reads`, files at least this large are parsed once.
SHARED_READ_MIN_BYTES = 64 * 1024
_shared = threading.local()


@contextlib.contextmanager
def shared_reads(names: Optional[Iterable[str]] = None, *, frozen: bool = False):
    """While inside, a large saved JSON file read again is not parsed again.

    Building a world's map catalogue asked for world_summary.json (10 MB at
    Quick) some twenty-five times, from as many readers, and parsed it each
    time. Inside this scope the same unchanged file (same path, size,
    modification time and inode) hands back the object it was parsed into,
    so the readers share it and must only read it. The scope is one thread's
    and ends with the block; nothing outlives it.

    ``names`` shares only the files of those names; ``frozen`` hands them
    back read-only (:class:`FrozenDict`), so a reader that tried to change
    one would fail at once rather than change what the next reader reads.
    """
    if getattr(_shared, "cache", None) is not None:
        yield
        return
    _shared.cache = {}
    _shared.archive_stack = contextlib.ExitStack()
    _shared.names = None if names is None else frozenset(names)
    _shared.frozen = bool(frozen)
    try:
        yield
    finally:
        _shared.cache = None
        _shared.names = None
        _shared.frozen = False
        _shared.archive_stack.close()


@contextlib.contextmanager
def _open_archive(path):
    import numpy as np
    # NumPy does not own a caller-supplied stream. Close both when the last
    # scoped reader finishes, and allow Windows to replace the archive meanwhile.
    with open_shared(path, "rb") as stream, np.load(stream, allow_pickle=False) as archive:
        yield archive


@contextlib.contextmanager
def saved_archive(path: str | os.PathLike):
    """``np.load(path, allow_pickle=False)`` for reading, closed after.

    Inside a :func:`shared_reads` scope the same unchanged archive is opened
    once for the scope: the map catalogue opened world_data.npz for each of
    its hundred views, and reading the directory of its 240 members each
    time came to a tenth of a second. Its arrays are read afresh each time.
    """
    cache = getattr(_shared, "cache", None)
    if cache is None:
        with _open_archive(path) as data:
            yield data
        return
    stat = os.stat(path)
    slot = ("archive", os.path.realpath(path), stat.st_size, stat.st_mtime_ns, stat.st_ino)
    if slot not in cache:
        cache[slot] = _shared.archive_stack.enter_context(_open_archive(path))
    yield cache[slot]


def shared_value(key: Any, build: Any) -> Any:
    """``build()``, made once per ``key`` inside a :func:`shared_reads` scope.

    For a reading derived from many saved files that one request needs more
    than once: Render Studio's preview plans its sheet twice, and each plan
    gathered the map's lore (a second each at Quick). Outside a scope it is
    built every time. Readers share the value and must only read it.
    """
    cache = getattr(_shared, "cache", None)
    if cache is None:
        return build()
    slot = ("value", key)
    if slot not in cache:
        cache[slot] = build()
    return cache[slot]


def _read_only(*_args, **_kwargs):
    raise TypeError("This saved document is shared between requests and is "
                    "read-only; copy the part you change (dict(...), list(...) "
                    "or copy.deepcopy).")


def _thawed(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _thawed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_thawed(item) for item in value]
    return value


class FrozenDict(dict):
    """A ``dict`` that refuses every change, for :func:`shared_document`.

    It is still a dict to every reader (``isinstance``, ``json.dumps``,
    ``==``); ``dict(...)``, ``.copy()`` and ``copy.copy`` give a plain
    shallow copy and ``copy.deepcopy`` a plain deep one. ``setdefault`` of a
    key it holds only reads.
    """

    __slots__ = ()
    __setitem__ = __delitem__ = __ior__ = _read_only
    clear = pop = popitem = update = _read_only

    def setdefault(self, key, default=None):
        if key in self:
            return self[key]
        return _read_only()

    def __copy__(self):
        return dict(self)

    def __deepcopy__(self, _memo):
        return _thawed(self)

    def __reduce__(self):
        return (dict, (_thawed(self),))


class FrozenList(list):
    """A ``list`` that refuses every change; see :class:`FrozenDict`."""

    __slots__ = ()
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _read_only
    append = extend = insert = pop = remove = clear = sort = reverse = _read_only

    def __copy__(self):
        return list(self)

    def __deepcopy__(self, _memo):
        return _thawed(self)

    def __reduce__(self):
        return (list, (_thawed(self),))


def _frozen_list(items: list) -> FrozenList:
    return FrozenList(_frozen_list(item) if type(item) is list else item for item in items)


def _frozen_object(pairs) -> FrozenDict:
    # json calls this innermost first, so the objects inside are frozen
    # already; only the lists among the values are left to freeze.
    return FrozenDict((key, _frozen_list(value) if type(value) is list else value)
                      for key, value in pairs)


def frozen_loads(text: str) -> Any:
    """``json.loads`` into :class:`FrozenDict` and :class:`FrozenList`."""
    value = json.loads(text, object_pairs_hook=_frozen_object)
    return _frozen_list(value) if type(value) is list else value


#: Saved documents :func:`shared_document` holds between requests, by name,
#: for the readers that ask for them (:func:`read_shared_json`). A world's
#: summary (13 MB at Sketch) is read by the world record and by most of the
#: routes a world's opening asks for, each parsing it again (some 50 ms
#: apiece at Sketch); its lore (7 MB at Quick) by the record, the arms, the
#: campaign forces, the divisions and the deferred lore, six parses an open.
SHARED_DOCUMENTS = frozenset({"world_summary.json", "world_lore.json"})
#: Of those, the ones every read inside :func:`shared_reads` takes from it
#: too. The lore is shared only with the readers that ask: the many that
#: read it inside a scope have not all been checked to leave it unchanged.
SCOPE_DOCUMENTS = frozenset({"world_summary.json"})
#: How many shared documents are held at once (the newest are kept): an
#: open world's summary and lore, and the last one's. One open world's
#: summary is some 28 MB in memory at Sketch.
SHARED_DOCUMENT_LIMIT = 4
_documents: "dict[str, tuple[tuple, Any]]" = {}
_documents_lock = threading.Lock()


def shared_document(path: str | os.PathLike, stat: os.stat_result) -> Any:
    """The saved document at ``path``, parsed once while it is unchanged.

    Held between requests and threads, keyed by the file's size,
    modification time and inode, so a save is read afresh. It is frozen
    (:class:`FrozenDict`), so a reader that tried to change it in place
    would fail at once rather than change what every other request sees.
    """
    real = os.path.realpath(path)
    stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    with _documents_lock:
        held = _documents.get(real)
    if held is not None and held[0] == stamp:
        return held[1]
    value = frozen_loads(read_text(path))
    with _documents_lock:
        _documents.pop(real, None)
        _documents[real] = (stamp, value)
        while len(_documents) > SHARED_DOCUMENT_LIMIT:
            _documents.pop(next(iter(_documents)))
    return value


@contextlib.contextmanager
def pending_summary(world_dir: str, stats: dict):
    """Let market readers see the as-yet unpublished summary in this thread.

    Use its on-disk types (including string keys) and never put it in caches
    keyed by the old file's stamp. Other threads keep seeing the last save.
    """
    previous = getattr(_shared, "pending", None)
    path = os.path.realpath(os.path.join(world_dir, "world_summary.json"))
    _shared.pending = (path, frozen_loads(_json_text(stats, True)))
    try:
        yield
    finally:
        _shared.pending = previous


def pending_document(path):
    pending = getattr(_shared, "pending", None)
    if pending is not None and os.path.realpath(path) == pending[0]:
        return pending[1]
    return None


def load_json(path: str | os.PathLike) -> Any:
    """``json.load`` of a saved file, read through :func:`read_text`."""
    pending = pending_document(path)
    if pending is not None:
        return pending
    cache = getattr(_shared, "cache", None)
    if cache is None:
        return json.loads(read_text(path))
    try:
        stat = os.stat(path)
    except OSError:
        return json.loads(read_text(path))
    if stat.st_size < SHARED_READ_MIN_BYTES:
        return json.loads(read_text(path))
    only = getattr(_shared, "names", None)
    if only is not None and os.path.basename(path) not in only:
        return json.loads(read_text(path))
    if os.path.basename(path) in SCOPE_DOCUMENTS:
        return shared_document(path, stat)
    key = (os.path.realpath(path), stat.st_size, stat.st_mtime_ns, stat.st_ino)
    if key not in cache:
        text = read_text(path)
        cache[key] = frozen_loads(text) if getattr(_shared, "frozen", False) else json.loads(text)
    return cache[key]


def read_json(path: str, default: Any = None) -> Any:
    try:
        return load_json(path)
    except (OSError, ValueError, TypeError):
        return default


def read_shared_json(path: str, default: Any = None) -> Any:
    """:func:`read_json` for a reader that only reads: a document in
    ``SHARED_DOCUMENTS`` comes from :func:`shared_document`, frozen."""
    pending = pending_document(path)
    if pending is not None:
        return pending
    try:
        stat = os.stat(path)
        if os.path.basename(path) not in SHARED_DOCUMENTS or stat.st_size < SHARED_READ_MIN_BYTES:
            return load_json(path)
        return shared_document(path, stat)
    except (OSError, ValueError, TypeError):
        return default


def new_world_id(name: str = "") -> str:
    """A fresh identity: the world's name made safe, and a random suffix.

    ``ashen-reach-1a2b3c4d`` (world/world_ids.py). Never derived from the
    seed or preset, so repeating either can never collide.
    """
    from .world_ids import new_world_id as readable_id
    return readable_id(name)


def manifest_path(world_dir: str) -> str:
    return os.path.join(world_dir, MANIFEST_NAME)


def load_manifest(world_dir: str) -> Optional[Dict[str, Any]]:
    data = read_json(manifest_path(world_dir))
    return data if isinstance(data, dict) else None


#: The World Brief as the world was built from it, and as the author has
#: changed it since. Its only saved copy: the manifest does not carry one, and
#: revisions and backups carry this file like any other authoritative file.
BRIEF_NAME = "world_brief.json"


def load_world_brief(world_dir: str) -> Optional[Dict[str, Any]]:
    """The world's saved brief, or ``None`` for a world made without one."""
    brief = read_json(os.path.join(world_dir, BRIEF_NAME))
    return brief if isinstance(brief, dict) else None


def save_world_brief(world_dir: str, brief: Dict[str, Any]) -> None:
    atomic_write_json(os.path.join(world_dir, BRIEF_NAME), brief)


def _normalise_config(config: Any) -> Optional[Dict[str, Any]]:
    if config is None:
        return None
    if dataclasses.is_dataclass(config):
        return {field.name: getattr(config, field.name)
                for field in dataclasses.fields(config)}
    if isinstance(config, dict):
        return dict(config)
    raise TypeError("resolved_config must be a dataclass or mapping")


def ensure_manifest(world_dir: str, *, world_id: Optional[str] = None,
                    seed: Optional[int] = None, preset: Optional[str] = None,
                    name: Optional[str] = None, resolved_config: Any = None,
                    project_status: Optional[str] = None) -> Dict[str, Any]:
    """Load a manifest or create a compatible one for a legacy/new world."""
    os.makedirs(world_dir, exist_ok=True)
    existing = load_manifest(world_dir)
    now = utc_timestamp()
    if existing:
        changed = False
        for key, value in (("seed", seed), ("preset", preset), ("name", name),
                           ("project_status", project_status)):
            if value is not None and existing.get(key) != value:
                existing[key] = value
                changed = True
        cfg = _normalise_config(resolved_config)
        if cfg is not None and existing.get("resolved_config") != cfg:
            existing["resolved_config"] = cfg
            changed = True
        if changed:
            existing["updated_at"] = now
            atomic_write_json(manifest_path(world_dir), existing)
        return existing

    folder_id = os.path.basename(os.path.abspath(world_dir))
    data: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "id": world_id or folder_id or new_world_id(),
        "name": name or (f"World {seed}" if seed is not None else "Untitled World"),
        "seed": seed,
        # ``None`` means "do not update" for an existing manifest.  Only a
        # newly adopted legacy world needs the balanced fallback.
        "preset": preset or "balanced",
        "created_at": now,
        "updated_at": now,
        "active_revision": None,
        "revisions": [],
        "project_status": project_status or "completed",
        "resolved_config": _normalise_config(resolved_config),
        "is_favorite": False,
        "tags": [],
        "notes": "",
    }
    # Only the initial generation owns creation provenance. Adopting a
    # legacy folder or re-publishing an existing world cannot establish it.
    if project_status == "generating":
        from .build_stamp import current_stamp
        data["created_with"] = current_stamp()
    atomic_write_json(manifest_path(world_dir), data)
    return data


#: One revision at a time per process: the id is chosen, the snapshot is
#: published and the manifest is updated as one step.
_REVISION_LOCK = threading.RLock()


def _next_revision_id(manifest: Dict[str, Any], world_dir: Optional[str] = None) -> str:
    """The next free revision id, counting folders the manifest never recorded.

    A snapshot folder published just before a crash, but never written into
    the manifest, used to take the id the manifest offered next, and every
    later revision then failed on it for good. Its id is simply skipped: the
    folder is left where it is, as evidence.
    """
    nums = []
    for rev in manifest.get("revisions", []):
        match = re.fullmatch(r"r(\d+)", str(rev.get("id", "")))
        if match:
            nums.append(int(match.group(1)))
    if world_dir is not None:
        folder = os.path.join(world_dir, REVISION_DIR)
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                match = re.fullmatch(r"r(\d+)", name)
                if match:
                    nums.append(int(match.group(1)))
    return f"r{(max(nums, default=0) + 1):04d}"


def _copy_verified(source: str, target: str) -> str:
    """Copy one file durably and return its SHA-256, or raise if it came up short."""
    digest = hashlib.sha256()
    expected = os.path.getsize(source)
    written = 0
    with open(source, "rb") as src, open(target, "wb") as dst:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            dst.write(chunk)
            digest.update(chunk)
            written += len(chunk)
        dst.flush()
        os.fsync(dst.fileno())
    if written != expected or os.path.getsize(target) != expected:
        raise OSError(f"Revision copy of {os.path.basename(source)} is incomplete")
    return digest.hexdigest()


def _file_digest(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


#: Revisions a canon save or a name lock takes by itself; the author never
#: named them. A checkpoint, a build or a restore is never folded or thinned.
AUTOMATIC_EDIT_KINDS = frozenset({"canon_edit", "name_choice"})
#: A canon save this soon after the last one replaces that revision rather
#: than adding one: each kept its own world summary and lore (9 MB and 6 MB
#: on a Sketch world), so a sitting of edits filled the disk.
FOLD_GAP_SECONDS = 5 * 60
#: ... while the run of saves it joins began no longer ago than this, so a
#: long sitting still leaves a revision every half hour.
FOLD_SPAN_SECONDS = 30 * 60
#: How many earlier lore overrides a folded revision remembers, so each
#: entry's earlier versions (world/lore_entry_history.py) survive the fold.
FOLD_TRAIL_LIMIT = 100
#: Automatic edit revisions kept whole: the newest this many, and before
#: them the last of each day.
KEEP_RECENT_EDITS = 20

#: Where revisions and continuity snapshots keep each distinct file once.
OBJECTS_DIR = "objects"
_DIGEST_RE = re.compile(r"[0-9a-f]{64}")
_REVISION_ID_RE = re.compile(r"r\d+")
#: An unreferenced object younger than this is left alone: another process
#: may have just written or reused it for a revision it has not named yet.
OBJECT_GRACE_SECONDS = 3600


def objects_dir(world_dir: str) -> str:
    return os.path.join(world_dir, REVISION_DIR, OBJECTS_DIR)


def object_path(world_dir: str, digest: str) -> str:
    if not _DIGEST_RE.fullmatch(str(digest)):
        raise ValueError("Invalid revision object digest")
    return os.path.join(objects_dir(world_dir), digest)


def _object_present(path: str, size: Optional[int] = None) -> bool:
    try:
        return os.path.isfile(path) and (size is None or os.path.getsize(path) == size)
    except OSError:
        return False


def _reuse_object(path: str) -> None:
    # A reused object is as new as its newest reference, so the grace window
    # covers it while the revision that reuses it is being published.
    try:
        os.utime(path, None)
    except OSError:
        pass


def _publish_object(world_dir: str, temporary: str, digest: str) -> str:
    """Move a finished, synced temporary file into the store under ``digest``."""
    target = object_path(world_dir, digest)
    if _object_present(target, os.path.getsize(temporary)):
        os.unlink(temporary)
        _reuse_object(target)
    else:
        os.chmod(temporary, 0o644)  # mkstemp is private; the store is not
        replace_file(temporary, target)
    return digest


def store_object(world_dir: str, source: str) -> str:
    """Keep one file's bytes in the store and return their SHA-256.

    The source is hashed first; content the store already holds is not
    copied again. New content is copied, synced and size-checked into a
    temporary file beside the store and only then renamed to its digest, so
    an object is never partial and a crash leaves at most a stray
    temporary file.
    """
    digest = _file_digest(source)
    target = object_path(world_dir, digest)
    if _object_present(target, os.path.getsize(source)):
        _reuse_object(target)
        return digest
    folder = objects_dir(world_dir)
    os.makedirs(folder, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    os.close(fd)
    try:
        # The copy's own digest is the truth: the source may have been
        # saved again between the hash and the copy.
        return _publish_object(world_dir, temporary,
                               _copy_verified(source, temporary))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def store_json_object(world_dir: str, data: Any) -> str:
    """Keep a JSON document in the store, written as :func:`atomic_write_json`
    writes it, so a snapshot of a summary shares the summary's own object."""
    folder = objects_dir(world_dir)
    os.makedirs(folder, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            write_json(handle, data)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        return _publish_object(world_dir, temporary, _file_digest(temporary))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _revision_folders(world_dir: str) -> list:
    root = os.path.join(world_dir, REVISION_DIR)
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        return []
    return sorted(os.path.join(root, name) for name in names
                  if _REVISION_ID_RE.fullmatch(name)
                  and os.path.isdir(os.path.join(root, name)))


def revision_file(world_dir: str, revision_id: str, filename: str) -> Optional[str]:
    """Where one captured file of a revision is kept, or None if it is gone.

    A folder written before the store holds its own copy; any other file is
    the store's object for the digest the revision recorded.
    """
    if not re.fullmatch(r"r\d{4,}", str(revision_id)):
        raise ValueError("Invalid revision identifier")
    revision_dir = os.path.join(world_dir, REVISION_DIR, revision_id)
    return _revision_source(world_dir, revision_dir, filename,
                            _revision_digests(revision_dir))


def _revision_digests(revision_dir: str) -> Dict[str, str]:
    sidecar = read_json(os.path.join(revision_dir, "revision.json"), {}) or {}
    digests = sidecar.get("file_digests") if isinstance(sidecar, dict) else None
    return digests if isinstance(digests, dict) else {}


def _revision_source(world_dir: str, revision_dir: str, filename: str,
                     digests: Dict[str, str]) -> Optional[str]:
    local = os.path.join(revision_dir, filename)
    if os.path.isfile(local):
        return local
    digest = digests.get(filename)
    if isinstance(digest, str) and _DIGEST_RE.fullmatch(digest):
        stored = object_path(world_dir, digest)
        if os.path.isfile(stored):
            return stored
    return None


def _move_into_store(world_dir: str, revision_dir: str) -> None:
    """Move one older revision folder's files into the store, losing nothing.

    Every file is checked against the digest the revision recorded before
    any is moved; a folder with a file that has changed, has no recorded
    digest or cannot be read is marked and left exactly as it is. Content
    the store lacks is renamed into it (one filesystem, no copy); content it
    already holds is removed only after the sidecar says the folder now
    lives in the store. Each step leaves a folder :func:`_revision_source`
    can still restore whole, so a crash part-way loses nothing either.
    """
    sidecar_path = os.path.join(revision_dir, "revision.json")
    sidecar = read_json(sidecar_path, None)
    if not isinstance(sidecar, dict) or sidecar.get("storage"):
        return
    digests = sidecar.get("file_digests")
    if not isinstance(digests, dict):
        return
    local = [name for name in os.listdir(revision_dir) if name != "revision.json"]
    reason = None
    for name in local:
        digest = digests.get(name)
        if not (isinstance(digest, str) and _DIGEST_RE.fullmatch(digest)):
            reason = f"{name} has no recorded digest"
        elif _file_digest(os.path.join(revision_dir, name)) != digest:
            reason = f"{name} has changed since it was captured"
        if reason:
            break
    if reason is None:
        for name, digest in digests.items():
            if name not in local and _revision_source(
                    world_dir, revision_dir, name, digests) is None:
                reason = f"{name} is missing"
                break
    if reason is not None:
        atomic_write_json(sidecar_path, {**sidecar, "storage": "folder",
                                         "storage_note": reason})
        return
    os.makedirs(objects_dir(world_dir), exist_ok=True)
    duplicates = []
    for name in local:
        source = os.path.join(revision_dir, name)
        target = object_path(world_dir, digests[name])
        if _object_present(target, os.path.getsize(source)):
            duplicates.append(source)
            _reuse_object(target)
        else:
            replace_file(source, target)
    atomic_write_json(sidecar_path, {**sidecar, "storage": "objects"})
    for source in duplicates:
        os.unlink(source)


def _referenced_objects(world_dir: str) -> Optional[set]:
    """Every digest a revision or continuity snapshot still names, or None
    when one of their records cannot be read (nothing is then pruned)."""
    referenced = set()
    for folder in _revision_folders(world_dir):
        path = os.path.join(folder, "revision.json")
        if not os.path.exists(path):
            continue
        try:
            sidecar = load_json(path)
        except (OSError, ValueError):
            return None
        digests = sidecar.get("file_digests") if isinstance(sidecar, dict) else None
        if isinstance(digests, dict):
            referenced.update(str(value) for value in digests.values())
        for step in folded_lore(sidecar):
            referenced.add(step["digest"])
    meta_path = os.path.join(world_dir, "snapshots", "meta.json")
    if os.path.exists(meta_path):
        try:
            rows = load_json(meta_path)
        except (OSError, ValueError):
            return None
        if not isinstance(rows, list):
            return None
        referenced.update(str(row.get("object")) for row in rows
                          if isinstance(row, dict) and row.get("object"))
    return referenced


def folded_lore(sidecar: Any) -> list:
    """The earlier lore overrides a folded revision remembers, oldest first:
    ``{"created_at", "digest"}`` for each canon save the fold replaced."""
    trail = sidecar.get("folded_lore") if isinstance(sidecar, dict) else None
    return [step for step in trail or () if isinstance(step, dict)
            and _DIGEST_RE.fullmatch(str(step.get("digest") or ""))]


def prune_revision_objects(world_dir: str, *, now: Optional[float] = None) -> int:
    """Remove stored objects no revision or snapshot names any more.

    Run after snapshots are pruned and after each revision. Objects touched
    within :data:`OBJECT_GRACE_SECONDS` stay, so a revision another process
    is publishing never loses a file it has just stored. Returns the bytes
    freed.
    """
    with _REVISION_LOCK:
        folder = objects_dir(world_dir)
        if not os.path.isdir(folder):
            return 0
        referenced = _referenced_objects(world_dir)
        if referenced is None:
            return 0
        cutoff = (time.time() if now is None else now) - OBJECT_GRACE_SECONDS
        freed = 0
        for name in os.listdir(folder):
            if name in referenced or not (
                    _DIGEST_RE.fullmatch(name) or name.startswith(".tmp-")):
                continue
            path = os.path.join(folder, name)
            try:
                status = os.stat(path)
                if status.st_mtime > cutoff:
                    continue
                os.unlink(path)
                freed += status.st_size
            except OSError:
                continue
        return freed


def content_revision(path: str) -> str:
    """The revision of a document editors save whole: its bytes' hash.

    An editor sends back the revision it read and the route refuses a save
    made from an older one. A hash rather than a counter, so every writer
    (the route, a rename, a rebuild carrying author data, a vault sync)
    moves it without having to remember to. A missing file has the
    revision of no bytes.
    """
    try:
        return _file_digest(path)[:16]
    except FileNotFoundError:
        return hashlib.sha256(b"").hexdigest()[:16]


def record_revision(world_dir: str, *, kind: str, label: str = "",
                    resolved_config: Any = None,
                    extra: Optional[Dict[str, Any]] = None,
                    files: Iterable[str] = AUTHORITATIVE_FILES,
                    housekeeping: bool = True) -> Dict[str, Any]:
    """Capture an immutable, replayable revision of the active world data.

    Each file's content is kept once in the store (:func:`store_object`),
    synced and size-checked, and its SHA-256 recorded in a ``revision.json``
    assembled in a staging folder; only the finished folder is renamed into
    place, and only then does the manifest name it. A crash part-way leaves
    no folder that looks like a revision, only objects nothing names, which
    a later prune removes. Older folders still holding their own copies move
    into the store here, and objects nothing names any more are pruned.

    ``housekeeping=False`` leaves that thinning and pruning to a later
    :func:`revision_housekeeping`: a publication that may still put the
    manifest back (world/publication_journal.py) must not first delete a
    revision folder the manifest it puts back names.
    """
    with _REVISION_LOCK:
        record = _record_revision(world_dir, kind=kind, label=label,
                                  resolved_config=resolved_config,
                                  extra=extra, files=files)
        if housekeeping:
            revision_housekeeping(world_dir)
        return record


def revision_housekeeping(world_dir: str) -> None:
    """Thin old automatic edits, move old folders into the store, prune objects.

    Housekeeping never costs the author the revision just recorded.
    """
    with _REVISION_LOCK:
        try:
            _thin_edit_revisions(world_dir)
        except (OSError, ValueError):
            pass
        for folder in _revision_folders(world_dir):
            try:
                if os.listdir(folder) != ["revision.json"]:
                    _move_into_store(world_dir, folder)
            except (OSError, ValueError):
                continue
        try:
            prune_revision_objects(world_dir)
        except OSError:
            pass


def _in_the_store(folder: str) -> bool:
    """A revision folder that holds only its record, its files in the store."""
    try:
        if os.listdir(folder) != ["revision.json"]:
            return False
    except OSError:
        return False
    sidecar = read_json(os.path.join(folder, "revision.json"), None)
    return isinstance(sidecar, dict) and sidecar.get("storage") == "objects"


def _drop_revision_folder(world_dir: str, revision_id: str) -> None:
    folder = os.path.join(world_dir, REVISION_DIR, revision_id)
    try:
        os.unlink(os.path.join(folder, "revision.json"))
        os.rmdir(folder)
    except OSError:
        pass


def _fold_target(world_dir: str, manifest: Dict[str, Any], kind: str,
                 label: str, now: float) -> Optional[Dict[str, Any]]:
    """The revision a canon save replaces, or None when it adds its own.

    Only the newest revision, still the active one: an automatic canon edit
    with the same label, taken within :data:`FOLD_GAP_SECONDS` in a run that
    began within :data:`FOLD_SPAN_SECONDS`, its files already in the store.
    Whatever came before the run -- a build, a checkpoint, a restore --
    stays the state to go back to.
    """
    if kind != "canon_edit":
        return None
    revisions = manifest.get("revisions") or []
    if not revisions:
        return None
    last = revisions[-1]
    if (last.get("id") != manifest.get("active_revision")
            or last.get("kind") != kind or last.get("label") != label):
        return None
    metadata = last.get("metadata") or {}
    try:
        created = float(last.get("created_at"))
        began = float(metadata.get("folded_since", created))
    except (TypeError, ValueError):
        return None
    if now - created > FOLD_GAP_SECONDS or now - began > FOLD_SPAN_SECONDS:
        return None
    if not _in_the_store(os.path.join(world_dir, REVISION_DIR, str(last.get("id")))):
        return None
    return last


def _thin_edit_revisions(world_dir: str) -> list:
    """Retire old automatic edit revisions; return the ids retired.

    The newest :data:`KEEP_RECENT_EDITS` canon edits and name locks stay,
    and of the older ones the last of each day. Nothing else is touched:
    checkpoints the author named, builds, restores and the revisions they
    restored, the active revision, and any folder still holding its own
    copies. The manifest stops naming a retired revision before its folder
    goes; its objects go at a prune once nothing else names them.
    """
    manifest = load_manifest(world_dir)
    if not manifest:
        return []
    revisions = manifest.get("revisions") or []
    held = {str((item.get("metadata") or {}).get("restored_from"))
            for item in revisions if isinstance(item, dict)}
    held.add(str(manifest.get("active_revision")))
    edits = [item for item in revisions if isinstance(item, dict)
             and item.get("kind") in AUTOMATIC_EDIT_KINDS]
    older = edits[:-KEEP_RECENT_EDITS] if len(edits) > KEEP_RECENT_EDITS else []
    days = set()
    retired = set()
    for item in reversed(older):
        try:
            day = time.strftime("%Y-%m-%d", time.gmtime(float(item.get("created_at"))))
        except (TypeError, ValueError, OverflowError):
            continue
        if day not in days:
            days.add(day)
            continue
        revision_id = str(item.get("id"))
        if revision_id in held:
            continue
        if _REVISION_ID_RE.fullmatch(revision_id) and _in_the_store(
                os.path.join(world_dir, REVISION_DIR, revision_id)):
            retired.add(revision_id)
    if not retired:
        return []
    manifest["revisions"] = [item for item in revisions
                             if str(item.get("id")) not in retired]
    atomic_write_json(manifest_path(world_dir), manifest)
    for revision_id in sorted(retired):
        _drop_revision_folder(world_dir, revision_id)
    return sorted(retired)


def _record_revision(world_dir: str, *, kind: str, label: str,
                     resolved_config: Any,
                     extra: Optional[Dict[str, Any]],
                     files: Iterable[str]) -> Dict[str, Any]:
    manifest = ensure_manifest(world_dir, resolved_config=resolved_config)
    revision_id = _next_revision_id(manifest, world_dir)
    revisions_root = os.path.join(world_dir, REVISION_DIR)
    os.makedirs(revisions_root, exist_ok=True)
    revision_dir = os.path.join(revisions_root, revision_id)
    stage = tempfile.mkdtemp(prefix=".new-", dir=revisions_root)
    os.chmod(stage, 0o755)  # mkdtemp is private; a revision folder is not

    try:
        captured = []
        digests: Dict[str, str] = {}
        for filename in files:
            source = os.path.join(world_dir, filename)
            if not os.path.isfile(source):
                continue
            digests[filename] = store_object(world_dir, source)
            captured.append(filename)

        now = utc_timestamp()
        label = label or kind.replace("_", " ").title()
        record: Dict[str, Any] = {
            "id": revision_id,
            "parent": manifest.get("active_revision"),
            "kind": kind,
            "label": str(label),
            "created_at": now,
            "files": captured,
        }
        if isinstance(label, (Text, Joined)):
            # A name with a name or a number in it ("Updated to 0.9.17") is
            # said in the reader's language from its message (world/ui_text.py).
            record["i18n"] = {"label": label.message()}
        metadata = dict(extra or {})
        folded = _fold_target(world_dir, manifest, kind, label, now)
        trail: list = []
        if folded is not None:
            # This save stands for the run: it comes from what the folded
            # revision came from, and keeps the lore each save of the run
            # wrote, so an entry's earlier versions are not lost with it.
            prior = folded.get("metadata") or {}
            record["parent"] = folded.get("parent")
            metadata["folded_saves"] = int(prior.get("folded_saves") or 1) + 1
            metadata["folded_since"] = prior.get("folded_since", folded.get("created_at"))
            folder = os.path.join(world_dir, REVISION_DIR, str(folded.get("id")))
            sidecar = read_json(os.path.join(folder, "revision.json"), {}) or {}
            trail = folded_lore(sidecar)
            lore = (sidecar.get("file_digests") or {}).get("lore_overrides.json")
            if isinstance(lore, str) and _DIGEST_RE.fullmatch(lore):
                trail.append({"created_at": folded.get("created_at"), "digest": lore})
            trail = trail[-FOLD_TRAIL_LIMIT:]
        from .publication import last_completed_build_id
        build_id = last_completed_build_id(world_dir)
        if build_id:
            metadata["publication_build_id"] = build_id
        health = read_json(os.path.join(world_dir, "simulation_health.json"), {}) or {}
        if isinstance(health, dict) and isinstance(health.get("score"), (int, float)):
            # A health report can remain current while the author edits lore or
            # creates a checkpoint. Only simulation-producing revisions own its
            # before/after delta and repair outcomes.
            comparison = (health.get("comparison") or {}
                          if kind in {"sculpt", "restore"} else {})
            metadata["simulation_health"] = {
                "score": int(health["score"]),
                "status": health.get("status", "unknown"),
                "counts": dict(health.get("counts") or {}),
                "score_delta": comparison.get("score_delta"),
                "resolved": len(comparison.get("resolved") or []),
                "introduced": len(comparison.get("introduced") or []),
                "attempted_repairs": list(comparison.get("attempted_repairs") or []),
            }
        if metadata:
            record["metadata"] = metadata
        # The digests live beside the snapshot rather than in the manifest,
        # which is read on almost every request and would grow with each one.
        written = {**record, "file_digests": digests, "storage": "objects"}
        if trail:
            written["folded_lore"] = trail
        atomic_write_json(os.path.join(stage, "revision.json"), written)
        replace_file(stage, revision_dir)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise

    if folded is not None:
        manifest["revisions"] = [item for item in manifest.get("revisions", [])
                                 if item.get("id") != folded.get("id")]
    manifest.setdefault("revisions", []).append(record)
    manifest["active_revision"] = revision_id
    manifest["updated_at"] = now
    cfg = _normalise_config(resolved_config)
    if cfg is not None:
        manifest["resolved_config"] = cfg
    atomic_write_json(manifest_path(world_dir), manifest)
    if folded is not None:
        # Only once the manifest no longer names it.
        _drop_revision_folder(world_dir, str(folded.get("id")))
        _free_folded_objects(world_dir, (sidecar.get("file_digests") or {}).values(),
                             folded.get("created_at"))
    return record


def _free_folded_objects(world_dir: str, digests: Iterable[str], created_at: Any) -> int:
    """Remove the objects only a just-folded revision named; return the bytes.

    The prune's hour of grace would keep each folded save's summary and
    lore for an hour, a sitting's worth of them. Revisions are recorded
    under :data:`_REVISION_LOCK`, so nothing in this process is publishing
    one; an object reused since the folded revision was taken (its time
    moved on) may be another process's, and is left for the prune.
    """
    referenced = _referenced_objects(world_dir)
    if referenced is None:
        return 0
    try:
        since = float(created_at) + 2
    except (TypeError, ValueError):
        return 0
    freed = 0
    for digest in set(str(value) for value in digests) - referenced:
        if not _DIGEST_RE.fullmatch(digest):
            continue
        path = object_path(world_dir, digest)
        try:
            status = os.stat(path)
            if status.st_mtime > since:
                continue
            os.unlink(path)
            freed += status.st_size
        except OSError:
            continue
    return freed


#: Captured in revisions, but saved without one: a revision's copy is only
#: what existed at the last unrelated revision. Restoring it deleted or rolled
#: back every measurement made since, and the open map's next save then read
#: as a change from another window. A restore leaves these as they are.
KEPT_ON_RESTORE = frozenset({"map_measurements.json"})


def restore_revision_files(world_dir: str, revision_id: str) -> Dict[str, Any]:
    """Restore one revision's authoritative files into the active working copy.

    Rendered artifacts are intentionally excluded; callers should re-run the
    simulator after this copy.  Each replacement is atomic, and the revision
    identifier is strictly validated so it cannot escape the project folder.
    """
    # Held so an older folder cannot move into the store between the check
    # and the copy.
    with _REVISION_LOCK:
        return _restore_revision_files(world_dir, revision_id)


def check_revision(world_dir: str, revision_id: str) -> None:
    """Raise ValueError when a revision could not be restored whole.

    The same check restore makes before it touches anything, for a caller
    that must refuse before it checkpoints the current canon.
    """
    with _REVISION_LOCK:
        _verified_sources(world_dir, revision_id)


def _relocated_original(world_dir: str, manifest: Dict[str, Any],
                        filename: str, source: str,
                        digest: str) -> Optional[bytes]:
    """The bytes a revision captured, if a copy's relocation is all that changed.

    Before Delta V9, keeping a previous version or building a rebuild draft
    moved every ``world_config.json`` in the copy to the copy's own folder,
    the revisions' copies included, and restoring any of them then refused it
    as changed. Moving the folder name back is accepted only when it gives
    exactly the digest the revision recorded.
    """
    if filename != "world_config.json":
        return None
    try:
        with open(source, "rb") as handle:
            raw = handle.read()
        current = json.loads(raw.decode("utf-8")).get("out_dir")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(current, str) or not current:
        return None
    import ntpath
    import posixpath
    paths = ntpath if "\\" in current else posixpath
    # The folder it was moved from is one this world or its revisions were
    # in, or a sibling named for this world's own ids.
    configs = [os.path.join(world_dir, filename)]
    for item in manifest.get("revisions", []):
        folder = os.path.join(world_dir, REVISION_DIR, str(item.get("id")))
        configs.append(_revision_source(world_dir, folder, filename,
                                        _revision_digests(folder)))
    seen = set()
    for config in filter(None, configs):
        document = read_json(config, {})
        recorded = document.get("out_dir") if isinstance(document, dict) else None
        if isinstance(recorded, str) and recorded:
            seen.add(recorded)
    names = {paths.basename(path) for path in seen}
    names.update(str(name) for name in (
        manifest.get("id"), (manifest.get("kept_version") or {}).get("world_id"),
        *(manifest.get("former_ids") or []), os.path.basename(os.path.abspath(world_dir)))
        if name)
    candidates = seen | {paths.join(paths.dirname(current), name) for name in names}
    escaped = json.dumps(current, ensure_ascii=False)[1:-1].encode("utf-8")
    for candidate in sorted(candidates - {current}):
        original = raw.replace(
            escaped, json.dumps(candidate, ensure_ascii=False)[1:-1].encode("utf-8"))
        if hashlib.sha256(original).hexdigest() == digest:
            return original
    return None


def _verified_sources(world_dir: str, revision_id: str):
    if not re.fullmatch(r"r\d{4,}", str(revision_id)):
        raise ValueError("Invalid revision identifier")
    manifest = load_manifest(world_dir)
    if not manifest:
        raise FileNotFoundError("World has no revision manifest")
    record = next((item for item in manifest.get("revisions", [])
                   if item.get("id") == revision_id), None)
    if not record:
        raise FileNotFoundError(f"Revision {revision_id} does not exist")
    revision_dir = os.path.join(world_dir, REVISION_DIR, revision_id)
    captured = {name for name in record.get("files", [])
                if name in AUTHORITATIVE_FILES and name not in KEPT_ON_RESTORE}
    # Check the whole snapshot before touching the working copy. Restoring
    # part of a revision -- a file missing from the snapshot, or changed since
    # it was taken -- mixed the old world with the new one and said nothing.
    digests = _revision_digests(revision_dir)
    # A path to copy, or the captured bytes themselves when they had to be
    # recovered from a relocated copy.
    sources: Dict[str, Any] = {}
    damaged = []
    for filename in sorted(captured):
        source = _revision_source(world_dir, revision_dir, filename, digests)
        if source is None:
            damaged.append(f"{filename} is missing")
        elif filename in digests and _file_digest(source) != digests[filename]:
            original = _relocated_original(
                world_dir, manifest, filename, source, digests[filename])
            if original is None:
                damaged.append(f"{filename} has changed")
            else:
                sources[filename] = original
        else:
            sources[filename] = source
    if damaged:
        raise ValueError(
            f"Revision {revision_id} is incomplete ({'; '.join(damaged)}); "
            "nothing was restored")
    return record, captured, sources


def _restore_revision_files(world_dir: str, revision_id: str) -> Dict[str, Any]:
    record, captured, sources = _verified_sources(world_dir, revision_id)
    restored = []
    # Absence is part of a snapshot.  For example, restoring the initial
    # generation must remove terrain overrides that were authored later.
    for filename in AUTHORITATIVE_FILES:
        active = os.path.join(world_dir, filename)
        if filename not in captured and filename not in KEPT_ON_RESTORE and os.path.isfile(active):
            os.unlink(active)
    for filename in record.get("files", []):
        if filename not in captured:
            continue
        source = sources[filename]
        fd, tmp = tempfile.mkstemp(prefix=".restore-", dir=world_dir)
        os.close(fd)
        try:
            if isinstance(source, bytes):
                with open(tmp, "wb") as handle:
                    handle.write(source)
            else:
                shutil.copyfile(source, tmp)
            replace_file(tmp, os.path.join(world_dir, filename))
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        restored.append(filename)
    return {"revision": record, "files": restored}


def update_manifest(world_dir: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    manifest = ensure_manifest(world_dir)
    # Unlisted keys are dropped rather than written, so a typo cannot invent a
    # manifest field that later code half-believes in. Anything genuinely new
    # has to be added here on purpose.
    allowed = {"name", "is_favorite", "tags", "notes",
               "resolved_config", "active_revision", "health", "project_status",
               "memory_profile",
               # The recipe a new world's own name is drawn from
               # (world/creation_names.recipe_key); rebuilds read it back.
               "creation_name_key",
               # Each publication's wall time (world/build_history.record_world).
               "builds",
               # The grid and peak a fit-to-my-memory build chose.
               "fit_memory",
               # A region world's home map (world/region_worlds.py).
               "region_world",
               "discover_entry", "interrupted_job", "example_world", "starter_world", "collection_discovery", "collection_card_id",
               # When the author put the world on the Library's Archived
               # shelf (world/manager.update_world); None once restored.
               "archived_at"}
    for key, value in updates.items():
        if key in allowed:
            manifest[key] = value
    manifest["updated_at"] = utc_timestamp()
    atomic_write_json(manifest_path(world_dir), manifest)
    return manifest
