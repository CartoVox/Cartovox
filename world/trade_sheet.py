"""Verify native sheet builds before their first journalled feature edit."""
from contextlib import contextmanager

import numpy as np

from . import publication
from .document_lock import document_lock
from .manifest import atomic_write_json, load_manifest, read_json
from .transport_facts import validate_transport_source


def validate_sheet(folder):
    """The sheet archive has a lake mask, not the globe's lake_id field."""
    summary = read_json(str(folder/"world_summary.json"), {})["flat_world"]
    grid = summary["grid"]
    shape = grid["height"], grid["width"]
    transport = read_json(str(folder/"transport_source.json"), {})
    validate_transport_source(transport)
    if any(transport["grid"][k] != grid[k] for k in ("width", "height")):
        raise ValueError("Sheet and transport grids differ")
    with np.load(folder/"flat_world.npz") as native, np.load(folder/"world_data.npz") as fields:
        for name, key in (("inside", "flat_inside"), ("land", "land"), ("lake", "lake"),
                          ("elevation", "elevation")):
            values = native[name]
            if values.shape != shape or not np.isfinite(values).all() or not np.array_equal(values, fields[key]):
                raise ValueError("Sheet archives disagree on "+name)
        for key in ("suitability", "temp_annual", "precip_annual", "realm"):
            values = fields[key]
            if values.shape != shape or not np.isfinite(values).all():
                raise ValueError("Invalid sheet field "+key)
    return dict(schema_version=1, counts={"sheet_cells": shape[0]*shape[1]},
                integrity_passed=True, passed=True, checks=[])


def baseline(copy):
    """Seal only an independent copy of the original, before rebuilding it."""
    if (copy/publication.FILENAME).exists():
        return None
    publication.begin(copy)
    return publication.finish(copy, validated=lambda: validate_sheet(copy))


@contextmanager
def verified_baseline(folder, record):
    """Adopt a verified native build only on first accept. The journal uses
    its inventory for the before-image. Never repair or replace a prior seal.
    """
    if record is None:
        yield
        return
    from .publication_journal import pending
    with document_lock(str(folder)):
        path = folder/publication.FILENAME
        manifest = load_manifest(str(folder)) or {}
        if (path.exists() or path.is_symlink() or manifest.get("project_status") != "completed"
                or not publication.verify(folder, record)["verified"]):
            raise ValueError("Sheet changed before trade publication")
        atomic_write_json(str(path), record)
        try:
            yield
        except Exception:
            if not pending(folder) and read_json(str(path), {}) == record:
                path.unlink()
            raise
