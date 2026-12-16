"""Session-private trade previews. World checkpoints and revisions stay untouched."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import secrets
import tempfile
import threading

from .folder_access import reading
from .history_engine import RunParams, Stopped
from .history_ground import HISTORY_INPUT_FILES
from .history_pins import PINS_FILE
from .jobs import GenerationCancelled
from .manifest import atomic_write_json
from .trade_history import simulate
from .ui_text import Text

_lock = threading.Lock()
_session = None


def _slot(folder):
    global _session
    if _session is None:
        _session = tempfile.TemporaryDirectory(prefix="cartovox-trade-")
    return Path(_session.name)/(hashlib.sha256(str(Path(folder).resolve()).encode()).hexdigest()+".json")


def _stamp(folder, region=None, scope=None):
    digest = hashlib.sha256()
    inputs = [*HISTORY_INPUT_FILES, PINS_FILE, "overrides.json", "hydrology_graph.json", "atlas_source.json"]
    if region:
        from .region_generation import build_path
        from .region_peoples import peoples_path
        from .region_maps import spec_path
        inputs.extend([spec_path(str(folder), region[0]), build_path(str(folder), *region),
                       peoples_path(str(folder), *region)])
    if scope and scope.get("continent"):
        from .continents import continent_record
        digest.update(json.dumps(continent_record(str(folder), scope["continent"]), sort_keys=True).encode())
    # Job progress and last-opened metadata rewrite world.json. Only its
    # identity, seed and active revision determine this preview.
    from .manifest import load_manifest
    manifest = load_manifest(str(folder)) or {}
    digest.update(json.dumps([manifest.get(k) for k in ("world_id", "seed", "active_revision")]).encode())
    for name in inputs:
        if name == "world.json":
            continue
        try:
            st = (Path(folder)/name).stat()
        except FileNotFoundError:
            continue
        digest.update(f"{name}/{st.st_size}/{st.st_mtime_ns}".encode())
    return digest.hexdigest()


def request(body):
    from .region_maps import LEVEL_ORDER
    params = RunParams.read(body)
    seed = body.get("run_seed")
    region = body.get("region")
    focus = body.get("focus")
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("seed")
    if region is not None and not (isinstance(region, list) and len(region) == 2
            and re.fullmatch(r"r[a-f0-9]{10}", str(region[0])) and region[1] in LEVEL_ORDER):
        raise ValueError("region")
    if focus is not None and not (isinstance(focus, list) and len(focus) == 2 and all(
            type(n) in (float, int) and math.isfinite(n) and abs(n) <= bound
            for n, bound in zip(focus, (180, 90)))):
        raise ValueError("focus")
    scope = {}
    continent = body.get("continent")
    if continent is not None:
        if type(continent) is not int or continent < 1 or region:
            raise ValueError("continent")
        scope["continent"] = continent
    return dict(params=params.as_dict(), run_seed=seed, region=region, focus=focus, scope=scope)


def _read(folder):
    try:
        return json.loads(_slot(folder).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def load(folder):
    with _lock:
        result = _read(folder)
    if result is not None:
        result["stale"] = result["stamp"] != _stamp(folder, result.get("region"), result.get("geometry", {}).get("scope"))
    return result


def discard(folder, run_id):
    with _lock:
        result = _read(folder)
        if not result or result["run_id"] != run_id:
            return False
        _slot(folder).unlink()
        _slot(folder).with_suffix(".resume").unlink(missing_ok=True)
        return True


def run(handle, folder, options):
    def report(years, total):
        if years % 5 == 0:
            handle.progress(years/total, "Growing trade…")

    try:
        with reading(folder):
            from .manifest import load_manifest, read_json
            scope = options.get("scope")
            stamp = _stamp(folder, options["region"], scope)
            with _lock:
                restart = _slot(folder).with_suffix(".resume")
            saved = read_json(str(restart), {}) or {}
            same = saved.get("options") == options and saved.get("stamp") == stamp
            def save(points):
                atomic_write_json(str(restart), dict(options=options, stamp=stamp, checkpoints=points), compact=True)
            result = simulate(folder, options["params"], options["run_seed"], region=options["region"],
                              scope=scope, progress=report, stop=handle.stop_requested,
                              checkpoints=saved["checkpoints"] if same else (), save=save)
            revision = (load_manifest(str(folder)) or {}).get("active_revision")
            result.update(run_id=secrets.token_hex(16), focus=options["focus"], stamp=stamp, base_revision=revision)
            if handle.stop_requested():
                raise Stopped("cancelled")
            if stamp != _stamp(folder, options["region"], scope):
                raise ValueError("changed")
            with _lock:
                atomic_write_json(str(_slot(folder)), result, compact=True)
                restart.unlink(missing_ok=True)
        handle.complete(Text("Trade preview ready"), outputs={"trade_run": result["run_id"]})
    except (Stopped, GenerationCancelled) as exc:
        handle.cancelled(exc, Text("Trade preview stopped"), "[cancelled] trade")
    except Exception as exc:
        handle.fail(exc, Text("Trade preview failed"))
