"""Check coverage and the saved inputs a continuity report describes.

Display caches, export files and atlas renders are deliberately not inputs.
The inexpensive freshness reading uses canonical file identities; it never
opens the numerical archive or runs a check.
"""
from __future__ import annotations

from functools import cached_property, lru_cache
import os
from pathlib import Path
from typing import Any, Callable

from .. import gazetteer as gz
from ..freshness import digest, source_record, stat_stamp
from .storage import _book_dir, _load_manifest, _read_text, book_series_facts

LABELS = {
    "text": "Chapter text", "references": "Links and figures",
    "targets": "Chapter targets", "chronology": "Scene chronology",
    "travel": "Dated journeys", "climate": "Climate and farming season",
    "sky": "Daylight and moon", "characters": "Character dates and names",
    "history": "Chronicle places and names", "spelling": "World-name spelling",
    "journeys": "Journey times in prose", "years": "Year changes",
    "distance": "Distances in prose", "realms": "Realm claims",
    "kinds": "Place kinds", "renames": "Renamed places",
    "removed_places": "Removed places in prose",
    "facts": "Character facts in prose",
    "succession": "Dynasty succession in prose",
    "variants": "Name spellings within the book",
    "lookalikes": "Look-alike character names",
    "place_lookalikes": "Look-alike place names",
    "threads": "Setup and payoff threads",
    "arcs": "Character arcs",
    "canon": "Author canon", "accepted": "Accepted findings",
    "historical_state": "Dated map state",
}

INPUT_FILES = (
    "world_data.npz", "world_config.json", "world_summary.json", "world_lore.json", "orbital_forcing.json",
    "world_overrides.json", "lore_overrides.json", "dynasties.json", "name_registry.json",
    "name_choices.json", "name_transfers.json", "historical_map.json", "calendar_eras.json",
    "tongues.json", "physiography.json", "world_features.geojson",
    "history_run.json", "history_eras.json", "history_parcels.npz", "history_pins.json",
    "history_chronicle_ids.json", "world_name_reconciliation.json",
    "rebuild_place_history.json",
)


def input_fingerprint(world_dir: str, book: Any, *, ignore_accepted: bool = False,
                      manuscript: dict | None = None) -> str:
    """Identify ordinary saved edits, including external chapter/canon edits.

    Atomic writes change inode/mtime even when lengths are equal. A file which
    cannot be stat'ed is represented as unreadable, not silently omitted.
    No display-cache write changes this fingerprint.
    """
    root = Path(os.path.realpath(world_dir))
    book_dir = Path(_book_dir(world_dir, book))
    paths = {root / name for name in INPUT_FILES}
    state_dir = root / "history_states"
    try:
        paths.update(state_dir.glob("*.json"))
    except OSError:
        paths.add(state_dir)
    paths.add(book_dir / "manuscript.json")
    if not ignore_accepted:
        paths.add(book_dir / "continuity_accepted.json")
    from .links import _RESEARCH_FILES

    codex = root / "codex"
    walk_errors: list[str] = []
    # The vault's pages (some 2,500 at Quick) are named as text, not as
    # paths: a run made and sorted a path for each, twice.
    relatives = set()
    sibling_targets = set()
    for folder, dirs, files in os.walk(codex, onerror=lambda exc: walk_errors.append(str(exc.filename))):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name != "_template")
        here = Path(folder).relative_to(root).as_posix()
        parts = here.split("/")
        research = (len(parts) == 4 and parts[:2] == ["codex", "novels"]
                    and parts[-1] == "research")
        targets = relatives
        if len(parts) >= 3 and parts[:2] == ["codex", "novels"]:
            owner = parts[2]
            own_book = owner == book_dir.name
            if not own_book and owner.casefold() == book_dir.name.casefold():
                try:
                    own_book = os.path.samefile(root / "codex" / "novels" / owner, book_dir)
                except OSError:
                    walk_errors.append(here)
            if not own_book:
                targets = sibling_targets
        targets.update(f"{here}/{name}" for name in files if not name.startswith(".")
                       and (name.lower().endswith(".md")
                            or research and os.path.splitext(name)[1].lower() in _RESEARCH_FILES))
    relatives.update(path.relative_to(root).as_posix() for path in paths)
    records = []
    # In the order the paths sorted in (pathlib compares their parts, case
    # folded where the system folds it).
    for relative in sorted(relatives, key=lambda name: os.path.normcase(name).split(os.sep)):
        records.append(source_record(str(root), relative))
    # A sibling page's name, resolved link and readability matter to
    # Checks. Its prose does not supply this book's vocabulary or findings.
    for relative in sorted(sibling_targets):
        path = root / relative
        records.append({"file": relative,
                        "target": os.path.realpath(path) if path.is_symlink() else None,
                        "readable": path.is_file() and os.access(path, os.R_OK)})
    # Viewing a map may update other manifest metadata; only committed world
    # identity matters to these checks.
    try:
        manifest = read_json_input(root, "world.json", optional=True)
        identity = {key: manifest.get(key) for key in ("id", "created_at", "active_revision")}
    except (OSError, ValueError):
        identity = {"unreadable": True}
    try:
        if manuscript is None:
            manuscript = _load_manifest(str(book_dir), include_missing=True)
        series = book_series_facts(str(book_dir), manuscript)
        figures = _figure_presence(root, book_dir, manuscript["chapters"])
    except (OSError, TypeError, ValueError, KeyError):
        series = figures = {"unreadable": True}
    payload = [3, records, sorted(walk_errors), identity, series, figures]
    return digest(payload)


@lru_cache(maxsize=256)
def _chapter_figures(path: str, stamp: tuple) -> tuple[str, ...]:
    from .figures import is_figure_path
    from .links import _WIKILINK_RE
    from .suggestions import settled

    if len(stamp) != 4:
        return ()
    raw = _read_text(path)
    if "![[" not in raw:
        return ()
    text = settled(raw)
    return tuple(target for match in _WIKILINK_RE.finditer(text)
                 if match.group(1) and is_figure_path(target := match.group(2).strip()))


def _figure_presence(root: Path, book_dir: Path, chapters: list[dict]) -> list[tuple[str, bool]]:
    """Only presence matters for figures embedded in this manuscript."""
    from .figures import figure_file

    targets = set()
    for row in chapters:
        path = str(book_dir / (row["file"] + ".md"))
        targets.update(_chapter_figures(path, stat_stamp(path)))
    return [(name, os.path.isfile(figure_file(str(root), name))) for name in sorted(targets)]


def read_json_input(root: str | Path, name: str, *, optional: bool = False) -> dict:
    """Unlike presentation readers, a check must report damaged input."""
    from ..manifest import load_json
    try:
        # Through the saved-file reader, so a report's shared reads parse
        # each large file once (world/manuscript/links.py).
        value = load_json(Path(root) / name)
    except FileNotFoundError:
        if optional:
            return {}
        raise
    if not isinstance(value, dict):
        raise ValueError(f"{name} must contain an object")
    return value


def error_message(error: Exception) -> str:
    if isinstance(error, FileNotFoundError):
        return "Required saved data is missing. Restore it and retry."
    if isinstance(error, PermissionError):
        return "Saved data could not be read. Check file access and retry."
    if isinstance(error, (OSError, ValueError, KeyError, UnicodeError)):
        return "Saved data is unavailable or damaged. Restore it and retry."
    return "This check failed. Retry; if it persists, include the check name in a bug report."


class Coverage:
    def __init__(self):
        self.rows: list[dict[str, Any]] = []

    def add(self, key: str, status: str, eligible: int, reason: str = "",
            context: dict | None = None) -> None:
        row = {"id": key, "label": LABELS[key], "status": status,
               "eligible": eligible, "checked": eligible if status == "checked" else 0,
               "reason": reason}
        # What the author would have to supply for the check to run (the
        # year a dated map state is missing for), so the report can offer it.
        if context:
            row["context"] = context
        self.rows.append(row)

    def run(self, key: str, eligible: int, task: Callable, *, blocked: str = "", default=None):
        if not eligible:
            self.add(key, "not_applicable", 0, "No eligible scenes or passages.")
            return default
        if blocked:
            self.add(key, "unavailable", eligible, blocked)
            return default
        try:
            result = task()
        except Exception as error:  # noqa: BLE001 - retained healthy checks must survive a failed family
            status = "unavailable" if isinstance(error, (OSError, ValueError, KeyError)) else "failed"
            self.add(key, status, eligible, error_message(error))
            return default
        self.add(key, "checked", eligible)
        return result

    @property
    def complete(self) -> bool:
        return all(row["status"] in {"checked", "not_applicable"} for row in self.rows)


def aggregate_coverage(chapters: list[dict]) -> dict:
    groups: dict[str, dict] = {}
    severity = {"not_applicable": 0, "checked": 1, "unavailable": 2, "failed": 3}
    for chapter in chapters:
        for row in chapter["coverage"]:
            merged = groups.setdefault(row["id"], {**row, "eligible": 0, "checked": 0, "chapters": []})
            merged["eligible"] += row["eligible"]
            merged["checked"] += row["checked"]
            if severity[row["status"]] > severity[merged["status"]]:
                merged.update(status=row["status"], reason=row["reason"])
            if row["status"] in {"unavailable", "failed"}:
                merged["chapters"].append(chapter["file"])
    rows = list(groups.values())
    complete = all(chapter["complete"] for chapter in chapters)
    return {"complete": complete, "status": "complete" if complete else "partial", "checks": rows}


class CheckedWorld(gz._World):
    """Shared strict readings for scene checks, without presentation fallbacks."""
    def _json(self, name: str, default: Any = None) -> Any:
        return read_json_input(self.dir, name, optional=name not in {"world_config.json", "world_summary.json"}) or default

    @cached_property
    def calendar(self) -> dict:
        from ..calendar import world_calendar
        from ..config import load_saved_config
        config, _report = load_saved_config(self.config)
        return world_calendar(self.dir, config)

    @cached_property
    def seasonal_fields(self):
        import numpy as np
        fields = {}
        with np.load(os.path.join(self.dir, "world_data.npz"), allow_pickle=False) as archive:
            for season in gz.SEASONS:
                for suffix in ("temperature", "precip_raw"):
                    name = f"season_{season}_{suffix}"
                    field = archive[name]
                    if field.ndim != 2 or not all(field.shape) or not np.isfinite(field).all():
                        raise ValueError(f"Invalid {name}")
                    fields[name] = field
        return fields

    def seasonal(self, lat, lon):
        def at(name):
            field = self.seasonal_fields[name]
            h, w = field.shape
            return float(field[min(h - 1, max(0, int((90 - lat) / 180 * h))),
                               min(w - 1, max(0, int((lon + 180) / 360 * w)))])
        raw = {season: at(f"season_{season}_precip_raw") for season in gz.SEASONS}
        total = sum(raw.values())
        return {season: {"temperature_c": at(f"season_{season}_temperature"),
                         "rain_share": raw[season] / total if total else 0.0} for season in gz.SEASONS}
