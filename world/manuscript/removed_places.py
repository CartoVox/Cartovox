"""Advisory prose mentions backed by saved releases or settlement comparisons.

A release means the rebuild could not carry that identity; it does not mean
that the place was destroyed in the story. No capitalization-based discovery
or present-map inference is used here, and dated scenes are left to history.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .check_coverage import read_json_input
from .continuity_checks import GEO_TERMS, _clean, excerpt, finding

PLACE_BUCKETS = frozenset(("cities", "realms", "continents", "ranges", "rivers", "lakes",
                           "waters", "oceans", "deserts", "powers", "physiography"))
# Explicit historical/remembered language makes this reading ambiguous. It
# stays quiet; this is not a tense parser or a claim that the story is wrong.
_HISTORICAL = re.compile(
    r"\b(?:once|formerly|former|remember\w*|recollect\w*|memories|memory|ruins?|"
    r"destroyed|abandoned|legend\w*|histor\w*|used to|no longer|years? ago)\b", re.I)
_CODE = re.compile(r"^\s*(`{3,}|~{3,})[^\n]*\n.*?^\s*\1[^\n]*(?:\n|$)|`[^`\n]*`", re.M | re.S)
_MARKDOWN_LINK = re.compile(r"!?\[[^\]\n]*\]\([^\)\n]*\)")


def released_places(world_dir: str, *, include_scope: bool = False):
    """Strictly read recorded, typed rebuild releases; absent legacy data is empty."""
    data = read_json_input(world_dir, "world_name_reconciliation.json", optional=True)
    if data and (type(data.get("version")) is not int or data["version"] != 1):
        raise ValueError("Unsupported rebuild-release review version")
    out, seen = [], set()
    for field in ("released_names", "released_entries"):
        rows = data.get(field, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("Invalid rebuild-release review rows")
        for row in rows:
            bucket, ident, name = row.get("bucket"), row.get("feature_id"), row.get("name")
            if row.get("released_by") != "rebuild" or not isinstance(bucket, str) or bucket not in PLACE_BUCKETS:
                continue
            if not isinstance(ident, str) or not ident.strip() or not isinstance(name, str):
                raise ValueError("Invalid recorded rebuild place identity or name")
            name = name.strip()
            if len(name) < 3 or name.casefold() in GEO_TERMS:
                continue
            key = bucket, ident, name.casefold()
            if key not in seen:
                out.append({"bucket": bucket, "feature_id": ident, "name": name, "released_by": "rebuild"})
                seen.add(key)
    from ..rebuild_place_history import read_history
    history = read_history(world_dir)
    for event in (history or {}).get('events', []):
        if event['status'] != 'recorded':
            raise ValueError('Saved generated-settlement comparison coverage is unavailable')
        for key in event['unpaired']:
            record = event['before'][key]
            subject = record['subject']
            name = subject['name'].strip()
            row_key = 'generated', record['source_identity']['entity_id'], name.casefold()
            if len(name) < 3 or name.casefold() in GEO_TERMS or row_key in seen:
                continue
            seen.add(row_key)
            out.append({'bucket': 'cities', 'feature_id': subject['id'], 'name': name,
                        'released_by': 'rebuild', 'provenance': {
                            'kind': 'generated-settlement', 'draft_id': event['draft_id'],
                            'source_world_id': event['source_world_id'], 'source_revision': event['source_revision'],
                            'entity_id': record['source_identity']['entity_id'], 'binding': record['binding']}})
    scope = ('Checks saved authored/reference releases and retained accepted-rebuild settlement comparisons only. '
             'Other unrecorded generated geography and earlier rebuilds without comparison evidence are outside this check.')
    if history is not None:
        from ..rebuild_place_history import MAX_EVENTS, MAX_BYTES
        scope += (f" Settlement history retains {len(history['events'])} comparison events "
                  f"(limit {MAX_EVENTS} events / {MAX_BYTES // (1024 * 1024)} MiB); "
                  f"{history['discarded_events']} older events were discarded.")
    return (out, scope) if include_scope else out


def removed_place_issues(segments: list[dict[str, Any]], scenes: list[dict[str, Any]],
                         labels: Mapping[str, str], released: list[dict[str, str]],
                         live_names: Iterable[str], people: Iterable[str]) -> list[dict[str, Any]]:
    """First unambiguous plain mention per released name per chapter."""
    excluded = {str(name).strip().casefold() for name in (*live_names, *people) if name}
    excluded.update(str(scene.get("pov") or "").strip().casefold() for scene in scenes)
    dated = {scene["id"] for scene in scenes if scene.get("year") is not None}
    by_name: dict[str, list[dict[str, str]]] = {}
    for row in released:
        folded = row["name"].casefold()
        if folded not in excluded:
            by_name.setdefault(folded, []).append(row)
    # A retired short name inside a longer known name is not a mention of
    # the retired identity (County of Crownhaven, Lord Crownhaven). Protect
    # those spans while retaining a standalone mention elsewhere in the scene.
    known = re.compile(r"(?<!\w)(?:" + "|".join(
        re.escape(name) for name in sorted(excluded - {""}, key=len, reverse=True))
        + r")(?!\w)", re.I) if excluded - {""} else None
    passages = []
    for segment in segments:
        if segment["id"] in dated:
            continue
        text = _MARKDOWN_LINK.sub(" ", _CODE.sub(" ", _clean(segment["text"])))
        protected = [(match.start(), match.end()) for match in known.finditer(text)] if known else []
        passages.append((segment["id"], text, protected))
    issues = []
    for rows in by_name.values():
        name = rows[0]["name"]
        pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
        for scene_id, text, protected in passages:
            match = next((hit for hit in pattern.finditer(text)
                          if not any(start < hit.end() and end > hit.start() for start, end in protected)
                          and not _HISTORICAL.search(excerpt(text, hit.start(), hit.end()))), None)
            if match is None:
                continue
            row = finding(scene_id, labels.get(scene_id, ""), "removed-place",
                f"mentions {name}; the saved rebuild review released this place. Check whether the book means the former place or a replacement.",
                quote=match.group(0), excerpt=excerpt(text, match.start(), match.end()),
                world="The rebuild could not carry this recorded place identity. This is not a claim that it was destroyed in the story.",
                subjects=[name], claims=("former", "history", "remember", "ruin", "survive", "still", "rebuild", "replacement", "book"))
            row["released_places"] = rows
            issues.append(row)
            break
    return issues
