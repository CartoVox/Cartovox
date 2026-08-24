"""Stable name records, alternatives, locks, and reader-confusion audits.

This module wraps the existing NameForge output rather than replacing it.  The
forge remains responsible for canonical map labels; this layer gives those
labels durable identities and an author-facing decision history.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
import copy
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .manifest import atomic_write_json, read_json
from .names import Language


CHOICES_FILE = "name_choices.json"
REGISTRY_FILE = "name_registry.json"
NAME_BUCKETS = (
    "continents", "oceans", "waters", "ranges", "rivers", "lakes",
    "deserts", "cities", "realms", "powers",
)


def _letters(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or "")).encode(
        "ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z]", "", value)


def phonetic_key(value: str) -> str:
    """A deliberately explainable approximation for reader confusion."""
    text = _letters(value)
    replacements = (("ph", "f"), ("ck", "k"), ("qu", "k"), ("th", "t"),
                    ("sh", "s"), ("ch", "c"), ("gh", "g"), ("y", "i"))
    for old, new in replacements:
        text = text.replace(old, new)
    text = re.sub(r"([a-z])\1+", r"\1", text)
    return text


def edit_distance(a: str, b: str) -> int:
    a, b = phonetic_key(a), phonetic_key(b)
    if len(a) < len(b):
        a, b = b, a
    row = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        next_row = [i]
        for j, char_b in enumerate(b, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1,
                                row[j - 1] + (char_a != char_b)))
        row = next_row
    return row[-1]


def similarity(a: str, b: str) -> float:
    pa, pb = phonetic_key(a), phonetic_key(b)
    return 1.0 - edit_distance(pa, pb) / max(len(pa), len(pb), 1)


def load_name_choices(world_dir: str) -> Dict[str, Any]:
    data = read_json(os.path.join(world_dir, CHOICES_FILE), {}) or {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("entities", {})
    data.setdefault("banned", [])
    return data


def save_name_choices(world_dir: str, choices: Dict[str, Any]) -> None:
    choices = dict(choices or {})
    choices.setdefault("entities", {})
    choices.setdefault("banned", [])
    atomic_write_json(os.path.join(world_dir, CHOICES_FILE), choices)


def choose_names(world_dir: str, selections: Iterable[Dict[str, Any]],
                 locked: bool = True) -> Dict[str, Any]:
    """Atomically accept several stable-name alternatives."""
    choices = load_name_choices(world_dir)
    applied = []
    for selection in selections or []:
        entity_id = str(selection.get("entity_id") or "")
        selected = str(selection.get("selected") or "").strip()
        if ":" not in entity_id or not selected:
            raise ValueError("Every batch name needs an entity_id and selected value")
        choices["entities"].setdefault(entity_id, {})
        choices["entities"][entity_id].update({
            "selected": selected, "locked": bool(locked)})
        applied.append({"entity_id": entity_id, "selected": selected})
    if not applied:
        raise ValueError("Choose at least one name")
    save_name_choices(world_dir, choices)
    return {"applied": applied, "choices": choices}


def _alternative_records(entity_id: str, etymology: Dict[str, Any], seed: int,
                         existing: Iterable[str], count: int = 8) -> List[Dict[str, Any]]:
    language = etymology.get("lang") or "khorash"
    kind = etymology.get("kind") or "continent"
    used = {str(item) for item in existing}
    output = []
    # Stable integer independent of Python's randomized hash implementation.
    identity_seed = sum((i + 1) * ord(char) for i, char in enumerate(entity_id))
    try:
        generator = Language(language, int(seed) + identity_seed + 900_001)
    except KeyError:
        generator = Language("khorash", int(seed) + identity_seed + 900_001)
    for index in range(count * 4):
        import numpy as np
        rng = np.random.default_rng(int(seed) + identity_seed + index * 7919)
        candidate = generator.compose(rng, kind)
        name = candidate.get("name") or ""
        if not name or name in used or any(similarity(name, old) >= 0.78 for old in used):
            continue
        used.add(name)
        output.append({
            "name": name,
            "stem": candidate.get("stem"),
            "language": candidate.get("lang", language),
            "gloss": " + ".join(root.get("meaning", "")
                                for root in candidate.get("roots", []) if root.get("meaning")),
            "pronunciation": candidate.get("pronunciation") or candidate.get("ipa"),
        })
        if len(output) >= count:
            break
    return output


def build_name_registry(named: Dict[str, Any], seed: int,
                        choices: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Create stable records and flag confusing pairs among important names."""
    choices = choices or {"entities": {}, "banned": []}
    etymologies = named.get("etymology") or {}
    records: List[Dict[str, Any]] = []
    all_primary: List[str] = []
    for bucket in NAME_BUCKETS:
        values = named.get(bucket) or {}
        if not isinstance(values, dict):
            continue
        for key, generated_name in values.items():
            entity_id = f"{bucket}:{key}"
            major = bucket != "cities" or str(key).startswith("C")
            choice = (choices.get("entities") or {}).get(entity_id, {})
            canonical = choice.get("selected") or generated_name
            etymology = (etymologies.get(bucket) or {}).get(key, {})
            record = {
                "id": entity_id,
                "type": bucket,
                "feature_id": key,
                "generated": generated_name,
                "canonical": canonical,
                "status": "locked" if choice.get("locked") else (
                    "accepted" if choice.get("selected") else "generated"),
                "scope": "major" if major else "local",
                "language": etymology.get("lang"),
                "stem": etymology.get("stem"),
                "gloss": " + ".join(root.get("meaning", "")
                                    for root in etymology.get("roots", []) if root.get("meaning")),
                "pronunciation": etymology.get("pronunciation") or etymology.get("ipa"),
                "phonetic_key": phonetic_key(canonical),
                "alternatives": [],
                "conflicts": [],
            }
            record["alternatives"] = _alternative_records(
                entity_id, etymology, seed, all_primary + [canonical],
                count=8 if major else 2)
            records.append(record)
            all_primary.append(canonical)

    for i, left in enumerate(records):
        for right in records[i + 1:]:
            # Compare the invented word, not generic map scaffolding. "The Sea
            # of X" and "The Sea of Y" do not confuse a reader; X and Y might.
            left_word = left.get("stem") or left["canonical"]
            right_word = right.get("stem") or right["canonical"]
            score = similarity(left_word, right_word)
            same_opening = _letters(left_word)[:5] == _letters(right_word)[:5]
            if score >= 0.72 or (same_opening and len(_letters(left_word)) >= 5):
                severity = "high" if score >= 0.82 or same_opening else "medium"
                left["conflicts"].append({"with": right["id"], "name": right["canonical"],
                                          "similarity": round(score, 3), "severity": severity})
                right["conflicts"].append({"with": left["id"], "name": left["canonical"],
                                           "similarity": round(score, 3), "severity": severity})

    major_records = [item for item in records if item["scope"] == "major"]
    conflict_groups = {}
    for scope in ("major", "local"):
        for severity in ("high", "medium"):
            conflict_groups[f"{scope}_{severity}"] = sum(
                1 for item in records
                if item["scope"] == scope
                and any(conflict["severity"] == severity
                        for conflict in item["conflicts"])
            )
    return {
        "schema_version": 1,
        "seed": int(seed),
        "world": named.get("world"),
        "records": records,
        "audit": {
            "total": len(records),
            "exact_collisions": len(all_primary) - len(set(all_primary)),
            "high_conflicts": sum(1 for item in major_records
                                  if any(c["severity"] == "high" for c in item["conflicts"])),
            "local_high_conflicts": sum(1 for item in records
                                        if item["scope"] == "local" and
                                        any(c["severity"] == "high" for c in item["conflicts"])),
            "locked": sum(1 for item in records if item["status"] == "locked"),
            "conflict_groups": conflict_groups,
        },
        "banned": list(choices.get("banned") or []),
    }


def write_name_registry(world_dir: str, named: Dict[str, Any], seed: int) -> Dict[str, Any]:
    registry = build_name_registry(named, seed, load_name_choices(world_dir))
    atomic_write_json(os.path.join(world_dir, REGISTRY_FILE), registry)
    return registry


def apply_name_choices(named: Dict[str, Any], choices: Dict[str, Any]) -> Dict[str, Any]:
    """Apply accepted names by stable ID before maps and prose are rendered."""
    out = copy.deepcopy(named or {})
    entities = (choices or {}).get("entities") or {}
    old_to_new: Dict[str, str] = {}
    for entity_id, choice in entities.items():
        if ":" not in entity_id or not choice.get("selected"):
            continue
        bucket, key = entity_id.split(":", 1)
        values = out.get(bucket)
        if isinstance(values, dict) and key in values:
            old = values[key]
            values[key] = str(choice["selected"])
            old_to_new[str(old)] = str(choice["selected"])

    for site_bucket in ("ocean_sites", "water_sites", "lake_sites"):
        for site in out.get(site_bucket, []) or []:
            if site.get("name") in old_to_new:
                site["name"] = old_to_new[site["name"]]
    return out


def choose_name(world_dir: str, entity_id: str, selected: str,
                locked: bool = True) -> Dict[str, Any]:
    selected = str(selected or "").strip()
    if not selected:
        raise ValueError("A chosen name cannot be empty")
    choices = load_name_choices(world_dir)
    choices["entities"].setdefault(entity_id, {})
    choices["entities"][entity_id].update({"selected": selected, "locked": bool(locked)})
    save_name_choices(world_dir, choices)
    return choices["entities"][entity_id]
