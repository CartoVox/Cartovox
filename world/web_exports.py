"""The web map and the world website as background jobs: how long they will
take, how far they are, a way to stop, and the finished file.

Both draw a pyramid of map tiles (world/offline_web_map.py ``tile_files``),
minutes of work the first time. A plain download said nothing meanwhile and
could not be stopped. Files are kept beside the library, in
``<worlds root>/.web-exports``, the newest :data:`KEEP`, never in a world.

The time said before the start is this machine's own pace, kept from its last
export (``pace.json``); without one, the measured band. While it runs, the
time left is what the places drawn so far took. Tiles the map has already
drawn are only read, so they are counted apart.
"""
from __future__ import annotations

from collections import deque
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any, Callable, Dict, Mapping, Optional
from uuid import uuid4

from .jobs import GenerationCancelled
from .manifest import atomic_write_json, read_json
from .ui_text import Joined, Text
from .windows_safe import move_path

ROOT_NAME = ".web-exports"
KINDS = {"web-map": "web map", "website": "world website"}
#: Finished exports kept, whichever world they are of.
KEEP = 3
#: Seconds of one worker to draw one tile of one layer, before this machine
#: has a pace of its own: measured on a 24-core laptop, alone and beside
#: other work (Dec 2026).
DRAW_SECONDS = (0.12, 0.45)
#: Seconds to read, cut and encode one tile already drawn.
READ_SECONDS = 0.02
#: A region's whole picture of a level, cut into tiles.
REGION_PICTURE_SECONDS = (0.4, 3.0)
#: The page and its data, before the first tile.
FIXED_SECONDS = (1.0, 6.0)
#: One worker's share of the server's memory while it reads tiles.
PEAK_BYTES = 512 * 1024**2
#: Drawn places the time left is read from: the first are the slowest, as the
#: workers warm up, and would promise too long a wait.
RECENT_PLACES = 60
EXPORT_ID = re.compile(r"webexport_[a-f0-9]{32}")


def root_of(world_dir: str) -> Path:
    return Path(os.path.dirname(os.path.realpath(world_dir))) / ROOT_NAME


def _pace(world_dir: str) -> Optional[float]:
    """This machine's seconds a tile and layer at its last export, or None."""
    try:
        value = float((read_json(str(root_of(world_dir) / "pace.json"), {}) or {}).get("seconds_per_tile"))
    except (TypeError, ValueError, AttributeError):
        return None
    return value if 0.005 < value < 60 else None


def undrawn(world_dir: str, layers: Mapping[str, str], top: int) -> int:
    """How many tiles of the pyramid the map has not drawn yet."""
    from . import map_tiles
    cache = Path(world_dir) / ".map-tiles"
    try:
        kept = {name for name in os.listdir(cache) if name.endswith(map_tiles.TILE_SUFFIX)}
    except OSError:
        kept = set()
    total = sum(2 * 4 ** level for level in range(top + 1))
    missing = 0
    for layer, revision in layers.items():
        try:
            name = map_tiles.tile_plan(world_dir, layer, 0, 0, 0, expected_revision=revision).png_path.name
        except (OSError, ValueError, KeyError):
            missing += total
            continue
        # <revision>-<view>-<level>-<x>-<y>-<choices><suffix>: only the place differs.
        before, after = name.split("-0-0-0-", 1)
        pattern = re.compile(re.escape(before) + r"-(\d+)-\d+-\d+-" + re.escape(after))
        drawn = sum(1 for one in kept if (found := pattern.fullmatch(one)) and int(found[1]) <= top)
        missing += max(0, total - drawn)
    return missing


def seconds_for(world_dir: str, layers: Mapping[str, str], top: int) -> Dict[str, Any]:
    """How long an export will take here: ``seconds`` as [low, high], the
    tiles still to draw and the same said in words."""
    from .offline_web_map import _workers
    from .region_share import home_map
    low, high = FIXED_SECONDS
    missing = 0
    if home_map(world_dir) is not None:
        count = len(layers) * (top + 1)
        low, high = low + count * REGION_PICTURE_SECONDS[0], high + count * REGION_PICTURE_SECONDS[1]
    else:
        missing = undrawn(world_dir, layers, top)
        total = len(layers) * sum(2 * 4 ** level for level in range(top + 1))
        pace = _pace(world_dir)
        band = DRAW_SECONDS if pace is None else (pace * 0.75, pace * 1.5)
        read = total * READ_SECONDS / 4
        workers = _workers(world_dir)
        low += missing * band[0] / workers + read * 0.5
        high += missing * band[1] / workers + read * 2
    from .generation_preflight import _duration
    first, last = _duration(low), _duration(high)
    said = (Text("About {time} on this machine.", time=last) if str(first) == str(last) else
            Text("About {low} to {high} on this machine.", low=first, high=last))
    return {"seconds": [round(low, 1), round(high, 1)], "undrawn_tiles": missing, "time": said}


#: Said while there is no pace: without it the job's own straight line
#: promised a time from no tile at all, longer at each look.
NO_PACE = {"eta": None, "range": None, "confidence": None}
#: Heavy work that makes a world, named by the world it makes.
WORLD_BUILDS = frozenset({"generation", "resimulate", "world_recovery", "version_update",
                          "resolution_upgrade", "rebuild_draft"})


def held_up() -> Optional[Text]:
    """Why map tiles are drawn slowly now, or None. A world build has the
    memory the map's workers would take (map_tile_pool.machine_pool_size), so
    an export beside one draws its tiles in the server, a few at a time."""
    from .jobs import MEMORY_GATE
    work = MEMORY_GATE.occupant_card()
    if work is None:
        return None
    if work.get("kind") in WORLD_BUILDS and work.get("name"):
        return Text("{world} is being built: map tiles are drawn slowly until it is done", world=work["name"])
    return Text("Other work is running: map tiles are drawn slowly until it is done")


class Watch:
    """What an export tells as it draws: places done, and the time left at
    the pace of the places drawn so far. Raises when the author stops it."""

    def __init__(self, progress: Callable[..., None] = lambda *_a: None,
                 stop: Callable[[], bool] = lambda: False):
        self._progress, self._stop = progress, stop
        self.total = self.layers = self.done = self.drawn = self.to_draw = 0
        self.seconds = 0.0
        self.workers = 1
        self.slowed = False
        self.began = self._said = 0.0
        self._recent: deque = deque(maxlen=RECENT_PLACES)

    def check(self) -> None:
        if self._stop():
            raise GenerationCancelled("Cancelled by the author")

    def begin(self, places: int, layers: int, to_draw: int) -> None:
        """``to_draw`` of the ``places`` have a tile the map has not drawn."""
        self.check()
        self.to_draw = to_draw
        self.total, self.layers, self.began = places, layers, time.monotonic()
        self._say()

    def place(self, seconds: Optional[float], workers: int) -> None:
        """One place is in the archive. ``seconds`` is what it took to draw,
        None when nothing had to be drawn."""
        self.done += 1
        self.workers = workers
        if seconds is not None:
            self.drawn += 1
            self.seconds += seconds
            self._recent.append(time.monotonic())
        self.check()
        if self.done == self.total or time.monotonic() - self._said >= 0.5:
            self._say()

    def waiting(self) -> None:
        """The next place is not drawn yet: beside a world build the first
        can take a minute, so what holds it up is said again."""
        self.check()
        if time.monotonic() - self._said >= 2:
            self._say()

    def reading(self) -> None:
        """Before the first tile, when a build beside it makes that slow."""
        why = held_up()
        if why is not None:
            self._progress(0.0, Joined([Text("Reading the world…"), why], " · "))

    def picture(self) -> None:
        """One of a region's pictures is in the archive."""
        self.place(None, 1)

    def left(self) -> Optional[Dict[str, Any]]:
        """The time left, or None before there is a pace to read. Places
        still to draw are told at the pace of the last drawn ones: those the
        map had already drawn go by in no time and say nothing of the rest."""
        elapsed = time.monotonic() - self.began
        to_draw = min(self.to_draw - self.drawn, self.total - self.done)
        if self.done < max(8, self.workers) or elapsed < 3:
            return None
        if to_draw > 0 and self.drawn < 8:
            return None
        remaining = ((self._recent[-1] - self._recent[0]) / (len(self._recent) - 1) * to_draw if to_draw > 0 else
                     elapsed / self.done * (self.total - self.done))
        return {"eta": round(remaining), "range": None,
                "confidence": "low" if self.done < self.total * 0.1 else "medium"}

    def _say(self) -> None:
        self._said = time.monotonic()
        tiles = self.total * self.layers
        said = Text("Map tiles: {done} of {total}", done=self.done * self.layers, total=tiles)
        why = held_up() if self.done < self.total else None
        self.slowed = self.slowed or why is not None
        self._progress(0.03 + 0.95 * self.done / max(1, self.total),
                       said if why is None else Joined([said, why], " · "),
                       lambda: self.left() or dict(NO_PACE))

    def pace(self) -> Optional[float]:
        """Seconds a drawn tile of one layer took one worker, once enough
        were drawn to say, and none beside other heavy work."""
        return self.seconds / (self.drawn * self.layers) if self.drawn >= 20 and not self.slowed else None


def run_job(handle, world_dir: str, world_id: str, request: Mapping[str, Any], export_id: str) -> None:
    """Background job entry (studio_routes/web_exports.py)."""
    folder = root_of(world_dir) / export_id
    try:
        watch = Watch(handle.progress, handle.stop_requested)
        folder.mkdir(parents=True)
        watch.reading()
        path = build(world_dir, request, watch)
        try:
            move_path(path, folder / "export.zip")
        finally:
            Path(path).unlink(missing_ok=True)
        meta = {"id": export_id, "world_id": world_id, "name": download_name(world_dir, request),
                "kind": request["kind"], "bytes": (folder / "export.zip").stat().st_size}
        atomic_write_json(str(folder / "export.json"), meta)
        pace = watch.pace()
        if pace is not None:
            atomic_write_json(str(folder.parent / "pace.json"), {"seconds_per_tile": round(pace, 4)})
        _prune(folder.parent, export_id)
        handle.complete(Text("Ready to download"), outputs={"web_export": record(meta)})
    except GenerationCancelled as error:
        shutil.rmtree(folder, ignore_errors=True)
        handle.cancelled(error, Text("Export stopped"), str(error))
    except KeyError as error:
        shutil.rmtree(folder, ignore_errors=True)
        handle.fail(ValueError(Text("Choose a campaign before exporting a player web map.")), None)
    except BaseException as error:  # noqa: BLE001 - said in the job, never a silent end
        shutil.rmtree(folder, ignore_errors=True)
        handle.fail(error, Text("Failed: {error}", error=str(error)))


def build(world_dir: str, request: Mapping[str, Any], watch: Optional[Watch] = None) -> str:
    """The asked-for archive as a temporary file."""
    options = {"campaign_id": request.get("campaign"), "language": request.get("language") or "en",
               "watch": watch}
    if request["kind"] == "website":
        from .world_website import build as website
        return website(world_dir, players=bool(request.get("players")), theme=request.get("theme") or "parchment",
                       max_level=request.get("max_level"), **options)
    from .offline_web_map import build as web_map
    return web_map(world_dir, for_players=bool(request.get("players")), **options)


def download_name(world_dir: str, request: Mapping[str, Any]) -> str:
    from .world_ids import export_stem
    page = "world-website" if request["kind"] == "website" else "web-map"
    return f"player-{page}.zip" if request.get("players") else f"{export_stem(world_dir)}_{page}.zip"


def record(meta: Mapping[str, Any]) -> Dict[str, Any]:
    from urllib.parse import quote
    return {"id": meta["id"], "name": meta["name"], "kind": meta["kind"], "bytes": meta["bytes"],
            "url": f"/api/worlds/{quote(meta['world_id'])}/web-exports/download?id={meta['id']}"}


def finished_file(world_dir: str, world_id: str, export_id: str) -> tuple[str, str]:
    """A finished export's file and the name it downloads under."""
    missing = FileNotFoundError(Text("This export is no longer kept. Export it again."))
    if not EXPORT_ID.fullmatch(str(export_id or "")):
        raise missing
    folder = root_of(world_dir) / export_id
    meta = read_json(str(folder / "export.json"), None)
    path = folder / "export.zip"
    if not isinstance(meta, Mapping) or meta.get("world_id") != world_id or not path.is_file():
        raise missing
    return str(path), str(meta["name"])


def new_id() -> str:
    return "webexport_" + uuid4().hex


def _prune(root: Path, keep: str) -> None:
    rows = sorted((path for path in root.iterdir() if path.is_dir() and EXPORT_ID.fullmatch(path.name)
                   and path.name != keep and (path / "export.json").is_file()),
                  key=lambda path: path.stat().st_mtime, reverse=True)
    for path in rows[KEEP - 1:]:
        shutil.rmtree(path, ignore_errors=True)
