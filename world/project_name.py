"""Author-chosen world titles share the existing canonical rename contract."""
from __future__ import annotations

import os
import re
from .manifest import load_manifest, read_json


def clean_name(value):
    if not isinstance(value, str) or len(value) > 120:
        raise ValueError('World name must be text of at most 120 characters')
    name = ' '.join(value.split())
    if not name:
        raise ValueError('World name cannot be empty')
    return name


def save_name(world_dir, value):
    """Persist canon first; unreadable author data is never replaced by defaults."""
    from .lore_override import get_lore_overrides, save_lore_overrides
    name = clean_name(value)
    overrides = get_lore_overrides(world_dir)
    overrides.setdefault('renames', {})['world'] = name
    save_lore_overrides(world_dir, overrides)
    return name


def preserve_manifest_name(world_dir, *, hold=None):
    """Carry an older manifest-only title into canon on an ordinary rebuild.

    Restore paths do not call this. Existing canon wins. Recognized generated
    copy labels remain Library metadata, not fictional planet names.
    """
    from .lore_override import get_lore_overrides, save_lore_overrides
    manifest = load_manifest(world_dir) or {}
    value = manifest.get('name')
    if not isinstance(value, str) or not value.strip():
        return False
    if value in {'World', 'Untitled World', f"World {manifest.get('seed')}", 'World None'}:
        return False
    summary = read_json(os.path.join(world_dir, 'world_summary.json'), {}) or {}
    lore = read_json(os.path.join(world_dir, 'world_lore.json'), {}) or {}
    previous = ((summary.get('lore') or {}).get('world_name')
                or (summary.get('names') or {}).get('world') or lore.get('world_name'))
    if not previous or value == previous:
        return False
    # These producers intentionally distinguish a Library copy from its world.
    upgrade = read_json(os.path.join(world_dir, 'resolution_upgrade.json'), {}) or {}
    suffix = f" - {str(upgrade.get('target_tier') or '').capitalize()} simulation"
    if upgrade and value.endswith(suffix):
        return False
    origin = read_json(os.path.join(world_dir, 'rebuild_origin.json'), {}) or {}
    if origin and value.endswith(' — rebuilt copy'):
        return False
    # A Library duplicate's "Name (copy)" (world/manager.duplicate_world).
    if manifest.get('duplicated_from') and re.search(r' \(copy(?: \d+)?\)\Z', value):
        return False
    overrides = get_lore_overrides(world_dir)
    if overrides.get('renames', {}).get('world'):
        return False
    # Old metadata accepted unrestricted strings. Preserve those exact author
    # bytes here; the new request limit must not truncate an existing title.
    overrides.setdefault('renames', {})['world'] = value
    save_lore_overrides(world_dir, overrides)
    if hold is not None:
        hold.wrote('lore_overrides.json')
    return True
