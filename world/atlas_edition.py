"""The Atlas Edition: the bound book as an output of building a world.

The bound atlas (world/pdf_atlas.py) was an export: an author who wanted the
book built the world, waited for the plates, then found it in the Export
menu. Create now asks for it alongside the plates ("Atlas edition"), and a
world built with it is bound as soon as its last plate is drawn -- at the end
of the build, or at the end of the deferred-plate run that finishes a
stopped one. The choice travels with the build's ``atlas_options`` (and so
with its recipe) as ``edition``: ``none`` or a paper.

What the lettering choice made is what is bound: named plates make the book
with its gazetteer, unlabelled plates the book to paint on, and both make
both, as the export would.

What it costs was measured, not guessed, on an Apple Silicon Mac at A4: a
six-plate publication atlas (65 megapixels, 63 MB of PNG) bound in 7.2 to
8.5 seconds, of which 0.7 s is measuring the legend; a twelve-plate Draft
atlas (33 megapixels) bound in 4.1 s, and its no-label twin in 3.6 s. That
is about a second and a tenth of a second per megapixel of plate, and each
file came to its plates' own bytes plus well under a megabyte, because the
PNGs are embedded rather than re-encoded. The preflight turns that into a
range from the plate pixels it already expects.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

#: The papers Create offers; the export offers more, but a book asked for at
#: build time is one a print shop quotes for.
EDITION_PAGES = ("a4", "a3", "letter")
NO_EDITION = "none"

#: Measured binding cost (see the module docstring): a fixed part -- the
#: cover, the contents, the legend's measurement and the colophon -- and a
#: part per megapixel of plate, with a band for a slower machine.
BIND_SECONDS_FIXED = 1.0
BIND_SECONDS_PER_MEGAPIXEL = 0.1
BIND_BAND = (0.7, 1.6)
#: The book is the plates' bytes plus its own type, cover picture and index.
BOOK_BYTES_FIXED = 1_000_000


def normalise_edition(value: Any) -> str:
    """``a4``, ``a3``, ``letter`` or ``none``; anything else is ``none``."""
    text = str(value or "").strip().lower()
    return text if text in EDITION_PAGES else NO_EDITION


def lettering_books(label_output: Any) -> List[bool]:
    """Which books the lettering choice makes: True is the lettered one."""
    from .plates import normalise_label_output
    output = normalise_label_output(label_output)
    return {"named": [True], "unlabelled": [False]}.get(output, [True, False])


def bind_seconds(pixels: float) -> float:
    """The measured seconds to bind one book of plates holding ``pixels``."""
    return BIND_SECONDS_FIXED + BIND_SECONDS_PER_MEGAPIXEL * max(0.0, float(pixels)) / 1e6


def estimate(*, pixels: float, plate_bytes: Optional[List[int]] = None,
             edition: str, label_output: Any) -> Dict[str, Any]:
    """What binding adds to a build: seconds and bytes, as ranges.

    ``pixels`` and ``plate_bytes`` are what the preflight already expects of
    one lettering's plates at most (pixels, then low and high bytes), so a
    book costs that again plus its type.
    """
    edition = normalise_edition(edition)
    if edition == NO_EDITION or pixels <= 0:
        return {"page": NO_EDITION, "books": 0, "range_seconds": [0, 0],
                "range_bytes": [0, 0], "text": ""}
    books = len(lettering_books(label_output))
    seconds = bind_seconds(pixels) * books
    low_s = max(1, int(round(seconds * BIND_BAND[0])))
    high_s = max(low_s, int(round(seconds * BIND_BAND[1])))
    low_b, high_b = (plate_bytes or [0, 0])[:2]
    # Each book carries one lettering's plates; a no-label book as many.
    low_b = (int(low_b) + BOOK_BYTES_FIXED) * books
    high_b = (int(high_b) + BOOK_BYTES_FIXED) * books
    paper = edition.upper() if edition != "letter" else "Letter"
    which = "and a no-label book" if books == 2 else ""
    return {
        "page": edition,
        "books": books,
        "range_seconds": [low_s, high_s],
        "range_bytes": [low_b, high_b],
        "text": " ".join(part for part in (f"bound {paper} atlas", which) if part),
    }


def requested_edition(world_dir: str) -> str:
    """The edition the world's build asked for, from its saved recipe."""
    try:
        with open(os.path.join(world_dir, "world_recipe.json"), encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return NO_EDITION
    options = recipe.get("atlas_options") if isinstance(recipe, Mapping) else None
    return normalise_edition((options or {}).get("edition"))


def plates_finished(atlas_render: Optional[Mapping[str, Any]]) -> bool:
    """Whether every plate the run asked for was drawn."""
    render = atlas_render or {}
    requested = int(render.get("requested_count") or 0)
    completed = int(render.get("completed_count") or 0)
    return requested > 0 and completed >= requested


def bind(world_dir: str, edition: str, label_output: Any, *,
         log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Bind the edition into the world's ``exports`` folder.

    Never raises: the world is already saved, so a book that cannot be
    bound is reported and left to the Export menu rather than failing it.
    """
    from .pdf_atlas import export_pdf_atlas

    edition = normalise_edition(edition)
    if edition == NO_EDITION:
        return {"state": "none", "books": []}
    started = time.time()
    books = []
    for labelled in lettering_books(label_output):
        began = time.time()
        try:
            result = export_pdf_atlas(world_dir, page=edition, labelled=labelled)
        except FileNotFoundError:
            # This lettering drew no plates (an older world with only one).
            continue
        except Exception as exc:  # noqa: BLE001 - reported, never fatal to a saved world
            if log:
                log(f"[atlas edition] the {edition.upper()} book could not be bound: {exc}")
            return {"state": "failed", "page": edition, "error": str(exc), "books": books}
        books.append({
            "file": os.path.relpath(result["path"], world_dir),
            "labelled": labelled,
            "pages": result["pages"],
            "plates": result["plates"],
            "bytes": result["bytes"],
            "seconds": round(time.time() - began, 1),
        })
        if log:
            log(f"[atlas edition] bound {os.path.basename(result['path'])}: "
                f"{result['pages']} pages, {result['plates']} plates, "
                f"{result['bytes'] / 1_000_000:.0f} MB in {time.time() - began:.1f}s")
    return {"state": "bound" if books else "no-plates", "page": edition, "books": books,
            "seconds": round(time.time() - started, 1)}


def after_plates(world_dir: str, edition: str, label_output: Any,
                 atlas_render: Optional[Mapping[str, Any]], *,
                 log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Bind the edition if the plates it binds are all drawn; else say why not."""
    edition = normalise_edition(edition)
    if edition == NO_EDITION:
        return {"state": "none", "books": []}
    if not plates_finished(atlas_render):
        render = atlas_render or {}
        if log:
            log(f"[atlas edition] {int(render.get('completed_count') or 0)} of "
                f"{int(render.get('requested_count') or 0)} plates are drawn; the "
                f"{edition.upper()} book is bound when the rest are finished")
        return {"state": "waiting", "page": edition, "books": []}
    return bind(world_dir, edition, label_output, log=log)
