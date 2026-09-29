"""Focused political presentation without discarding simulated polities.

The political raster and ``lore.realms`` remain complete.  This module only
decides which realms receive long-form Compendium pages and handbooks, and which
appear in the compact Other Polities index.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping


FOCUSED_MODE = "promoted_only"
COMPATIBILITY_MODE = "all_realms"
VALID_MODES = {FOCUSED_MODE, COMPATIBILITY_MODE}

#: What every published page says when a world has no realm at all. A world
#: whose realms are left to the author ("Only the realms I draw",
#: feature_edits.apply_realm_source) still has towns, roads and tongues, so
#: the pages that list realms say plainly there are none yet instead of
#: printing an empty heading or a placeholder realm.
NO_REALMS_YET = ("No realms yet: this world's realms are the author's to "
                 "draw with the Sculptor's Realm tool.")


def _slug(name: str) -> str:
    return "".join(
        char for char in str(name or "")
        if char.isalnum() or char in (" ", "_", "-")
    ).strip()


def is_promoted(realm: Mapping[str, Any]) -> bool:
    """Legacy realms without a tier retain their long-form presentation."""
    tier = realm.get("presentation_tier")
    return tier != "secondary"


def _had_full_secondary_output(out_dir: str,
                               secondary: List[Mapping[str, Any]]) -> bool:
    """Detect pre-policy worlds before replacing either generated directory."""
    for index, realm in enumerate(secondary, 1):
        filename = (_slug(realm.get("name")) or f"Realm_{index}") + ".md"
        if os.path.isfile(os.path.join(
                out_dir, "codex", "_generated", "realms", filename)):
            return True
        if os.path.isfile(os.path.join(out_dir, "codex", "realms", filename)):
            return True
        if os.path.isfile(os.path.join(out_dir, "handbooks", filename)):
            return True
    return False


def resolve_political_presentation(
        out_dir: str, lore: Mapping[str, Any], stats: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve and save one presentation policy shared by every renderer."""
    realms = list(lore.get("realms") or [])
    promoted = [realm for realm in realms if is_promoted(realm)]
    secondary = [realm for realm in realms if not is_promoted(realm)]

    requested = ((lore.get("presentation") or {}).get("political_detail")
                 if isinstance(lore.get("presentation"), Mapping) else None)
    saved = stats.get("lore_presentation") or {}

    if requested in VALID_MODES:
        mode, source = requested, "author"
    elif saved.get("mode") in VALID_MODES:
        mode = saved["mode"]
        source = str(saved.get("source") or "saved")
    elif realms and any(realm.get("presentation_tier") is None
                        for realm in realms):
        mode, source = COMPATIBILITY_MODE, "legacy"
    elif secondary and _had_full_secondary_output(out_dir, secondary):
        mode, source = COMPATIBILITY_MODE, "compatibility"
    else:
        mode, source = FOCUSED_MODE, "default"

    detailed = realms if mode == COMPATIBILITY_MODE else promoted
    compact = [] if mode == COMPATIBILITY_MODE else secondary
    result = {
        "schema_version": 1,
        "mode": mode,
        "source": source,
        "realm_count": len(realms),
        "detailed_realm_ids": [realm.get("id") for realm in detailed],
        "compact_realm_ids": [realm.get("id") for realm in compact],
    }
    stats["lore_presentation"] = result
    return {**result, "detailed_realms": detailed, "compact_realms": compact}
