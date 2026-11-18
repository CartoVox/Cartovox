"""The author's canon, which the Checks never contradict.

A decision the author has written down is not a continuity error. Two places
hold such decisions, and the Checks read both before they report anything:

``codex/Continuity_Log.md``
    The author's own page (``world/codex.py`` writes it once and never
    again). Every line of it -- a bullet, a sentence of a paragraph, a
    heading -- is read as one statement of canon. A statement settles a
    finding when it names everything the finding is about and says the thing
    the book says. "Highport is a city in the books." settles "the city of
    Highport" on a town; "Eastwatch lies forty miles from Highport by the old
    road." settles a distance between those two places; "Kernhold is how the
    river folk spell Kernholt." settles that spelling. A line that only names
    the place ("Highport and Eastwatch are at war.") settles nothing, so the
    log never hides a finding by accident. There is no syntax to learn.

``lore_overrides.json``
    What the author wrote in CartoVox itself: a settlement's own prose, a
    realm's or culture's fields, the author's notes and appended timeline
    events. Each is read the same way, with the thing it describes named at
    the front ("Highport: a great walled city").

Settled findings are not dropped: the report lists them, with the line that
settled each, and counts them as "settled by your log".

Accepted findings
    The panel's Accept keeps one finding out of the list for good. The
    acceptance lives with the book (``continuity_accepted.json`` beside its
    ``manuscript.json``) and is keyed by what the finding is -- its kind, its
    chapter and scene, the places or people it is about and the words it
    quotes -- not by its wording, so a reworded check keeps the acceptance and
    a rewritten sentence is read again.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from typing import Any, Iterable, Mapping

from ..manifest import atomic_write_json, read_json
from .base import ManuscriptError
from .storage import _book_dir

LOG_PAGE = os.path.join("codex", "Continuity_Log.md")
ACCEPTED_FILE = "continuity_accepted.json"
MAX_ACCEPTED = 2000
MAX_LINE_CHARS = 600

#: Lines CartoVox itself wrote into a new log; they state no canon.
_TEMPLATE_LINES = (
    "your page. cartovox wrote it once", "logline — one sentence",
    "record every canon decision here", "the manuscript's checks read this page",
)
_SENTENCE = re.compile(r"(?<=[.!?…])[\"'”’)]*\s+")
_MARKUP = re.compile(r"^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)+")
_EMPHASIS = re.compile(r"[*_`]+")
_LINK = re.compile(r"!?\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")


def _fold(text: Any) -> str:
    return " ".join(str(text or "").replace("’", "'").replace("‘", "'").casefold().split())


def _plain(line: str) -> str:
    line = _LINK.sub(lambda m: (m.group(2) or m.group(1).rsplit("/", 1)[-1]), line)
    return _EMPHASIS.sub("", _MARKUP.sub("", line)).strip()


def _statements(text: str) -> Iterable[str]:
    """Each line, and each sentence of a long line, as written."""
    for raw in str(text or "").splitlines():
        line = _plain(raw)
        if not line or any(_fold(line).startswith(stock) for stock in _TEMPLATE_LINES):
            continue
        pieces = [line] if len(line) <= 160 else [p for p in _SENTENCE.split(line) if p.strip()]
        for piece in pieces:
            yield piece[:MAX_LINE_CHARS]


class Canon:
    """Statements of canon, each with where it came from."""

    def __init__(self, statements: Iterable[tuple[str, str]] = ()):
        self.rows: list[dict[str, str]] = []
        for source, text in statements:
            folded = _fold(text)
            if not folded:
                continue
            self.rows.append({"source": source, "line": text, "folded": folded})

    def __len__(self) -> int:
        return len(self.rows)

    def settles(self, finding: Mapping[str, Any]) -> dict[str, str] | None:
        """The first statement naming every subject and one claim, if any.

        A finding with no subjects is about nothing a line could name, so
        nothing settles it. Subjects are whole words; a claim is a word
        prefix, so "harvest" is said by "harvests" and "harvested"."""
        subjects = [_fold(name) for name in finding.get("subjects") or [] if _fold(name)]
        claims = [_fold(word) for word in finding.get("claims") or [] if _fold(word)]
        # A Canon with no statements settles nothing: a book's every finding
        # compiled its patterns to search none.
        if not subjects or not self.rows:
            return None
        subject_res = [re.compile(rf"(?<!\w){re.escape(name)}(?!\w)") for name in subjects]
        claim_res = [re.compile(rf"(?<!\w){re.escape(word)}") for word in claims]
        for row in self.rows:
            text = row["folded"]
            # A line that does not hold every subject at all cannot name them.
            if not all(name in text for name in subjects):
                continue
            if not all(pattern.search(text) for pattern in subject_res):
                continue
            if claim_res and not any(pattern.search(text) for pattern in claim_res):
                continue
            return {"by": row["source"], "line": row["line"]}
        return None


def _log_statements(world_dir: str, *, strict: bool = False) -> list[tuple[str, str]]:
    try:
        with open(os.path.join(world_dir, LOG_PAGE), encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return []
    except OSError:
        if strict:
            raise
        return []
    return [("log", line) for line in _statements(text)]


def _override_statements(world_dir: str, *, strict: bool = False) -> list[tuple[str, str]]:
    """What the author wrote in CartoVox, each line led by what it is about."""
    from ..lore_override import get_lore_overrides
    if strict:
        from .check_coverage import read_json_input
        read_json_input(world_dir, "lore_overrides.json", optional=True)
    try:
        data = get_lore_overrides(world_dir)
    except Exception:  # noqa: BLE001 - an unreadable file states no canon here
        if strict:
            raise
        return []
    names = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = names.get("names") or {}
    out: list[tuple[str, str]] = []

    def name_of(bucket: str, key: Any) -> str:
        key = str(key or "").strip()
        bare = key.split(":", 1)[-1]
        return str((names.get(bucket) or {}).get(bare) or key)

    def add(subject: str, value: Any) -> None:
        if isinstance(value, str) and value.strip():
            for line in _statements(value):
                out.append(("overrides", f"{subject}: {line}" if subject else line))

    for key, fields in (data.get("settlements") or {}).items():
        if isinstance(fields, Mapping):
            for value in fields.values():
                add(name_of("cities", key), value)
    for bucket, names_bucket in (("realms", "realms"), ("cultures", "cultures"),
                                 ("religions", ""), ("places_of_power", "powers")):
        for key, fields in (data.get(bucket) or {}).items():
            if not isinstance(fields, Mapping):
                continue
            subject = name_of(names_bucket, key) if names_bucket else str(key)
            for value in fields.values():
                add(subject, value)
    for text in (data.get("notes") or {}).values():
        add("", text)
    for event in ((data.get("timeline") or {}).get("append") or []):
        if isinstance(event, Mapping):
            year = event.get("year")
            lead = f"Year {year}" if isinstance(year, (int, float)) else ""
            body = " ".join(str(event.get(key) or "") for key in ("title", "description", "text", "summary"))
            add(lead, body.strip())
    return out


def load_canon(world_dir: str, *, strict: bool = False) -> Canon:
    """The log and the overrides, read once per report."""
    return Canon([*_log_statements(world_dir, strict=strict), *_override_statements(world_dir, strict=strict)])


# --------------------------------------------------------------------------
# Accepted findings
# --------------------------------------------------------------------------

def finding_id(finding: Mapping[str, Any], chapter: str) -> str:
    """What a finding is about, not how it is worded."""
    parts = [str(finding.get("kind") or ""), str(chapter or "").casefold(),
             str(finding.get("scene") or ""),
             "|".join(sorted(_fold(name) for name in finding.get("subjects") or [])),
             _fold(finding.get("quote"))]
    return hashlib.sha1("␟".join(parts).encode("utf-8")).hexdigest()[:16]


def _accepted_path(world_dir: str, book: Any) -> str:
    return os.path.join(_book_dir(world_dir, book), ACCEPTED_FILE)


def load_accepted(world_dir: str, book: Any) -> dict[str, dict[str, Any]]:
    data = read_json(_accepted_path(world_dir, book), {}) or {}
    rows = data.get("accepted") if isinstance(data, Mapping) else None
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if isinstance(row, Mapping) and row.get("id"):
            out[str(row["id"])] = dict(row)
    return out


def _save_accepted(world_dir: str, book: Any, rows: dict[str, dict[str, Any]]) -> None:
    atomic_write_json(_accepted_path(world_dir, book),
                      {"schema_version": 1, "accepted": list(rows.values())[-MAX_ACCEPTED:]})


def _short(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def accept_finding(world_dir: str, book: Any, finding: Mapping[str, Any]) -> dict[str, Any]:
    """Keep one finding out of the report for good; returns the stored row."""
    finding_key = str((finding or {}).get("id") or "").strip()
    if not re.fullmatch(r"[0-9a-f]{8,40}", finding_key):
        raise ManuscriptError("A finding to accept is needed")
    rows = load_accepted(world_dir, book)
    row = {"id": finding_key, "kind": _short(finding.get("kind"), 40),
           "chapter": _short(finding.get("chapter"), 200), "label": _short(finding.get("label"), 200),
           "message": _short(finding.get("message"), 600), "at": int(time.time())}
    rows.pop(finding_key, None)
    rows[finding_key] = row
    _save_accepted(world_dir, book, rows)
    return row


def restore_finding(world_dir: str, book: Any, finding_key: Any) -> dict[str, Any]:
    """Take an acceptance back: the finding is reported again."""
    rows = load_accepted(world_dir, book)
    removed = rows.pop(str(finding_key or ""), None)
    if removed is None:
        raise ManuscriptError("That finding is not accepted")
    _save_accepted(world_dir, book, rows)
    return removed
