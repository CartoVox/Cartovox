"""Shared progress and lifecycle bookkeeping for background jobs."""

from __future__ import annotations

import os
from typing import Any

from .manifest import read_json, update_manifest


def _pct(fraction: Any) -> float | None:
    """A fraction as a percentage, or None if it was never measured."""
    return None if fraction is None else round(float(fraction) * 100.0, 1)


def _saved_config(world_dir: str) -> dict[str, Any]:
    return read_json(os.path.join(world_dir, "world_config.json"), {})


def _set_project_status(world_dir: str, status: str) -> None:
    """Record a project lifecycle status without ever failing the job.

    The status exists to keep the Library honest about a world that is being
    rewritten.  Losing the update is far better than aborting a rebuild that
    is otherwise succeeding, so a storage error here is deliberately ignored.
    """
    try:
        update_manifest(world_dir, {"project_status": status})
    except OSError:
        pass


def _discard_live_fields(world_dir: str) -> None:
    """The numbers the author worked on while the world built are scaffolding
    for that one build; remove them however it ended (the pictures stay)."""
    from .live_preview import discard_fields
    discard_fields(world_dir)
