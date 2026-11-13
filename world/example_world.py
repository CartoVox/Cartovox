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

Why it is generated rather than shipped
---------------------------------------

The obvious alternative is to put a finished world in the installer. Measured,
this recipe produces **238 MB**; the macOS disk image is currently 96.9 MB in
total, so bundling one would more than triple every download to carry a world
most people will replace within the hour. Downloading it on first run instead
would mean the app reaching out to a server, which it otherwise never does.
Generating it locally keeps both properties: no installer weight, and no
network. It took **101.8 seconds** and saved 227 MiB (238 MB) when built from
the Library on 16 October 2026 (generator epoch 61), on an Apple M5 Pro MacBook
Pro (18-core CPU, 48 GB memory, macOS 27.0.1). It had measured 112.5 seconds
and 262 MiB on 14 October, and 83.9 seconds on an earlier generator.

The cost is disclosed and the build is started by the author, never silently.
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

#: Measured by building it from the Library of a sandbox Studio on macOS arm64,
#: Python 3.14.8, on the reference Mac below (generator epoch 180, the compiled
#: transport kernel): the job finished in **80.0 seconds** and the saved world
#: holds **274,822,166 bytes** for this exact recipe. Stated as a range because
#: a slower machine is the common case, and a number without a machine
#: attached is a promise rather than an estimate.
#: The upper bound is deliberately generous: being early is forgivable here,
#: being late is what makes someone think the app has hung.
COST: Dict[str, Any] = {
    "seconds": [80, 300],
    "bytes": [262 * 1024 * 1024, 305 * 1024 * 1024],
    "text": ("about 80 seconds on an M5 Pro Mac, up to 5 minutes on slower machines, "
             "and about 275 MB of disk"),
    "measured_on": ("Apple M5 Pro MacBook Pro (18-core CPU, 48 GB memory, "
                    "macOS 27.0.1), 13 November 2026"),
}

#: What the fixed recipe actually names the world. Generation is deterministic,
#: so this seed always produces the same planet with the same name -- the world
#: is named by the simulation, exactly like every other project, and this is
#: only how the Create screen refers to it before one exists. It said
#: "Eldrebrenn" until Delta V5, "Ljosmearh" until the Delta V9 generator
#: (epoch 61) and "Beinnorn" until Delta V16, each time long after the
#: generator had changed what the seed is called; tools/build_tour_why.py
#: checks it against the world it bakes the welcome's first panel from.
NAME = "Mearhoheim"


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
