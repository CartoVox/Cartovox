"""Private, read-only Shape requests. A revision owns one native view.

The browser supplies the generation inputs, never a grid or file. An open
can run on one HTTP thread while a close or a newer request cancels it.
Only a fully prepared, current view can populate the single cache slot.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import base64
import json
import re
import threading

import numpy as np
from PIL import Image

from . import candidate_ground
from .candidate_build import accept, compile_lines
from .candidate_selection import Selection, selection
from .candidate_transforms import Conflict, operations
from .sphere import Grid
from .generation_inputs import inputs_hash, structural_inputs, tectonic_intent
from .job_runners import GenerationSpec
from .jobs import MEMORY_GATE
from .progress import cancel_scope, checkpoint

PAGE = 64
TILE = 256
MAX_BYTES = 512 * 1024
MAX_CELLS = 2880 * 1440  # Largest measured Fit grid.
_FIELDS = {"seed", "choice_id", "inputs_hash", "preset", "brief", "overrides",
           "planet_profile", "tectonic_intent", "tier", "memory_profile",
           "atlas", "fit", "fit_budget_bytes", "own_map"}


class Unavailable(Exception):
    """Machine-readable reason. The editor owns its localised recovery choices."""


def _integer(n, low=0, high=2**31 - 1):
    if type(n) is not int or not low <= n <= high:
        raise ValueError("range")
    return n


def recipe(raw, *, terrain=None):
    from .config import CONFIG
    from .generation_preflight import fit_budget_default_bytes, fit_grid
    from .generation_quality import normalise_tier
    from .low_memory import normalize, validate_run
    from .presets import PRESETS

    if not isinstance(raw, dict) or raw.keys() - _FIELDS:
        raise ValueError("recipe")
    seed = _integer(raw["seed"])
    choice = _integer(raw.get("choice_id", seed), high=2**53 - 1)
    preset = raw.get("preset", "balanced")
    tier = normalise_tier(raw["tier"])
    profile = normalize(raw.get("memory_profile"))
    atlas = raw.get("atlas", False)
    if (preset not in PRESETS or type(atlas) is not bool
            or type(raw.get("fit", False)) is not bool
            or any(raw.get(k) is not None and not isinstance(raw[k], dict)
                   for k in ("brief", "overrides", "tectonic_intent"))
            or (raw.get("planet_profile") is not None and not isinstance(raw["planet_profile"], str))):
        raise ValueError("recipe")
    validate_run(profile, tier=tier, atlas=atlas)
    inputs = structural_inputs(raw)
    overrides = inputs["overrides"]
    if any(k.endswith(("_path", "_dir", "_file")) or k in ("seed", "real_earth", "world_shape")
           for k in overrides):
        raise ValueError("source")
    if inputs["brief"]:
        from .brief import build_refusal
        if build_refusal(inputs["brief"]):
            raise ValueError("brief")
    for field, maximum in (("width", 2880), ("height", 1440)):
        if field in overrides:
            _integer(overrides[field], 1, maximum)
    if terrain is not None:
        from .candidate_import import identify
        if raw.get("own_map") != "copy":
            raise ValueError("source")
        card, stamp = identify(inputs, terrain)
        if raw.get("inputs_hash") not in (None, card):
            raise Unavailable("source")
    else:
        stamp = inputs_hash(inputs)
        if "own_map" in raw or raw["inputs_hash"] != stamp:
            raise Unavailable("source")
    fitted = None
    if raw.get("fit") or "fit_budget_bytes" in raw:
        if atlas or profile != "standard":
            raise ValueError("fit")
        budget = (_integer(raw["fit_budget_bytes"], high=2**53 - 1)
                  if "fit_budget_bytes" in raw else fit_budget_default_bytes())
        fit = fit_grid(CONFIG, budget_bytes=budget, source_kind="imported" if terrain else "procedural")
        if fit["too_small"]:
            raise Unavailable("memory")
        tier = fit["base_tier"]
        fitted = (fit["width"], fit["height"])
    # Tier and memory affect the frame. They do not change which card this is.
    from .candidate_build import source_id
    source = source_id(seed, choice, preset, stamp)
    if terrain is not None:
        from dataclasses import replace
        from .import_candidates import _spec
        return source, replace(_spec(inputs, terrain, seed, "", preset), tier=tier,
                               memory_profile=profile, atlas=atlas, fit_grid=fitted)
    return source, GenerationSpec(
        world_id="", out_dir="", seed=seed, preset=preset, atlas=atlas, atlas_options={},
        tier=tier, memory_profile=profile, fit_grid=fitted, world_name="",
        user_overrides=overrides, world_brief=inputs["brief"],
        planet_profile=inputs["planet_profile"], tectonic_intent=tectonic_intent(inputs["tectonic_intent"]),
        foundation_history_id="", foundation_path="", terrain_bytes=None, terrain_filename="",
        terrain_source_bytes=None, terrain_source_filename="", terrain_preparation=None, nation_brief=None)


def _admit(cfg):
    from .generation_preflight import memory_estimate
    if cfg.width * cfg.height > MAX_CELLS:
        raise ValueError("grid")
    if memory_estimate(cfg, workers=1)["fits"] is False:
        raise Unavailable("memory")
    checkpoint()


@dataclass
class Base:
    key: tuple
    frame: dict
    grid: Grid
    index: Selection
    elevation: np.ndarray
    dry: bool = False
    tectonics: object = None
    brief: dict | None = None
    intent: dict | None = None
    held: np.ndarray | None = None
    sheet: dict | None = None
    terrain: dict | None = None


@dataclass
class NativeView:
    source: str
    frame: dict
    index: Selection
    picture: Image.Image
    base: Base | None = None
    reports: list | None = None
    plates: np.ndarray | None = None
    transport: dict | None = None
    reading: object = None
    groups: list | None = None

    def read(self, query, opening=False):
        from .preview import image_to_base64
        if not isinstance(query, dict) or query.keys() - {"offset", "limit", "tile", "hit"}:
            raise ValueError("query")
        total = len(self.index.parts)
        start = _integer(query.get("offset", 0), high=total)
        limit = _integer(query.get("limit", PAGE), 1, PAGE)
        reply = dict(source=self.source, frame=self.frame, total=total, offset=start,
                     parts=self.index.parts[start:start + limit])
        if opening:
            if self.groups:
                reply["groups"] = self.groups
            if self.base and self.base.sheet:
                reply["sheet"] = self.base.sheet
            if self.reading:
                reply["reading"] = self.reading.summary
            reply["reports"] = self.reports or []
            if self.transport is not None:
                reply["plate_transport"] = self.transport
            overview = self.picture.copy()
            overview.thumbnail((720, 360))
            reply["overview"] = image_to_base64(overview, "PNG")
            # Bounded selection overlay. Keep integer labels exact across
            # thumbnail resampling. Native hits still decide each pick.
            ids = Image.fromarray(self.index.labels).resize(overview.size, Image.Resampling.NEAREST)
            labels = np.asarray(ids, dtype=np.uint32)
            rgb = np.stack([labels >> shift for shift in (0, 8, 16)], axis=-1).astype(np.uint8)
            reply["labels"] = image_to_base64(Image.fromarray(rgb), "PNG")
        for key, count in (("hit", 2), ("tile", 4)):
            if key not in query:
                continue
            box = query[key]
            if not isinstance(box, list) or len(box) != count:
                raise ValueError(key)
            x = _integer(box[0], high=self.picture.width - 1)
            y = _integer(box[1], high=self.picture.height - 1)
            if key == "hit":
                reply[key] = self.index.hit(x, y)
            else:
                w = _integer(box[2], 1, min(TILE, self.picture.width - x))
                h = _integer(box[3], 1, min(TILE, self.picture.height - y))
                reply[key] = dict(box=box, labels_u32le=self.index.tile(x, y, w, h),
                                  picture=image_to_base64(self.picture.crop((x, y, x + w, y + h)), "PNG"))
                if self.plates is not None:
                    ids = self.plates[y:y + h, x:x + w].astype("<u4", copy=False)
                    reply[key]["plates_u32le"] = base64.b64encode(ids.tobytes()).decode("ascii")
        return reply


def _prepare(source, spec):
    from .low_memory import worker_policy
    from .tectonics import has_no_sea
    with worker_policy(spec.memory_profile):
        point = candidate_ground.prepare_ground(spec, preflight=_admit)
        checkpoint()
        grid = point.tec.grid
        index = selection(grid, point.land, source)
        return Base(_key(source, spec), candidate_ground.ground_frame(point), grid, index,
                    point.elev, has_no_sea(point.tec.cfg), point.tec, spec.world_brief, spec.tectonic_intent,
                    getattr(point, "held", None), getattr(point, "sheet", None))


def _key(source, spec):
    return source, spec.tier, spec.memory_profile, spec.fit_grid


def _history(history, source):
    if history is None:
        return []
    if not isinstance(history, dict) or history.keys() != {"version", "source", "frame", "operations"}:
        raise ValueError("history")
    _integer(history["version"], 1, 1)
    if history["source"] != source:
        raise Unavailable("source")
    parsed = operations(history["operations"])
    # Each target can require a scan of the grid. Bound work even when a
    # small packet repeats a long list of references. Count prior transforms
    # too, since inverse sampling walks the chain back to its first stamp.
    depths = {}
    work = 0
    for op in parsed:
        if op.islands:
            work += len(op.islands["path"]) + op.islands["count"] * 2
        if op.brush:
            work += len(op.brush.points)
        for target in op.targets:
            depths[target] = depths.get(target, 0) + 1
            work += depths[target]
    if work > 4096:
        raise ValueError("work")
    return parsed


def rematch_history(previous, base, history):
    """Offer only reciprocal, unambiguous matches on a different grid.

    Never guess the owner of a split, join or copy. A later operation on
    one of those new IDs needs a fresh pick on the destination grid.
    """
    from .candidate_selection import rematch
    if previous.frame != history["frame"]:
        raise Unavailable("frame")
    delta = base.frame["shift_turns"] - previous.frame["shift_turns"]
    def point(pair):
        lon = round(pair[0] + delta * 360_000_000)
        return [(lon + 180_000_000) % 360_000_000 - 180_000_000, pair[1]]

    matched = {}
    edits = []
    for op in history["operations"]:
        checkpoint()
        new = dict(op)
        for target in op.get("targets", []):
            if target not in matched:
                part = rematch(previous.grid, previous.index, target, base.grid, base.index,
                               shift_turns=delta)
                matched[target] = part["id"]
        if "targets" in op:
            new["targets"] = [matched[key] for key in op["targets"]]
        for field in ("pivot", "destination"):
            if field in op:
                new[field] = point(op[field])
        if "points" in op:
            new["points"] = [point(pair) for pair in op["points"]]
        edits.append(new)
    return dict(history, frame=base.frame, operations=edits)


def _render(base, history, parsed):
    from .candidate_plates import transport
    from .candidate_replay import replay_parsed
    from .preview import render_fast_relief
    checkpoint()
    if history is not None and base.frame != history["frame"]:
        raise Unavailable("frame")
    source = base.key[0]
    result = replay_parsed(base.grid, base.elevation, base.index, source, parsed, dry=base.dry, held=base.held)
    checkpoint()
    tec, report = transport(base.tectonics, base.index.labels > 0, result)
    checkpoint()
    from .candidate_reading import Reading
    view = NativeView(source, base.frame, result.index,
                      render_fast_relief(base.grid, result.elevation, result.land), base, result.reports,
                      tec.plate_id, report)
    if result.family:
        view.groups = result.family.groups(result.index)
    view.reading = Reading(view, result.elevation)
    return view


_lock = threading.RLock()
_serial = threading.Lock()
_views = {}  # Also evicted by read_caches on idle or under memory pressure.
_revisions = OrderedDict()
_active = None


def _request(body, terrain=None, root=None):
    from . import workshop_shape
    global _active
    if not isinstance(body, dict) or len(json.dumps(body, allow_nan=False)) > MAX_BYTES:
        raise ValueError("bytes")
    action, session = body["action"], body["session"]
    revision = _integer(body["revision"])
    view = _integer(body.get("view", 0))
    if not isinstance(session, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,64}", session):
        raise ValueError("session")
    fields = {"open": {"recipe", "history", "rivers", "previous_grid"}, "read": {"source", "query"}, "close": set()}[action]
    if body.keys() - (fields | {"session", "revision", "action", "view"}):
        raise ValueError("fields")
    token = session, revision
    tag = dict(session=session, revision=revision, view=view)
    if action == "read":
        if body.get("query") == {"climate": True}:
            # Only a settled revision pays for a card solve. Do not hold
            # the admission lock while computing it or let a late reply win.
            with _serial:
                with _lock:
                    current = _views.get(token)
                    if current is None or current.source != body["source"]:
                        return {**tag, "cancelled": True}
                if not hasattr(current.reading, "climate"):
                    raise ValueError("climate")
                heat = current.reading.climate(current.base)
                with _lock:
                    if _views.get(token) is not current:
                        return {**tag, "cancelled": True}
                    return {**tag, "source": current.source, "heat": heat}
        with _lock:
            current = _views.get(token)
            if current is None or current.source != body["source"]:
                raise Unavailable("stale")
        return {**tag, **current.read(body["query"])}
    if action == "open":
        raw = body["recipe"]
        if isinstance(raw, dict) and raw.get("own_map") == "copy" and terrain is None:
            # A session can reuse its own validated upload, never a path or
            # a reference to a different editor's cached foundation.
            with _lock:
                last = _views.get(_active)
                if last is None or _active[0] != session or last.base.terrain is None:
                    raise Unavailable("source")
                terrain = last.base.terrain
        workshop = isinstance(raw, dict) and "workshop" in raw
        if workshop:
            if terrain or "rivers" in body or "previous_grid" in body:
                raise ValueError("source")
            spec = workshop_shape.recipe(raw, root)
            source, previous_spec = spec.source, None
            history = body.get("history")
            parsed = workshop_shape.parse(history, source)
            accepted = workshop_shape.accept(history, source, revision)
        else:
            source, spec = recipe(raw, terrain=terrain)
            history = body.get("history")
            parsed = _history(history, source)
            if body.get("rivers") is not None and history is None:
                raise ValueError("history")
            accepted = accept(history, revision, body.get("rivers"))
            previous_spec = None
            if "previous_grid" in body:
                size = body["previous_grid"]
                sizes = {"tier", "fit", "fit_budget_bytes", "memory_profile", "atlas"}
                if not history or body.get("rivers") or not isinstance(size, dict) or size.keys() - sizes:
                    raise ValueError("previous_grid")
                old = {k: v for k, v in body["recipe"].items() if k not in sizes}
                _, previous_spec = recipe({**old, **size}, terrain=terrain)
    with _lock:
        prior = _revisions.get(session, -1)
        if revision < prior or (revision == prior and action == "open"):
            raise Unavailable("stale")
        _revisions[session] = revision
        _revisions.move_to_end(session)
        if len(_revisions) > 64:
            _revisions.popitem(last=False)
        if action == "close":
            if _active and _active[0] == session:
                _active = None
                _views.clear()
            return tag
        previous = _views.get(_active)
        key = spec.key if workshop else _key(source, spec)
        base = previous.base if previous and previous.base.key == key else None
        del previous
        _active = token
        _views.clear()

    def check():
        with _lock:
            if _active != token:
                raise Unavailable("stale")

    try:
        return _prepare_view(session, token, tag, source, spec, base, history, parsed, accepted, check, previous_spec, terrain)
    except Unavailable as exc:
        # A close that overtakes work already admitted is a successful
        # cancellation. Stale opens and reads still fail at admission.
        if str(exc) == "stale":
            return {**tag, "cancelled": True}
        raise


def _prepare_view(session, token, tag, source, spec, base, history, parsed, accepted, check, previous_spec, terrain):
    with _serial, cancel_scope(check):
        check()
        with MEMORY_GATE.lock:
            if MEMORY_GATE.blocker("candidate_search") is not None:
                raise Unavailable("busy")
            MEMORY_GATE.acquire("candidate_shape", session, "candidate_search")
        try:
            from . import workshop_shape
            workshop = isinstance(spec, workshop_shape.Workshop)
            if base is None:
                base = workshop_shape.prepare(spec) if workshop else _prepare(source, spec)
            base.terrain = terrain
            if previous_spec:
                previous = _prepare(source, previous_spec)
                history = rematch_history(previous, base, history)
                del previous
                parsed = _history(history, source)
                accepted = accept(history, token[1])
            current = (workshop_shape.render if workshop else _render)(base, history, parsed)
            result = current.read({}, opening=True)
            if accepted:
                if not workshop:
                    compile_lines(accepted.get("rivers"), current.base.grid, current.index)
                result["candidate_shape"] = accepted
            with _lock:
                check()
                _views[token] = current
            return {**tag, **result}
        finally:
            MEMORY_GATE.release("candidate_shape", session)


def request(body, *, terrain=None, root=None):
    try:
        return _request(body, terrain, root), 200
    except (Unavailable, Conflict) as exc:
        return {"error": str(exc)}, 409
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return {"error": "invalid"}, 400
