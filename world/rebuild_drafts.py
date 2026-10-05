"""Durable, isolated full rebuilds.

Accepting a draft publishes it as a separate world; adopting it replaces the
source world in place, keeping every identity that still matches and the
replaced world beside the draft until the author lets it go.
"""
from __future__ import annotations
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import numpy as np
from PIL import Image
from .manifest import atomic_write_json, load_manifest, read_json, record_revision
from .jobs import REGISTRY, GenerationCancelled
from .sculpt_review import review_world

LOCK = threading.RLock()
ID = re.compile(r"[a-f0-9]{32}")
ACTIVE = {"queued", "building"}
FIELDS = (("elevation", "Elevation", "m", .01), ("land", "Land / sea", "", 0),
          ("temp_annual", "Annual temperature", "°C", .01),
          ("precip_annual", "Annual precipitation", "mm/year", .01),
          ("biome_id", "Biome classification", "", 0),
          ("is_river", "River footprint", "", 0), ("lake", "Lake footprint", "", 0))


def _root(source):
    return Path(source).parent / ".rebuild-drafts"


def _folder(source, identifier):
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ValueError("Invalid rebuild draft identity")
    root = _root(source)
    folder = root / identifier
    if root.is_symlink() or folder.is_symlink():
        raise ValueError("Draft folders must be local directories")
    return folder


def _read(folder):
    if (folder / "draft.json").is_symlink():
        raise ValueError("Draft metadata must be a local file")
    state = read_json(str(folder / "draft.json"))
    if not isinstance(state, dict):
        raise ValueError("Rebuild draft is unavailable")
    return state


def _write(folder, state):
    atomic_write_json(str(folder / "draft.json"), state)


def _display_cache(relative):
    """Recognized generated displays, not arbitrary exports or authored inputs."""
    from .presentation import PROJECTION_IDS
    from .storage import STYLE_CACHE_RE
    parts = Path(relative).parts
    return (relative in {"projection_sources/01_relief.png", "projection_sources/02_biomes.png"}
            or bool(STYLE_CACHE_RE.fullmatch(relative))
            or len(parts) >= 4 and parts[0] == "projections" and parts[1] in PROJECTION_IDS
            and bool(re.fullmatch(r"presentation-v[0-9]+", parts[2])) and relative.endswith(".png"))


def _viewing_cache(relative):
    """Measurements kept beside the world the first time a map needs them
    (the geosites and the placed deposits), each keyed on the saved fields and
    measured again identically when missing or out of date."""
    from .deposits import CACHE_DIR as DEPOSITS
    from world.geosite_specs import CACHE_DIR as GEOSITES
    return Path(relative).parts[0] in {GEOSITES, DEPOSITS}


def signature(source, version=3):
    """Detect ordinary source changes without repeatedly loading numerical arrays."""
    from .upsample import is_rebuildable_scaled_cache_path
    if version not in {1, 2, 3}: raise ValueError("Unknown draft freshness version")
    inputs = set()
    if version >= 2:
        config = read_json(str(Path(source) / "world_config.json"), {}) or {}
        if isinstance(config, dict):
            for field in ("terrain_heightmap_path", "tectonic_intent_path", "geologic_foundation_path"):
                value = config.get(field)
                if isinstance(value, str) and value: inputs.add(os.path.relpath(Path(source) / value, source))
    rows = []
    for entry in sorted(Path(source).rglob("*")):
        relative = str(entry.relative_to(source))
        # Kept map pictures, and the measurements some maps keep, arrive
        # whenever the author looks at a map; looking never changes the world.
        ignored = relative.split(os.sep)[0] in {"renders", ".render-cache"} or is_rebuildable_scaled_cache_path(relative) or version >= 2 and (_display_cache(relative) or _viewing_cache(relative))
        if version >= 3:
            # New signatures ignore derived viewport tiles and cooperative
            # session/OS lock markers. Older signatures retain their exact
            # recorded meaning; an explicitly configured input always wins.
            ignored = ignored or Path(relative).parts[0] == ".map-tiles" or relative in {
                ".cartovox-edit-session.json", ".cartovox-documents.lock"}
        if ignored and relative not in inputs:
            continue
        if entry.is_symlink():
            raise ValueError("Copy linked files into this world before building a draft")
        if entry.is_file():
            stat = entry.stat()
            rows.append((str(entry.relative_to(source)), stat.st_size, stat.st_mtime_ns))
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def _own(source, identifier):
    folder = _folder(source, identifier)
    state = _read(folder)
    if state.get("target_id") != "world_" + identifier:
        raise ValueError("Draft destination identity is invalid")
    if state["source_id"] != Path(source).name:
        raise ValueError("This draft belongs to another world")
    return folder, state


def reserve(source, submission, identifier):
    with LOCK:
        folder = _folder(source, identifier)
        request = {key: submission.get(key) for key in ("active_revision", "override_strategy", "overrides")}
        if folder.exists():
            _, state = _own(source, identifier)
            if state["submission"] != request:
                raise ValueError("This draft identity was already used for different edits")
            return folder, state, False
        if (Path(source).parent / ("world_" + identifier)).exists():
            raise ValueError("This draft identity already belongs to a saved world")
        existing = list_drafts(source)
        if sum(row["status"] not in {"discarded", "accepted", "restored"} for row in existing) >= 3:
            raise ValueError("Keep at most three drafts per world. Discard a draft before building another.")
        review = review_world(str(source), Path(source).name, request["overrides"],
                              request["override_strategy"], request["active_revision"])
        if REGISTRY.status_snapshot(Path(source).name, "", 0).get("status") in {"running", "queued"}:
            raise RuntimeError("Wait for the source world job before building a draft")
        config = read_json(str(Path(source) / "world_config.json"))
        if not isinstance(config, dict) or config.get("seed") is None:
            raise ValueError("A saved simulation recipe and seed are required")
        # A portable source is required. Never let the worker read changing external inputs.
        for field in ("terrain_heightmap_path", "tectonic_intent_path", "geologic_foundation_path"):
            value = config.get(field)
            if value and not (Path(source) / value).resolve().is_relative_to(Path(source).resolve()):
                raise ValueError("Copy imported simulation inputs into this world before building a draft")
        manifest = load_manifest(str(source)) or {}
        source_signature = signature(source)
        folder.mkdir(parents=True)
        state = {"id": identifier, "source_id": Path(source).name,
                 "target_id": "world_" + identifier, "status": "queued", "created_at": time.time(),
                 "source_signature": source_signature, "signature_version": 3, "submission": request,
                 "seed": int(config["seed"]), "preset": manifest.get("preset", "balanced"),
                 "name": str(manifest.get("name") or "World") + " — rebuilt copy", "review": review}
        _write(folder, state)
        return folder, state, True


def public(source, state, source_signature=None):
    result = {key: state.get(key) for key in ("id", "target_id", "status", "created_at", "name", "error", "report")}
    review = state.get("review") or {}
    if isinstance(review, dict) and isinstance(
            review.get("local_regeneration"), dict):
        result["local_regeneration"] = review["local_regeneration"]
    from .rebuild_identity import project
    if result.get("report"):
        result["report"] = {**result["report"], "continuity": project(state)}
    result["active_revision"] = state["submission"]["active_revision"]
    result["adopted"] = bool(state.get("adopted"))
    result["original_kept"] = bool(state.get("adopted")) and (_folder(source, state["id"]) / REPLACED).is_dir()
    result["stale"] = state["status"] != "accepted" and (source_signature or signature(source, state.get("signature_version", 1))) != state["source_signature"]
    if state["status"] in ACTIVE:
        job = REGISTRY.status_snapshot(state["target_id"], "", 0)
        result["progress"] = job.get("progress", 0)
        result["step"] = job.get("current_step", "Building isolated draft…")
        if job.get("status") not in {"running", "queued"}:
            result["status"] = "interrupted"
            result["error"] = "Draft build was interrupted. Discard it and build another."
    job = REGISTRY.status_snapshot(state['target_id'], '', 0)
    if state['status'] == 'ready' and job.get('kind') == 'rebuild_accept' and job.get('status') in {'running', 'queued'}:
        result.update(status='saving', progress=job.get('progress', 0), step=job.get('current_step', 'Preparing name transfer…'))
    elif state['status'] == 'ready' and (Path(_folder(source, state['id']))/'name-application').exists():
        result['error'] = 'An earlier name transfer was interrupted. Saving retries from the unchanged reviewed draft; discarding removes its temporary files.'
    return result


def list_drafts(source):
    root = _root(source)
    if root.is_symlink():
        raise ValueError("Draft folders must be local directories")
    result = []
    signatures = {}
    for folder in root.glob("*"):
        if folder.is_symlink() or not ID.fullmatch(folder.name):
            continue
        state = read_json(str(folder / "draft.json"), {})
        if isinstance(state, dict) and state.get("source_id") == Path(source).name:
            version = state.get("signature_version", 1)
            if version not in signatures: signatures[version] = signature(source, version)
            result.append(public(source, state, signatures[version]))
    return sorted(result, key=lambda row: (row["status"] in {"accepted", "discarded"}, -row["created_at"]))[:20]


def _protected_ground(after, shape):
    """The cells the rebuilt world's own sculpt protections cover, or None.

    Read from the rebuilt copy's effective overrides, so an appended edit
    and the protections already in the world both count.
    """
    from .edit_schema import enabled_operations
    from .sphere import Grid
    from .terrain_protection import sculpt_protection_mask
    overrides = read_json(str(Path(after) / "overrides.json"), {}) or {}
    operations = [op for op in enabled_operations(overrides.get("elevation_nudges") or [])
                  if op.get("mode") == "protect"]
    if not operations:
        return None
    config = read_json(str(Path(after) / "world_config.json"), {}) or {}
    grid = Grid(shape[1], shape[0], float(config.get("radius_km") or 6371.0))
    mask = np.zeros(shape, dtype=bool)
    for operation in operations:
        try:
            mask |= sculpt_protection_mask(grid, operation)
        except (TypeError, ValueError):
            continue
    return mask if mask.any() else None


def compare(before, after):
    from .rebuild_change_maps import change_map
    rows, change_maps = [], []
    with np.load(Path(before) / "world_data.npz", allow_pickle=False) as old, np.load(Path(after) / "world_data.npz", allow_pickle=False) as new:
        shape = old["elevation"].shape
        if len(shape) != 2 or not all(shape):
            raise ValueError("A non-empty two-dimensional saved grid is required")
        original_land = np.asarray(old["land"], dtype=bool) if "land" in old.files and old["land"].shape == shape else old["elevation"] > 0
        if not np.isfinite(new["elevation"]).all():
            raise ValueError("Rebuilt elevations contain invalid values")
        if shape != new["elevation"].shape:
            raise ValueError("The rebuilt grid changed; cell comparisons are unavailable")
        protected = _protected_ground(after, shape)
        for key, label, unit, tolerance in FIELDS:
            if key not in old.files or key not in new.files:
                rows.append({"label": label, "available": False})
                continue
            a, b = np.asarray(old[key]), np.asarray(new[key])
            if a.shape != shape or b.shape != shape or not np.isfinite(a).all() or not np.isfinite(b).all():
                rows.append({"label": label, "available": False})
                continue
            delta = b.astype(float) - a.astype(float)
            mask = np.abs(delta) > tolerance
            row = {"label": label, "available": True, "changed_cells": int(mask.sum()),
                   "percent": float(mask.mean()*100), "tolerance": tolerance, "unit": unit}
            if unit:
                row.update(minimum=float(delta.min()), maximum=float(delta.max()))
            if protected is not None:
                # Inside and outside the protected ground, so an author can see
                # the protection held where it promises to (elevation) and
                # what else still moved inside it.
                row.update(protected_cells=int(protected.sum()),
                           changed_inside_protection=int((mask & protected).sum()),
                           changed_outside_protection=int((mask & ~protected).sum()))
            rows.append(row)
            change_maps.append(change_map(a, b, original_land, key=key, label=label, unit=unit,
                                          tolerance=tolerance, protected=protected))
        from .rebuild_location_maps import capture as capture_locations
        rebuilt_land = np.asarray(new['land'], dtype=bool) if 'land' in new.files and new['land'].shape == shape else new['elevation'] > 0
        location_maps = capture_locations(before, after, original_land, rebuilt_land)
    old_summary = read_json(str(Path(before) / "world_summary.json"), {}) or {}
    new_summary = read_json(str(Path(after) / "world_summary.json"), {}) or {}
    from .rebuild_continuity import compare as compare_continuity
    continuity = compare_continuity(before, after, old_summary, new_summary)
    continuity["location_maps"] = location_maps
    records = []
    for key, label in (("cradles", "Settlement hearths"), ("secondary_centres", "Secondary settlements"),
                       ("names", "Generated names"), ("lore", "Generated lore")):
        a, b = old_summary.get(key), new_summary.get(key)
        records.append({"label": label, "available": a is not None and b is not None,
                        "changed": a != b, "before_count": len(a) if isinstance(a, (list, dict)) else None,
                        "after_count": len(b) if isinstance(b, (list, dict)) else None})
    images = []
    for file, label in (("01_relief.png", "Relief and water"), ("02_biomes.png", "Biomes"), ("12_civilisation.png", "Settlements and routes")):
        pair = {"label": label}
        for key, directory in (("before", before), ("after", after)):
            path = Path(directory) / file
            if path.is_file():
                with Image.open(path) as img:
                    img.thumbnail((640, 400)); stream = io.BytesIO(); img.convert("RGB").save(stream, format="PNG")
                    pair[key] = "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()
        if "before" in pair and "after" in pair:
            images.append(pair)
    from .rebuild_references import capture
    from .rebuild_reference_apply import capture_targets
    from .rebuild_name_review import capture as capture_names
    references = capture(before); references["targets"] = capture_targets(after)
    references["name_evidence"] = capture_names(after)
    from .rebuild_canon import capture as capture_canon
    references["canon_evidence"] = capture_canon(before, after)
    return {"references": references, "fields": rows, "records": records, "images": images, "change_maps": change_maps, "continuity": continuity,
            "notice": "Measured after the full rebuild. Numeric tolerances are shown; missing fields are unavailable. Collection flags compare whole saved records. Settlement and route correspondence is reviewed separately below. Map thumbnails are downsampled."}


def cell(folder, state, payload):
    """Every compared field at one saved cell, before and after the rebuild.

    Read from the draft's own baseline and rebuilt copy -- the pair the
    change maps were drawn from -- so a picked cell always agrees with the
    colour under it, whatever has happened to the original world since.
    """
    if state.get("status") not in {"ready", "accepted"}:
        raise RuntimeError("Only a finished draft can be read cell by cell")
    try:
        row, col = int((payload or {}).get("row")), int((payload or {}).get("col"))
    except (TypeError, ValueError):
        raise ValueError("Choose a cell by its row and column") from None
    from .biomes import BIOME_NAMES
    before, after = folder / "before", folder / "world"
    with np.load(before / "world_data.npz", allow_pickle=False) as old, \
            np.load(after / "world_data.npz", allow_pickle=False) as new:
        shape = old["elevation"].shape
        if not (0 <= row < shape[0] and 0 <= col < shape[1]):
            raise ValueError(f"That cell is outside the {shape[1]} × {shape[0]} saved grid")
        fields = []
        for key, label, unit, tolerance in FIELDS:
            if key not in old.files or key not in new.files or old[key].shape != shape or new[key].shape != shape:
                fields.append({"key": key, "label": label, "available": False})
                continue
            a, b = old[key][row, col], new[key][row, col]
            entry = {"key": key, "label": label, "unit": unit, "available": True,
                     "changed": bool(abs(float(b) - float(a)) > tolerance)}
            if key == "biome_id":
                name = lambda i: BIOME_NAMES[int(i)] if 0 <= int(i) < len(BIOME_NAMES) else f"Biome {int(i)}"
                entry.update(before=name(a), after=name(b))
            elif key in {"land", "is_river", "lake"}:
                entry.update(before=bool(a), after=bool(b))
            else:
                entry.update(before=round(float(a), 2), after=round(float(b), 2),
                             delta=round(float(b) - float(a), 2))
            fields.append(entry)
    protected = _protected_ground(after, shape)
    height, width = shape
    return {"row": row, "col": col,
            "lat": round(90.0 - (row + 0.5) * 180.0 / height, 3),
            "lon": round(-180.0 + (col + 0.5) * 360.0 / width, 3),
            "inside_protection": None if protected is None else bool(protected[row, col]),
            "fields": fields, "changed": [entry["label"] for entry in fields if entry.get("changed")]}


def _relocate_config(directory, old_root, new_root):
    # These paths are recipe inputs, not arbitrary author text or external scene links.
    files = list(Path(directory).rglob("world_config.json")) + [Path(directory) / "atlas_source.json"]
    for file in files:
        if not file.is_file():
            continue
        def walk(value):
            if isinstance(value, dict): return {k: walk(v) for k, v in value.items()}
            if isinstance(value, list): return [walk(v) for v in value]
            if isinstance(value, str) and value.startswith(str(old_root) + os.sep):
                return str(new_root) + value[len(str(old_root)):]
            if value == str(old_root): return str(new_root)
            return value
        atomic_write_json(str(file), walk(read_json(str(file))))


def run(handle, source, identifier):
    folder, state = _own(source, identifier)
    target = folder / "world"
    try:
        if signature(source, state.get("signature_version", 1)) != state["source_signature"]:
            raise ValueError("The source world changed before copying. Build a new draft.")
        state["status"] = "building"; _write(folder, state)
        handle.log("Copying this world into an isolated draft. The original stays unchanged.")
        def copy_file(src, dst):
            handle.cancel()
            return shutil.copy2(src, dst)
        # The source's saved simulation is keyed to its own folder and is
        # never valid in the draft's.
        shutil.copytree(source, target, copy_function=copy_file,
                        ignore=shutil.ignore_patterns(".stage-cache", ".render-cache"))
        if signature(source, state.get("signature_version", 1)) != state["source_signature"]:
            raise ValueError("The source changed while copying. Build a new draft.")
        _relocate_config(target, source, target)
        # Keep a compact comparison baseline, not a second full world copy.
        baseline = folder / "before"; baseline.mkdir()
        for name in ("rock_overrides.json", "world_data.npz", "world_summary.json", "world_config.json", "world_features.geojson", "world.json", "entity_identities.json", "lore_overrides.json", "name_choices.json", "campaigns.json", "regional_projects.json", "world_lore.json", "01_relief.png", "02_biomes.png", "12_civilisation.png"):
            if (target / name).is_file(): shutil.copy2(target / name, baseline / name)
        from .override import resimulate_with_overrides
        resimulate_with_overrides(state["target_id"], state["seed"], state["preset"], state["submission"]["overrides"],
            output_dir=str(target), register=False, merge_existing=state["submission"]["override_strategy"] == "append",
            log_callback=handle.log, progress_callback=handle.progress, cancel_callback=handle.cancel)
        handle.cancel()
        if (target / "world_data.npz").stat().st_mtime_ns == (baseline / "world_data.npz").stat().st_mtime_ns:
            raise ValueError("The rebuild did not write a new numerical archive")
        report = compare(baseline, target)
        state.update(status="ready", report=report)
        _write(folder, state)
        handle.complete("Draft ready. Compare it before saving a separate world.")
    except GenerationCancelled as error:
        state.update(status="cancelled", error=str(error)); _write(folder, state)
        handle.cancelled(error, "Draft cancelled", "The original world is unchanged.")
    except Exception as error:
        state.update(status="failed", error=str(error)); _write(folder, state)
        handle.fail(error)


#: Inside a draft folder: the world an in-place adoption replaced.
REPLACED = "replaced"


def _landed(source, state):
    """Where an accepted draft lives: a new world, or the source's own folder."""
    return Path(source) if state.get("adopted") else Path(source).parent / state["target_id"]


def _adopted_here(source, identifier):
    origin = read_json(str(Path(source) / "rebuild_origin.json"), {}) or {}
    return origin.get("draft_id") == identifier and bool(origin.get("adopted_in_place"))


def _finish_accept(source, folder, state):
    state["status"] = "accepted"
    state.pop("error", None)
    _write(folder, state)
    if (folder / "before").exists(): shutil.rmtree(folder / "before")
    (folder / "reference-application.json").unlink(missing_ok=True)
    from .rebuild_name_apply import cleanup
    cleanup(folder)
    destination = _landed(source, state)
    if ((read_json(str(destination/'rebuild_origin.json'), {}) or {}).get('draft_id') == state['id']
            and (folder/'world').exists()):
        shutil.rmtree(folder/'world')
    from .manager import rebuild_index, invalidate_search_index
    rebuild_index(); invalidate_search_index()
    return public(source, state)


def act(source, identifier, action, payload=None, *, _accept_job=False, progress=None):
    progress = progress or (lambda fraction, label: None)
    if action != 'status' and not _accept_job and isinstance(identifier, str) and ID.fullmatch(identifier):
        job = REGISTRY.status_snapshot('world_'+identifier, '', 0)
        if job.get('kind') == 'rebuild_accept' and job.get('status') in {'running', 'queued'}:
            raise RuntimeError('This rebuilt copy is being saved. Wait for name transfer to finish before changing or discarding it.')
    with LOCK:
        folder, state = _own(source, identifier)
        if action == "status": return public(source, state)
        if action == "cell": return cell(folder, state, payload)
        if action in {"review-identity", "review-reference"}:
            if state["status"] != "ready": raise RuntimeError("Only a ready, unaccepted draft can be reviewed")
            published = Path(source).parent / state["target_id"]
            if published.is_dir() and (read_json(str(published / "rebuild_origin.json"), {}) or {}).get("draft_id") == identifier:
                _finish_accept(source, folder, state)
                raise RuntimeError("The rebuilt copy has already been saved. Identity review is read-only; refresh drafts.")
            if signature(source, state.get("signature_version", 1)) != state["source_signature"]: raise RuntimeError("The source changed. Build a fresh draft before reviewing identities.")
            from .rebuild_identity import decide, review_state
            from .rebuild_reference_apply import choose, restore
            restore(folder, state)
            if action == "review-reference": choose(folder, state, payload or {})
            else:
                version = review_state(state)["version"]
                decide(state, payload or {})
                if review_state(state)["version"] != version:
                    state["cleared_reference_selections"] = len(state.get("reference_selections") or {})
                    state["reference_selections"] = {}
                    state["name_owner_decisions"] = {}
            _write(folder, state)
            return public(source, state)
        if action == "cancel":
            response, code = REGISTRY.request_cancel(state["target_id"])
            if code >= 400: raise RuntimeError(response["error"])
            if response.get("status") == "cancelled":
                state.update(status="cancelled", error="Draft cancelled before it started.")
                _write(folder, state)
            return public(source, state)
        if action not in {"accept", "adopt", "discard", "restore-original"}: raise ValueError("Unknown draft action")
        if action == "restore-original": return _restore_original(source, folder, state)
        if action == "discard" and state.get("adopted"): return _release_original(source, folder, state)
        in_place = action == "adopt"
        busy_ids = ([] if _accept_job else [state["target_id"]]) + ([Path(source).name] if action in {"accept", "adopt"} else [])
        if any(REGISTRY.status_snapshot(key, "", 0).get("status") in {"running", "queued"} for key in busy_ids):
            raise RuntimeError("Wait for the current world job to finish before accepting or discarding.")
        destination = Path(source) if in_place else Path(source).parent / state["target_id"]
        if state["status"] == "accepted": return _finish_accept(source, folder, state)
        # Recover a process interruption after the atomic directory rename.
        if _adopted_here(source, identifier):
            state["adopted"] = True
            return _finish_accept(source, folder, state)
        if destination.is_dir() and (read_json(str(destination / "rebuild_origin.json"), {}) or {}).get("draft_id") == identifier:
            return _finish_accept(source, folder, state)
        if action == "discard":
            for name in ("world", "before"):
                if (folder / name).exists(): shutil.rmtree(folder / name)
            (folder / "reference-application.json").unlink(missing_ok=True)
            from .rebuild_name_apply import cleanup
            cleanup(folder)
            state.update(status="discarded"); state.pop("report", None); _write(folder, state)
            return public(source, state)
        if state["status"] != "ready": raise RuntimeError("Only a completed draft can be accepted")
        if signature(source, state.get("signature_version", 1)) != state["source_signature"]:
            raise RuntimeError("The source world changed. Keep it and build a fresh comparison draft.")
        target = folder / "world"
        if not in_place and destination.exists(): raise RuntimeError("The destination world already exists")
        from .rebuild_reference_apply import apply, restore
        restore(folder, state)
        from .rebuild_identity import confirm_matches, project, publish
        if in_place:
            # Replacing the original keeps every identity that still matches.
            confirm_matches(state)
            try:
                project(state)
            except (ValueError, RuntimeError) as error:
                raise RuntimeError("The name and canon transfers you chose no longer fit once every match keeps "
                                   "its identity. Review them, then replace the world again.") from error
            _write(folder, state)
        from . import rebuild_name_apply as names
        impact = (project(state) or {}).get('reference_impact') or {}
        has_names = bool(impact.get('name_transfer_count'))
        has_canon = bool(impact.get('canon_transfer_count'))
        has_text = has_names or has_canon
        from . import rebuild_canon as canon
        if has_text: progress(.05, 'Checking space and copying the reviewed draft…')
        stage = names.prepare(folder, state) if has_text else folder
        target = stage/'world'
        try:
            if has_text:
                publish(target, {**state, "status": "accepted"})
                progress(.35, 'Applying reviewed canon and refreshing lore, Compendium pages and exports…' if has_canon else 'Transferring names and rebuilding lore, city plans and exports…')
                if has_canon: canon.apply(target, state)
                if has_names: names.apply(target, state)
                elif has_canon: canon.refresh(target)
            if has_text: progress(.85, 'Checking identities and saving the completed copy…')
            apply(stage, state, names_prepared=has_text)
            if not has_text: publish(target, {**state, "status": "accepted"})
            _relocate_config(target, folder/'world', destination)
            manifest = load_manifest(str(target)) or {}
            if in_place:
                original = load_manifest(str(source)) or {}
                manifest.update(id=Path(source).name, name=original.get("name") or manifest.get("name"),
                                project_status="completed")
            else:
                manifest.update(id=state["target_id"], name=state["name"], project_status="completed")
            atomic_write_json(str(target / "world.json"), manifest)
            record_revision(str(target), kind="sculpt_draft",
                            label="Replaced by its rebuilt draft" if in_place else "Accepted comparison draft",
                            resolved_config=read_json(str(target / "world_config.json")),
                            extra={"source_world_id": state["source_id"], "source_revision": state["submission"]["active_revision"],
                                   **({"adopted_in_place": True} if in_place else {})})
            atomic_write_json(str(target / "rebuild_origin.json"), {"draft_id": identifier, "source_world_id": state["source_id"],
                                                                     **({"adopted_in_place": True} if in_place else {})})
            if signature(source, state.get("signature_version", 1)) != state["source_signature"]:
                raise RuntimeError("The source changed during acceptance. Build a fresh draft.")
            if has_names: names.validate(folder/'world', project(state)['reference_impact'])
            if has_canon: canon.validate(folder/'world', project(state)['reference_impact'])
            if in_place:
                # Two renames: the original steps aside into the draft folder,
                # then the rebuilt world takes its folder. Either both happen
                # or the original is put straight back.
                kept = folder / REPLACED
                if kept.exists(): shutil.rmtree(kept)
                os.rename(source, kept)
                try:
                    os.rename(target, source)
                except BaseException:
                    os.rename(kept, source)
                    raise
                state["adopted"] = True
                state["adopted_signature"] = signature(source, state.get("signature_version", 1))
            else:
                os.rename(target, destination)
        finally:
            if has_text: names.cleanup(folder)
            elif target.exists(): restore(folder, state)
        return _finish_accept(source, folder, state)



def _restore_original(source, folder, state):
    """Put the replaced world back, while the adopted one is still untouched."""
    if not state.get("adopted"):
        raise RuntimeError("This draft replaced nothing; there is no original to put back")
    kept = folder / REPLACED
    if not kept.is_dir():
        raise RuntimeError("The original is no longer kept")
    if not _adopted_here(source, state["id"]):
        raise RuntimeError("This world is no longer the one the draft replaced it with")
    if signature(source, state.get("signature_version", 1)) != state.get("adopted_signature"):
        raise RuntimeError("The world has been edited since it was replaced; putting the original back "
                           "would lose that work. Save a copy of it first if you still want the original.")
    if REGISTRY.status_snapshot(Path(source).name, "", 0).get("status") in {"running", "queued"}:
        raise RuntimeError("Wait for the current world job to finish before putting the original back.")
    undone = folder / "adopted"
    if undone.exists(): shutil.rmtree(undone)
    os.rename(source, undone)
    try:
        os.rename(kept, source)
    except BaseException:
        os.rename(undone, source)
        raise
    shutil.rmtree(undone, ignore_errors=True)
    state.update(status="restored", adopted=False)
    state.pop("adopted_signature", None)
    _write(folder, state)
    from .manager import rebuild_index, invalidate_search_index
    rebuild_index(); invalidate_search_index()
    return public(source, state)


def _release_original(source, folder, state):
    """Let the replaced world go once the author is happy with the new one."""
    kept = folder / REPLACED
    if kept.exists(): shutil.rmtree(kept)
    return public(source, state)


def run_name_accept(handle, source, identifier, action='accept'):
    """Keep long derived-output work visible to polling and app-close checks."""
    try:
        act(source, identifier, action, _accept_job=True, progress=handle.progress)
        handle.complete('World replaced by its rebuilt draft; the original is kept until you let it go.'
                        if action == 'adopt' else
                        'Rebuilt copy saved; rendered map labels can now be refreshed.')
    except Exception as error:
        with LOCK:
            folder, state = _own(source, identifier)
            state['error'] = str(error)
            _write(folder, state)
        handle.fail(error, 'Reviewed text changes did not finish. The draft is available to retry.')
