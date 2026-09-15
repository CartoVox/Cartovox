"""Quality tiers used by CartoVox's finished-world workflow.

Preview grids are intentionally tiny and disposable. A committed world is not:
its numerical grid becomes the source for every relief, biome, climate, and data
export. Keep that distinction in one place so a stale preview recipe cannot
silently turn into a pixelated finished atlas.

Three tiers are committed worlds -- Sketch, Quick and Full -- and they differ
only in how many cells the same simulation is evaluated on. A coarser tier is
not a different or lesser model: every stage runs, and the saved archive holds
the same members. It is a real world that can be rebuilt at a finer tier later,
which is why ``world.resolution_upgrade`` starts a new project rather than
overwriting the one the author already has.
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

# A Sketch is a fixed, deliberately cheap look at a seed: a quarter of Quick's
# cells and reduced solver budgets, measured at roughly half a minute against
# Quick's minute and a half on an Apple Silicon development Mac.  Its numbers
# are pinned rather than derived from the request, because the whole promise of
# the tier is that its cost does not depend on what the author typed.
SKETCH_MINIMUMS = {
    "width": 360,
    "height": 180,
    "moisture_iterations": 80,
    "current_iterations": 250,
}

#: Every committed simulation tier, cheapest first.
TIER_MINIMUMS = {
    "sketch": SKETCH_MINIMUMS,
    "quick": QUICK_MINIMUMS,
    "full": FULL_MINIMUMS,
}

TIER_ORDER: Tuple[str, ...] = ("sketch", "quick", "full")

DEFAULT_TIER = "full"


def normalise_tier(tier: Any) -> str:
    """Return a known tier name, or raise for anything else.

    Guessing here would let a typo silently produce a world at a resolution
    nobody chose, so an unknown tier is an error rather than a fallback.
    """
    name = str(tier or "").strip().lower()
    if name not in TIER_MINIMUMS:
        raise ValueError(
            f"Unknown simulation tier {tier!r}; "
            f"expected one of {', '.join(TIER_ORDER)}.")
    return name


def finer_tiers(tier: Any) -> Tuple[str, ...]:
    """The tiers a world at ``tier`` can still be rebuilt up to."""
    return TIER_ORDER[TIER_ORDER.index(normalise_tier(tier)) + 1:]


def tier_for_grid(width: Any) -> str:
    """Name the tier a saved world's grid width corresponds to.

    Worlds record the tier they were built at, but a grid is the only evidence
    a hand-built or imported world leaves.  Reading it back is deliberately
    generous: anything at or below a tier's own width belongs to that tier.
    """
    try:
        cells = int(width)
    except (TypeError, ValueError):
        return DEFAULT_TIER
    for name in TIER_ORDER:
        if cells <= int(TIER_MINIMUMS[name]["width"]):
            return name
    return DEFAULT_TIER


def enforce_studio_quality(cfg: Any, *, tier: str) -> Tuple[Any, Dict[str, dict]]:
    """Return a config safe for a committed Studio run and its corrections.

    Full runs never fall below the normal production grid or solver budgets.
    Quick runs halve unusually large grids, but retain the established 720x360
    floor and deterministic reduced solver budgets. Sketch runs pin every one
    of the four numbers, so the tier's cost is the same whatever was requested.
    The command-line generator remains unrestricted for developers who
    intentionally need smaller fixtures.
    """
    tier = normalise_tier(tier)
    requested = {name: getattr(cfg, name) for name in FULL_MINIMUMS}
    if tier == "sketch":
        effective = dict(SKETCH_MINIMUMS)
    elif tier == "quick":
        effective = {
            "width": max(QUICK_MINIMUMS["width"], requested["width"] // 2),
            "height": max(QUICK_MINIMUMS["height"], requested["height"] // 2),
            "moisture_iterations": QUICK_MINIMUMS["moisture_iterations"],
            "current_iterations": QUICK_MINIMUMS["current_iterations"],
        }
    else:
        effective = {
            name: max(value, FULL_MINIMUMS[name])
            for name, value in requested.items()
        }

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
