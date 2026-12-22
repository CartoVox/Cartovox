"""Intermediate rebuild boundaries, between the two publication checkpoints.

Snapshots are taken *before* later stages mutate their inputs. Only a completed
publication can install them. An authenticated index names immutable, compressed
buffers shared by all the boundaries of one world. No pickle or buffer is read
before its identity has been checked against that index.
"""
from __future__ import annotations

import errno
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import stage_checkpoint as cp
from .edit_plan import feature_stage
from .machine import cpu_count
from .windows_safe import atomic_write_bytes, replace_file, replacing

try:
    from compression import zstd
except ImportError:  # Python before 3.14, or a build without libzstd
    zstd = None

# Resources and settlements already have publication checkpoints.
POINTS = tuple(name for name in cp.STAGES if name not in ("resources", "settle"))
STAGE_NAMES = {"tec": "tectonics", "clim": "climate", "glacial": "glaciation",
               "hyd": "hydrology", "surface": "surface geology", "civ": "civilisation",
               "fant": "fantasy"}
SKIP = {"tec": ("tectonics",), "clim": ("tectonics", "sculpt", "climate"),
        "glacial": ("tectonics", "sculpt", "climate", "glaciation"),
        "hyd": cp.SKIPPED_PHASES[:6], "surface": cp.SKIPPED_PHASES[:7],
        "civ": cp.SKIPPED_PHASES[:9], "fant": cp.SKIPPED_PHASES}
LIMIT = 768 * 1024 ** 2
INDEX = "steps-v3"


def _edits(ctx, stage):
    from .mountain_guide import is_guide

    def read(op):
        if not isinstance(op, dict):
            return True
        first = feature_stage(op)
        # Imported lines grade the terrain before the first climate solve.
        if ctx.cfg.terrain_heightmap_path and first == "hydrology":
            return True
        first = {"hydrology": "hyd", "biomes": "surface", "civilization": "civ",
                 "fantasy": "fant", "settlement": "settle"}.get(first, "tec")
        return cp.STAGES.index(first) <= cp.STAGES.index(stage)

    edits = dict(ctx.overrides_data)
    edits.pop("custom_pois", None)
    edits["feature_removals"] = [op for op in edits.get("feature_removals", ()) if read(op)]
    if stage == "tec":
        edits["elevation_nudges"] = [op for op in edits.get("elevation_nudges", ())
                                     if is_guide(op) or op.get("mode") == "plate_motion"]
    return cp._key(edits)


# Installed builds qualify saved ground by model epoch. Register only
# epochs whose first affected solver is known. Unlisted ground changes
# conservatively retire every point, as in ground_epoch().
FIRST_CHANGED_STAGE = {
    243: "hyd",  # RV1 changes river routing on the post-glacial ground.
    244: "hyd",  # Globe/disc lowland valley-width scaling & erosion wander.
    245: "hyd",  # LK-B1: lake spill paths descend into the hollow actually reached.
    246: "clim",  # RD54: subpolar overturning current, freezing-clamped SST advection & maritime coasts.
    247: "clim",  # RD58/59: subtropical subsidence, continental storm occlusion & summer continentality.
    248: "clim",  # Coupled continent-ocean summer monsoon inflow & moist-inflow shallow-low gate.
    249: "clim",  # Keep monsoon deep-convection inside Hadley edge & storm occlusion deeper inland (Great Lakes/Michigan).
    250: "clim",  # Q2: the first climate is capped at FIRST_CLIMATE_MOISTURE_STEPS moisture steps.
}


def _prefix_code(code, stage):
    from .build_stamp import ground_epoch
    from .checkpoint_sources import prefix

    if code.startswith("stage-source-v1:terrain:"):
        since, runtime = ground_epoch(), prefix(code, stage)
    elif code.startswith("ground-epoch-v1:"):
        _, epoch, runtime = code.split(":", 2)
        since = int(epoch)
    else:
        return prefix(code, stage)
    while since in FIRST_CHANGED_STAGE and cp.STAGES.index(stage) < cp.STAGES.index(FIRST_CHANGED_STAGE[since]):
        since = ground_epoch(since - 1)
    return f"ground-epoch-v1:{since}:{runtime}"


def _key(ctx, stage, inputs):
    values = dict(inputs, edits=_edits(ctx, stage), code=_prefix_code(inputs["code"], stage))
    if stage == "tec":
        values.pop("climate", None)
    return cp._key([INDEX, stage, values])


def _folder(ctx):
    return Path(cp.cache_dir(ctx.out_dir)) / "steps"


def _index(ctx):
    secret = cp._secret(create=False)
    if not secret or _folder(ctx).is_symlink() or _folder(ctx).parent.is_symlink():
        return {}
    try:
        path = _folder(ctx) / INDEX
        if path.stat().st_size > 4 * 1024 ** 2:
            return {}
        signature, data = path.read_bytes().split(b"\n", 1)
        if hmac.compare_digest(signature, cp._sign(secret, data).encode()):
            return json.loads(data)
    except (OSError, ValueError):
        pass
    return {}


def invalidate(world_dir):
    folder = Path(cp.cache_dir(world_dir)) / "steps"
    if not folder.is_symlink() and not folder.parent.is_symlink():
        (folder / INDEX).unlink(missing_ok=True)


def _objects(point):
    return cp._stage_objects(point) + (cp._stage_objects(point.ground) if hasattr(point, "ground") else [])


def _links(terrain):
    # Peoples resume against terrain.ckpt. Keep shared references shared,
    # including a ground read back through a checkpoint's guarded shells.
    if terrain is None:
        return {}
    return {"terrain." + name: obj for name, obj in vars(terrain).items()
            if name in cp.TERRAIN_STAGES + cp.TERRAIN_WORLD and obj is not None
            and not isinstance(obj, (int, float, str))}


class _Writer(cp._Pickler):
    def persistent_id(self, obj):
        return self.links.get(id(obj)) or super().persistent_id(obj)


class _Reader(cp._Unpickler):
    def persistent_load(self, pid):
        return self.links[pid] if pid in self.links else super().persistent_load(pid)


#: Bytes of copied fields that may wait for the background writer. A stage
#: larger than this (a Full hydrology is about 1.1 GB) still goes alone; the
#: next waits until it is written, so a build never holds two such sets.
PENDING_BYTES = 1280 * 1024 ** 2
#: Threads shuffling, hashing and compressing one stage's fields at once.
PACK_THREADS = max(1, min(3, cpu_count() - 1))


def _pack(raw, width, known):
    # Put mantissa bytes beside other mantissa bytes, exponent bytes
    # beside other exponents. Reversible, including NaNs and signed zeros.
    if width > 1:
        raw = np.frombuffer(raw, np.uint8).reshape(-1, width).T.tobytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest in known:
        return digest, None
    packed = zstd.compress(raw, level=3) if zstd else zlib.compress(raw, 1)
    return digest, (packed, hashlib.sha256(packed).hexdigest())


class _Batch:
    """Transient buffers live outside the project, even for a cancelled build.

    The job thread only pickles a stage and copies its arrays. Shuffling,
    hashing and compressing them run on a small pool (``zlib``, ``hashlib``
    and NumPy copies release the GIL), and one writer thread files them in
    capture order. :meth:`finish` joins both before the index is written.
    """

    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cartovox-steps-")
        self.folder = Path(self.temp.name)
        self.parts = {}
        self.size = 0
        self.points = {}
        self.notes = []
        self.closed = False
        self.pending = 0
        self.room = threading.Condition()
        from .generation_performance import SidePool, _BUILD
        # The I/O coordinator waits for the packing pool, so it must never
        # hold a packer's slot. On one core run both inline in the caller.
        writer = SidePool if _BUILD and not _BUILD.side else ThreadPoolExecutor
        self.writer = writer(1, thread_name_prefix="stage-points")
        self.packers = SidePool(PACK_THREADS, thread_name_prefix="stage-pack")
        self.futures = []

    def _bundle(self, stage, packing, widths):
        """One immutable file per boundary. A later boundary can refer to
        individual slices of any earlier bundle without copying a field."""
        pending = {}
        order = []
        path = self.folder / stage
        signature = hashlib.sha256()
        with path.open("wb") as output:
            for future in packing:
                digest, payload = future.result()
                order.append(digest)
                if digest in self.parts or digest in pending:
                    continue
                data, check = payload
                if self.size + output.tell() + len(data) > LIMIT:
                    raise OverflowError("stage storage limit")
                pending[digest] = (output.tell(), len(data), check)
                signature.update(data)
                output.write(data)
            size = output.tell()
        if pending:
            name = signature.hexdigest()
            replace_file(path, self.folder / name)
            self.size += size
            self.parts.update({key: (name, size, *part) for key, part in pending.items()})
        else:
            path.unlink()
        return [[*self.parts[key], width] for key, width in zip(order, widths)]

    def reserve(self, nbytes):
        """Wait until ``nbytes`` more copies fit beside those already waiting."""
        with self.room:
            self.room.wait_for(lambda: self.pending == 0 or self.pending + nbytes <= PENDING_BYTES)
            self.pending += nbytes

    def _release(self, nbytes):
        with self.room:
            self.pending -= nbytes
            self.room.notify_all()

    def submit(self, stage, raws, meta, nbytes):
        """Hand copied buffers to the writer; the caller reserved ``nbytes``."""
        try:
            self.futures.append(self.writer.submit(self._keep, stage, raws, meta, nbytes))
        except RuntimeError:
            self._release(nbytes)

    def _keep(self, stage, raws, meta, nbytes):
        try:
            if self.closed:
                return
            known = self.parts
            packing = [self.packers.submit(_pack, raw, width, known) for raw, width in raws]
            widths = [width for _, width in raws]
            raws.clear()
            # A partial snapshot must not crowd smaller later stages off disk.
            try:
                parts = self._bundle(stage, packing, widths)
            except Exception as exc:
                for job in packing:
                    job.cancel()
                (self.folder / stage).unlink(missing_ok=True)
                if not isinstance(exc, OverflowError):
                    self.notes.append(f"  {stage} checkpoint not kept: {type(exc).__name__}: {exc}")
                return
            self.points[stage] = {"parts": parts, **meta}
        finally:
            self._release(nbytes)

    def wait(self):
        """Wait for every stage submitted so far."""
        for future in self.futures:
            future.result()
        self.futures = []

    def finish(self, ctx=None):
        """Wait for every submitted stage; report what could not be kept."""
        self.wait()
        self.writer.shutdown(wait=True)
        self.packers.shutdown(wait=True)
        if ctx is not None:
            for note in self.notes:
                ctx.step(note)
        self.notes = []

    def close(self):
        self.closed = True
        self.writer.shutdown(wait=True, cancel_futures=True)
        self.packers.shutdown(wait=True, cancel_futures=True)
        self.temp.cleanup()


# Keep the fields the terrain checkpoint already proves are needed by
# publication, plus the inputs to the intervening solves. The first climate
# also seeds the final moisture solve. Its solver workspaces are disposable.
_WATER = {
    **cp.TERRAIN_READ,
    "Glaciation": cp.TERRAIN_READ["Glaciation"] | {"elevation"},
    "Climate": cp.TERRAIN_READ["Climate"] | {"elev", "land", "ocean"},
}
_COVER = {
    **cp.TERRAIN_READ,
    "Hydrology": cp.TERRAIN_READ["Hydrology"] | {
        "soil_water", "observations", "shoreline_wet_fraction"},
    "SurfaceGeology": cp.TERRAIN_READ["SurfaceGeology"] | {"aridity"},
}


def _fields(ctx, stage, point):
    objects = _objects(point)
    whole = {id(obj) for obj in (*objects, ctx.cfg, ctx.grid, ctx.story_cfg)}
    water = stage in ("tec", "clim", "glacial")
    reads = _WATER if water else _COVER if stage in ("hyd", "surface") else None
    stages = {}
    for obj in objects:
        state, dropped = cp._cut(obj, whole, reads=reads, keys_only=())
        seasons = state.get("seasons")
        if type(obj).__name__ == "Climate" and isinstance(seasons, dict):
            keys = cp.SEASON_READ | {"moisture_state"} if water else cp.SEASON_READ
            state["seasons"] = {k: cp._PartMapping.of(v, keys) for k, v in seasons.items()}
        stages[id(obj)] = (obj, state, dropped)
    return stages


def capture(ctx, stage, point, terrain=None):
    """Record live inputs at their original precision. Never round a working field."""
    if (getattr(ctx, "planned_influence", None) is not None
            or getattr(ctx, "local_influence", None) is not None or getattr(ctx, "held_peoples", None)
            or getattr(ctx, "coast_lasso_scope", None) is not None):
        return
    try:
        batch = getattr(ctx, "step_batch", None)
        if batch is None:
            ctx.step_batch = batch = _Batch()
        if batch.size >= LIMIT:
            return
        stream = io.BytesIO()
        stages = _fields(ctx, stage, point)
        writer = _Writer(stream, ctx, stages)
        writer.links = {id(obj): key for key, obj in _links(terrain).items()}
        if stage == "fant" and point.fant is not None:
            # The replay of site edits supplies the actual towns, not yesterday's.
            writer.links[id(point.fant.civ)] = "none"
        writer.dump(point)
        meta = {"fields": sorted(vars(point)),
                "attributes": [sorted(state) for _, state, _ in stages.values()]}
        # Later stages mutate these arrays: copy them now (a memcpy each);
        # the background threads do the slow part. At most PENDING_BYTES of
        # copies wait for them (or one stage, if larger).
        nbytes = sum(a.nbytes for a in writer.buffers) + stream.tell()
        batch.reserve(nbytes)
        try:
            raws = [(stream.getvalue(), 1)]
            stream = None
            raws.extend((a.tobytes(order="A"), a.itemsize) for a in writer.buffers)
        except BaseException:
            batch._release(nbytes)
            raise
        writer = None
        batch.submit(stage, raws, meta, nbytes)
    except (Exception, cp.CheckpointMiss) as exc:
        ctx.step(f"  {stage} checkpoint not kept: {type(exc).__name__}: {exc}")


def abandon(ctx):
    ctx.step_prefix = {}
    batch = getattr(ctx, "step_batch", None)
    if batch is not None:
        ctx.step_batch = None
        batch.close()


def _install(source, target):
    # The file name is the hash of the complete packed bytes. Check even
    # an existing file so a damaged or truncated cache repairs itself.
    if not target.is_symlink() and target.is_file() and target.stat().st_size == source.stat().st_size:
        with target.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() == target.name:
                return
    try:
        replace_file(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
            raise
        # The system temporary folder can be on another volume.
        with replacing(target) as temporary:
            shutil.copyfile(source, temporary)


def _prune(folder, used):
    for path in folder.iterdir():
        part = len(path.name) == 64 and all(c in "0123456789abcdef" for c in path.name)
        if path.name in ("steps-v1", "steps-v2") or (part and path.name not in used):
            path.unlink(missing_ok=True)


def publish(ctx):
    batch = getattr(ctx, "step_batch", None)
    if batch is None:
        # A local solve invalidates the old index without capturing new
        # boundaries. Do not keep a whole generation of unreachable arrays.
        folder = _folder(ctx)
        if not folder.is_symlink() and not folder.parent.is_symlink() and folder.is_dir():
            if not (folder / INDEX).exists():
                try:
                    _prune(folder, set())
                except OSError:
                    pass
        return
    try:
        batch.finish(ctx)
        folder = _folder(ctx)
        if folder.is_symlink() or folder.parent.is_symlink():
            return
        folder.mkdir(parents=True, exist_ok=True)
        records = getattr(ctx, "step_prefix", {}).copy()
        outputs = cp._terrain_outputs(ctx.out_dir)
        # A water edit rewrites coupling and provenance below the ice
        # boundary. That must not retire the ice for the next water edit.
        for name in ("tec", "clim", "glacial"):
            if name in records:
                records[name]["outputs"] = outputs
        for stage, point in batch.points.items():
            inputs = getattr(ctx, "saved_head" if stage in ("civ", "fant") else "saved_ground", None)
            if inputs:
                if stage not in ("civ", "fant"):
                    point["outputs"] = outputs
                records[stage] = dict(point, key=_key(ctx, stage, inputs))
        # One generation per boundary, shared arrays counted only once.
        keep, used, total = {}, set(), 0
        for stage in ("glacial", "civ", "fant", "hyd", "surface", "clim", "tec"):
            if stage not in records or (stage == "fant" and "civ" not in keep):
                continue
            files = {name: size for name, size, *_ in records[stage]["parts"] if name not in used}
            # The signed index is bounded separately on read. Include it
            # in the on-disk cap, including shared-part references.
            index_size = len(cp._canonical({**keep, stage: records[stage]}).encode()) + 65
            if index_size <= 4 * 1024 ** 2 and total + sum(files.values()) + index_size <= LIMIT:
                keep[stage] = records[stage]
                total += sum(files.values())
                used.update(files)
        for name in used:
            source = batch.folder / name
            if source.is_file():
                _install(source, folder / name)
        data = cp._canonical(keep).encode()
        signature = cp._sign(cp._secret(create=True), data).encode()
        content = signature + b"\n" + data
        index = folder / INDEX
        if (index.is_symlink() or not index.is_file() or index.stat().st_size != len(content)
                or index.read_bytes() != content):
            atomic_write_bytes(str(index), content)
        _prune(folder, used)
    except Exception as exc:
        ctx.step(f"  stage checkpoints not saved: {exc}")
    finally:
        abandon(ctx)


def _load(ctx, record, terrain=None):
    def read(part):
        name, size, offset, length, digest, width = part
        path = _folder(ctx) / name
        if path.is_symlink() or path.stat().st_size != size:
            raise cp.CheckpointMiss("saved field")
        with path.open("rb") as handle:
            handle.seek(offset)
            data = handle.read(length)
        if len(data) != length or hashlib.sha256(data).hexdigest() != digest:
            raise cp.CheckpointMiss("saved field")
        raw = zstd.decompress(data) if zstd and data.startswith(b"\x28\xb5\x2f\xfd") else zlib.decompress(data)
        if width > 1:
            return np.frombuffer(raw, np.uint8).reshape(width, -1).T.copy(order="C")
        return raw

    state, *arrays = record["parts"]
    buffers = (bytearray(read(part)) if part[-1] == 1 else read(part) for part in arrays)
    reader = _Reader(io.BytesIO(read(state)), ctx, buffers)
    reader.links = _links(terrain)
    value = reader.load()
    if (sorted(vars(value)) != record["fields"]
            or [sorted(vars(obj)) for obj in _objects(value)] != record["attributes"]):
        raise cp.CheckpointMiss("stage attributes")
    return value


def resume(ctx, *, terrain=None, inspect=False):
    """Find the last matching prefix. Missing/corrupt entries fall back in order."""
    records = _index(ctx)
    if not records or getattr(ctx, "coast_lasso_scope", None) is not None:
        return None, None
    people = terrain is not None
    try:
        inputs = cp.head_inputs(ctx) if people else cp.terrain_inputs(ctx)
    except Exception:
        return None, None
    outputs = None
    for stage in reversed(POINTS[-2:] if people else POINTS[:-2]):
        record = records.get(stage)
        try:
            if not record or record["key"] != _key(ctx, stage, inputs):
                continue
            if not people:
                if outputs is None:
                    outputs = cp._terrain_outputs(ctx.out_dir)
                if outputs != record["outputs"]:
                    continue
            if stage == "fant" and records["civ"]["key"] != _key(ctx, "civ", inputs):
                continue
            if inspect:
                # Do not decompress the world to quote a rebuild. Missing or
                # truncated buffers can already be ruled out at review time.
                needed = (record, records["civ"]) if stage == "fant" else (record,)
                folder = _folder(ctx)
                if any((folder / name).stat().st_size != size for r in needed
                       for name, size, *_ in r["parts"]):
                    continue
                return stage, None
            if stage == "fant":
                point = _load(ctx, records["civ"], terrain)
                point.magic = _load(ctx, record, terrain)
            else:
                point = _load(ctx, record, terrain)
            # A full publication discards the old index. Carry forward the
            # preceding boundaries only, never an unrelated later snapshot.
            ctx.step_prefix = {k: records[k] for k in POINTS[:POINTS.index(stage) + 1] if k in records}
            return stage, point
        except (Exception, cp.CheckpointMiss):
            continue
    return None, None


def planned_after(world_dir, effective, *, at_peoples):
    """The same authenticated search as execution, without unpickling."""
    try:
        ctx = cp._planning_ctx(world_dir, effective)
        if ctx is None:
            return None
        from .coast_lasso import changed_loops
        from .override import get_world_overrides
        from .sphere import Grid
        ctx.grid = Grid(ctx.cfg.width, ctx.cfg.height, ctx.cfg.radius_km, drawing=True)
        ctx.coast_lasso_scope = changed_loops(ctx.grid, get_world_overrides(world_dir), effective)
        stage, _ = resume(ctx, terrain=True if at_peoples else None, inspect=True)
        return stage
    except (Exception, cp.CheckpointMiss):
        return None
