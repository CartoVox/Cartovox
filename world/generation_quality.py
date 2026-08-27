"""Quality tiers used by Atlas Studio's finished-world workflow.

Preview grids are intentionally tiny and disposable. A committed world is not:
its numerical grid becomes the source for every relief, biome, climate, and data
export. Keep that distinction in one place so a stale preview recipe cannot
silently turn into a pixelated finished atlas.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, Tuple


FULL_MINIMUMS = {
    "width": 1440,
    "height": 720,
    "moisture_iterations": 260,
    "current_iterations": 900,
}

QUICK_MINIMUMS = {
    "width": 720,
    "height": 360,
    "moisture_iterations": 140,
    "current_iterations": 500,
}


def enforce_studio_quality(cfg: Any, *, quick: bool) -> Tuple[Any, Dict[str, dict]]:
    """Return a config safe for a committed Studio run and its corrections.

    Full runs never fall below the normal production grid or solver budgets.
    Quick runs halve unusually large grids, but retain the established 720x360
    floor and deterministic reduced solver budgets. The command-line generator
    remains unrestricted for developers who intentionally need smaller fixtures.
    """
    requested = {name: getattr(cfg, name) for name in FULL_MINIMUMS}
    if quick:
        effective = {
            "width": max(QUICK_MINIMUMS["width"], requested["width"] // 2),
            "height": max(QUICK_MINIMUMS["height"], requested["height"] // 2),
            "moisture_iterations": QUICK_MINIMUMS["moisture_iterations"],
            "current_iterations": QUICK_MINIMUMS["current_iterations"],
        }
        tier = "quick"
    else:
        effective = {
            name: max(value, FULL_MINIMUMS[name])
            for name, value in requested.items()
        }
        tier = "full"

    adjustments = {
        name: {
            "requested": requested[name],
            "effective": effective[name],
            "tier": tier,
        }
        for name in effective
        if effective[name] != requested[name]
    }
    return replace(cfg, **effective), adjustments


def apply_atlas_finish(cfg: Any, quality: str) -> Any:
    """Resolve the product-level atlas finish to renderer settings.

    Studio generation, deferred rendering, and the preflight must use the same
    definition of Draft.  Keeping it here prevents the estimate from describing
    one set of plate dimensions while the renderer quietly uses another.
    """
    if str(quality).strip().lower() != "draft":
        return cfg
    return replace(
        cfg,
        atlas_supersample=1,
        plate_width_world=min(int(cfg.plate_width_world), 2400),
        plate_width_continent=min(int(cfg.plate_width_continent), 2100),
        plate_width_region=min(int(cfg.plate_width_region), 1800),
    )
