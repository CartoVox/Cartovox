"""Render Studio job specification and reporting adapter."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# Render Studio
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RenderStudioSpec:
    world_dir: str
    out_dir: str
    plan: Mapping[str, Any] = field(default_factory=dict)


def render_studio_runner(
        spec: RenderStudioSpec,
) -> Callable[[Callable[[int, int, str], None]], dict[str, Any]]:
    """Return the callable the render registry drives with a reporter."""

    from . import render_studio as render_studio_mod

    def run(report: Callable[[int, int, str], None]) -> dict[str, Any]:
        return render_studio_mod.render(
            spec.world_dir, spec.out_dir, plan=dict(spec.plan),
            progress=report)

    return run
