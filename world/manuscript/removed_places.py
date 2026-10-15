"""Advisory prose mentions backed by saved releases or accepted comparisons.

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
    has_geography = any(evidence['status'] == 'recorded'
                        for event in (history or {}).get('events', [])
                        for evidence in _geography(event).values())
    for event in (history or {}).get('events', []):
        geography = _geography(event)
        if event['status'] != 'recorded' and not has_geography:
            raise ValueError('Saved generated-settlement comparison coverage is unavailable')
        for key in event['unpaired'] if event['status'] == 'recorded' else []:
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
        for bucket, evidence in geography.items():
            if evidence['status'] != 'recorded':
                continue
            for key in evidence['unpaired']:
                record = evidence['before'][key]
                subject = record['subject']
                name = (subject['name'] or '').strip()
                row_key = 'generated', record['source_identity']['entity_id'], name.casefold()
                if len(name) < 3 or name.casefold() in GEO_TERMS or row_key in seen:
                    continue
                seen.add(row_key)
                out.append(dict(bucket=bucket, feature_id=subject['id'], name=name, released_by='rebuild',
                    provenance=dict(kind='generated-geography', draft_id=event['draft_id'],
                        source_world_id=event['source_world_id'], source_revision=event['source_revision'],
                        entity_id=record['source_identity']['entity_id'], binding=record['binding'])))
    scope = ('Checks saved authored/reference releases and retained accepted-rebuild settlement comparisons, '
             'plus covered named-site comparisons for continents, ranges, rivers, lakes, seas/bays, oceans and deserts, '
             'and independently recorded natural regions with complete same-grid footprints and generated places of power with complete saved model/site coverage. '
             'Other unrecorded generated geography and earlier rebuilds without comparison evidence are outside this check.')
    if history is not None:
        from ..rebuild_place_history import MAX_EVENTS, MAX_BYTES
        scope += (f" Place history retains {len(history['events'])} comparison events "
                  f"(limit {MAX_EVENTS} events / {MAX_BYTES // (1024 * 1024)} MiB); "
                  f"{history['discarded_events']} older events were discarded.")
        geography_events = sum('geography' in event for event in history['events'])
        scope += f" Named-site evidence is present in {geography_events} of {len(history['events'])} retained events."
        region_events = sum('natural_regions' in (event.get('geography') or {}) for event in history['events'])
        scope += (f" Natural-region evidence is present in {region_events} of {len(history['events'])} retained events; "
                  "earlier events have no retroactive region coverage. Different grid resolutions, missing or partial "
                  "region/land inventories are outside this check; any sufficient overlapping candidate stays quiet.")
        power_events = sum('powers' in (event.get('geography') or {}) for event in history['events'])
        scope += (f" Power evidence is present in {power_events} of {len(history['events'])} retained events; "
                  "earlier events have no retroactive power coverage. Missing or partial model/site inventories are outside this check; any nearby candidate stays quiet.")
        unavailable_settlements = sum(event['status'] != 'recorded' for event in history['events'])
        if unavailable_settlements:
            scope += (f" Settlement comparison coverage is unavailable for {unavailable_settlements} retained events; "
                      "no settlement disappearance is inferred from those events. Independently recorded geography is still checked.")
        unavailable = sorted({bucket for event in history['events']
                              for bucket, evidence in _geography(event).items()
                              if evidence['status'] != 'recorded'})
        if unavailable:
            scope += ' Named geography coverage unavailable in retained comparisons: ' + ', '.join(unavailable) + '; no disappearance is inferred for those inventories.'
    return (out, scope) if include_scope else out


def _geography(event):
    geography = event.get('geography') or {}
    buckets = dict(geography.get('buckets', {}))
    if 'natural_regions' in geography:
        buckets['physiography'] = geography['natural_regions']
    if 'powers' in geography:
        buckets['powers'] = geography['powers']
    return buckets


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
    names = {folded: rows[0]["name"] for folded, rows in by_name.items()}
    found = [(scene_id, text, protected, _mentions(names, text)) for scene_id, text, protected in passages]
    for folded, rows in by_name.items():
        name = rows[0]["name"]
        for scene_id, text, protected, hits in found:
            match = next(((first, last) for first, last in hits.get(folded, ())
                          if not any(start < last and end > first for start, end in protected)
                          and not _HISTORICAL.search(excerpt(text, first, last))), None)
            if match is None:
                continue
            review = ('has no carried correspondence for' if any(
                (place.get('provenance') or {}).get('kind') == 'generated-geography' for place in rows)
                else 'released')
            row = finding(scene_id, labels.get(scene_id, ""), "removed-place",
                f"mentions {name}; the saved rebuild review {review} this place. Check whether the book means the former place or a replacement.",
                quote=text[match[0]:match[1]], excerpt=excerpt(text, *match),
                world="The rebuild could not carry this recorded place identity. This is not a claim that it was destroyed in the story.",
                subjects=[name], claims=("former", "history", "remember", "ruin", "survive", "still", "rebuild", "replacement", "book"))
            row["released_places"] = rows
            issues.append(row)
            break
    return issues


_WORD = re.compile(r"\w+")
_WORD_CHARACTER = re.compile(r"\w")
_ARTICLES = frozenset(("the", "a", "an"))


def _mentions(names: Mapping[str, str], text: str) -> dict[str, list[tuple[int, int]]]:
    """Every plain mention of each name (key -> name) in ``text``, in order.

    One pass over the words finds them all, rather than a scan per released
    name. A name matches whole, between non-word characters, exactly as
    written except a leading article, which matches in either case:
    "forded the Varn" mentions The Varn as "The Varn ran high" does.
    """
    by_first: dict[str, list[tuple[str, str, int]]] = {}
    hits: dict[str, list[tuple[int, int]]] = {}
    for key, name in names.items():
        head = _WORD.match(name)
        if head is None:  # a name that opens with punctuation is found the plain way
            hits[key] = [match.span() for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text)]
            continue
        by_first.setdefault(head.group().casefold(), []).append((key, name, head.end()))
    for word in _WORD.finditer(text):
        start = word.start()
        for key, name, head in by_first.get(word.group().casefold(), ()):
            end = start + len(name)
            lead, written = text[start:start + head], name[:head]
            if (end > len(text) or _WORD_CHARACTER.match(text, end)
                    or text[start + head:end] != name[head:]
                    or lead != written and not (written.casefold() in _ARTICLES
                                                and lead.casefold() == written.casefold())):
                continue
            hits.setdefault(key, []).append((start, end))
    for spans in hits.values():
        spans.sort()
    return hits
