"""Durable evidence that a generation finished writing one coherent snapshot.

Individual output files are replaced atomically, but the whole build is not one
filesystem transaction. A revision ID alone therefore cannot prove completion.
This journal is begun before simulation writes, then sealed only after saved
data validation and fingerprints of the delivered outputs. Recovery never
rewrites author documents or guesses that an interrupted write was harmless.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

from .manifest import atomic_write_json, load_json, load_manifest, update_manifest
from .windows_safe import replace_file

SCHEMA_VERSION = 1
FILENAME = "publication_state.json"
# Public, generated state only. Revisions, manuscripts, author overrides, job
# logs and derived caches (world/storage.py's classify_path, which includes the
# generated Compendium pages) are outside this completion record, so a compact
# backup that leaves the cache out restores to a world that still verifies.
RECORD_FILES = frozenset({
    "world_data.npz", "world_config.json", "world_summary.json", "world_lore.json",
    "world_lore.generated.json", "world_names.generated.json", "name_sites.json",
    "world_naming_baseline.json", "simulation_health.json", "world_features.geojson",
    "hydrology_graph.json", "tectonic_provenance.json", "moisture_provenance.json",
    "orbital_forcing.json", "climate_coupling.json", "physiography.json", "aquifers.json", "domestication.json",
    "ridge_skeleton.json", "ridge_skeleton.geojson", "provinces.json", "provinces.npz",
    "divisions.json", "divisions.npz",
    "atlas_source.json", "atlas_fields.npz", "transport_source.json", "WORLDBOOK.md",
    "terrain_import.json", "nation_brief_report.json", "realm_handbooks.zip", "vectors_bundle.zip",
    "terrain_datum_migration.json", "walls.json", "canals.json",
})
GENERATED_FOLDERS = ("projection_sources", "plates", "arms", "handbooks", "city_plans", "vectors")
_MAP = re.compile(r"\d{2}_.+\.(?:png|svg)\Z", re.IGNORECASE)


def _read(root: Path) -> dict | None:
    path = root / FILENAME
    if path.is_symlink():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) and value.get("schema_version") == SCHEMA_VERSION else None


def _safe_path(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError("Invalid publication file path")
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Publication output is a symlink: {relative}")
    return current


def on_demand_output(name):
    """Sources are sealed. These drawings can be created or evicted later."""
    from .data_sheets import managed
    return name.startswith('plates/') or managed(name)


def _inventory(root: Path, *, deferred=False) -> list[str]:
    names = {name for name in RECORD_FILES if os.path.lexists(root / name)}
    names.update(entry.name for entry in root.iterdir() if _MAP.fullmatch(entry.name))
    for relative in GENERATED_FOLDERS:
        folder = _safe_path(root, relative)
        if not folder.exists():
            continue
        for parent, dirs, files in os.walk(folder, followlinks=False):
            # A symlink must not let a save acquire or inspect outside files.
            for name in (*dirs, *files):
                if (Path(parent) / name).is_symlink():
                    raise ValueError(f"Publication output is a symlink: {name}")
            # Retired atlas sheets are preserved separately, not delivered as
            # part of this build. Renderer cache folders are equally independent.
            dirs[:] = [name for name in dirs if name != "retired" and not name.startswith(".")]
            names.update((Path(parent) / name).relative_to(root).as_posix()
                         for name in files if not name.startswith("."))
    if deferred:
        # Optional regenerated sheets can appear or be evicted without
        # invalidating the original, signed numerical inputs.
        names = {name for name in names if not on_demand_output(name)}
    from .storage import classify_path
    return sorted(name for name in names if classify_path(name) != "derived_cache")


def _fingerprint(path: Path) -> str:
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    after = path.stat()
    signature = lambda stat: (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    if signature(before) != signature(after):
        raise OSError(f"Publication output changed while being checked: {path.name}")
    return digest.hexdigest()


def product_digest(path, name, deferred):
    if deferred and name == "world_summary.json":
        # The atlas can be drawn, interrupted and resumed after sealing.
        # Its own source stamps cover those two fields. Still protect all
        # other summary fields, especially the inputs to lazy products.
        summary = load_json(path)
        if not isinstance(summary, dict):
            raise ValueError("Invalid saved summary")
        for key in ("atlas_plates", "atlas_render"):
            summary.pop(key, None)
        return hashlib.sha256(json.dumps(summary, sort_keys=True).encode()).hexdigest()
    return _fingerprint(path)


def verify(world_dir: str | Path, record: dict | None = None) -> dict:
    """Verify the entire recorded output inventory; no world files are changed."""
    root = Path(world_dir)
    record = _read(root) if record is None else record
    if not isinstance(record, dict) or record.get("phase") != "complete":
        return {"verified": False, "reason": "No completed build record is available"}
    files = record.get("files")
    if (record.get("schema_version") != SCHEMA_VERSION or not isinstance(files, dict)
            or not files or not isinstance(record.get("outputs"), dict)
            or not re.fullmatch(r"[a-f0-9]{32}", str(record.get("build_id") or ""))
            or any(type(record["outputs"].get(name)) is not bool for name in ("numerical", "summary"))):
        return {"verified": False, "reason": "The completed build record is incomplete"}
    required = {"world_config.json"}
    if record["outputs"].get("numerical"):
        required.add("world_data.npz")
    if record["outputs"].get("summary"):
        required.add("world_summary.json")
    disabled = {name for name, enabled in (("world_data.npz", record["outputs"]["numerical"]),
                                           ("world_summary.json", record["outputs"]["summary"])) if not enabled}
    if disabled.intersection(files) or any(os.path.lexists(root / name) for name in disabled):
        return {"verified": False, "reason": "A disabled output still exposes data from an earlier build"}
    if not required.issubset(files):
        return {"verified": False, "reason": "The build record does not cover required outputs"}
    try:
        current = set(_inventory(root, deferred=record.get("deferred_maps") is True))
        changed = [name for name, digest in files.items() if name in current
                   and product_digest(_safe_path(root, name), name, record.get("deferred_maps") is True) != digest]
        missing = sorted(set(files) - current)
        added = sorted(current - set(files))
    except (OSError, ValueError, TypeError) as error:
        return {"verified": False, "reason": str(error)}
    verified = not (changed or missing or added)
    return {"verified": verified, "build_id": record.get("build_id"),
            "reason": ("Saved outputs match a completed build" if verified
                       else "Saved outputs differ from the completed build"),
            "changed": changed, "missing": missing, "added": added}


def begin(world_dir: str | Path) -> dict:
    """Persist the incomplete state before any generated file can change."""
    root = Path(world_dir)
    previous = prior = _read(root)
    if prior and prior.get('phase') == 'map_ready':
        from .publication_work import wait
        if not wait(root):
            raise ValueError("Cannot start a rebuild before the previous publication finishes")
        previous = prior = _read(root)
    # Only one prior completed snapshot is needed, not an ever-growing chain.
    if previous and previous.get("phase") != "complete":
        previous = previous.get("previous")
    if not verify(root, previous)["verified"]:
        previous = None
    manifest = load_manifest(str(root))
    before_status = (manifest or {}).get("project_status")
    owns_status = bool(manifest) and before_status not in {"generating", "editing"}
    if owns_status:
        # Also covers direct rebuild callers, outside the usual job runner.
        # A quit between this write and the journal is conservatively incomplete.
        update_manifest(str(root), {"project_status": "editing"})
    begun = {
        "schema_version": SCHEMA_VERSION, "phase": "preparing",
        "build_id": uuid.uuid4().hex, "started_at": time.time(),
        "previous": previous, "status_before": before_status, "owns_status": owns_status,
    }
    atomic_write_json(str(root / FILENAME), begun)
    if prior and prior.get("phase") == "complete":
        # A finished world keeps a copy of what this build may replace, so a
        # build that does not finish puts it back (world/publication_rollback.py).
        # The journal as it was goes back with it, whether or not the files
        # verified: the world is then exactly what it was before the build.
        from .folder_access import moving
        from . import publication_rollback
        with moving(str(root)):
            begun["rollback"] = publication_rollback.keep(root, begun["build_id"], prior)
        atomic_write_json(str(root / FILENAME), begun)
    return begun


def _roll_back(root: Path, record: dict) -> bool:
    """Put the world back as it was before this build; True when done.

    The failed build is remembered on the journal (``rolled_back``), with the
    checks that failed, so the job and a later reader can say what happened.
    Files the caller wrote before the build began are the caller's to put
    back (world/world_update_job_runners.py).
    """
    from . import publication_rollback
    if not record.get("rollback"):
        return False
    kept = publication_rollback.put_back(root, record["build_id"])
    if kept is None:
        return False
    current = _read(root) or record
    failed = {"build_id": record["build_id"], "at": time.time()}
    if current.get("validation_failure"):
        failed["validation_failure"] = current["validation_failure"]
    atomic_write_json(str(root / FILENAME), {**kept["journal"], "rolled_back": failed})
    return True


def abandon(world_dir: str | Path, begun: dict | None, *, committed: bool) -> bool:
    """Put back what a build that stopped had replaced; never author data.

    Returns True when the world is as it was before the build. Restores only
    a status this wrapper owned.
    """
    from .folder_access import moving
    from . import publication_rollback
    root = Path(world_dir)
    restored = False
    if begun and begun.get("rollback"):
        if committed:
            try:
                with moving(str(root)):
                    restored = _roll_back(root, begun)
            except OSError:
                # The copy stays; the next start finishes putting it back.
                restored = False
        else:
            # Nothing was replaced; the pre-commit hold put back the rest.
            publication_rollback.discard(root)
    if begun and begun.get("owns_status"):
        update_manifest(str(world_dir), {"project_status": "incomplete" if committed and not restored
                                       else begun.get("status_before") or "incomplete"})
    return restored


def rolled_back(world_dir: str | Path) -> dict | None:
    """The failed build whose files were put back, while the journal says so."""
    record = _read(Path(world_dir))
    value = (record or {}).get("rolled_back")
    return value if isinstance(value, dict) else None


def writing(world_dir: str | Path) -> None:
    root = Path(world_dir)
    record = _read(root)
    if not record or record.get("phase") != "preparing":
        raise RuntimeError("The world publication journal was not prepared")
    record["phase"] = "writing"
    atomic_write_json(str(root / FILENAME), record)


def retire_disabled_outputs(world_dir: str | Path, *, numerical: bool, summary: bool) -> None:
    """Remove obsolete optional files from the live world after its commit point.

    Keep their exact bytes in a build-specific recovery folder. The two explicit
    generated outputs are the whole allowlist; author files are never moved.
    """
    root = Path(world_dir)
    record = _read(root)
    if not record or record.get("phase") != "writing" or not re.fullmatch(
            r"[a-f0-9]{32}", str(record.get("build_id") or "")):
        raise RuntimeError("Optional outputs can only be retired after publication begins writing")
    retired = dict(record.get("retired_outputs") or {})
    for name, enabled in (("world_data.npz", numerical), ("world_summary.json", summary)):
        if enabled or not os.path.lexists(root / name):
            continue
        source = _safe_path(root, name)
        if not source.is_file():
            raise ValueError(f"Optional output is not a file: {name}")
        relative = f".retired-generated/{record['build_id']}/{name}"
        destination = _safe_path(root, relative)
        if destination.exists():
            raise ValueError(f"A retired output already exists for this build: {name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        replace_file(source, destination)
        retired[name] = relative
        # Persist each move. A process exit between move and journal still
        # leaves recoverable bytes and a writing/incomplete publication.
        record["retired_outputs"] = retired
        atomic_write_json(str(root / FILENAME), record)


def _validation_failure_message(checks: list[dict]) -> str:
    """Give job logs actionable detail without dumping an entire report."""
    def brief(value, limit=180):
        text = " ".join(str(value).split())
        if len(text) <= limit:
            return text
        # File errors often end with the useful filename after a long user
        # directory. Retain both ends rather than cutting away that filename.
        head = (limit - 1) * 2 // 3
        return text[:head] + "…" + text[-(limit - head - 1):]

    ids = [brief(row["id"], 100) for row in checks]
    message = f"World publication validation failed: {', '.join(ids[:10])}"
    if len(ids) > 10:
        message += f" (+{len(ids) - 10} more checks)"
    details = []
    for row in checks[:3]:
        evidence = row.get("evidence") or {}
        issues = evidence.get("issues")
        reasons = ([brief(issue) for issue in issues[:3]]
                   if isinstance(issues, list) and issues else
                   [brief(evidence["reason"])] if evidence.get("reason") else [])
        detail = brief(row.get("message") or row["id"])
        if reasons:
            detail += ": " + "; ".join(reasons)
        details.append(f"{brief(row['id'], 100)}: {detail}")
    if details:
        message += "; " + " | ".join(details)
    return message[:2400]


MAP_INPUTS = ("world_data.npz", "world_config.json", "world_summary.json", "world_lore.json",
              "atlas_source.json", "hydrology_graph.json")


def is_handoff(record):
    return bool(record and record.get("phase") == "map_ready"
                and isinstance(record.get("remaining"), dict)
                and isinstance(record.get("build_id"), str)
                and re.fullmatch(r"[a-f0-9]{32}", record["build_id"]))


def map_ready(world_dir, remaining, *, reserve=None):
    """Durably hand off an openable map. Never call this a verified build.

    All inputs to the remaining products are already on disk. Retain the
    rollback copy until the second part has actually passed its checks.
    """
    root = Path(world_dir)
    record = _read(root)
    if not record or record.get('phase') != 'writing':
        raise RuntimeError("Map publication was not prepared")
    for name in MAP_INPUTS:
        if not _safe_path(root, name).is_file():
            raise ValueError(f"Map publication lacks {name}")
    if reserve:
        # Exclude an automatic restart in Studio before a head reader
        # can see this marker, including across Create's folder rename.
        reserve(record['build_id'])
    record.update(phase='map_ready', map_at=time.time(), remaining=remaining, deferred_maps=True)
    atomic_write_json(str(root / FILENAME), record)
    return record['build_id']


def finish(world_dir: str | Path, *, numerical: bool = True, summary: bool = True,
           validated=None, continuation=None) -> dict:
    """Validate and seal final outputs before the job can report completion.

    ``validated``, when given, is a call that returns this world's
    ``validate_saved_world`` report, begun by a caller once every file it
    reads was final."""
    from .folder_access import moving
    from .scientific_validation import publication_checks

    root = Path(world_dir)
    # HTTP renders can update generated maps. Drain those requests before the
    # short verification/recording phase so their outputs cannot race the seal.
    with moving(str(root)):
        record = _read(root)
        if continuation is not None:
            if not record or record.get("phase") != "map_ready" or record.get("build_id") != continuation:
                raise RuntimeError("This map was superseded by another publication")
        elif not record or record.get("phase") not in {"preparing", "writing"}:
            raise RuntimeError("The world publication journal was not prepared")
        required = {"world_config.json"}
        if numerical:
            required.add("world_data.npz")
        if summary:
            required.add("world_summary.json")
        disabled = [name for name, enabled in (("world_data.npz", numerical), ("world_summary.json", summary))
                    if not enabled and os.path.lexists(root / name)]
        if disabled:
            raise ValueError(f"World publication still exposes disabled outputs: {', '.join(disabled)}")
        missing = sorted(name for name in required if not _safe_path(root, name).is_file())
        if missing:
            raise ValueError(f"World publication lacks required outputs: {', '.join(missing)}")
        for name in required:
            if name.endswith(".json"):
                value = load_json(root / name)
                if not isinstance(value, dict) or not value:
                    raise ValueError(f"World publication has an empty or invalid {name}")
        validation = ((validated() if validated is not None else publication_checks(root))
                      if numerical else None)
        if not numerical:
            from .datum_migration_validation import saved_check
            datum_migration = saved_check(root)
            if datum_migration is not None and datum_migration.status == 'error':
                raise ValueError(f'World publication validation failed: terrain.datum_migration; {datum_migration.message}')
        if validation and not validation.get("integrity_passed", validation["passed"]):
            failed = [row for row in validation["checks"] if row["status"] == "error"]
            # A long upgrade must retain the evidence behind its failure, not
            # merely the invariant ID. This is diagnostic metadata on the
            # existing unfinished journal, never a completion seal or repair.
            record["validation_failure"] = {
                "checked_at": time.time(), "schema_version": validation["schema_version"],
                "counts": validation["counts"], "passed": validation["passed"],
                "integrity_passed": validation.get("integrity_passed", validation["passed"]),
                "failed_checks": failed,
            }
            message = _validation_failure_message(failed)
            try:
                atomic_write_json(str(root / FILENAME), record)
            except (OSError, ValueError) as error:
                # A full disk must not replace the original validation failure
                # with an unrelated exception while attempting to explain it.
                message += f"; Could not save failure details: {type(error).__name__}"
            raise ValueError(message)
        files = {name: product_digest(_safe_path(root, name), name, continuation is not None)
                 for name in _inventory(root, deferred=continuation is not None)}
        completed = {
            "schema_version": SCHEMA_VERSION, "phase": "complete",
            "build_id": record["build_id"], "started_at": record["started_at"],
            "completed_at": time.time(), "files": files,
            "outputs": {"numerical": numerical, "summary": summary},
            "validation": ({"schema_version": validation["schema_version"],
                            "counts": validation["counts"],
                            "passed": validation["passed"],
                            "integrity_passed": validation.get("integrity_passed", validation["passed"]),
                            "dry_channel_consistency_passed": validation.get("dry_channel_consistency_passed"),
                            "physical_errors": [row for row in validation["checks"]
                                                if row["status"] == "error"
                                                and row["evidence"].get("failure_kind") == "physical_contradiction"]}
                           if validation else None),
        }
        if continuation is not None:
            completed.update(map_at=record["map_at"], deferred_maps=True)
        if record.get("retired_outputs"):
            completed["retired_outputs"] = dict(record["retired_outputs"])
        atomic_write_json(str(root / FILENAME), completed)
        from .publication_rollback import discard
        discard(root)
        if record.get("owns_status"):
            update_manifest(str(root), {"project_status": "completed"})
        return completed


def last_completed_build_id(world_dir: str | Path) -> str | None:
    """Revision provenance only; this cheap lookup is not an integrity check."""
    record = _read(Path(world_dir))
    if record and (record.get("phase") == "complete" or is_handoff(record)):
        return record.get("build_id")
    return None


def recover(world_dir: str | Path) -> dict:
    """Promote matching finished outputs, or put an unfinished build's files
    back from the copy kept before it wrote; author files are never touched."""
    from . import publication_rollback
    root = Path(world_dir)
    record = _read(root)
    if is_handoff(record):
        # A quit between the map handoff and the job recording its revision.
        # The head read restarts the tail. This is not a validation seal.
        if all(_safe_path(root, name).is_file() for name in MAP_INPUTS):
            return {"verified": False, "map_ready": True, "build_id": record["build_id"]}
    result = verify(root, record)
    if result["verified"]:
        publication_rollback.discard(root)
        return result
    if record and record.get("phase") in {"preparing", "writing", "map_ready"}:
        # An exit while the build wrote, or while its files were being put
        # back, leaves the kept copy: finish putting the world back as it was.
        if _roll_back(root, record):
            result = verify(root)
            if result["verified"]:
                result["reason"] = "The unfinished build's files were put back as they were before it began"
            return result
        previous = record.get("previous")
        if isinstance(previous, dict):
            unchanged = verify(root, previous)
            if unchanged["verified"]:
                atomic_write_json(str(root / FILENAME), previous)
                publication_rollback.discard(root)
                return {**unchanged, "reason": "The interrupted build left the previous completed outputs unchanged"}
            result = unchanged
        result["phase"] = record["phase"]
    return result
