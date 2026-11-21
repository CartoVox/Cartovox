"""What a description asked for, clause by clause, and what became of it.

"4 ideas picked up · 3 not applied" and "4 of 4 active checks passed" are
both true of a 147-word brief and neither covers it: the author could not
tell which of their sentences the search measured, which only set a control,
which CartoVox cannot make, and which it did not understand at all. The
ledger is built from the reading's own output -- the cues, the phrases that
lost a control, the notes about what is not modelled -- so it claims nothing
the reading did not. A clause nothing read is said to be not understood.

States:

``checked``      a Must have or Prefer check the search measures, in place
``set``          applied to a control or setting that makes it so
``approximate``  in place, but what it sets only leans the world that way,
                 or measures less exactly than the words ask
``pending``      understood, offered, not applied yet
``manual``       understood, but it would replace a value set by hand
``conflict``     understood, but another phrase asks the same control for
                 something else, or the counts disagree
``dismissed``    offered, and the author said it is not what they meant
``unsupported``  understood, and CartoVox has no control for it yet
``unread``       not understood
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .ui_text import Joined, Text, message

STATES = ("checked", "set", "approximate", "pending", "manual", "conflict",
          "dismissed", "unsupported", "unread")
#: Fields whose controls steer the world toward the words rather than make
#: them so: a silhouette, zones of continents, placed climates.
_APPROXIMATE_FIELDS = ("topology.archetype", "topology.ocean_divide",
                       "settings.continent_", "climate_zones.")
_CLAUSE = re.compile(r"[^.!?;:,]+")
#: Fewer words than this is a fragment of the clause before it ("and
#: archipelagos"), not a clause of its own.
_MIN_WORDS = 3


def clause_spans(text: str) -> List[Tuple[int, int]]:
    """The clauses of a description, as ``(start, end)`` offsets."""
    spans: List[Tuple[int, int]] = []
    for match in _CLAUSE.finditer(text):
        piece = match.group(0)
        if not piece.strip():
            continue
        start = match.start() + len(piece) - len(piece.lstrip())
        end = match.end() - (len(piece) - len(piece.rstrip()))
        short = len(text[start:end].split()) < _MIN_WORDS
        # A short fragment after a comma belongs to the clause before it.
        joined = text[spans[-1][1]:start] if spans else ""
        if spans and short and "," in joined and not re.search(r"[.!?;]", joined):
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    return spans


def clause_at(text: str, at: int) -> str:
    """The clause holding offset ``at``: the words a dismissal is kept by."""
    for start, end in clause_spans(text):
        if start <= at < end:
            return " ".join(text[start:end].split())
    return ""


def _cue_state(cue: Mapping[str, Any]) -> str:
    field = str(cue.get("field") or "")
    if cue.get("dismissed"):
        return "dismissed"
    if not cue.get("agrees"):
        return "manual" if cue.get("overrides") else "pending"
    if cue.get("approximate") or field.startswith(_APPROXIMATE_FIELDS):
        return "approximate"
    if field.startswith(("must_have.", "prefer.")):
        return "checked"
    return "set"


def _check_id(cue: Mapping[str, Any]) -> Optional[str]:
    if cue.get("check_id"):
        return str(cue["check_id"])
    field = str(cue.get("field") or "")
    if not field.startswith(("must_have.", "prefer.")) or not cue.get("rule"):
        return None
    from .metrics import author_rule_spec
    mode = "must" if field.startswith("must_have.") else "prefer"
    spec = author_rule_spec(cue["rule"], mode)
    return spec.get("id") if spec.get("scored") else None


def _span(text: str, at: Any, evidence: Any) -> Optional[Tuple[int, int]]:
    try:
        start = int(at)
    except (TypeError, ValueError):
        return None
    if not 0 <= start < len(text):
        return None
    return start, min(len(text), start + max(1, len(str(evidence or ""))))


def _label(value: Any) -> str:
    """A cue's label as the ledger shows it: a label the reading wrote as
    interface text keeps its message (world/ui_text.py)."""
    return value if isinstance(value, (Text, Joined)) else str(value or "")


def build(text: str, cues: Sequence[Mapping[str, Any]],
          echoes: Sequence[Mapping[str, Any]] = (),
          ambiguities: Sequence[Mapping[str, Any]] = (),
          unsupported: Sequence[Mapping[str, Any]] = (),
          places: Sequence[Mapping[str, Any]] = (),
          placed_ids: Iterable[str] = ()) -> Dict[str, Any]:
    """The ledger of one reading: ``rows`` by clause and ``counts`` by state.

    Every item carries its ``span``; clauses one item spans are one row, so
    "two large, one medium and two smaller" is one requirement, not three.
    """
    items: List[Dict[str, Any]] = []

    def add(state: str, span: Optional[Tuple[int, int]], label: str, **extra):
        if span is None:
            return
        note = extra.get("note")
        if note and not isinstance(note, str):
            extra["note"] = str(note)
        said = message(note)
        if isinstance(said, Mapping):
            # A sentence the server wrote, said again in the reader's
            # language (world/ui_text.py).
            extra["note_i18n"] = said
        items.append({"state": state, "span": span, "label": label, **extra})

    for cue in cues:
        span = cue.get("span") or _span(text, cue.get("at"), cue.get("evidence"))
        state = _cue_state(cue)
        extra: Dict[str, Any] = {"field": cue.get("field")}
        check = _check_id(cue)
        if check:
            extra["check_id"] = check
        if cue.get("approximate_note"):
            extra["note"] = cue["approximate_note"]
        if cue.get("overrides"):
            extra["overrides"] = cue["overrides"]
        add(state, tuple(span) if span else None, _label(cue.get("label")), **extra)
    won = {str(cue.get("evidence") or ""): _cue_state(cue) for cue in cues}
    for echo in echoes:
        if echo.get("same"):
            # The same request said twice: its clause shares the state of
            # the phrase that was read first.
            state = won.get(str(echo.get("agrees_with") or ""))
            if state:
                add(state, _span(text, echo.get("at"), echo.get("evidence")),
                    _label(echo.get("label")), field=echo.get("field"),
                    note=Text("The same request as “{said}”.",
                              said=str(echo.get("agrees_with") or "")))
            continue
        # A clash the author settled ("not about the land") is set aside.
        add("dismissed" if echo.get("dismissed") else "conflict",
            _span(text, echo.get("at"), echo.get("evidence")),
            _label(echo.get("label")), note=echo.get("note") or "")
    for row in ambiguities:
        add("conflict", _span(text, row.get("at"), row.get("evidence")),
            _label(row.get("label")), note=row.get("note") or "")
    for row in unsupported:
        add("unsupported", _span(text, row.get("at"), row.get("evidence")),
            _label(row.get("label")), note=row.get("note") or "",
            **({"local_detail": True} if row.get("local_detail") else {}))
    placed = set(placed_ids)
    for row in places:
        add("approximate" if row.get("id") in placed else "pending",
            _span(text, row.get("at"), row.get("evidence")),
            f"an area to place: {row.get('feature', '')} · {row.get('where', '')}",
            field="region_briefs")

    clauses = clause_spans(text)
    # Clauses joined by an item that spans them read as one requirement.
    groups: List[List[int]] = [[index] for index in range(len(clauses))]
    owner = list(range(len(clauses)))
    for item in items:
        start, end = item["span"]
        touched = sorted({owner[index] for index, (left, right) in enumerate(clauses)
                          if left < end and start < right})
        for other in touched[1:]:
            groups[touched[0]].extend(groups[other])
            for index in groups[other]:
                owner[index] = touched[0]
            groups[other] = []
    rows: List[Dict[str, Any]] = []
    for root, members in enumerate(groups):
        if not members:
            continue
        members.sort()
        start, end = clauses[members[0]][0], clauses[members[-1]][1]
        mine = sorted((item for item in items
                       if owner[_first(clauses, item["span"])] == root),
                      key=lambda item: item["span"][0])
        # A request said twice in one clause ("70% ocean, 30% land") is one.
        seen = set()
        mine = [item for item in mine
                if not (item.get("field") and (item["field"], item["state"]) in seen)
                and not seen.add((item.get("field"), item["state"]))]
        rows.append({
            "text": " ".join(text[start:end].split()), "start": start, "end": end,
            "items": ([{key: value for key, value in item.items() if key != "span"}
                       for item in mine] or [{"state": "unread", "label": ""}]),
        })
    rows.sort(key=lambda row: row["start"])
    counts = {state: 0 for state in STATES}
    for row in rows:
        for item in row["items"]:
            counts[item["state"]] += 1
    return {"rows": rows, "counts": counts}


def _first(clauses: Sequence[Tuple[int, int]], span: Tuple[int, int]) -> int:
    for index, (left, right) in enumerate(clauses):
        if left < span[1] and span[0] < right:
            return index
    return 0


#: Where the Build step's account files each state: in place, beaten by a
#: value the author set by hand, or not part of the build. A saved world's
#: report says "Not built" of exactly the second and the pending third.
ACCOUNT_PARTS = {"set": "used", "checked": "used", "approximate": "used",
                 "manual": "yours",
                 "pending": "unresolved", "conflict": "unresolved",
                 "dismissed": "unresolved", "unsupported": "unresolved",
                 "unread": "unresolved"}


def account(ledger: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """The ledger as one account of what a build will make of the words.

    ``used`` is what the description has in place, ``yours`` what it asks
    for that a value set by hand beats, and ``unresolved`` what will not be
    applied: not applied yet, in conflict, set aside, not modelled, or not
    understood. Each item keeps its clause, so the account reads as the
    author's own words.
    """
    parts: Dict[str, List[Dict[str, Any]]] = {"used": [], "yours": [], "unresolved": []}
    for row in ledger.get("rows") or []:
        for item in row.get("items") or []:
            state = item.get("state") or "unread"
            parts[ACCOUNT_PARTS.get(state, "unresolved")].append(
                {**item, "state": state, "clause": row.get("text") or ""})
    return parts


def saved_planet_profile(world_dir: str) -> Optional[str]:
    """The planet type a saved world was built as, or None for Earth-like.

    A chosen card records the planet it was searched under; a build records
    the one it composed in its revision (world/job_runners.py).
    """
    import os
    from .candidate_promise import read as read_promise
    from .manifest import load_manifest
    card = ((read_promise(world_dir) or {}).get("contract") or {})
    if isinstance(card.get("planet_profile"), str) and card["planet_profile"]:
        return card["planet_profile"]
    manifest = load_manifest(world_dir) if os.path.isdir(world_dir) else None
    for revision in reversed((manifest or {}).get("revisions") or []):
        metadata = revision.get("metadata") if isinstance(revision, Mapping) else None
        if isinstance(metadata, Mapping) and "planet_profile" in metadata:
            profile = metadata["planet_profile"]
            return profile if isinstance(profile, str) and profile else None
    return None


def saved_ledger(brief: Any, checks: Sequence[Mapping[str, Any]],
                 config: Optional[Mapping[str, Any]] = None,
                 planet_profile: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The ledger of a saved world's own description, with what it measured.

    Read against the saved brief, the saved world's settings (``config``,
    world_config.json) and the planet type it was built as, so a suggestion
    reads as set exactly where the build used it: a planet cue Create showed
    as set once read "Not built" on the world it built. None for a world
    built without a description.
    """
    if not isinstance(brief, Mapping) or not str(brief.get("thesis") or "").strip():
        return None
    from .brief import read_thesis
    from .config import PlanetConfig
    known = {field for field in PlanetConfig.__dataclass_fields__}
    settings = {key: value for key, value in (config or {}).items()
                if key in known and isinstance(value, (bool, int, float, str))}
    reading = read_thesis(brief["thesis"], dict(brief), settings=settings,
                          planet_profile=planet_profile)
    return with_outcomes(reading["ledger"], checks)


def with_outcomes(ledger: Mapping[str, Any], checks: Sequence[Mapping[str, Any]],
                  built: bool = True) -> Dict[str, Any]:
    """The ledger of a saved world: each measured item beside its outcome.

    ``checks`` are the saved world's own checks (manager.get_world's
    ``story_checks``), matched by id. An item that was offered and never
    applied was not part of the build, and says so.
    """
    by_id = {str(check.get("id")): check for check in checks or []
             if isinstance(check, Mapping) and check.get("id")}
    rows = []
    counts = {state: 0 for state in (*STATES, "held", "missed", "not_built")}
    for row in ledger.get("rows") or []:
        items = []
        for item in row.get("items") or []:
            item = dict(item)
            check = by_id.get(str(item.get("check_id") or ""))
            if check is not None and check.get("passed") is not None:
                item["outcome"] = "held" if check["passed"] else "missed"
                item["measured"] = check.get("actual") or (
                    f"{check.get('value'):g}{check.get('unit') or ''}"
                    if isinstance(check.get("value"), (int, float)) else "")
                item["target"] = check.get("target") or ""
                counts[item["outcome"]] += 1
            elif built and item["state"] in ("pending", "manual"):
                item["state"] = "not_built"
            counts[item["state"]] += 1
            items.append(item)
        rows.append({**row, "items": items})
    return {"rows": rows, "counts": counts}
