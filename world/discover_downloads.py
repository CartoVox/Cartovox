"""Discover receipts belong to the installation's data folder, never a world.

Only native save handlers know a destination. The browser can acknowledge a
transfer by catalogue id, but cannot supply a path or read one back.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from . import discover_catalogue
from .manifest import atomic_write_json, read_json
from .paths import data_root

_FILENAME = "discover-downloads.json"
_lock = threading.Lock()


def _read() -> dict:
    records = read_json(str(data_root() / _FILENAME), {})
    if not isinstance(records, dict):
        return {}
    return {key: row for key, row in records.items()
            if isinstance(row, dict) and type(row.get("at")) in (int, float)
            and 0 < row["at"] < 253402300800}


def _public(row: dict) -> dict:
    return {"at": row["at"], "saved": bool(row.get("path"))}


def history(catalogue: dict) -> dict:
    records = _read()
    return {row["id"]: _public(records[row["id"]]) for row in catalogue["entries"]
            if row.get("style_file") and row["id"] in records}


def record(identifier: str, *, destination: Path | None = None) -> dict:
    entry = discover_catalogue.entry(discover_catalogue.load(), identifier)
    if not entry.get("style_file"):
        raise ValueError("Not a downloadable Discover entry")
    row = {"at": time.time()}
    if destination is not None:
        row["path"] = str(destination.absolute())
    with _lock:
        records = _read()
        records[identifier] = row
        atomic_write_json(str(data_root() / _FILENAME), records)
    return _public(row)


def saved_path(identifier: str) -> Path | None:
    """For native reveal only. A missing file does not erase the receipt."""
    value = _read().get(identifier, {}).get("path")
    if isinstance(value, str) and value and Path(value).is_absolute():
        path = Path(value)
        if path.is_file():
            return path
    return None
