"""What CartoVox learns by reading its own source, written down at build time.

Two features read the application's source while it runs: the Advanced
settings sheet takes each field's note and section from ``config.py``, and
setting help measures which modules read each field. An installed build
ships no source, so the build runs both readings once and bundles the result
as ``world/source_facts.json``; at run time each falls back to that file
when there is no source beside it.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from .paths import resource_path

FACTS_NAME = "source_facts.json"
SCHEMA_VERSION = 1


def build_facts() -> Dict[str, Any]:
    """Read the source now and return what the running app needs from it."""
    from .config import source_notes_and_groups
    from .setting_help import measure_reads
    notes, groups = source_notes_and_groups()
    reads = measure_reads(force=True)
    return {
        "schema_version": SCHEMA_VERSION,
        "config_notes": notes,
        "config_groups": groups,
        "reads": {name: {"modules": list(row["modules"]), "drivers": list(row["drivers"])}
                  for name, row in sorted(reads.items())},
    }


def write_facts(folder: Path) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / FACTS_NAME
    path.write_text(json.dumps(build_facts(), indent=1, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


@lru_cache(maxsize=1)
def load_facts() -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(Path(resource_path("world", FACTS_NAME)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        return None
    return data
