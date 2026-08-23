"""
The Author's Lore Override Layer.

Generated lore is deterministic from the seed — that is what keeps map,
dossier and vault consistent. But an author must be able to rename a realm,
replace a ruler, append a timeline event or pin a private note WITHOUT losing
those edits when the world is re-simulated.

`lore_overrides.json` sits in the world folder next to `overrides.json`.
The forge generates fresh every run, then this layer is applied on top —
in generate.py, in override.py, and in the studio's fast re-apply path.

Renames are applied as a global text substitution over the whole lore payload,
so allies, rivals, trade-route endpoints, story hooks and codex wiki-links all
follow a rename automatically.
"""

import copy
import json
import os
import re
from typing import Any, Dict, List, Optional

from .manifest import atomic_write_json, read_json


EMPTY_OVERRIDES: Dict[str, Any] = {
    "renames": {      # {"realms": {id-or-name: new}, "cities": {...},
                      #  "cultures": {...}, "powers": {...},
                      #  "continents": {...}, "oceans": {...}, "world": "..."}
    },
    "realms": {},     # {id-or-name: {field: value}} merged into the realm entry
    "cultures": {},   # {id-or-name: {field: value}} merged into the culture entry
    "religions": {},  # {name: {field: value}} merged into the religion entry
    "timeline": {"append": [], "eras": {}},
    "story_hooks": {"append": []},
    "notes": {},      # {slug: markdown} — the author's own articles
}


def get_lore_overrides(world_dir: str) -> Dict[str, Any]:
    """Load lore_overrides.json, or an empty override set."""
    path = os.path.join(world_dir, "lore_overrides.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return _merge_defaults(data)
        except Exception:
            pass
    return copy.deepcopy(EMPTY_OVERRIDES)


def save_lore_overrides(world_dir: str, data: Dict[str, Any]):
    """Persist the author's lore overrides next to the terrain overrides."""
    path = os.path.join(world_dir, "lore_overrides.json")
    atomic_write_json(path, _merge_defaults(data or {}))


def save_generated_lore(world_dir: str, lore: Dict[str, Any]) -> str:
    """Persist the immutable generated base used for every override reapply."""
    path = os.path.join(world_dir, "world_lore.generated.json")
    atomic_write_json(path, lore or {})
    return path


def load_generated_lore(world_dir: str) -> Dict[str, Any]:
    """Load pristine generated lore, migrating a legacy world conservatively."""
    generated = read_json(os.path.join(world_dir, "world_lore.generated.json"))
    if isinstance(generated, dict):
        return generated

    # A legacy checkout has only the already-rendered lore.  Treat that as its
    # initial base once; subsequent saves are then idempotent.  We cannot infer
    # which prose was generated versus edited, so retaining all of it is safer.
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    legacy = summary.get("lore") if isinstance(summary, dict) else None
    if not isinstance(legacy, dict):
        legacy = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    if isinstance(legacy, dict):
        save_generated_lore(world_dir, legacy)
        return legacy
    return {}


def _merge_defaults(data: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(EMPTY_OVERRIDES)
    for key, value in (data or {}).items():
        if key in ("timeline", "story_hooks") and isinstance(value, dict) \
                and isinstance(out[key], dict):
            for sub, subval in value.items():
                out[key][sub] = subval
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        elif key in out:
            out[key] = value
    return out


# ---------------------------------------------------------------------------
# Matching helpers: entries match on their id or their current name.
# ---------------------------------------------------------------------------

def _matches(entry: Dict[str, Any], key: Any) -> bool:
    key = str(key)
    return str(entry.get("id", "")) == key or str(entry.get("name", "")) == key


def _find(items: List[Dict[str, Any]], key: Any) -> Optional[Dict[str, Any]]:
    for it in items or []:
        if _matches(it, key):
            return it
    # Era names are long and punctuated; a substring match is friendlier than
    # demanding the exact string.
    if isinstance(key, str) and key.strip():
        low = key.strip().lower()
        for it in items or []:
            if low in str(it.get("name", "")).lower() or \
                    low in str(it.get("era", "")).lower():
                return it
    return None


def _index_of_realm(realms: List[Dict[str, Any]], key: str) -> Optional[int]:
    """Match a realm by id (realm_2), hearth key (C2) or current name."""
    for i, r in enumerate(realms):
        if _matches(r, key):
            return i
    m = re.fullmatch(r"C(\d+)", str(key))
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(realms):
            return idx
    return None


def _apply_renames(lore: Dict[str, Any], names: Optional[Dict[str, Any]],
                   renames: Dict[str, Any]) -> Dict[str, str]:
    """Apply every rename; return the old→new substitution map."""
    subs: Dict[str, str] = {}
    realms = lore.get("realms", [])
    cultures = lore.get("cultures", [])
    powers = lore.get("places_of_power", [])
    religions = lore.get("religions", [])

    # --- world name ---
    if renames.get("world"):
        old, new = lore.get("world_name", ""), str(renames["world"])
        if old and new and old != new:
            lore["world_name"] = new
            subs[old] = new
            if names is not None:
                names["world"] = new

    # --- cities: a city is a realm's capital; C<index> targets the realm ---
    for key, new in (renames.get("cities") or {}).items():
        idx = _index_of_realm(realms, str(key))
        if idx is None:
            continue
        old = realms[idx].get("capital", "")
        if old and str(new) != old:
            realms[idx]["capital"] = str(new)
            subs[old] = str(new)
            if names is not None and isinstance(names.get("cities"), dict):
                cid = f"C{idx + 1}"
                if names["cities"].get(cid) == old:
                    names["cities"][cid] = str(new)

    # --- realms ---
    for key, new in (renames.get("realms") or {}).items():
        r = _find(realms, key)
        if r is None:
            continue
        old = r.get("name", "")
        if old and str(new) != old:
            r["name"] = str(new)
            subs[old] = str(new)

    # --- powers ---
    for key, new in (renames.get("powers") or {}).items():
        p = _find(powers, key)
        if p is None and str(key).startswith("P"):
            # "P1" -> poi_1
            p = _find(powers, "poi_" + str(key)[1:])
        if p is None:
            continue
        old = p.get("name", "")
        if old and str(new) != old:
            p["name"] = str(new)
            subs[old] = str(new)

    # --- cultures ---
    for key, new in (renames.get("cultures") or {}).items():
        c = _find(cultures, key)
        if c is None:
            continue
        old = c.get("name", "")
        if old and str(new) != old:
            c["name"] = str(new)
            subs[old] = str(new)

    # --- religions ---
    for key, new in (renames.get("religions") or {}).items():
        rel = _find(religions, key)
        if rel is None:
            continue
        old = rel.get("name", "")
        if old and str(new) != old:
            rel["name"] = str(new)
            subs[old] = str(new)

    # --- geographic features live in the names dict --------------------
    if names is not None:
        for bucket in ("continents", "oceans", "waters", "ranges", "rivers",
                       "lakes", "deserts"):
            source = bucket
            for key, new in (renames.get(bucket) or {}).items():
                src = names.get(source, {})
                target = None
                if str(key) in src:
                    target = str(key)
                elif new is not None:
                    # match by current name
                    for k, v in src.items():
                        if v == str(key):
                            target = k
                            break
                if target is None:
                    continue
                old = src[target]
                if old and str(new) != old:
                    src[target] = str(new)
                    subs[old] = str(new)

    return subs


def _rewrite_references(lore: Dict[str, Any], subs: Dict[str, str]):
    """Substitute every old name with its new one across the whole payload."""
    if not subs:
        return
    # Longest names first so partial overlaps resolve cleanly.
    pairs = sorted(subs.items(), key=lambda kv: -len(kv[0]))

    def walk(node):
        if isinstance(node, str):
            for old, new in pairs:
                if old and old != new:
                    node = node.replace(old, new)
            return node
        if isinstance(node, list):
            return [walk(v) for v in node]
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        return node

    for key in list(lore.keys()):
        if key == "author_notes":
            continue
        lore[key] = walk(lore[key])


def apply_lore_overrides(lore: Dict[str, Any], overrides: Optional[Dict[str, Any]],
                         names: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return a copy of the lore with the author's overrides applied."""
    out = copy.deepcopy(lore or {})
    ov = _merge_defaults(overrides or {})
    renames = ov.get("renames") or {}

    # --- field merges FIRST, matched against the generated names -------
    for key, fields in (ov.get("realms") or {}).items():
        r = _find(out.get("realms", []), key)
        if r is None and re.fullmatch(r"C\d+", str(key)):
            idx = _index_of_realm(out.get("realms", []), str(key))
            r = out["realms"][idx] if idx is not None else None
        if r is not None and isinstance(fields, dict):
            for field, value in fields.items():
                if field == "ruler" and isinstance(value, dict) \
                        and isinstance(r.get("ruler"), dict):
                    r["ruler"].update(value)
                elif field in ("allies", "rivals", "disputes") and isinstance(value, list):
                    r[field] = value
                else:
                    r[field] = value
    for key, fields in (ov.get("cultures") or {}).items():
        c = _find(out.get("cultures", []), key)
        if c is not None and isinstance(fields, dict):
            c.update(fields)
    for key, fields in (ov.get("religions") or {}).items():
        rel = _find(out.get("religions", []), key)
        if rel is not None and isinstance(fields, dict):
            rel.update(fields)

    subs = _apply_renames(out, names, renames)

    # --- timeline ------------------------------------------------------
    timeline = out.setdefault("timeline", [])
    eras = (ov.get("timeline") or {}).get("eras") or {}
    for era_key, edit in eras.items():
        if not isinstance(edit, dict):
            continue
        era = _find(timeline, era_key)
        if era is None:
            era = {"era": str(era_key), "summary": "", "events": []}
            timeline.append(era)
        if "summary" in edit:
            era["summary"] = edit["summary"]
        if "events" in edit:
            era["events"] = list(edit["events"])
    for item in (ov.get("timeline") or {}).get("append") or []:
        if not isinstance(item, dict):
            continue
        if item.get("era") and not item.get("year") and not item.get("event"):
            continue
        era_key = item.get("era")
        era = _find(timeline, era_key) if era_key else None
        if era is None and era_key:
            era = {"era": str(era_key), "summary": "Author timeline extension.",
                   "events": []}
            timeline.append(era)
        target_era = era or (timeline[-1] if timeline else None)
        if target_era is None:
            target_era = {"era": "Author history", "summary": "Author timeline extension.",
                          "events": []}
            timeline.append(target_era)
        target_era.setdefault("events", []).append({
                "id": item.get(
                    "id", f"author_event_{len(target_era.get('events', [])) + 1}"),
                "year": item.get("year", "—"),
                "event": item.get("event", ""),
                "participants": list(item.get("participants") or []),
                "location": item.get("location", "Unresolved by author"),
                "cause": item.get("cause", "Author-authored event"),
                "result": item.get("result", "Unresolved by author"),
                "persistent_consequence": item.get(
                    "persistent_consequence", "Unresolved by author"),
                "canon_status": "author_canon",
        })

    # --- story hooks ---------------------------------------------------
    hooks = out.setdefault("story_hooks", [])
    for h in (ov.get("story_hooks") or {}).get("append") or []:
        if isinstance(h, dict) and h.get("title"):
            hooks.append(h)

    # --- author notes ---------------------------------------------------
    if ov.get("notes"):
        out["author_notes"] = dict(ov["notes"])

    # --- follow every rename through cross-references ------------------
    _rewrite_references(out, subs)

    return out


def reapply_to_world(world_dir: str) -> Dict[str, Any]:
    """
    Fast path: re-apply overrides to the world's EXISTING lore json and rebuild
    the Obsidian vault. No simulation needed — text edits only.

    Returns the updated lore dict.
    """
    from .codex import build_codex_vault

    ov = get_lore_overrides(world_dir)
    summary_path = os.path.join(world_dir, "world_summary.json")
    lore_path = os.path.join(world_dir, "world_lore.json")

    summary: Dict[str, Any] = {}
    if os.path.exists(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as f:
                summary = json.load(f)
        except Exception:
            summary = {}

    # Always start from the pristine generated base.  Starting from
    # ``summary['lore']`` reapplied append operations to their own output and
    # duplicated events/hooks every time the Save button was pressed.
    lore: Dict[str, Any] = load_generated_lore(world_dir)

    names = summary.get("names") or {}
    lore = apply_lore_overrides(lore, ov, names=names)

    atomic_write_json(lore_path, lore)
    summary["lore"] = lore
    summary["names"] = names
    atomic_write_json(summary_path, summary)

    build_codex_vault(world_dir, lore, summary)
    try:
        from .handbook import build_handbooks
        build_handbooks(world_dir, lore, summary)
    except Exception as e:
        print(f"Warning: handbook rebuild failed: {e}")
    try:
        from .manifest import update_manifest
        update_manifest(world_dir, {"name": lore.get("world_name") or
                                    names.get("world") or "Untitled World"})
    except Exception as e:
        print(f"Warning: manifest update failed: {e}")
    return lore
