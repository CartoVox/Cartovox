"""Saved-world restore, settings rebuild and version-update jobs."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
import os
import tempfile
import time
from typing import Any

from .jobs import GenerationCancelled, JobHandle
from .manifest import (
    atomic_write_json,
    check_revision,
    load_manifest,
    load_world_brief,
    read_json,
    record_revision,
    restore_revision_files,
    save_world_brief,
    update_manifest,
)
from world.job_runner_common import _saved_config, _set_project_status
from .windows_safe import rename_path, replace_file
from .ui_text import Figure, Text


# ---------------------------------------------------------------------------
# Revision restore, erosion acceptance, resolution upgrade, re-simulation
# ---------------------------------------------------------------------------

def _left_as_it_was(world_dir: str, committed: bool, put_back=None) -> bool:
    """Whether a failed rebuild left the world it started from.

    Before the commit nothing was replaced. After it, the publication puts
    the files back as they were when the build began
    (world/publication_rollback.py); ``put_back`` undoes what the job itself
    wrote before that.
    """
    if not committed:
        return True
    from . import publication
    if publication.rolled_back(world_dir) is None:
        return False
    if put_back is not None:
        put_back()
    return True


@dataclass(frozen=True)
class RestoreSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    revision_id: str
    expected_revision: str | None = None
    system_root: str | None = None


def _revision_name(world_dir: str, revision_id: str) -> str:
    """A revision by the name its row shows ("Terrain sculpt"), not its id.

    "Restored r0001" sent the author to work out which version r0001 was.
    A name saved as a plain message stays translatable; one with values of
    its own is said as it was saved.
    """
    rows = (load_manifest(world_dir) or {}).get("revisions") or []
    row = next((item for item in rows if isinstance(item, Mapping)
                and item.get("id") == revision_id), None)
    if not row:
        return revision_id
    said = (row.get("i18n") or {}).get("label") if isinstance(row.get("i18n"), Mapping) else None
    if isinstance(said, Mapping):
        return Text(str(said["key"])) if said.get("key") and not said.get("values") \
            else str(row.get("label") or revision_id)
    # A plain saved name ("Initial generation") is its own message.
    return Text(str(row["label"])) if row.get("label") else revision_id


def _follow_home(world_dir: str, handle: JobHandle) -> None:
    """A region world opens on its region: a rebuild that moved the world
    under it builds the region again before the job says it is done, as
    Update does. Without this the finished job showed, and opened, the
    region as it was before the change. Any other world, and a region the
    change did not reach, is left alone. The time left is what the region
    took last time."""
    from .manifest import read_json
    from .region_generation import TILES_SHARE, build_path
    from .region_worlds import MANIFEST_KEY, home_state, rebuild_home
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if not isinstance(record, Mapping) or not record.get("region") or not record.get("level"):
        return
    rid, level = str(record["region"]), str(record["level"])
    try:
        if home_state(world_dir, rid, level) == "ready":
            return
        built = (read_json(build_path(world_dir, rid, level), None) or {}).get("measured") or {}
        took = float(built.get("seconds") or 0.0) / TILES_SHARE
        started = time.time()

        def left():
            remaining = max(5, round(took - (time.time() - started)))
            return {"eta": remaining, "range": None, "confidence": None} if took else None

        rebuild_home(world_dir, log=handle.log, progress=lambda fraction, label: handle.progress(
            0.95 + 0.045 * fraction, label, left))
    except Exception as exc:  # noqa: BLE001 - the host world itself rebuilt cleanly
        handle.log(f"[region] the region map could not be rebuilt ({exc}); "
                   "it is built again when the world opens")


def run_restore(handle: JobHandle, spec: RestoreSpec) -> None:
    from .override import resimulate_with_overrides

    world_dir = spec.world_dir
    revision_id = spec.revision_id
    try:
        # A revision that cannot be restored whole is refused before the
        # world is checkpointed or marked: it used to gain a "Before
        # restoring" revision and read incomplete with nothing restored.
        if (spec.expected_revision is not None
                and (load_manifest(world_dir) or {}).get("active_revision") != spec.expected_revision):
            raise ValueError(Text("This basin repair is no longer the active revision."))
        check_revision(world_dir, revision_id)
    except (OSError, ValueError) as exc:
        handle.fail(exc)
        return
    _set_project_status(world_dir, "editing")
    name = _revision_name(world_dir, revision_id)
    try:
        record_revision(
            world_dir, kind="pre_restore",
            label=Text("Before restoring {revision}", revision=name),
            resolved_config=_saved_config(world_dir),
        )
        restored = restore_revision_files(world_dir, revision_id)
        handle.log(f"restored {len(restored['files'])} authoritative files "
                   f"from {revision_id}")
        resimulate_with_overrides(
            spec.world_id, spec.seed, spec.preset, {},
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel,
            output_dir=world_dir, register=not spec.system_root)
        _follow_home(world_dir, handle)
        record_revision(
            world_dir, kind="restore", label=Text("Restored {revision}", revision=name),
            resolved_config=_saved_config(world_dir),
            extra={"restored_from": revision_id},
        )
        _set_project_status(world_dir, "completed")
        if spec.system_root:
            record_revision(
                spec.system_root, kind="restore", label=Text("Restored {revision}", revision=name),
                resolved_config=_saved_config(world_dir),
                extra={"restored_from": revision_id, "sheet_dir": os.path.relpath(world_dir, spec.system_root)},
            )
            _set_project_status(spec.system_root, "completed")
        handle.complete(Text("Restored {revision_id}", revision_id=name), eta=None,
                        clear_atlas_phase=False)
    except GenerationCancelled as exc:
        # Revision files already changed; the archive may still describe the
        # pre-restore world. Cancelling cannot certify those as one snapshot.
        _set_project_status(world_dir, "incomplete")
        handle.cancelled(
            exc, Text("Restore cancelled"),
            "[cancelled] Restore stopped; rebuild the restored settings before opening this world.")
    except Exception as exc:
        _set_project_status(world_dir, "incomplete")
        handle.fail(exc)


#: What the job card says when a rebuild failed after it began writing and
#: the world's files were put back as they were.
_UNCHANGED_STEP = Text("Rebuild failed; the world is as it was before it started")


def _show_preview(handle: JobHandle):
    """Hand the rebuild's provisional pictures (world/live_preview.py) to the
    job the page already polls, as a new world's build does."""
    return lambda frame: handle.update(live_preview=frame)


def _fail(handle: JobHandle, error: BaseException, unchanged: bool) -> None:
    if unchanged:
        handle.fail(error, _UNCHANGED_STEP, world_unchanged=True)
    else:
        handle.fail(error)


#: What a settings rebuild that was stopped says, by its subject.
RUN_CANCELLED = {
    "erosion": Text("Erosion run cancelled"),
    "climate": Text("Climate run cancelled"),
    "coast": Text("Coast run cancelled"),
    "health_repair": Text("Health repair run cancelled"),
    "generated_lore": Text("Generated lore run cancelled"),
    "civilisation": Text("Civilisation run cancelled"),
    "naming": Text("Naming run cancelled"),
}


@dataclass(frozen=True)
class ErosionAcceptSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    label: str
    settings: Mapping[str, Any]
    updated_config: Mapping[str, Any]
    #: What the restore point is called, and the settings' key beside it.
    revision_kind: str = "erosion"
    subject: str = "erosion"
    #: World Brief sections the setting also lives in, written once the
    #: rebuild has finished (the naming families are both a setting and a
    #: line of the brief). Nothing the rebuild reads.
    brief_updates: Mapping[str, Any] | None = None
    #: The health repair the settings carry out, for the rebuilt report to
    #: say what came of it (world/health_repair.py).
    repair: Mapping[str, Any] | None = None
    #: Measure the world's climate and water before and after, for the
    #: review a climate change shows when it finishes (world/climate_lab.py).
    review: bool = False
    #: A disc world's record as the change leaves it (its warmest ring and
    #: warm band moved: world/disc_worlds.py ring_changes), written into its
    #: manifest once the rebuild has finished.
    disc: Mapping[str, Any] | None = None
    setup: Mapping[str, Any] | None = None
    # Only the home-orbit editor stages extra moon changes for tides.
    sky_moons: list | None = None
    sky_revision: str | None = None


def _measured(world_dir: str) -> Mapping[str, Any] | None:
    """A climate review's measures, or None: a review never fails a rebuild."""
    from .climate_lab import climate_measures
    try:
        return climate_measures(world_dir)
    except Exception:  # noqa: BLE001 - the rebuild is what was asked for
        return None


def _update_brief(world_dir: str, updates: Mapping[str, Any]) -> None:
    """Merge ``{section: {key: value}}`` into the world's saved brief."""
    brief = load_world_brief(world_dir)
    if brief is None:
        return
    for section, values in updates.items():
        brief[section] = {**(brief.get(section) or {}), **dict(values)}
    save_world_brief(world_dir, brief)


def run_erosion_accept(handle: JobHandle, spec: ErosionAcceptSpec) -> None:
    """Rebuild a world with accepted settings, or leave it as it was.

    Written for the Erosion Lab and shared by any saved-world setting that
    takes a rebuild (generated lore is the other). The re-simulation reads its
    settings from ``world_config.json``, so the new values have to be written
    there first. Until the rebuild commits, the saved world is still the old
    one, so a cancel or a failure before that point puts the previous settings
    back: otherwise the next edit would quietly rebuild with values the author
    never saw applied.
    """
    from .override import resimulate_with_overrides

    world_dir = spec.world_dir
    config_path = os.path.join(world_dir, "world_config.json")
    started = time.time()
    before_status = (load_manifest(world_dir) or {}).get("project_status") or "incomplete"
    try:
        with open(config_path, "rb") as handle_in:
            previous_config = handle_in.read()
    except OSError:
        previous_config = None
    _set_project_status(world_dir, "editing")
    committed = False

    def _commit() -> None:
        nonlocal committed
        committed = True
        handle.protect(
            "Writing the updated world; cancellation is no longer "
            "offered so the maps and the archive cannot disagree.")

    previous_sky = None
    staged_sky_path = None
    staged_config = False

    def _put_back_previous_settings() -> None:
        if staged_sky_path is not None:
            if previous_sky is None:
                from pathlib import Path
                Path(staged_sky_path).unlink(missing_ok=True)
            else:
                _restore_bytes(staged_sky_path, previous_sky)
        if staged_config and previous_config is not None:
            _restore_bytes(config_path, previous_config)

    def _restore_bytes(path, content):
        fd, temporary = tempfile.mkstemp(prefix=".erosion-", dir=world_dir)
        with os.fdopen(fd, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        replace_file(temporary, path)

    before = _measured(world_dir) if spec.review else None
    try:
        stats = {}
        # An edit to the disc's frame or a brief's words alone leaves the
        # numerical world intact, even when it has no simulation checkpoint.
        if not spec.setup or spec.settings:
            if spec.sky_revision is not None:
                from . import sky_observatory as sky
                if sky.revision(world_dir) != spec.sky_revision:
                    raise sky.StaleSky("Sky inputs changed; reopen the explorer before saving")
                if spec.sky_moons is not None:
                    sky_path = os.path.join(world_dir, sky.FILE)
                    if os.path.exists(sky_path):
                        with open(sky_path, "rb") as source:
                            previous_sky = source.read()
                    sky.save(world_dir, {"revision":spec.sky_revision,
                                        "setup":{**sky.load(world_dir), "moons":spec.sky_moons}})
                    staged_sky_path = sky_path
            atomic_write_json(config_path, dict(spec.updated_config))
            staged_config = True
            stats = resimulate_with_overrides(
                spec.world_id, spec.seed, spec.preset, {},
                log_callback=handle.log, progress_callback=handle.progress,
                cancel_callback=handle.cancel, commit_callback=_commit,
                name_continuity=True,
                output_dir=world_dir,
                repair_attempts=[spec.repair] if spec.repair else ())
        if spec.setup:
            _save_setup(world_dir, spec.setup, handle, rebuilt=bool(spec.settings))
        if spec.brief_updates:
            _update_brief(world_dir, spec.brief_updates)
        if spec.disc:
            _update_disc(world_dir, spec.disc)
        _follow_home(world_dir, handle)
        extra: dict = {f"{spec.subject}_settings": dict(spec.settings)}
        outputs = None
        after = _measured(world_dir) if before is not None else None
        if after is not None:
            from .climate_lab import climate_review
            review = climate_review(before, after, label=spec.label)
            review["rebuilt"] = "climate" if (stats or {}).get("rebuilt") == "climate" else "whole"
            extra[f"{spec.subject}_review"] = review
            outputs = {f"{spec.subject}_review": review}
        record_revision(
            world_dir, kind=spec.revision_kind, label=spec.label,
            resolved_config=_saved_config(world_dir), extra=extra)
        if "custom_species" in spec.settings:
            from .manager import invalidate_search_index
            invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        _set_project_status(world_dir, "completed")
        handle.complete(Text("Finished in {seconds}s", seconds=Figure(time.time() - started, ".1f")), outputs=outputs,
                        eta=None, clear_atlas_phase=False)
    except GenerationCancelled as exc:
        if not committed:
            _put_back_previous_settings()
        _set_project_status(world_dir, "incomplete" if committed else before_status)
        subject = spec.subject.replace("_", " ")
        handle.cancelled(exc, RUN_CANCELLED.get(spec.subject) or Text("{subject} run cancelled",
                                                                       subject=subject.capitalize()),
                         f"[cancelled] {subject.capitalize()} run stopped at a "
                         f"safe boundary; the previous {subject} settings are "
                         "back in place.")
    except Exception as exc:
        if not committed:
            _put_back_previous_settings()
        unchanged = _left_as_it_was(world_dir, committed, _put_back_previous_settings)
        _set_project_status(world_dir, before_status if unchanged else "incomplete")
        _fail(handle, exc, committed and unchanged)


def _save_setup(world_dir, setup, handle, *, rebuilt):
    """Keep the edited Create inputs beside the result, including both disc faces."""
    from . import disc_worlds, region_worlds, region_maps
    save_world_brief(world_dir, setup["brief"])
    if "region" not in setup:
        update_manifest(world_dir, {"planet_profile": setup["planet_profile"], "preset": setup["preset"],
                                    "setup_advanced": setup["advanced"]})
        return
    manifest = load_manifest(world_dir)
    current = manifest[region_worlds.MANIFEST_KEY]
    record = {**current, **setup["region"], "stage": current["stage"]}
    if "orbit" not in setup["region"]:
        record.pop("orbit", None)
    disc = record["disc"]
    if not rebuilt and current.get("region") and record["level"] == current["level"]:
        # The rim is painted when viewed. Existing tiles and place records stay valid.
        record["region"] = current["region"]
        update_manifest(world_dir, {region_worlds.MANIFEST_KEY: record})
        return
    for face, key in (("front", "region"), ("back", "back_region")):
        if face == "back" and not disc_worlds.two_sided(disc):
            record.pop(key, None)
        else:
            made = region_maps.create_region(world_dir, disc_worlds.extent(disc, face), manifest.get("name"))
            record[key] = made["id"]
    update_manifest(world_dir, {region_worlds.MANIFEST_KEY: record})
    region_worlds.rebuild_home(world_dir, log=handle.log, progress=handle.progress)


def _update_disc(world_dir: str, disc: Mapping[str, Any]) -> None:
    """The disc world's record says where its warm ring now falls, as its
    rebuilt climate has it; its region is built again after it (_follow_home)."""
    from .manifest import load_manifest, update_manifest
    from .region_worlds import MANIFEST_KEY
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if isinstance(record, Mapping) and isinstance(record.get("disc"), Mapping):
        update_manifest(world_dir, {MANIFEST_KEY: {**record, "disc": dict(disc)}})


@dataclass(frozen=True)
class ResolutionUpgradeSpec:
    source_world_id: str
    source_dir: str
    target_world_id: str
    target_dir: str
    seed: int
    preset: str
    target_tier: str = "full"
    terrain_mode: str = "recipe"


def run_resolution_upgrade(handle: JobHandle,
                           spec: ResolutionUpgradeSpec) -> None:
    from .manager import delete_world, invalidate_search_index, rebuild_index
    from .override import resimulate_with_overrides
    from .resolution_upgrade import prepare_resolution_upgrade

    target_dir = spec.target_dir
    started = time.time()
    try:
        _cfg, prepared = prepare_resolution_upgrade(
            spec.source_dir, target_dir, spec.target_world_id,
            spec.target_tier, spec.terrain_mode)
        handle.checkpoint.world_dir = target_dir
        handle.log(
            f"[upgrade] source project left untouched; rebuilding a "
            f"separate {spec.target_tier}-simulation project")
        handle.log(
            f"[upgrade] grid {prepared['source']['width']}x"
            f"{prepared['source']['height']} -> "
            f"{prepared['target']['width']}x"
            f"{prepared['target']['height']}")
        # The finer world is the same world: names, and everything the
        # author keyed by a place, follow each place that is still there;
        # the rest goes to the author's review, never silently elsewhere.
        stats = resimulate_with_overrides(
            spec.target_world_id, spec.seed, spec.preset, {},
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel, name_continuity=True,
            build_kind="resolution_upgrade")
        update_manifest(target_dir, {
            "name": prepared["target_name"],
            "project_status": "completed",
        })
        record_revision(
            target_dir, kind="resolution_upgrade",
            label="Full-resolution rebuild",
            resolved_config=_saved_config(target_dir),
            extra={
                "source_world_id": spec.source_world_id,
                "source_resolution": prepared["source"],
                "target_resolution": prepared["target"],
                "continuity_notice": prepared["notice"],
                "terrain_mode": prepared["terrain_mode"],
            },
        )
        rebuild_index()
        invalidate_search_index()
        try:
            from .build_history import directory_size, record as record_build
            atlas_render = stats.get("atlas_render") or {}
            record_build(
                time.time() - started, tier=prepared["target_tier"],
                cfg=_cfg, build_kind='resolution_upgrade',
                atlas=bool(atlas_render.get("requested")),
                width=prepared["target"]["width"],
                height=prepared["target"]["height"],
                samples_per_year=int(getattr(_cfg, "climate_samples_per_year", 4)),
                label_output=(atlas_render.get("selection") or {}).get(
                    "label_output", "both"),
                requested_plate_count=int(
                    atlas_render.get("requested_count") or 0),
                completed_plate_count=int(
                    atlas_render.get("completed_count") or 0),
                atlas_source=os.path.isfile(os.path.join(
                    target_dir, "atlas_source.json")),
                output_bytes=directory_size(target_dir),
                phases=(stats.get("build_timings") or {}).get("phases"),
            )
        except Exception:
            pass
        from .name_continuity import review_waiting
        from . import version_update as update
        review = review_waiting(target_dir)
        handle.complete(
            update.upgrade_finish_text(time.time() - started, review),
            outputs={"resolution_upgrade": prepared,
                     "atlas_render": stats.get("atlas_render") or {},
                     "name_review": review},
            clear_atlas_phase=False)
    except GenerationCancelled as exc:
        if os.path.isdir(target_dir):
            delete_world(spec.target_world_id)
        handle.cancelled(
            exc, Text("Cancelled safely; the Quick project was not changed"),
            "[cancelled] The incomplete full-resolution copy was moved to "
            "trash.")
    except Exception as exc:
        if os.path.isdir(target_dir):
            try:
                update_manifest(target_dir, {"project_status": "failed"})
                rebuild_index()
            except OSError:
                pass
        handle.fail(exc, Text("Failed: {error}", error=str(exc)))


@dataclass(frozen=True)
class ResimulateSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    overrides: Mapping[str, Any]
    override_strategy: str
    recovery: bool = False
    #: Rebuild only the area the edits reach when that is small (world/local_rebuild.py).
    local: bool = False
    terrain_foundation: Mapping[str, Any] | None = None
    require_whole_ground: bool = False
    basin_repair: Mapping[str, Any] | None = None
    system_root: str | None = None


@contextmanager
def show_brush(handle: JobHandle, spec: ResimulateSpec):
    """Use the committed elevation before the worker starts replacing files."""
    from .live_preview import discard_pictures, emitter
    root = spec.world_dir
    try:
        # Only a picture. A missing archive or an invalid old edit should
        # still go through the worker's normal recovery and error handling.
        emit = emitter(root, _show_preview(handle), fields=False,
                       prefix="rebuild", background=False)
        emit("relief", brush=spec.overrides, append=spec.override_strategy == "append")
        yield
    finally:
        discard_pictures(root)


def run_resimulate(handle: JobHandle, spec: ResimulateSpec) -> None:
    from .override import resimulate_with_overrides

    world_dir = spec.world_dir
    overrides = dict(spec.overrides)
    previous_foundation = None
    t0 = time.time()
    before_status = (load_manifest(world_dir) or {}).get("project_status") or "incomplete"
    # A rebuild replaces the saved archive and every derived map.  Until it
    # finishes, the folder is neither the old world nor the new one, so the
    # Library must not advertise it as ready.  Reconciliation turns an
    # abandoned ``editing`` manifest back into an honest entry on next start.
    _set_project_status(world_dir, "editing")
    committed = False

    def _commit() -> None:
        nonlocal committed
        committed = True
        handle.protect(
            "Writing the updated world; cancellation is no longer "
            "offered so the maps and the archive cannot disagree.")

    try:
        if spec.recovery:
            from .rebuild_recovery import offer
            # Queued jobs can start long after their initial preflight.
            plan = offer(world_dir, manifest={**(load_manifest(world_dir) or {}),
                                              "project_status": before_status})
            if not plan or not plan["available"]:
                raise ValueError((plan or {}).get("reason") or "This world no longer needs recovery.")
        if spec.terrain_foundation is not None:
            from . import terrain_snapshot
            expected = spec.terrain_foundation['active_revision']
            revision_root = spec.system_root or world_dir
            if str((load_manifest(revision_root) or {}).get('active_revision') or 'legacy') != expected:
                raise ValueError('The world changed while this request waited. Reload and try again.')
            data = terrain_snapshot.capture(world_dir, spec.terrain_foundation.get('guide'))
            sheet_rev = record_revision(world_dir, kind='pre_terrain_foundation', label='Before keeping current terrain',
                                        resolved_config=_saved_config(world_dir))
            if spec.system_root:
                record_revision(spec.system_root, kind='pre_terrain_foundation', label='Before keeping current terrain',
                                resolved_config=_saved_config(world_dir),
                                extra={'sheet_id': spec.terrain_foundation.get('ring_id') or 'planet',
                                       'sheet_revision': sheet_rev['id']})
            previous_foundation = terrain_snapshot.remember_files(world_dir)
            # Holding in place needs no copy of the world's own records.
            terrain_snapshot.install(world_dir, data,
                hold=spec.terrain_foundation.get('preserve_world') is True)
        if spec.basin_repair is not None:
            from .health_repair import basin_plan
            preview, operations = basin_plan(world_dir, spec.basin_repair["pit"])
            if preview["token"] != spec.basin_repair["token"]:
                raise ValueError(Text("This world changed after the outlet was previewed. Preview it again."))
            overrides = {"elevation_nudges": operations}

        def _rebuild(local: bool):
            return resimulate_with_overrides(
                spec.world_id, spec.seed, spec.preset, overrides,
                log_callback=handle.log, progress_callback=handle.progress,
                cancel_callback=handle.cancel,
                commit_callback=_commit,
                merge_existing=(spec.override_strategy == "append"),
                output_dir=world_dir,
                register=not spec.system_root,
                name_continuity=True, local=local,
                require_whole_ground=spec.require_whole_ground,
                basin_repair=spec.basin_repair,
                preview_callback=_show_preview(handle))

        try:
            stats = _rebuild(spec.local)
        except ValueError as exc:
            # A local rebuild whose saved world does not verify was put back
            # as it was; the whole world is then rebuilt, as it is when a
            # local rebuild is not possible, so the author's edit still lands
            # rather than failing.
            if not (spec.local and previous_foundation is None
                    and str(exc).startswith("World publication validation failed")
                    and _left_as_it_was(world_dir, committed)):
                raise
            handle.log(f"  the area around the edit did not verify ({exc}); the world "
                       "was put back and is rebuilt whole instead")
            committed = False
            stats = _rebuild(False)
        revision_kind = "rebuild_recovery" if spec.recovery else "sculpt"
        revision_label = "Rebuilt interrupted world" if spec.recovery else "Terrain sculpt"
        if spec.terrain_foundation is not None:
            revision_kind = "terrain_foundation"
            revision_label = ("Kept current terrain with supplied plates"
                              if spec.terrain_foundation.get('guide') is not None
                              else "Kept current terrain")
        if spec.basin_repair is not None:
            revision_kind = "basin_repair"
            revision_label = Text("Repaired a basin outlet")
        sheet_after = record_revision(
            world_dir, kind=revision_kind, label=revision_label,
            resolved_config=_saved_config(world_dir),
            extra={
                "operation_count": sum(
                    len(value) for value in overrides.values()
                    if isinstance(value, list)),
                "override_strategy": spec.override_strategy,
                **({"basin_repair_before": spec.basin_repair["revision"]}
                   if spec.basin_repair is not None else {}),
            },
        )
        if spec.system_root:
            record_revision(
                spec.system_root, kind=revision_kind, label=revision_label,
                resolved_config=_saved_config(world_dir),
                extra={
                    "sheet_id": (spec.terrain_foundation or {}).get("ring_id") or "planet",
                    "sheet_revision": sheet_after["id"],
                },
            )
            _set_project_status(spec.system_root, "completed")
            from .manager import rebuild_index
            rebuild_index()
        from .diff import diff_world
        try:
            report = diff_world(world_dir)
        except Exception:
            report = ""
        if report:
            handle.append_logs(["", "— continuity diff —",
                                *report.splitlines()])
        _set_project_status(world_dir, "completed")
        if spec.terrain_foundation is not None and spec.terrain_foundation.get("preserve_world") is not True:
            # A disc or region world's home map stays current with its kept-terrain rebuild.
            from .region_worlds import rebuild_home
            try:
                rebuild_home(
                    world_dir, log=handle.log,
                    progress=lambda fraction, label: handle.progress(0.95 + 0.045 * fraction, label))
            except Exception as exc:  # noqa: BLE001 - the host world itself rebuilt cleanly
                handle.log(f"[region] the region map could not be rebuilt ({exc}); "
                           "it is built again when the world opens")
        # Whether the area around the edit was rebuilt, or the whole world
        # (a local rebuild that was not possible runs in full), and how much
        # of the world a local one solved again.
        outputs = {"rebuilt": (stats or {}).get("rebuilt") or "whole"}
        if outputs["rebuilt"] == "local" and (stats or {}).get("rebuilt_area"):
            outputs["rebuilt_area"] = dict(stats["rebuilt_area"])
        handle.complete(Text("Finished in {seconds}s", seconds=Figure(time.time() - t0, ".1f")), eta=None,
                        clear_atlas_phase=False, outputs=outputs)
        # The map catalogue the reopened world waits for (world/kept_answers.py).
        from .kept_answers import warm_in_background
        warm_in_background(os.path.basename(world_dir), world_dir)
    except GenerationCancelled as exc:
        if previous_foundation is not None and not committed:
            terrain_snapshot.restore_files(world_dir, previous_foundation)
        # Cancellation is refused once the commit begins, so a cancelled
        # rebuild leaves the previous world as it was, including an incomplete
        # world whose recovery was cancelled before it could finish.
        _set_project_status(world_dir, "incomplete" if committed else before_status)
        handle.cancelled(
            exc, Text("Re-simulation cancelled"),
            "[cancelled] Re-simulation stopped at a safe pipeline boundary.")
    except Exception as exc:
        if previous_foundation is not None and not committed:
            terrain_snapshot.restore_files(world_dir, previous_foundation)
        # Before the commit the saved world is untouched. After it, the last
        # completed build's files are put back; only when that could not be
        # done does the archive hold the failed build's fields.
        unchanged = _left_as_it_was(
            world_dir, committed, None if previous_foundation is None
            else lambda: terrain_snapshot.restore_files(world_dir, previous_foundation))
        _set_project_status(world_dir, before_status if unchanged else "incomplete")
        _fail(handle, exc, committed and unchanged)


# ---------------------------------------------------------------------------
# Update to this version (world/version_update.py)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class VersionUpdateSpec:
    world_id: str
    world_dir: str
    seed: int
    preset: str
    keep_id: str
    keep_dir: str
    keep_name: str


def run_version_update(handle: JobHandle, spec: VersionUpdateSpec) -> None:
    """Keep the world as it is, then rebuild it in place with this build.

    The rebuild is the ordinary one (the Sculptor's Apply with nothing new):
    the stored edits are replayed and every name, note and mark follows its
    place. The update bypasses saved simulations, which belong to the build
    that made them, and discards them only once publication cannot be stopped.
    """
    from . import version_update as update
    from .build_stamp import read_stamp
    from .manager import invalidate_search_index, rebuild_index
    from .override import resimulate_with_overrides
    from .stage_checkpoint import discard as discard_checkpoint

    world_dir = spec.world_dir
    started = time.time()
    saved_before = _saved_config(world_dir)
    stamp_before = read_stamp(saved_before)
    made_with = update.made_with_label(saved_before)
    running = update.running_label()
    name_before = str((load_manifest(world_dir) or {}).get("name") or "")
    # A cancellable update can still discard this copy. Keep it off the
    # Library shelf until the write boundary, so a refresh cannot start
    # loading its thumbnails (or invite edits) just before Stop removes it.
    kept_staging = update.staged_copy_dir(spec.keep_dir)
    kept = False
    committed = False
    # A world holding its saved rivers, settlements and lore only redraws
    # them, so updating it re-simulates them with this build instead; the
    # kept copy still holds the originals. Stopping before the commit puts
    # the hold back.
    from . import world_reproduction
    held_path = os.path.join(world_dir, world_reproduction.MARKER)
    held = (read_json(held_path, None)
            if world_reproduction.enabled(world_dir) else None)

    def _hold_again() -> None:
        if held is not None and not committed:
            atomic_write_json(held_path, held)

    def _commit() -> None:
        nonlocal committed
        if os.path.lexists(spec.keep_dir):
            raise FileExistsError(f"{spec.keep_id} already exists")
        handle.protect(
            "Writing the updated world; cancellation is no longer offered "
            "so the maps and the archive cannot disagree. The previous "
            f"version stays in the Library as {spec.keep_name}.")
        rename_path(kept_staging, spec.keep_dir)
        committed = True
        update._remove_staged_marker(spec.keep_dir)
        discard_checkpoint(world_dir)

    try:
        if saved_before.get('sea_level_m'):
            from .config import load_saved_config
            from .override import get_world_overrides
            from .terrain_datum_migration import prepare
            legacy_cfg, _ = load_saved_config(saved_before)
            prepare(legacy_cfg, get_world_overrides(world_dir), world_dir,
                    capture_inputs=False)
        handle.progress(0.0, Text("Keeping a copy as {keep_name}…", keep_name=spec.keep_name))
        copied = update.keep_previous_version(
            world_dir, kept_staging, spec.keep_id, spec.keep_name,
            cancel=handle.cancel)
        kept = True
        # Prepare paths for the final folder while stopping is still safe.
        # The commit then needs only the atomic directory rename.
        update.prepare_staged_copy(kept_staging, spec.keep_dir, spec.world_id)
        rebuild_index()
        invalidate_search_index()
        handle.log(f"[update] made with {made_with}; the world as it was is "
                   f"kept safely as {spec.keep_name}; it appears in the Library "
                   "when the updated world begins saving"
                   f"{' (a clone)' if copied['cloned'] else ''}")
        before = update.measure_before(world_dir)
        _set_project_status(world_dir, "editing")
        if held is not None:
            world_reproduction.disable(world_dir)
        stats = resimulate_with_overrides(
            spec.world_id, spec.seed, spec.preset, {},
            log_callback=handle.log, progress_callback=handle.progress,
            cancel_callback=handle.cancel, commit_callback=_commit,
            merge_existing=True, name_continuity=True, reuse_checkpoint=False,
            migrate_legacy_datum=True, build_kind="update",
            preview_callback=_show_preview(handle))
        seconds = round(time.time() - started, 1)
        # The Library name is the author's, whatever the rebuild's namer says.
        if name_before and (load_manifest(world_dir) or {}).get("name") != name_before:
            update_manifest(world_dir, {"name": name_before})
        report = update.outcome(world_dir, before)
        record = {
            "at": int(time.time()), "seconds": seconds,
            "from": stamp_before, "from_label": made_with,
            "to": update.current_stamp(), "to_label": running,
            "kept": {"world_id": spec.keep_id, "name": spec.keep_name},
            "report": report, "summary": update.summary_line(report),
        }
        update.write_record(world_dir, record)
        record_revision(
            world_dir, kind="version_update", label=Text("Updated to {version}", version=running),
            resolved_config=_saved_config(world_dir),
            extra={"from": made_with, "to": running,
                   "kept_world_id": spec.keep_id})
        handle.append_logs(["", f"— updated from {made_with} to {running} —",
                            *([record["summary"]] if record["summary"] else [])])
        from .diff import diff_world
        try:
            diff = diff_world(world_dir)
        except Exception:
            diff = ""
        if diff:
            handle.append_logs(["", "— continuity diff —", *diff.splitlines()])
        _set_project_status(world_dir, "completed")
        rebuild_index()
        invalidate_search_index()
        try:
            from .build_history import directory_size, record as record_build
            saved = _saved_config(world_dir)
            record_build(
                seconds, tier="full", atlas=update._has_plates(world_dir),
                build_kind='version_update',
                width=int(saved.get("width") or 0),
                height=int(saved.get("height") or 0),
                samples_per_year=int(saved.get("climate_samples_per_year") or 4),
                output_bytes=directory_size(world_dir),
                phases=(stats.get("build_timings") or {}).get("phases"))
        except Exception:
            pass
        # A region world stays one: its region is built again on the updated
        # world. A region that cannot be built now is built when it opens.
        from .region_worlds import rebuild_home
        try:
            rebuilt = rebuild_home(
                world_dir, log=handle.log,
                progress=lambda fraction, label: handle.progress(0.95 + 0.045 * fraction, label))
        except Exception as exc:  # noqa: BLE001 - the world itself is updated
            rebuilt = None
            handle.log(f"[region] the region map could not be rebuilt ({exc}); "
                       "it is built again when the world opens")
        if rebuilt:
            record["region"] = rebuilt
            update.write_record(world_dir, record)
            rebuild_index()
        handle.complete(update.finish_text(running, seconds, report),
                        outputs={"version_update": record},
                        eta=None, clear_atlas_phase=False)
    except GenerationCancelled as exc:
        # Before the commit the world is exactly as it was, so the copy made
        # of it is not needed.
        _hold_again()
        _set_project_status(world_dir, "completed")
        if kept:
            update.discard_kept(kept_staging)
            rebuild_index()
        handle.cancelled(
            exc, Text("Update cancelled; the world is unchanged"),
            "[cancelled] The update stopped before the world was rewritten.")
    except Exception as exc:
        _hold_again()
        unchanged = _left_as_it_was(
            world_dir, committed,
            None if held is None else lambda: atomic_write_json(held_path, held))
        _set_project_status(world_dir, "completed" if unchanged else "incomplete")
        if kept and not committed:
            update.discard_kept(kept_staging)
        try:
            rebuild_index()
        except OSError:
            pass
        if committed and unchanged:
            handle.fail(exc, (
                Text("Update failed: {error}. The world is as it was before the update, "
                     "and a copy of it is in the Library as {keep_name}.",
                     error=str(exc), keep_name=spec.keep_name)),
                world_unchanged=True)
        else:
            handle.fail(exc, (
                f"Update failed: {exc}. The previous version is in the Library "
                f"as {spec.keep_name}.") if committed else None)
