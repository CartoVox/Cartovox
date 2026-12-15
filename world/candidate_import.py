"""The supplied foundation of an editable globe copy. Never change its source."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np


def identify(inputs, terrain):
    """Bind the card and original artwork, even when two files decode alike."""
    from .import_candidates import inputs_hash
    prep = terrain['preparation']
    report = prep['report']
    if (prep.get('shape_placement') or prep.get('rebuild_snapshot') or report.get('real_earth')
            or inputs['overrides'].get('world_shape', 'globe') != 'globe'
            or inputs['overrides'].get('real_earth')):
        raise ValueError('source')
    card = inputs_hash(inputs, terrain)
    digest = hashlib.sha256(card.encode())
    digest.update(terrain.get('source_bytes') or terrain['bytes'])
    if prep.get('biome_author') is not None:
        digest.update(np.ascontiguousarray(prep['biome_author']))
    return card, digest.hexdigest()


def setup(terrain, stamp):
    """References for a cold rebuild. The upload itself stays in the import files."""
    return dict(file=terrain['filename'], digest=hashlib.sha256(terrain['bytes']).hexdigest(),
                original=dict(file=terrain['source_filename'],
                              digest=hashlib.sha256(terrain['source_bytes']).hexdigest()), stamp=stamp)


def check_files(folder, record):
    from .candidate_transforms import Conflict
    if 'original' in record:
        check_files(folder, record['original'])
    name = record['file']
    path = Path(folder) / name
    if not name or Path(name).name != name or path.is_symlink() or not path.is_file():
        raise Conflict('source')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != record['digest']:
            raise Conflict('source')


def original_coasts(ctx):
    """Exact Draw outlines are authored edits that precede Shape on both paths."""
    from . import recipe_coasts
    from .manifest import read_json
    recipe = read_json(str(Path(ctx.out_dir) / 'terrain_import_recipe.json'), {}) or {}
    drawn = recipe.get('drawn_canvas') or {}
    if drawn and recipe_coasts.origin_of(drawn) == recipe_coasts.ORIGIN:
        from .edit_schema import normalise_overrides
        operations = recipe_coasts.coast_operations(drawn, ctx.cfg.radius_km)
        return normalise_overrides({'elevation_nudges': operations})['elevation_nudges']
    return []


def constraints(ctx, point):
    """Water guides and exact outlines stay geographic. Plate guides pin the mosaic."""
    from . import crisp_coasts, recipe_rivers, river_guide
    from .terrain_import import ground_as_supplied
    grid = ctx.grid
    kept = ground_as_supplied(ctx.cfg)
    guide = river_guide.guide_from_recipe(ctx.out_dir)
    lines = [r for r in recipe_rivers.recorded(ctx.out_dir, ground_kept=kept) if r['forced']]
    held = river_guide.line_mask(lines, grid.w, grid.h)
    if guide and not kept:
        held |= river_guide.lake_mask(guide, grid.w, grid.h)
    coast = crisp_coasts.hold(grid, point.nudges, point.elev, None)
    if coast is not None:
        held |= coast.mask
    coverage = point.terrain_import.coverage
    return held, dict(kept=kept, plates=point.tec.plate_guide is not None,
                      protected=int(held.sum()), covered=int(coverage.sum()) if coverage is not None else held.size)


def carry(ctx, point, result):
    """Carry painted material and coverage. Climate requests stay at their coordinates."""
    from .map_intent import NO_READING
    sheet = point.terrain_import
    origin = result.origin
    if origin is None:  # A river layer alone leaves all source samples in place.
        return

    def moved(field, empty):
        return np.where(origin < 0, empty, field.ravel()[origin]).astype(field.dtype)

    if sheet.coverage is not None:
        sheet.coverage = moved(sheet.coverage, False)
        ctx.import_coverage = sheet.coverage
    if sheet.authored_land is not None:
        sheet.authored_land = moved(sheet.authored_land, False) & result.land
    if sheet.biome_author is not None:
        sheet.biome_author = moved(sheet.biome_author, NO_READING)
    if sheet.intent is not None and 'classes' in sheet.intent:
        sheet.intent['classes'] = moved(sheet.intent['classes'], NO_READING)
    sheet.land, sheet.elevation = result.land, result.elevation
