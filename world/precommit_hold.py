"""A rebuild that stops before it commits leaves the world as it was.

Re-simulation computes the new world in memory and only starts replacing
the saved one at its commit point, after which cancelling is no longer
offered. That was the promise; in practice a dozen small files were written
on the way there -- the names and their registry, the naming baseline, the
generated lore, the health report, the worldbook, the ridge skeleton, the
provenance files. Cancelled at the last moment, a sculpt left the new names
and a health report for a world that was never saved beside the old
archive: 11 files changed and 2 added on a Sketch world.

So the rebuild holds a copy of the world's top-level text files from the
moment it starts, and if it stops before committing it puts back what it
changed and removes what it added. Files the author or another request
writes -- the manifest, the author's overrides, brief, campaigns and the
like -- are never put back, since an edit made while the rebuild ran would
be undone. ``name_choices.json`` is both: the rebuild writes the brief's name
locks into it, so it is put back only while it still holds exactly what the
rebuild wrote (:meth:`PreCommitHold.wrote`).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from typing import Dict, List, Optional
from .windows_safe import replacing

HELD_SUFFIXES = (".json", ".md", ".geojson")
#: Written by the author or by other requests, never by a rebuild before it
#: commits; left as they are when a rebuild is abandoned.
NOT_RESTORED = frozenset({
    "sky_scenario.json",
    "sky_constellations.json",
    "stellar_neighbourhood.json",
    "body_maps.json",
    "roll_tables.json",
    "relations.json",
    "calendars.json",
    "hex_keys.json",
    "dynasties.json",
    "timeline_links.json",
    "vector_edits.json",
    "tokens.json",
    "world_tour.json",
    "map_sketches.json",
    "story_canvases.json",
    "bestiary.json",
    "world.json", "world_config.json", "overrides.json", "lore_overrides.json",
    "world_brief.json", "nation_brief.json", "name_choices.json", "lexicon.json", "campaigns.json", "world_hotspots.json",
    "regional_projects.json", "lineage.json", "world_name_reconciliation.json",
    "world_summary.json", "world_lore.json", "city_plans.json", "render_manifest.json",
    "terrain_import_recipe.json", "tectonic_intent.json", "history.json",
    "geologic_foundation.json", "entity_identities.json", "identity_review.json",
    "history_pins.json",
    "calendar_eras.json",
    "map_measurements.json",
    "own_regions.json",
    "deposit_edits.json",
    "underworld_edits.json",
    "atlas_label_edits.json",
    "atlas_plate_edits.json",
    "home_fate.json",
    "empire_vaults.json",
})


def _digest(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def _held(name: str) -> bool:
    return name.endswith(HELD_SUFFIXES) and not name.startswith(".")


class PreCommitHold:
    """The world's text files as they were when a rebuild started."""

    def __init__(self, world_dir: str):
        self.world_dir = world_dir
        self.copy_dir: Optional[str] = tempfile.mkdtemp(prefix="cartovox-rebuild-")
        self.before: Dict[str, str] = {}
        self.written: Dict[str, Optional[str]] = {}
        for entry in os.scandir(world_dir):
            if entry.is_file(follow_symlinks=False) and _held(entry.name):
                shutil.copy2(entry.path, os.path.join(self.copy_dir, entry.name))
                self.before[entry.name] = _digest(entry.path) or ""

    def wrote(self, name: str) -> None:
        """The rebuild wrote this author file itself; it may be put back."""
        self.written[name] = _digest(os.path.join(self.world_dir, name))

    def _restorable(self, name: str) -> bool:
        if name in self.written:
            return _digest(os.path.join(self.world_dir, name)) == self.written[name]
        return name not in NOT_RESTORED

    def restore(self) -> List[str]:
        """Put the held files back; the names that were changed or removed."""
        if self.copy_dir is None:
            return []
        touched = []
        for entry in os.scandir(self.world_dir):
            name = entry.name
            if (entry.is_file(follow_symlinks=False) and _held(name)
                    and name not in self.before and self._restorable(name)):
                os.remove(entry.path)
                touched.append(name)
        for name, digest in self.before.items():
            path = os.path.join(self.world_dir, name)
            if _digest(path) == digest or not self._restorable(name):
                continue
            with replacing(path) as temporary:
                shutil.copy2(os.path.join(self.copy_dir, name), temporary)
            touched.append(name)
        self.close()
        return sorted(touched)

    def close(self) -> None:
        if self.copy_dir is not None:
            shutil.rmtree(self.copy_dir, ignore_errors=True)
            self.copy_dir = None
