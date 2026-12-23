"""Bounded, cancellable animations of saved evidence, without simulation writes."""
from __future__ import annotations

from dataclasses import dataclass
import base64
import binascii
from io import BytesIO
import math
import os
from pathlib import Path
import queue
import shutil
import tempfile
import threading
import time
from typing import Any, Mapping

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from .glyph_fallback import draw_text, font_length
from .freshness import digest, file_hash
from .jobs import GenerationCancelled
from .manifest import atomic_write_json, read_json
from .windows_safe import rename_path
from .ui_text import Figure, Text, language, say

MAX_FRAMES = 96
WIDTHS = (640, 960, 1280)
#: A disc's frames are one of its faces, on its own map (world/disc_sheet.py).
KINDS = ("deep-time", "realm-growth", "weather-year", "chronicle-borders", "contagion", "cataclysm")
FORMATS = ("gif", "webp", "mp4", "webm")
#: The longest event line a Chronicle frame prints beneath its year.
MAX_SUBTITLE = 140

#: Export › Spinning globe: the planet card's globe turned once round, each
#: frame drawn in the browser by the renderer the planet picture uses
#: (web/globe.js turntable) and handed here one at a time to be encoded.
TURNTABLE = "turntable"
#: The frame sizes offered, as (width, height).
TURNTABLE_SIZES = {"720p": (1280, 720), "1080p": (1920, 1080), "square": (1080, 1080), "4k": (3840, 2160)}
TURNTABLE_FPS = (24, 30)
TURNTABLE_SECONDS = (4, 20)
#: The formats that keep a see-through sky; the video writers here have no
#: alpha channel.
TURNTABLE_CLEAR = ("gif", "webp")
#: How long the encoder waits for the globe's next frame before it decides
#: the page has gone; and how long a frame waits for room in the queue.
FRAME_WAIT_S = 90.0
#: Frames waiting to be encoded: the globe draws ahead by at most this many,
#: so a 4K turn holds a handful of frames, never all of them.
FRAME_QUEUE = 3
#: Formats a frame may arrive in: PNG (a clear sky) or JPEG (an opaque one).
FRAME_FORMATS = ("PNG", "JPEG")

#: Campaign › War animator: a campaign's war played on its map, each frame
#: drawn in the page (web/war-timeline.js) and sent like the globe's. Video
#: is 1080p; a GIF, decoded whole by every viewer, is 720p at a lower rate.
WAR = "war"
WAR_SIZES = {"mp4": (1920, 1080), "webm": (1920, 1080), "gif": (1280, 720)}
WAR_FPS = {"mp4": (24, 30), "webm": (24, 30), "gif": (10, 12, 15)}
WAR_SECONDS = (3, 180)
#: Explore in 3D's camera path (web/flythrough.js): a flight through the
#: kept views of a continent, region or city, each frame drawn in the page
#: and handed here as the globe's are. Always a video.
FLYTHROUGH = "flythrough"
FLYTHROUGH_SIZES = {"720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160)}
FLYTHROUGH_FPS = (24, 30, 60)
FLYTHROUGH_SECONDS = (2, 180)
FLYTHROUGH_FORMATS = ("mp4", "webm")
#: City › Export › Animation (TT-7): a town with its weather, water, smoke and the
#: day passing into night, each frame drawn in the page from the city's own
#: pictures (web/cartovox-city-animate.js) and sent here as the globe's are. A
#: GIF, decoded whole by every viewer, stops at 1080p and a lower rate.
TOWN = "town"
TOWN_SIZES = {"720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160)}
TOWN_FPS = {"mp4": (24, 30), "webm": (24, 30), "gif": (10, 12, 15)}
TOWN_GIF_SIZES = ("720p", "1080p")
TOWN_SECONDS = (2, 60)
#: The kinds whose frames the page draws and streams here.
STREAMED = (TURNTABLE, WAR, FLYTHROUGH, TOWN)
#: A ringworld's Day & night played through one lighting cycle: the shadow
#: screens' night bands sweeping over its saved relief map
#: (world/ringworld.py ``clock_offset`` and ``lit_at``, as the map shows them).
RING_NIGHT = "ring-night"


def integer(value, default, low, high, label):
    value = default if value is None else value
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if isinstance(value, bool) or not math.isfinite(number) or int(number) != number or not low <= number <= high:
        raise ValueError(f"{label} must be a whole number from {low} to {high}.")
    return int(number)


@dataclass(frozen=True)
class AnimationSpec:
    source_dir: str
    output_root: str
    animation_id: str
    kind: str
    format: str
    width: int
    fps: int
    frames: int
    options: Mapping[str, Any]
    inputs: tuple[str, ...]
    fingerprint: str


def fingerprint(directory, inputs):
    return digest([(name, file_hash(Path(directory) / name)) for name in inputs])


def prepare(source_dir, output_root, animation_id, body) -> AnimationSpec:
    kind = str(body.get("kind") or "")
    fmt = str(body.get("format") or "gif")
    if kind == TURNTABLE:
        return prepare_turntable(source_dir, output_root, animation_id, body)
    if kind == WAR:
        return prepare_war(source_dir, output_root, animation_id, body)
    if kind == FLYTHROUGH:
        return prepare_flythrough(source_dir, output_root, animation_id, body)
    if kind == TOWN:
        return prepare_town(source_dir, output_root, animation_id, body)
    if kind == RING_NIGHT:
        return prepare_ring_night(source_dir, output_root, animation_id, body)
    if kind not in KINDS or fmt not in FORMATS:
        raise ValueError("Choose Deep Time, realm growth, Chronicle borders or weather year, and GIF, WebP, MP4 or WebM.")
    width = integer(body.get("width"), 960, 640, 1280, "Width")
    if width not in WIDTHS:
        raise ValueError("Choose 640, 960 or 1280 pixels wide.")
    fps = integer(body.get("fps"), 6, 1, 12, "Frames per second")
    frames = integer(body.get("frames"), 24 if kind == "weather-year" else 40, 4, MAX_FRAMES, "Frame count")
    options = {}
    core_inputs = ("history.json",) if kind == "deep-time" else ("world_data.npz", "world_config.json", "historical_map.json", "world_lore.json")
    before = fingerprint(source_dir, core_inputs)
    if kind == "deep-time":
        data = read_json(os.path.join(source_dir, "history.json"), {})
        rows = data.get("snapshots") or []
        if data.get("kind") != "geologic-cycle-history" or len(rows) < 2:
            raise ValueError("Keep a Deep Time history with at least two eras before exporting.")
        names = []
        ages = []
        for row in rows:
            name = str(row.get("frame") or "")
            path = Path(source_dir) / name
            if not name or Path(name).parent != Path("frames") or not path.resolve().is_relative_to(Path(source_dir).resolve()):
                raise ValueError("This history has no valid saved frame for every era. Replay it before exporting.")
            age = float(row.get("age_myr"))
            if not math.isfinite(age):
                raise ValueError("A saved Deep Time era has an invalid age.")
            names.append(name)
            ages.append(age)
        if any(b <= a for a, b in zip(ages, ages[1:])):
            raise ValueError("Saved Deep Time eras must be in increasing age order.")
        frames = min(frames, len(rows))
        selected = np.linspace(0, len(rows) - 1, frames, dtype=int).tolist()
        # The era drawn as the viewer can draw it: its climate frame, or by
        # rock age, height or plate (world/geologic_history_eras.py).
        from .geologic_history_eras import ERA_VIEWS
        view = str(body.get("view") or "climate")
        if view != "climate" and view not in ERA_VIEWS:
            raise ValueError("Choose the climate, rock age, height, plates, last-shaped-by, fossils or ore-belts view.")
        captions = body.get("event_captions", False)
        if not isinstance(captions, bool):
            raise ValueError(Text("Choose whether to include timeline event captions."))
        language_code = language(body.get("language"))
        options = {"snapshots": [{**rows[index], "index": index} for index in selected],
                   "saved_eras": len(rows), "view": view, "language": language_code}
        if captions:
            from .geologic_timeline import timeline_events

            by_era = {row["index"]: row["events"] for row in timeline_events(rows)}
            previous = -1
            for row in options["snapshots"]:
                index = row["index"]
                # A shortened animation still carries events between its
                # sampled eras. Say them on the next frame we actually draw.
                row["event_captions"] = list(dict.fromkeys(
                    say(event["caption"], language_code)
                    for era in range(previous + 1, index + 1)
                    for event in by_era.get(era, ())
                ))
                previous = index
            options["event_captions"] = True
        inputs = ("history.json", "history_data.npz", *names)
    else:
        if not os.path.isfile(os.path.join(source_dir, "world_data.npz")):
            raise ValueError("This world has no saved numerical fields. Rebuild it before exporting.")
        inputs = ("world_data.npz", "world_config.json")
        if kind == "cataclysm":
            # A Cataclysm Lab event played over the saved ground: its own
            # frames, as the panel's scrubber shows them (world/cataclysm.py).
            from .cataclysm import FRAMES, clean_event
            event = clean_event(body.get("event") or {})
            if event["kind"] == "eruption":
                # An eruption is filmed on its own square about the vent,
                # as the panel plays it (world/eruption_film.py), at any
                # number of frames between its saved ones.
                options = {"event": event, "film": True}
            else:
                frames = min(frames, FRAMES)
                options = {"event": event,
                           "indices": np.linspace(0, FRAMES - 1, frames).round().astype(int).tolist()}
        elif kind == "weather-year":
            from .weather_year import LAYERS
            layer = str(body.get("layer") or "rain")
            if layer not in LAYERS:
                raise ValueError("Choose a supported weather layer.")
            frames = min(frames, 48)
            if not isinstance(body.get("ice", True), bool):
                raise ValueError("Ice edge must be on or off.")
            options = {"layer": layer, "ice": body.get("ice", True)}
        elif kind == "contagion":
            # A spread from the Journey Lab's contagion map, reckoned again
            # from its settings (world/contagion.py) on the saved ground.
            from .contagion import settings
            options = settings(body.get("spread") or {})
            inputs += ("world_summary.json", "transport_source.json", "world_features.geojson")
        elif kind == "chronicle-borders":
            from .historical_state import branch_id
            options = chronicle_years(source_dir, branch_id(body.get("branch") or "canon"), frames)
            frames = len(options["years"])
            from .travel_inputs import PLACE_INPUTS
            from .transport_facts import FEATURE_INPUTS
            inputs = tuple(dict.fromkeys((*inputs, "historical_map.json", "world_lore.json",
                                         *PLACE_INPUTS, *FEATURE_INPUTS, *options.pop("state_files"))))
        else:
            from .historical_maps import load_historical_map
            from .historical_state import branch_id
            branch = branch_id(body.get("branch") or "canon")
            data = load_historical_map(source_dir, branch=branch)
            if data.get("branch_id") != branch:
                raise ValueError("The selected history branch is unavailable.")
            setting = data.get("realm_growth") or {}
            start, end = setting.get("start_year"), setting.get("end_year")
            if not setting.get("enabled") or not isinstance(start, (float, int)) or not isinstance(end, (float, int)) or not math.isfinite(start) or not math.isfinite(end) or end <= start:
                raise ValueError("Enable realm growth in Chronicle and save its beginning and end years first.")
            options = {"start_year": start, "end_year": end, "branch": branch}
            inputs += ("historical_map.json", "world_lore.json")
    disc = None if options.get("film") else _disc(source_dir)
    if disc is not None:
        from .disc_sheet import clean_face
        options["face"] = clean_face(disc, body.get("face"))
    if before != fingerprint(source_dir, core_inputs):
        raise ValueError("The saved source changed while preparing the export. Retry from this view.")
    return AnimationSpec(str(source_dir), str(output_root), animation_id, kind, fmt, width,
                         fps, frames, options, inputs, fingerprint(source_dir, inputs))


def _disc(source_dir):
    """The world's disc record, or None on a globe or a flat world."""
    from .disc_worlds import disc_of
    return disc_of(str(source_dir))


def _face_sheet(spec):
    """The face of the disc these frames draw, or None for a world drawn
    whole on its own flat map."""
    if not spec.options.get("face"):
        return None
    from .disc_sheet import DiscSheet
    return DiscSheet(spec.source_dir, _disc(spec.source_dir), spec.options["face"], spec.width)


def _choice(body, name, default, allowed, message):
    value = body.get(name, default)
    if value not in allowed:
        raise ValueError(message)
    return value


def prepare_turntable(source_dir, output_root, animation_id, body) -> AnimationSpec:
    """A seamless turn of the globe: its size, length and rate, checked
    before the globe draws a frame.

    The frame count is the length times the rate; frame i shows the planet
    turned i/N of a full turn, so the frame after the last is the first
    again and the loop has no seam (web/globe.js turntable)."""
    fmt = _choice(body, "format", "mp4", FORMATS, "Choose GIF, WebP, MP4 or WebM.")
    size = _choice(body, "size", "1080p", tuple(TURNTABLE_SIZES), "Choose 720p, 1080p, square 1080 or 4K.")
    fps = integer(body.get("fps"), 30, 1, 60, "Frames per second")
    if fps not in TURNTABLE_FPS:
        raise ValueError("Choose 24 or 30 frames per second.")
    seconds = integer(body.get("seconds"), 8, *TURNTABLE_SECONDS, "Length in seconds")
    background = _choice(body, "background", "space", ("space", "transparent"), "Choose a starfield or a clear sky.")
    clear = background == "transparent"
    if clear and fmt not in TURNTABLE_CLEAR:
        raise ValueError("Only GIF and WebP keep a clear sky; choose one of them or the starfield.")
    # GIF and WebP pictures are decoded whole by every viewer: 4K stays a video.
    if size == "4k" and fmt not in ("mp4", "webm"):
        raise ValueError("4K turns are written as MP4 or WebM video; choose a smaller size for GIF or WebP.")
    direction = _choice(body, "direction", "east", ("east", "west"), "Choose the turn eastward or westward.")
    flags = {}
    for name, default in (("tilt", True), ("clouds", True), ("night", False)):
        flags[name] = body.get(name, default)
        if not isinstance(flags[name], bool):
            raise ValueError("Tilt, clouds and night side must each be on or off.")
    title = body.get("title") or ""
    if not isinstance(title, str) or len(title) > 120:
        raise ValueError("Keep the title strap to 120 characters.")
    if not os.path.isdir(source_dir):
        raise ValueError("Open a saved world before exporting its spinning globe.")
    width, height = TURNTABLE_SIZES[size]
    options = {"size": size, "height": height, "seconds": seconds, "background": background,
               "direction": direction, **flags, "title": title.strip()}
    return AnimationSpec(str(source_dir), str(output_root), animation_id, TURNTABLE, fmt, width,
                         fps, seconds * fps, options, (), fingerprint(source_dir, ()))


def prepare_war(source_dir, output_root, animation_id, body) -> AnimationSpec:
    """A campaign's war played from its first day to its last: the format,
    rate and length, checked before the page draws a frame. Frame i shows
    the war i/(N-1) of the way through, so the last frame is its last day."""
    fmt = _choice(body, "format", "mp4", tuple(WAR_SIZES), "Choose MP4, WebM or GIF.")
    fps = integer(body.get("fps"), WAR_FPS[fmt][-1 if fmt != "gif" else 1], 1, 60, "Frames per second")
    if fps not in WAR_FPS[fmt]:
        raise ValueError(Text("Choose {rates} frames per second.", rates=" / ".join(str(rate) for rate in WAR_FPS[fmt])))
    seconds = integer(body.get("seconds"), 20, *WAR_SECONDS, "Length in seconds")
    title = body.get("title") or ""
    if not isinstance(title, str) or len(title) > 120:
        raise ValueError("Keep the title to 120 characters.")
    if not os.path.isdir(source_dir):
        raise ValueError("Open a saved world before exporting its war.")
    width, height = WAR_SIZES[fmt]
    options = {"size": f"{height}p", "height": height, "seconds": seconds, "background": "space",
               "title": title.strip(), "war_id": str(body.get("war_id") or "")[:80]}
    return AnimationSpec(str(source_dir), str(output_root), animation_id, WAR, fmt, width,
                         fps, seconds * fps, options, (), fingerprint(source_dir, ()))


def prepare_flythrough(source_dir, output_root, animation_id, body) -> AnimationSpec:
    """A camera flight's video: its size, rate and length, checked before
    the page draws a frame. The page flies the same path at the same rate
    whatever the screen manages, so the video's length is the path's."""
    fmt = _choice(body, "format", "mp4", FLYTHROUGH_FORMATS, "Choose MP4 or WebM.")
    size = _choice(body, "size", "1080p", tuple(FLYTHROUGH_SIZES), "Choose 720p, 1080p or 4K.")
    fps = integer(body.get("fps"), 30, 1, 60, "Frames per second")
    if fps not in FLYTHROUGH_FPS:
        raise ValueError("Choose 24, 30 or 60 frames per second.")
    seconds = integer(body.get("seconds"), 8, *FLYTHROUGH_SECONDS, "Length in seconds")
    title = body.get("title") or ""
    if not isinstance(title, str) or len(title) > 120:
        raise ValueError("Keep the title to 120 characters.")
    if not os.path.isdir(source_dir):
        raise ValueError("Open a saved map before exporting its flight.")
    width, height = FLYTHROUGH_SIZES[size]
    options = {"size": size, "height": height, "seconds": seconds, "background": "sky",
               "title": title.strip()}
    return AnimationSpec(str(source_dir), str(output_root), animation_id, FLYTHROUGH, fmt, width,
                         fps, seconds * fps, options, (), fingerprint(source_dir, ()))


def prepare_town(source_dir, output_root, animation_id, body) -> AnimationSpec:
    """An animated town's file: its size, rate and length, checked before the
    page draws a frame. Its frames are drawn from the page alone."""
    fmt = _choice(body, "format", "mp4", tuple(TOWN_FPS), "Choose MP4, WebM or GIF.")
    sizes = TOWN_GIF_SIZES if fmt == "gif" else tuple(TOWN_SIZES)
    size = _choice(body, "size", "1080p", sizes,
                   "Choose 720p or 1080p for a GIF." if fmt == "gif" else "Choose 720p, 1080p or 4K.")
    fps = integer(body.get("fps"), TOWN_FPS[fmt][-1 if fmt != "gif" else 1], 1, 60, "Frames per second")
    if fps not in TOWN_FPS[fmt]:
        raise ValueError(Text("Choose {rates} frames per second.", rates=" / ".join(str(rate) for rate in TOWN_FPS[fmt])))
    seconds = integer(body.get("seconds"), 10, *TOWN_SECONDS, "Length in seconds")
    title = body.get("title") or ""
    if not isinstance(title, str) or len(title) > 120:
        raise ValueError("Keep the title to 120 characters.")
    # Nothing saved is read: a library with no world in it yet (a first city
    # on a fresh install) exports its town all the same.
    width, height = TOWN_SIZES[size]
    options = {"size": size, "height": height, "seconds": seconds, "background": "ground",
               "title": title.strip()}
    return AnimationSpec(str(source_dir), str(output_root), animation_id, TOWN, fmt, width,
                         fps, seconds * fps, options, (), fingerprint(source_dir, ()))


def prepare_ring_night(source_dir, output_root, animation_id, body) -> AnimationSpec:
    """A ringworld's lighting cycle over its relief map, at evenly spaced
    hours from midnight at the map's middle."""
    fmt = _choice(body, "format", "gif", FORMATS, "Choose GIF, WebP, MP4 or WebM.")
    width = integer(body.get("width"), 960, 640, 1280, "Width")
    if width not in WIDTHS:
        raise ValueError("Choose 640, 960 or 1280 pixels wide.")
    fps = integer(body.get("fps"), 6, 1, 12, "Frames per second")
    frames = integer(body.get("frames"), 24, 4, MAX_FRAMES, "Frame count")
    config = read_json(os.path.join(source_dir, "world_config.json"), {}) or {}
    if config.get("flat_edge") != "ring" or not os.path.isfile(os.path.join(source_dir, "maps", "relief.png")):
        raise ValueError("Open a built ringworld to export its day and night.")
    inputs = ("world_data.npz", "world_config.json", "maps/relief.png")
    return AnimationSpec(str(source_dir), str(output_root), animation_id, RING_NIGHT, fmt, width,
                         fps, frames, {}, inputs, fingerprint(source_dir, inputs))


def _ring_night_frames(spec, check):
    """The relief map with the night laid over it as the map's Day & night
    lays it (world/flat_almanac.py ``light_at``), hour by hour."""
    from .flat_almanac import NIGHT_ALPHA, NIGHT_RGB, _setup, light_at
    setup = _setup(spec.source_dir)
    cycle = float(setup["day_hours"])
    with Image.open(Path(spec.source_dir) / "maps" / "relief.png") as picture:
        base = picture.convert("RGBA")
    for index in range(spec.frames):
        check()
        hour = cycle * index / spec.frames
        dark = 1.0 - light_at(setup, 0, hour)
        alpha = np.round(255.0 * NIGHT_ALPHA * dark * setup["grid"].inside).astype(np.uint8)
        night = np.zeros((*alpha.shape, 4), dtype=np.uint8)
        night[..., :3] = NIGHT_RGB
        night[..., 3] = alpha
        layer = Image.fromarray(night, "RGBA").resize(base.size, Image.Resampling.BILINEAR)
        frame = base.copy()
        frame.alpha_composite(layer)
        # As wide as the belt is long, rounded to even rows for video.
        aspect = spec.width / (2 * math.ceil(spec.width * base.height / base.width / 2))
        yield caption(frame, spec.width, f"Day and night | hour {hour:.2f} of {cycle:g} at the map's middle"
                      f" | {index + 1}/{spec.frames}", aspect=aspect)


def axial_tilt(source_dir):
    """The planet's saved axial tilt in degrees, which the turn shows when
    its tilt is on (the default build's when the world saved none)."""
    from .config import PlanetConfig
    saved = read_json(os.path.join(source_dir, "world_config.json"), {}) or {}
    value = saved.get("axial_tilt_deg", PlanetConfig.axial_tilt_deg)
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else PlanetConfig.axial_tilt_deg


class FrameQueue:
    """The frames of one spinning-globe export between the page that draws
    them and the job that encodes them. The page sends frame after frame in
    order; it waits while FRAME_QUEUE frames are already waiting, so only a
    few are ever held."""

    def __init__(self, frames):
        self.frames = frames
        self.expected = 0
        self.sending = False
        self.closed = False
        self.opened = time.monotonic()
        self.waiting = queue.Queue(maxsize=FRAME_QUEUE)
        self.lock = threading.Lock()

    def offer(self, index, data):
        with self.lock:
            if self.closed:
                raise LookupError(Text("This export has stopped. Start a fresh export."))
            if self.sending:
                raise ValueError("Send one frame at a time.")
            if index != self.expected:
                raise ValueError(f"Frames arrive in order: frame {self.expected + 1} comes next.")
            self.sending = True
        try:
            deadline = time.monotonic() + FRAME_WAIT_S
            while True:
                try:
                    self.waiting.put(data, timeout=0.25)
                    break
                except queue.Full:
                    if self.closed:
                        raise LookupError(Text("This export has stopped. Start a fresh export.")) from None
                    if time.monotonic() > deadline:
                        raise TimeoutError("The encoder fell behind; retry the export.") from None
            with self.lock:
                self.expected += 1
        finally:
            with self.lock:
                self.sending = False

    def take(self, check):
        deadline = time.monotonic() + FRAME_WAIT_S
        while True:
            check()
            try:
                return self.waiting.get(timeout=0.25)
            except queue.Empty:
                if time.monotonic() > deadline:
                    raise ValueError(Text("The globe stopped sending frames. Keep CartoVox open while it exports.")) from None

    def close(self):
        self.closed = True
        # Whatever was waiting goes with the export.
        while True:
            try:
                self.waiting.get_nowait()
            except queue.Empty:
                break


_FRAME_QUEUES: dict[str, FrameQueue] = {}
_FRAME_QUEUES_LOCK = threading.Lock()


def open_frames(spec):
    """Make the queue a spinning-globe export reads its frames from. One a
    page left behind (it never started) goes after a day."""
    with _FRAME_QUEUES_LOCK:
        for key, stale in list(_FRAME_QUEUES.items()):
            if time.monotonic() - stale.opened > 86400:
                stale.close()
                del _FRAME_QUEUES[key]
        frames = _FRAME_QUEUES[spec.animation_id] = FrameQueue(spec.frames)
    return frames


def close_frames(animation_id):
    with _FRAME_QUEUES_LOCK:
        frames = _FRAME_QUEUES.pop(animation_id, None)
    if frames is not None:
        frames.close()


def offer_frame(animation_id, index, encoded):
    """One frame from the page, as base64 PNG or JPEG, for the export's
    queue. Refused when the export has gone (LookupError), out of order or
    unreadable (ValueError), or the encoder is stuck (TimeoutError)."""
    with _FRAME_QUEUES_LOCK:
        frames = _FRAME_QUEUES.get(str(animation_id))
    if frames is None:
        raise LookupError(Text("This export has stopped. Start a fresh export."))
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < frames.frames:
        raise ValueError("Send a frame number within the turn.")
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("Send the frame as a PNG or JPEG picture.")
    try:
        data = base64.b64decode(encoded.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Send the frame as a PNG or JPEG picture.") from None
    frames.offer(index, data)
    return frames.expected


def _turntable_frames(spec, check):
    """The globe's frames as the page sends them, checked against the size
    asked for and opened one at a time."""
    with _FRAME_QUEUES_LOCK:
        frames = _FRAME_QUEUES.get(spec.animation_id)
    if frames is None:
        raise ValueError(Text("This export has stopped. Start a fresh export."))
    size = (spec.width, spec.options["height"])
    mode = "RGBA" if spec.options["background"] == "transparent" else "RGB"
    for _index in range(spec.frames):
        data = frames.take(check)
        try:
            with Image.open(BytesIO(data)) as image:
                if image.format not in FRAME_FORMATS or image.size != size:
                    raise ValueError("A frame arrived at the wrong size or in an unknown format.")
                frame = image.convert(mode)
        except (OSError, Image.DecompressionBombError):
            raise ValueError("A frame arrived that is not a readable picture.") from None
        yield frame


def encode_gif_stream(path, frames, fps, check, clear=False):
    """A looping GIF written frame by frame, each with its own palette, so
    only the frame being written is held. A clear sky keeps palette entry
    255 for the see-through pixels."""
    from PIL import GifImagePlugin
    delay = round(100 / fps) * 10
    count = 0
    with open(path, "wb") as handle:
        for image in frames:
            check()
            picture = image.convert("RGB").quantize(colors=255 if clear else 256)
            params = {"duration": delay, "disposal": 2 if clear else 1, "include_color_table": True}
            if clear:
                palette = (picture.getpalette() or [])[:255 * 3]
                indices = np.asarray(picture).copy()
                indices[np.asarray(image.getchannel("A")) < 128] = 255
                picture = Image.fromarray(indices, "P")
                picture.putpalette(palette + [0] * (768 - len(palette)))
                params["transparency"] = 255
            if count == 0:
                info = {"loop": 0, **({"transparency": 255} if clear else {})}
                header, _used = GifImagePlugin.getheader(picture, info=info)
                handle.write(b"".join(header))
            for chunk in GifImagePlugin.getdata(picture, **params):
                handle.write(chunk)
            count += 1
        handle.write(b";")
    return count


def encode_webp_stream(path, frames, fps, check, clear=False):
    """An animated WebP fed to the encoder one frame at a time, the way
    Pillow's own writer does, without first holding every frame."""
    from PIL import _webp
    encoder = None
    count = 0
    step = 1000 / fps
    for image in frames:
        check()
        frame = image.convert("RGBA" if clear else "RGB")
        if encoder is None:
            # Transparent black behind every frame; loop forever; lossy key
            # frames every few frames, as Pillow's defaults.
            encoder = _webp.WebPAnimEncoder(frame.size, 0, 0, False, 3, 5, False, False)
        encoder.add(frame.getim(), round(count * step), False, 90, 100, 4)
        count += 1
    if encoder is None or count < 2:
        raise ValueError("The animation needs at least two frames.")
    encoder.add(None, round(count * step), False, 90, 100, 0)
    data = encoder.assemble("", "", "")
    if data is None:
        raise ValueError("The WebP encoder could not write this animation. Choose GIF or a video.")
    Path(path).write_bytes(data)
    return count


def _event_year(event, era):
    year = event.get("year") if event.get("year") is not None else era.get("start_year")
    return year if isinstance(year, (int, float)) and math.isfinite(year) else None


def chronicle_years(source_dir, branch, frames):
    """The years a Chronicle border replay steps through, and what happened.

    The years span the branch's accepted Living History run, if it has one,
    and its dated accepted events; each frame's subtitle names the events
    since the frame before. A branch with nothing dated has nothing to replay.
    """
    from .historical_maps import load_historical_map
    from .historical_state import STATE_DIR, _accepted
    data = load_historical_map(source_dir, branch=branch)
    if data.get("branch_id") != branch:
        raise ValueError("The selected history branch is unavailable.")
    from .calendar_eras import load
    from .history_years import told
    reckoning = load(str(source_dir))
    events, marks, span = [], [], []
    for era in data.get("eras") or []:
        for event in era.get("events") or []:
            year = _event_year(event, era)
            if year is not None and _accepted(event):
                events.append((year, told(event, "title", reckoning)))
                span.append(year)
                if event.get("geometry", {}).get("coordinates"):
                    marks.append((year, event["geometry"]))
    state_files = []
    key = data.get("state_key")
    if key:
        state_files.append(f"{STATE_DIR}/{key}.json")
        from .historical_cache import accepted_snapshot
        snapshot = accepted_snapshot(Path(source_dir) / STATE_DIR / f"{key}.json", key)
        eras = (snapshot or {}).get("eras") or {}
        for name in ("start_year", "end_year"):
            if isinstance(eras.get(name), (int, float)):
                span.append(eras[name])
    if not span or max(span) <= min(span):
        raise ValueError("This history branch has no dated border changes to replay. Accept a Living History "
                         "run or date the Chronicle's events first.")
    start, end = int(math.floor(min(span))), int(math.ceil(max(span)))
    years = sorted({int(round(value)) for value in np.linspace(start, end, frames)})
    events.sort()
    return {"years": years, "branch": branch, "events": events[:2000], "marks": marks[:2000], "state_files": state_files,
            "title": next((row["title"] for row in data.get("branches") or [] if row.get("id") == branch), branch)}


def assert_current(spec):
    if fingerprint(spec.source_dir, spec.inputs) != spec.fingerprint:
        raise ValueError("The saved source changed during export. Start a fresh export; no animation was published.")


def caption(image, width, text, subtitle=None, aspect=2.0, *, subtitle_lines=1):
    """Fixed size preserves the full source aspect; the caption travels with
    it, and a subtitle (a Chronicle frame's events) under it. A frame is two
    wide to one high unless ``aspect`` says otherwise (a ring's long belt)."""
    height = round(width / aspect)
    band = 76 + 18 * (subtitle_lines - 1) if subtitle is not None else 48
    canvas = Image.new("RGB", (width, height + band), "#18202c")
    image = image.convert("RGB")
    image.thumbnail((width, height), Image.Resampling.LANCZOS)
    canvas.paste(image, ((width - image.width) // 2, (height - image.height) // 2 + band))
    size = 14 if width == 640 else 18
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", size)
        small = ImageFont.truetype("DejaVuSans.ttf", size - 3)
    except OSError:
        font = ImageFont.load_default(size=size)
        small = ImageFont.load_default(size=size - 3)
    draw = ImageDraw.Draw(canvas)
    draw_text(draw, (12, 14), text, font, "#f2f2e6")
    if subtitle:
        lines = [subtitle]
        if subtitle_lines > 1:
            lines = []
            line = ""
            for word in subtitle.split():
                combined = f"{line} {word}" if line else word
                if line and font_length(combined, small) > width - 24:
                    lines.append(line)
                    line = word
                else:
                    line = combined
            if line:
                lines.append(line)
        for i, line in enumerate(lines[:subtitle_lines]):
            if i == subtitle_lines - 1 and len(lines) > subtitle_lines:
                line += "…"
            while len(line) > 4 and font_length(line, small) > width - 24:
                line = line[:-2].rstrip(" …") + "…"
            draw_text(draw, (12, 14 + size + 10 + 18 * i), line, small, "#c9c2a8")
    return canvas


def source_frames(spec, check=lambda: None):
    """Yield captured numerical reads or real saved frames, one frame at a time."""
    if spec.kind in STREAMED:
        yield from _turntable_frames(spec, check)
        return
    if spec.kind == RING_NIGHT:
        yield from _ring_night_frames(spec, check)
        return
    sheet = _face_sheet(spec)

    def whole(picture):
        """A picture of the whole hidden globe as the world's own: itself,
        or on a disc the face it lies on."""
        return picture if sheet is None else sheet.finish(sheet.lay(picture))

    aspect = 2.0 if sheet is None else 1.0
    if spec.kind == "deep-time":
        from .geologic_history import HISTORY_FRAME_BANNER_HEIGHT

        view = spec.options.get("view") or "climate"
        label = {"rock-age": "Rock age", "elevation": "Height", "plates": "Plates|tectonic",
                 "shaped-by": "Last shaped by", "fossils": "Fossils", "ores": "Ore belts"}.get(view, "Climate")
        code = spec.options.get("language", "en")
        for row in spec.options["snapshots"]:
            path = Path(spec.source_dir) / row["frame"]
            if view != "climate":
                from .geologic_history_eras import ensure_era_view
                path = Path(ensure_era_view(spec.source_dir, int(row["index"]), view))
            heading = " · ".join(say(part, code) for part in (
                Text("Deep Time"), Text("{age} million years", age=Figure(float(row["age_myr"]), "g")),
                Text(label), Text("Era {index} of {count}", index=row["index"] + 1, count=spec.options["saved_eras"]),
            ))
            subtitle = (" ".join(row.get("event_captions", ())) if spec.options.get("event_captions") else None)
            with Image.open(path) as image:
                # The saved native frame has its own English banner. Keep the
                # drawing and use one caption in the interface's language.
                if image.height * 2 - image.width == HISTORY_FRAME_BANNER_HEIGHT * 2:
                    with image.crop((0, HISTORY_FRAME_BANNER_HEIGHT, image.width, image.height)) as map_image:
                        yield caption(whole(map_image), spec.width, heading, subtitle, aspect, subtitle_lines=3)
                else:
                    yield caption(whole(image), spec.width, heading, subtitle, aspect, subtitle_lines=3)
        return
    if spec.kind == "weather-year":
        from .weather_year import LAYERS, display_factor, load_year, paint_frame, step_date
        year = load_year(spec.source_dir)
        layer = spec.options["layer"]
        if sheet is not None:
            from .disc_sheet import date_words, weather_image
            for index in range(spec.frames):
                check()
                # The date with the season the disc is in at its hub.
                date = step_date(year, index, spec.frames)
                yield caption(weather_image(sheet, layer, index, spec.frames, ice=spec.options["ice"]), spec.width,
                              f"{LAYERS[layer]['label']} | {date_words(date, sheet.face)} | saved seasonal blend {index + 1}/{spec.frames}",
                              aspect=1.0)
            return
        for index in range(spec.frames):
            rgb = paint_frame(year, layer, index, spec.frames, ice=spec.options["ice"],
                              factor=display_factor(year.shape), display=True)
            date = step_date(year, index, spec.frames)
            yield caption(Image.fromarray(rgb), spec.width,
                          f"{LAYERS[layer]['label']} | day {date['day_of_year'] + 1:g} | saved seasonal blend {index + 1}/{spec.frames}")
        return
    if spec.kind == "chronicle-borders":
        yield from _chronicle_frames(spec, sheet)
        return
    if spec.kind == "contagion":
        from .contagion import animation_frames
        # A disc is a small part of its globe's picture: drawn twice as wide.
        for picture, text in animation_frames(spec.source_dir, spec.options, spec.frames,
                                              spec.width * (1 if sheet is None else 2)):
            check()
            yield caption(whole(picture), spec.width, text, aspect=aspect)
        return
    if spec.kind == "cataclysm" and spec.options.get("film"):
        from .eruption_film import film
        for picture, text in film(spec.source_dir, spec.options["event"], spec.frames, spec.width):
            check()
            yield caption(picture, spec.width, text, aspect=1.0)
        return
    if spec.kind == "cataclysm":
        from .cataclysm import caption as event_caption, frame_image, relief_base, simulate
        event = spec.options["event"]
        result = simulate(spec.source_dir, event)
        across = spec.width * (1 if sheet is None else 2)
        base = relief_base(spec.source_dir, across).convert("RGBA")
        for index in spec.options["indices"]:
            check()
            frame = base.copy()
            frame.alpha_composite(frame_image(spec.source_dir, event, index, width=across)
                                  .resize(base.size))
            yield caption(whole(frame), spec.width, event_caption(result, index), aspect=aspect)
        return
    from .settlement import fit_reach
    from .history_eras import realm_colour
    with np.load(Path(spec.source_dir) / "world_data.npz", allow_pickle=False) as archive:
        if not {"realm", "realm_growth_km", "elevation", "land"}.issubset(archive.files):
            raise ValueError("This world has no saved realm-growth fields. Rebuild it before exporting.")
        realm = np.asarray(archive["realm"], dtype=np.int32)
        reach = fit_reach(np.asarray(archive["realm_growth_km"]), realm)
        elevation = np.asarray(archive["elevation"], dtype=np.float32)
        land = np.asarray(archive["land"], dtype=bool)
    held = (realm >= 0) & (reach >= 0) & np.isfinite(reach)
    if not held.any() or not np.isfinite(reach[held].max()) or reach[held].max() <= 0:
        raise ValueError("This world has no dated realm expansion to replay.")
    maximum = float(reach[held].max())
    shade = np.clip(elevation, 0, None)
    shade = shade / max(float(np.nanmax(shade)), 1.0)
    base = np.empty((*realm.shape, 3), dtype=np.uint8)
    base[:] = (24, 32, 44)
    base[land] = (55 + shade[land, None] * np.array([70, 65, 55])).astype(np.uint8)
    if sheet is not None:
        # The disc's own ground, each pixel held as its place on the globe is.
        base = sheet.quiet_ground()
        held, realm, reach = sheet.at(held) & sheet.land, sheet.at(realm), sheet.at(reach)
    from .nations import author_colours
    author = author_colours(str(spec.source_dir))
    palette = {int(value): ImageColor.getrgb(realm_colour(int(value), author))
               for value in np.unique(realm[held])}
    start, end = spec.options["start_year"], spec.options["end_year"]
    for index in range(spec.frames):
        share = index / (spec.frames - 1)
        # Same forty-step reveal and rounded kilometre threshold as Chronicle.
        threshold = math.floor(share * 40) / 40 * maximum
        threshold = math.floor(threshold + 0.5)
        visible = held if index == spec.frames - 1 else held & (reach <= threshold)
        rgb = base.copy()
        for value, colour in palette.items():
            rgb[visible & (realm == value)] = colour
        when = start + share * (end - start)
        yield caption(Image.fromarray(rgb) if sheet is None else sheet.finish(rgb), spec.width,
                      f"Realm growth | year {when:g} | inferred from saved reach {index + 1}/{spec.frames}", aspect=aspect)


def _chronicle_frames(spec, sheet=None):
    """Each year's borders as the Chronicle holds them on the branch: the
    accepted Living History owners and the dated territory changes."""
    from .campaign import world_realms
    from .historical_state import HistoricalState
    from .history_eras import realm_colour
    from .nations import author_colours
    with np.load(Path(spec.source_dir) / "world_data.npz", allow_pickle=False) as archive:
        elevation = np.asarray(archive["elevation"], dtype=np.float32)
        land = np.asarray(archive["land"], dtype=bool)
    height, width = land.shape
    shade = np.clip(elevation, 0, None)
    shade = shade / max(float(np.nanmax(shade)), 1.0)
    base = np.empty((height, width, 3), dtype=np.uint8)
    base[:] = (24, 32, 44)
    base[land] = (55 + shade[land, None] * np.array([70, 65, 55])).astype(np.uint8)
    if sheet is not None:
        base = sheet.quiet_ground()
        ground = sheet.land
    else:
        ground = land
    author = author_colours(str(spec.source_dir))
    # A realm is the colour the map gives it, found by its name.
    by_name = {row["name"]: row["colour"] for row in world_realms(str(spec.source_dir))}
    years, events = spec.options["years"], spec.options["events"]
    # Summary-less worlds still have authored event locations and may have
    # an accepted snapshot. They have no current settlement catalogue.
    places = None if (Path(spec.source_dir) / "world_summary.json").is_file() else []
    previous = None
    for index, year in enumerate(years):
        state = HistoricalState(str(spec.source_dir), year, spec.options["branch"], places=places)
        if state.metadata.get("status") == "unavailable":
            raise ValueError(state.metadata.get("note") or "The Chronicle's dated state is unavailable.")
        owners, known = state.realm_grid(height, width)
        if sheet is not None:
            owners, known = sheet.at(owners), sheet.at(known)
        rgb = base.copy()
        for value in np.unique(owners[known & (owners >= 0)]):
            name = state.realm_names.get(int(value))
            colour = by_name.get(name) or realm_colour(int(value), author)
            rgb[known & (owners == value) & ground] = ImageColor.getrgb(colour)
        happened = [title for when, title in events
                    if (previous is None and when <= year) or (previous is not None and previous < when <= year)]
        subtitle = " · ".join(happened[-4:])
        if len(happened) > 4:
            subtitle = f"+{len(happened) - 4} · " + subtitle
        picture = Image.fromarray(rgb) if sheet is None else sheet.finish(rgb)
        draw = ImageDraw.Draw(picture)
        # Places and routes in pixels: on a disc about as large as on a
        # globe's map, which is drawn smaller and enlarged.
        dot = 2 if sheet is None else max(2, round(spec.width / 240))

        def point(lon, lat):
            if sheet is not None:
                return sheet.point(lon, lat)
            return ((float(lon) + 180) * width / 360, (90 - float(lat)) * height / 180)

        def line(segment, colour, stroke=1):
            for a, b in zip(segment, segment[1:]):
                if sheet is not None:
                    # Nothing is drawn past the rim or from the other face.
                    ends = point(*a[:2]), point(*b[:2])
                    if None not in ends:
                        draw.line((*ends[0], *ends[1]), fill=colour, width=stroke * max(1, dot // 2))
                    continue
                x, y = point(*a[:2])
                nx, ny = point(*b[:2])
                if abs(x - nx) > width / 2:
                    nx += width if nx < x else -width
                for offset in (-width, 0, width):
                    draw.line((x + offset, y, nx + offset, ny), fill=colour, width=stroke)

        for route in state.routes:
            geometry = route.get("geometry") or {}
            coords = geometry.get("coordinates") or []
            if geometry.get("type") == "LineString":
                line(coords, "#e8c991")
            elif geometry.get("type") == "MultiLineString":
                for segment in coords:
                    line(segment, "#e8c991")
        for place in state.places.values():
            if place.get("kind") == "settlement" and place.get("presence") == "present":
                at = point(place["lon"], place["lat"])
                if at is None:
                    continue
                x, y = at
                draw.ellipse((x-dot, y-dot, x+dot, y+dot), fill="#f7edcf", outline="#1a2330")
        for when, geometry in spec.options.get("marks", ()):
            if when > year or (previous is not None and when <= previous):
                continue
            coords = geometry["coordinates"]
            kind = geometry["type"]
            if kind == "point" and len(coords) == 2:
                at = point(*coords)
                if at is None:
                    continue
                x, y = at
                arm = 2 * dot
                draw.polygon([(x, y-arm), (x+arm, y), (x, y+arm), (x-arm, y)], fill="#f49370")
            elif kind in ("line", "area") and len(coords) >= 2:
                line(coords + coords[:1] if kind == "area" else coords, "#f49370", 2)
        previous = year
        basis = "saved simulation" if state.snapshot else "recorded changes only"
        yield caption(picture, spec.width,
                      f"Chronicle | {year:g} | {basis} | {index + 1}/{len(years)}",
                      subtitle[:MAX_SUBTITLE * 2], aspect=2.0 if sheet is None else 1.0)


def encode_mp4(path, frames, fps, check, codecs=("avc1", "mp4v")):
    import cv2
    writer = None
    codec = ""
    count = 0
    try:
        for image in frames:
            check()
            rgb = np.asarray(image.convert("RGB"))
            if writer is None:
                height, width = rgb.shape[:2]
                for codec in codecs:
                    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*codec), fps, (width, height))
                    if writer.isOpened():
                        break
                    writer.release()
                if not writer.isOpened():
                    raise ValueError("The installed video encoder cannot write this video. Choose GIF on this machine.")
            writer.write(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
            count += 1
    finally:
        if writer is not None:
            writer.release()
    capture = cv2.VideoCapture(str(path))
    try:
        decoded = 0
        while True:
            check()
            ok, _ = capture.read()
            if not ok:
                break
            decoded += 1
        if decoded != count or decoded < 2:
            raise ValueError("The video could not be verified. Choose GIF or retry the export.")
    finally:
        capture.release()
    return codec


def export_animation(spec, *, progress=None, stop=None, protect=None):
    progress = progress or (lambda fraction, label: None)
    stop = stop or (lambda: False)

    def check():
        if stop():
            raise GenerationCancelled("Animation export stopped; previous exports are kept.")

    assert_current(spec)
    root = Path(spec.output_root)
    root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".animation-", dir=root))
    target = root / spec.animation_id
    filename = "animation." + spec.format
    palette_frames = []
    try:
        def frames():
            for index, image in enumerate(source_frames(spec, check)):
                check()
                progress((index + 1) / spec.frames * .8, Text("Drawing frame {number} of {total}", number=index + 1,
                                                                   total=spec.frames))
                yield image
        codec = "gif"
        if spec.format == "mp4":
            codec = encode_mp4(temporary / filename, frames(), spec.fps, check)
        elif spec.format == "webm":
            codec = encode_mp4(temporary / filename, frames(), spec.fps, check, codecs=("VP80", "VP90"))
        elif spec.kind in STREAMED:
            # The globe's turn and a war are long and may be large: written as they arrive.
            clear = spec.options["background"] == "transparent"
            encode = encode_webp_stream if spec.format == "webp" else encode_gif_stream
            codec = spec.format
            encode(temporary / filename, frames(), spec.fps, check, clear=clear)
            _verify_frames(temporary / filename, spec.frames, check)
        elif spec.format == "webp":
            codec = "webp"
            palette_frames.extend(frames())
            check()
            if len(palette_frames) < 2:
                raise ValueError("The animation needs at least two frames.")
            palette_frames[0].save(temporary / filename, format="WEBP", save_all=True,
                                  append_images=palette_frames[1:], duration=round(1000 / spec.fps),
                                  loop=0, lossless=True)
            with Image.open(temporary / filename) as saved:
                if saved.n_frames < 2:
                    raise ValueError("The animation needs at least two frames.")
                for index in range(saved.n_frames):
                    check()
                    saved.seek(index)
                    saved.load()
        else:
            for image in frames():
                palette_frames.append(image.quantize(colors=256))
            check()
            palette_frames[0].save(temporary / filename, format="GIF", save_all=True,
                                  append_images=palette_frames[1:], duration=round(100 / spec.fps) * 10,
                                  loop=0, disposal=2, optimize=False)
            with Image.open(temporary / filename) as saved:
                if saved.n_frames < 2:
                    raise ValueError("The GIF contains fewer than two distinct frames.")
                for index in range(saved.n_frames):
                    check()
                    saved.seek(index)
                    saved.load()
        progress(.95, Text("Checking the saved source before publication"))
        check()
        assert_current(spec)
        metadata = {"schema_version": 1, "kind": spec.kind, "format": spec.format,
                    "frames": spec.frames, "fps": spec.fps, "width": spec.width,
                    "codec": codec, "source_fingerprint": spec.fingerprint,
                    "options": dict(spec.options), "filename": filename}
        atomic_write_json(str(temporary / "animation.json"), metadata)
        check()
        if protect:
            protect("Publishing the verified animation")
        rename_path(temporary, target)
        return {"animation": f"/api/animations/download?id={spec.animation_id}&file={filename}",
                "animation_info": f"/api/animations/download?id={spec.animation_id}&file=animation.json",
                "frames": spec.frames, "codec": codec, "bytes": (target / filename).stat().st_size}
    finally:
        for image in palette_frames:
            image.close()
        shutil.rmtree(temporary, ignore_errors=True)


def _verify_frames(path, expected, check):
    """Every frame of a written GIF or WebP opens, and there are as many as
    were sent."""
    with Image.open(path) as saved:
        if saved.n_frames != expected:
            raise ValueError("The animation could not be verified. Retry the export.")
        for index in range(saved.n_frames):
            check()
            saved.seek(index)
            saved.load()


def run_animation(handle, spec):
    # A spinning globe's queue closes before the job says it has ended, so
    # the page's next frame is refused rather than taken by a finished job.
    def settle():
        if spec.kind in STREAMED:
            close_frames(spec.animation_id)

    try:
        result = export_animation(spec, progress=handle.progress, stop=handle.stop_requested,
                                  protect=handle.protect)
        settle()
        handle.complete(Text("Animation ready to download"), outputs=result)
    except GenerationCancelled as error:
        settle()
        handle.cancelled(error, Text("Animation export stopped"), str(error))
    except Exception as error:
        settle()
        handle.fail(error, Text("Animation export failed: {error}", error=str(error)))
