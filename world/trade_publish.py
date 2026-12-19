"""Publish the private simulation, people, transport and Chronicle as one undo."""
from __future__ import annotations

import dataclasses
import filecmp
import os
from pathlib import Path
import shutil
import tempfile

from . import publication_journal as journal, trade_sheet
from .manifest import load_manifest, read_json
from .override import _merge_overrides, get_world_overrides, save_world_overrides
from .trade_features import feature_operations, story_pins
from .trade_preview import load, discard
from .ui_text import Text


def pending(folder, run_id):
    run = load(folder)
    if not run or run["run_id"] != run_id or run.pop("stale"):
        raise ValueError("Trade preview is no longer current")
    return run


def _chronicle(folder, run, label):
    from .history_eras import build_timeline, realm_colour
    from .history_ground import saved_fingerprint
    from .historical_state import verified_state
    from .living_history import file_verified_run

    rid = run["run_id"]
    start = run["params"]["start_year"]
    end = start+run["params"]["span"]-1
    prefix = "trade_"+rid
    # Separate ids let a trade era coexist with every ordinary run.
    events = [dict(e, id=prefix+"_"+e["id"]) for e in run.get("events", [])]
    events.append(dict(id=prefix, type="other", kind="trade", title=str(label),
                       year=end, prominence=100, participants=[r["name"] for r in run["realms"]]))
    record = dict(run, key=rid, events=events)
    state = None
    # Only the parent frame can be interpreted by Chronicle's political raster.
    # Local ownership stays with the native frame in the immutable run.
    if not run.get("local") and run["geometry"]["kind"] == "globe":
        record["fingerprint"] = saved_fingerprint(str(folder))
        eras = dict(key=rid, fingerprint=record["fingerprint"], engine_version=run["engine_version"],
                    start_year=start, end_year=end, towns=run["history_towns"], roads=run["roads"],
                    realms=[dict(r, colour=realm_colour(i)) for i, r in enumerate(run["realms"])],
                    owners=build_timeline(run["initial_owner"], run["transfers"], start, end))
        state = verified_state(str(folder), record, eras, run["labels"])
    file_verified_run(str(folder), record, state, era_prefix=prefix+"_",
                      ids_file="history_chronicle_ids_"+prefix+".json")


def _rebuild(folder, target, run, ops, pins=()):
    """Writers with in-place output need an independent scratch folder.
    Publish only their reviewed products, never their temporary revision."""
    from .scientific_validation import validate_saved_world
    from .generation_performance import worker_limit

    shutil.copytree(folder, target, ignore=shutil.ignore_patterns(
        ".publication-journal", "revisions", "objects", ".export-cache", "*.lock"))
    sheet = run["geometry"]["kind"] in ("sheet", "torus", "ring")
    original = trade_sheet.baseline(target) if sheet else None
    updates = {"feature_removals": ops, **({"custom_pois": list(pins)} if pins else {})}
    with worker_limit(1):
        if sheet:
            from .config import load_saved_config
            from .flat_world import build
            save_world_overrides(str(target), _merge_overrides(get_world_overrides(str(target)), updates))
            cfg = load_saved_config(read_json(str(target/"world_config.json"), {}))[0]
            build(dataclasses.replace(cfg, out_dir=str(target)))
        else:
            from .override import resimulate_with_overrides
            resimulate_with_overrides(folder.name, run["world_seed"],
                                      (load_manifest(str(folder)) or {}).get("preset") or "balanced",
                                      updates, output_dir=str(target), register=False, name_continuity=True)
    summary = read_json(str(target/"world_summary.json"), {})
    edits = summary.get("feature_edits", {})
    applied = {row["id"] for group in ("civilization", "settlement")
               for row in edits.get(group, []) if row["status"] == "applied"}
    if any(op["id"] not in applied for op in ops):
        raise ValueError("Unbuilt trade features")
    return (trade_sheet.validate_sheet(target) if sheet else validate_saved_world(target)), original


def accept(folder, run_id, label, *, worker=False):
    folder = Path(folder).resolve()
    run = pending(folder, run_id)
    ops = feature_operations(run)
    pins = story_pins(run)
    updates = {"feature_removals": ops, **({"custom_pois": pins} if pins else {})}
    with tempfile.TemporaryDirectory(prefix="trade-build-") as scratch:
        target = Path(scratch)/folder.name
        validation = original = None
        if (ops or pins) and not run.get("local"):
            if worker:
                from .build_process import rebuild_copy
                validation, original = rebuild_copy(_rebuild, folder, target, run, ops, pins)
            else:
                validation, original = _rebuild(folder, target, run, ops, pins)

        def stage(copy):
            if run != pending(folder, run_id):
                raise ValueError("Trade source changed")
            if not ops and not pins:
                return
            if run.get("local"):
                new = _merge_overrides(get_world_overrides(str(folder)), updates)
                save_world_overrides(str(copy), new)
                return
            for path in target.rglob("*"):
                name = path.relative_to(target).as_posix()
                if name != "overrides.json" and journal.covered(name) != "output":
                    continue
                if not path.is_file() or name == "world_config.json":
                    continue
                dest = copy/name
                if dest.is_file() and filecmp.cmp(path, dest, shallow=False):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.unlink(missing_ok=True)
                shutil.copyfile(path, dest)

        with trade_sheet.verified_baseline(folder, original):
            result = journal.publish(folder, stage, run, lambda copy: _chronicle(copy, run, label),
                                     label=label, base_revision=run.get("base_revision"),
                                     numerical_validation=validation, kind="trade_accept")
    discard(folder, run_id)
    return result


def publish_job(handle, folder, run_id, label):
    try:
        handle.progress(.1, "Growing trade…")
        result = accept(folder, run_id, label, worker=True)
        handle.complete(Text("Filed in Chronicle"), outputs={"trade_run": result["run_id"]})
    except Exception as exc:
        handle.fail(exc, Text("Could not file the run. Check the current world and branch."))
