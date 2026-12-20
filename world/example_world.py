"""The finished world a newcomer can look at before building one.

Why this exists
---------------

Until now there was no way to see what CartoVox produces without committing to
a build: a Quick world is a minute and a half, a full publication batch is
twenty-five, and the Library of someone who has just installed the app is
empty. The first thing a stranger saw was a form.

The example is a real project, not a screenshot and not a read-only fixture.
It is generated from a fixed recipe into the author's own library, so every
part of the app works on it -- open it, sculpt it, rename its realms, export
its plates, throw it away. Nothing downstream needs to know it was the example.

Built on this computer, never shipped
-------------------------------------

Installers used to carry the example already built and packed (a 71 MB
archive in the Mac bundle), so it opened in seconds. CartoVox 1.0.2 dropped
it to make the download smaller: the example is built from the recipe below
on the author's own computer, at the cost stated in :data:`COST`, started by
the author and never silently, with the same build progress as any world.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from .manifest import load_manifest


#: Marks the project as the generated example. It is an ordinary manifest key,
#: so a world keeps working normally if the author edits or renames it -- the
#: marker only stops the app offering to build a second one.
MANIFEST_KEY = "example_world"

#: The recipe, fixed so that every installation sees the same world and can be
#: talked about in support and documentation. Quick rather than Sketch because
#: the point of the example is the finished artefact: the illustrated plates,
#: the dossier and the Compendium are what a newcomer is being shown, and a Sketch
#: grid gives visibly blocky coastlines at plate scale. Draft plate finish
#: rather than publication because it is a third of the time for a sheet that
#: still reads as a published map at screen size.
RECIPE: Dict[str, Any] = {
    "seed": 20260914,
    "preset": "balanced",
    "tier": "quick",
    "atlas": True,
    "atlas_options": {"quality": "draft"},
}

#: The unbundled Library recipe was measured in a private source Studio with
#: Python 3.14.8, epoch 212 and the compiled transport kernel. Its job took
#: 78.6 seconds and saved 309,087,492 bytes with the complete Draft atlas.
#: Its time was measured again for 1.3.1 (20 December 2026, epoch 252, an
#: in-process source Studio on the Linux reference laptop at load 5-10): the job, which now frames
#: the Draft plates and draws them afterwards, took 68.1 seconds. The disk
#: figure was not measured again. The broad upper time and size estimates
#: allow for other machines.
COST: Dict[str, Any] = {
    "seconds": [70, 300],
    "bytes": [294 * 1024 * 1024, 342 * 1024 * 1024],
    "estimated_mb": 310,
    "text": ("about 70 seconds on a 24-core Intel laptop, up to 5 minutes on slower "
             "machines, and about 310 MB of disk"),
    "measured_on": ("Intel Core Ultra 9 275HX laptop (24 cores, 30 GB memory, "
                    "Ubuntu 26.04), 20 December 2026"),
}

#: What the fixed recipe actually names the world. Generation is deterministic,
#: so this seed always produces the same planet with the same name -- the world
#: is named by the simulation, exactly like every other project, and this is
#: only how the Create screen refers to it before one exists. It said
#: "Eldrebrenn" until Delta V5, "Ljosmearh" until the Delta V9 generator
#: (epoch 61), "Beinnorn" until Delta V16 and "Mearhoheim" until the 1.0
#: generator (epoch 198), each time long after the generator had changed
#: what the seed is called; tools/build_tour_why.py checks it against the
#: world it bakes the welcome's map from (web/tour/why.json), and the
#: first-run test holds the two to each other.
NAME = "Eofordal"


def _is_example(world_dir: str) -> bool:
    manifest = load_manifest(world_dir) or {}
    return bool(manifest.get(MANIFEST_KEY))


def find_example(worlds_root: str) -> Optional[str]:
    """Return the id of the generated example, or None.

    The marker is read from each manifest rather than from a remembered id, so
    moving a library between machines, or restoring one from a backup, still
    finds the example instead of offering to build a second copy.
    """
    root = os.path.realpath(str(worlds_root))
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None
    for name in names:
        candidate = os.path.join(root, name)
        if os.path.isdir(candidate) and _is_example(candidate):
            return name
    return None


def example_state(worlds_root: str, *, busy_world_ids=()) -> Dict[str, Any]:
    """Describe the example for the Create screen.

    ``busy_world_ids`` are the worlds a generation job currently owns. A world
    that is still being built exists on disk with an incomplete manifest, so
    presence alone cannot distinguish "ready" from "building".
    """
    world_id = find_example(worlds_root)
    if world_id is None:
        return {"status": "absent", "world_id": None, "recipe": dict(RECIPE),
                "cost": dict(COST), "name": NAME}

    manifest = load_manifest(os.path.join(str(worlds_root), world_id)) or {}
    status = str(manifest.get("project_status") or "")
    building = world_id in set(busy_world_ids) or status in (
        "generating", "editing")
    ready = status == "completed" and bool(manifest.get("active_revision"))
    return {
        "status": "building" if building else "ready" if ready else "unusable",
        "world_id": world_id,
        "name": manifest.get("name") or NAME,
        "recipe": dict(RECIPE),
        "cost": dict(COST),
        # An abandoned or failed example is the author's to delete, exactly
        # like any other project. Saying so is better than silently offering
        # to build a second one beside it.
        "project_status": status or None,
    }
