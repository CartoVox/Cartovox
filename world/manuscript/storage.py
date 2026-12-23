"""Paths, atomic writes, the book manifest, history and the trash.

Every write goes through a temporary file and ``os.replace``; the previous
text is copied into a bounded per-chapter history before the replace; and
deletes move into a trash folder rather than removing anything.
"""

from __future__ import annotations

import hashlib
from functools import wraps
import os
import re
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from typing import Any, Mapping
from ..windows_safe import move_path, replace_file

_WRITE_LOCKS = {}
_WRITE_LOCKS_GUARD = threading.Lock()


def locked_write(function):
    """Serialize validation and publication for all writing in one world."""
    @wraps(function)
    def write(world_dir, *args, **kwargs):
        key = os.path.realpath(world_dir)
        with _WRITE_LOCKS_GUARD:
            lock = _WRITE_LOCKS.setdefault(key, threading.RLock())
        from ..document_lock import document_lock
        with document_lock(world_dir), lock:
            return function(world_dir, *args, **kwargs)
    return write

from ..manifest import atomic_write_json, read_json
from .base import (
    DEFAULT_STATUS,
    HISTORY_DIR,
    HISTORY_KEEP,
    MANIFEST_NAME,
    MAX_DETAIL_CHARS,
    MAX_LABELS,
    MAX_FONT_SIZE,
    MIN_FONT_SIZE,
    MAX_LABEL_CHARS,
    MAX_NOTES_CHARS,
    MAX_SYNOPSIS_CHARS,
    MATTER_PAGES,
    MAX_MATTER_CHARS,
    MAX_TARGET_WORDS,
    MAX_TITLE_CHARS,
    ManuscriptError,
    ManuscriptNotFound,
    NOVELS_DIR,
    SCHEMA_VERSION,
    STATUSES,
    STYLE_CHOICES,
    STYLE_DEFAULTS,
    TRASH_DIR,
    TRASH_META,
    _UNSAFE_RE,
)
from .figures import is_figure_path
from .planning import PLANNING_KEYS, clean_colour, clean_follows, normalise_planning, series_facts
from .presets import normalise_presets, preset_rows
from .metrics import count_words, suggested_words
from .suggestions import count as suggestion_count


def normalise_scenes(value):
    from .scenes import normalise_scenes as _normalise
    return _normalise(value)


def scene_rows(text, metadata):
    from .scenes import scene_rows as _rows
    return _rows(text, metadata)


def scene_splits(text):
    from .scenes import scene_splits as _splits
    return _splits(text)


def scene_rows_from(splits, metadata):
    from .scenes import scene_rows_from as _rows
    return _rows(splits, metadata)


# --------------------------------------------------------------------------
# Names and paths
# --------------------------------------------------------------------------

def clean_title(value: Any, *, what: str = "Title") -> str:
    """A title an author typed, made safe as a folder or file stem."""
    title = re.sub(r"\s+", " ", str(value or "")).strip()
    title = _UNSAFE_RE.sub("-", title).strip(" .-")
    if not title:
        raise ManuscriptError(f"{what} is required")
    if title.startswith(("_", ".")):
        raise ManuscriptError(f"{what} cannot start with an underscore or a dot")
    if len(title) > MAX_TITLE_CHARS:
        raise ManuscriptError(f"{what} is longer than {MAX_TITLE_CHARS} characters")
    if title.lower().endswith((".md", ".markdown")):
        title = title.rsplit(".", 1)[0].strip(" .-") or title
    return title


def display_title(value: Any, stem: str) -> str:
    """A title as the author wrote it, for the binder, the Read view and
    every export: ``clean_title`` makes the file name and turned "Chapter 1:
    The Road?" into "Chapter 1- The Road" everywhere (QA116S turn 5). Only
    spacing and control characters go; the file keeps the safe name."""
    title = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    title = re.sub(r"\s+", " ", title).strip()
    if title.lower().endswith((".md", ".markdown")):
        title = title.rsplit(".", 1)[0].strip()
    if not title or len(title) > MAX_TITLE_CHARS:
        return stem
    try:
        return title if clean_title(title).casefold() == stem.casefold() else stem
    except ManuscriptError:
        return stem


def _novels_root(world_dir: str) -> str:
    return os.path.join(os.path.realpath(world_dir), NOVELS_DIR)


def _inside(root: str, candidate: str) -> bool:
    return os.path.realpath(candidate).startswith(os.path.realpath(root) + os.sep)


def _book_dir(world_dir: str, book: Any, *, must_exist: bool = True) -> str:
    stem = clean_title(book, what="Book")
    root = _novels_root(world_dir)
    folder = os.path.join(root, stem)
    if not _inside(root, folder):
        raise ManuscriptError("Book name is not allowed")
    if must_exist and not os.path.isfile(os.path.join(folder, MANIFEST_NAME)):
        raise ManuscriptNotFound("Book not found")
    return folder


def _chapter_path(book_dir: str, chapter: Any) -> str:
    stem = clean_title(chapter, what="Chapter")
    path = os.path.join(book_dir, stem + ".md")
    if not _inside(book_dir, path):
        raise ManuscriptError("Chapter name is not allowed")
    return path


def _stamp() -> str:
    # Both halves come from one rounded count of milliseconds so they cannot
    # disagree: rounding the fraction on its own turned .9996 into 1.000 while
    # gmtime still floored to the second, stamping the end of a second as
    # though it were the start of one and sorting it before its own past.
    whole, millis = divmod(round(time.time() * 1000), 1000)
    return time.strftime("%Y%m%dT%H%M%S", time.gmtime(whole)) + f".{millis:03d}"


def _atomic_write_text(path: str, text: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".md", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
        return handle.read()


def _version(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _history_key(name: str) -> tuple[str, int]:
    """Order history copies by stamp, then by the same-millisecond index."""
    stem = name[:-3] if name.endswith(".md") else name
    base, _sep, index = stem.partition("-")
    try:
        return base, int(index or 1)
    except ValueError:
        return base, 1


def _printable(value: Any) -> str:
    """Words without the control characters Word and e-book files have no
    place for: one makes the whole book unreadable. A line or page break
    pasted from Word (a vertical tab, a form feed) stays a line break."""
    return re.sub(r"[\x00-\x08\x0e-\x1f]", "", re.sub(r"[\x0b\x0c]", "\n", str(value or "")))


def _clean_detail(value: Any, *, limit: int, multiline: bool = False) -> str:
    text = _printable(value)
    if multiline:
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    else:
        text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _normalise_labels(value: Any) -> list[str]:
    values = value if isinstance(value, (list, tuple)) else str(value or "").split(",")
    labels: list[str] = []
    seen: set[str] = set()
    for raw in values:
        label = _clean_detail(raw, limit=MAX_LABEL_CHARS)
        key = label.casefold()
        if not label or key in seen:
            continue
        labels.append(label)
        seen.add(key)
        if len(labels) >= MAX_LABELS:
            break
    return labels


# --------------------------------------------------------------------------
# Manifest
# --------------------------------------------------------------------------

def clean_part(value: Any) -> str:
    """A Part's title as a chapter row keeps it: one line, bounded."""
    return _clean_detail(value, limit=MAX_TITLE_CHARS)


_CHAPTER_UID_RE = re.compile(r"^u[0-9a-f]{12}$")


def new_chapter_uid() -> str:
    """A new chapter's own id, which no rename changes."""
    return "u" + os.urandom(6).hex()


def _derived_uid(file: str, attempt: int = 0) -> str:
    """The id of a chapter that has none saved yet, the same on every read
    until the manifest keeps it."""
    seed = file.casefold() + (f"#{attempt}" if attempt else "")
    return "u" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


#: A picture on the book's research shelf, as a chapter's heading image names it.
_SHELF_PICTURE_RE = re.compile(r"^research/[^/\\]+\.(?:png|jpe?g|gif|webp)$", re.I)


def clean_heading_image(value: Any, *, strict: bool = False) -> str:
    """A chapter's (or its Part's) heading picture: a map, plate, city plan
    or arms of the world (``![[path]]``'s paths), or ``research/<file>``, a
    picture on the book's research shelf; "" for none."""
    from .figures import is_figure_path
    text = str(value or "").strip()
    if not text or is_figure_path(text) or _SHELF_PICTURE_RE.match(text):
        return text
    if strict:
        raise ManuscriptError("Choose a map, plate or a picture on the research shelf for the heading")
    return ""


def heading_image_path(book_dir: str, value: Any) -> str:
    """The world-relative path of a heading picture, "" when there is none
    or it is no longer there."""
    from .figures import figure_file
    text = clean_heading_image(value)
    if not text:
        return ""
    world_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(book_dir))))
    if text.startswith("research/"):
        path = os.path.join(os.path.realpath(book_dir), text)
        relative = f"codex/novels/{os.path.basename(os.path.realpath(book_dir))}/{text}"
        return relative if _inside(book_dir, path) and os.path.isfile(path) else ""
    return text if os.path.isfile(figure_file(world_dir, text)) else ""


def _normalise_chapter(row: Mapping[str, Any]) -> dict[str, Any]:
    file = clean_title(row.get("file") or row.get("title"), what="Chapter")
    uid = str(row.get("uid") or "")
    status = str(row.get("status") or DEFAULT_STATUS).strip().lower()
    if status not in STATUSES:
        status = DEFAULT_STATUS
    try:
        target = int(row.get("target_words") or 0)
    except (TypeError, ValueError):
        target = 0
    target = max(0, min(MAX_TARGET_WORDS, target))
    try:
        updated = int(row.get("updated_at") or 0)
    except (TypeError, ValueError):
        updated = 0
    return {
        "file": file,
        # What follows the chapter through a rename: its file is its name,
        # so a key on the file (a corkboard card's place) would be lost.
        "uid": uid if _CHAPTER_UID_RE.match(uid) else _derived_uid(file),
        "title": str(row.get("title") or file).strip() or file,
        "status": status,
        "target_words": target,
        "synopsis": _clean_detail(
            row.get("synopsis"), limit=MAX_SYNOPSIS_CHARS, multiline=True),
        "pov": _clean_detail(row.get("pov"), limit=MAX_DETAIL_CHARS),
        "setting": _clean_detail(row.get("setting"), limit=MAX_DETAIL_CHARS),
        "notes": _clean_detail(
            row.get("notes"), limit=MAX_NOTES_CHARS, multiline=True),
        "labels": _normalise_labels(row.get("labels")),
        # The title of the Part this chapter opens, "" when it opens none.
        "part": clean_part(row.get("part")),
        # Pictures printed above the chapter's title and above its Part's
        # (clean_heading_image): a world figure or a picture on the shelf.
        "heading_image": clean_heading_image(row.get("heading_image")),
        "part_image": clean_heading_image(row.get("part_image")),
        # An author colour label's id (planning.py), "" for none.
        "colour": clean_colour(row.get("colour")),
        "scenes": normalise_scenes(row.get("scenes")),
        "snapshots": _normalise_snapshots(row.get("snapshots")),
        "annotations": _normalise_annotations(row.get("annotations")),
        "updated_at": updated,
    }


MAX_SNAPSHOTS = 200
MAX_ANNOTATIONS = 400
MAX_ANNOTATION_CHARS = 2_000
MAX_REPLIES = 100
MAX_COMMENT_NAME_CHARS = 60
_STAMP_RE = re.compile(r"^[0-9]{8}T[0-9]{6}(?:\.[0-9]+)?(?:-[0-9]+)?$")
_NOTE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
#: A comment may mark its words as the setup or the payoff of a named
#: thread (world/manuscript/threads.py); the name is the thread's.
THREAD_ROLES = ("setup", "payoff")
MAX_THREAD_CHARS = 80


def _normalise_snapshots(value: Any) -> dict[str, str]:
    """Names an author gave to history copies, keyed by stamp."""
    out: dict[str, str] = {}
    if not isinstance(value, Mapping):
        return out
    for stamp, name in value.items():
        if not _STAMP_RE.match(str(stamp)):
            continue
        clean = _clean_detail(name, limit=MAX_DETAIL_CHARS)
        if clean:
            out[str(stamp)] = clean
        if len(out) >= MAX_SNAPSHOTS:
            break
    return out


def _seconds(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _normalise_replies(value: Any) -> list[dict[str, Any]]:
    """A comment's thread: each reply's words, who wrote it and when."""
    rows: list[dict[str, Any]] = []
    for row in value if isinstance(value, list) else []:
        if not isinstance(row, Mapping):
            continue
        text = _clean_detail(row.get("text"), limit=MAX_ANNOTATION_CHARS, multiline=True)
        if not text.strip():
            continue
        rows.append({"text": text, "by": _clean_detail(row.get("by"), limit=MAX_COMMENT_NAME_CHARS),
                     "at": _seconds(row.get("at"))})
        if len(rows) >= MAX_REPLIES:
            break
    return rows


def _normalise_annotations(value: Any) -> list[dict[str, Any]]:
    """Comments anchored in the prose by `<!-- atlas:note id=… -->`: the
    words, who wrote them, replies, and whether the thread is resolved, and
    the setup or payoff of a named thread the words are. Who, replies,
    resolved and the thread are kept only when there is something to keep."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in value or []:
        if not isinstance(row, Mapping):
            continue
        note_id = str(row.get("id") or "").strip()
        if not _NOTE_ID_RE.match(note_id) or note_id in seen:
            continue
        seen.add(note_id)
        clean = {"id": note_id, "text": _clean_detail(row.get("text"), limit=MAX_ANNOTATION_CHARS, multiline=True),
                 "created_at": _seconds(row.get("created_at"))}
        by = _clean_detail(row.get("by"), limit=MAX_COMMENT_NAME_CHARS)
        if by:
            clean["by"] = by
        replies = _normalise_replies(row.get("replies"))
        if replies:
            clean["replies"] = replies
        if row.get("resolved") is True:
            clean["resolved"] = True
            clean["resolved_at"] = _seconds(row.get("resolved_at"))
        thread = _clean_detail(row.get("thread"), limit=MAX_THREAD_CHARS)
        if thread and row.get("role") in THREAD_ROLES:
            clean["thread"], clean["role"] = thread, row["role"]
        rows.append(clean)
        if len(rows) >= MAX_ANNOTATIONS:
            break
    return rows


MAX_GOAL_WORDS = 100_000
MAX_GOAL_DAYS = 400
#: The most words an hour of the day keeps over a book's whole life.
MAX_HOUR_WORDS = 100_000_000
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
#: Every day of the week, Monday first (Python's ``date.weekday()``).
ALL_WRITING_DAYS = (0, 1, 2, 3, 4, 5, 6)


def clean_writing_days(value: Any) -> list[int] | None:
    """The weekdays the author writes on, Monday 0 to Sunday 6, sorted;
    None for a value that names none of them."""
    if not isinstance(value, (list, tuple)):
        return None
    days = set()
    for day in value:
        try:
            number = int(day)
        except (TypeError, ValueError):
            continue
        if 0 <= number <= 6:
            days.add(number)
    return sorted(days) or None


def normalise_goals(value: Any) -> dict[str, Any]:
    """The book's daily word goal, its whole-book target and finish date,
    the weekdays the author writes on (a day off counts towards neither
    the words a day still needed nor a broken streak), the words written
    per calendar day, and the words written in each hour of the day (0-23,
    the writer's own clock) since the book began."""
    goals = {"daily_words": 0, "book_words": 0, "deadline": "", "writing_days": list(ALL_WRITING_DAYS),
             "log": {}, "hours": [0] * 24}
    if not isinstance(value, Mapping):
        return goals
    goals["writing_days"] = clean_writing_days(value.get("writing_days")) or list(ALL_WRITING_DAYS)
    try:
        goals["daily_words"] = max(0, min(MAX_GOAL_WORDS, int(value.get("daily_words") or 0)))
    except (TypeError, ValueError):
        goals["daily_words"] = 0
    try:
        goals["book_words"] = max(0, min(MAX_TARGET_WORDS, int(value.get("book_words") or 0)))
    except (TypeError, ValueError):
        goals["book_words"] = 0
    deadline = str(value.get("deadline") or "")
    goals["deadline"] = deadline if _DATE_RE.match(deadline) else ""
    log = value.get("log")
    if isinstance(log, Mapping):
        rows = []
        for date, words in log.items():
            if not _DATE_RE.match(str(date)):
                continue
            try:
                rows.append((str(date), max(0, min(MAX_GOAL_WORDS, int(words)))))
            except (TypeError, ValueError):
                continue
        rows.sort()
        goals["log"] = dict(rows[-MAX_GOAL_DAYS:])
    hours = value.get("hours")
    if isinstance(hours, list) and len(hours) == 24:
        try:
            goals["hours"] = [max(0, min(MAX_HOUR_WORDS, int(words))) for words in hours]
        except (TypeError, ValueError):
            pass
    return goals


MAX_IDEAS = 200
MAX_IDEA_CHARS = 4_000
_IDEA_ID_RE = re.compile(r"^i[0-9]{1,6}$")


def normalise_ideas(value: Any) -> list[dict[str, Any]]:
    """The book's loose ideas: short texts that belong to no chapter yet."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in value if isinstance(value, list) else []:
        if not isinstance(row, Mapping):
            continue
        ident = str(row.get("id") or "")
        if not _IDEA_ID_RE.match(ident) or ident in seen:
            continue
        seen.add(ident)
        text = str(row.get("text") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        try:
            created = int(row.get("created_at") or 0)
        except (TypeError, ValueError):
            created = 0
        rows.append({"id": ident, "text": text[:MAX_IDEA_CHARS], "created_at": created})
    return rows[:MAX_IDEAS]


def clean_isbn(value: Any) -> str:
    """An ISBN-10 or ISBN-13 as its digits (an ISBN-10 may end in X), or ""
    for none; hyphens and spaces are dropped and the check digit must hold."""
    text = re.sub(r"[\s-]+", "", str(value or "")).upper()
    if not text:
        return ""
    if re.fullmatch(r"[0-9]{13}", text):
        total = sum(int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(text[:12]))
        if (10 - total % 10) % 10 == int(text[12]):
            return text
    elif re.fullmatch(r"[0-9]{9}[0-9X]", text):
        total = sum((10 - index) * (10 if digit == "X" else int(digit)) for index, digit in enumerate(text))
        if total % 11 == 0:
            return text
    raise ManuscriptError("ISBN must be a valid ISBN-10 or ISBN-13")


def _ebook_metadata(incoming: Mapping[str, Any], style: dict[str, Any]) -> None:
    """The e-book's listing: series number, ISBN, description, subjects and
    its own cover, each held to what a store accepts."""
    if "series_number" in incoming:
        number = str(incoming.get("series_number") or "").strip()
        if number and not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,2})?", number):
            raise ManuscriptError("Number in the series must be a number like 2 or 2.5")
        style["series_number"] = number
    if "isbn" in incoming:
        style["isbn"] = clean_isbn(incoming.get("isbn"))
    if "description" in incoming:
        text = str(incoming.get("description") or "").replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if len(text) > MAX_MATTER_CHARS:
            raise ManuscriptError(f"The description holds at most {MAX_MATTER_CHARS:,} characters")
        style["description"] = text
    if "subjects" in incoming:
        rows = [re.sub(r"\s+", " ", part).strip() for part in str(incoming.get("subjects") or "").split(",")]
        style["subjects"] = ", ".join(row[:80] for row in rows if row)[:400]
    if "ebook_cover" in incoming:
        path = str(incoming.get("ebook_cover") or "").strip()
        if path and clean_heading_image(path) != path:
            raise ManuscriptError("Choose a map, plate or a picture on the research shelf for the e-book cover")
        style["ebook_cover"] = path


def normalise_style(value: Any, base: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The author's typesetting choices, each held to its allowed values."""
    style = dict(STYLE_DEFAULTS)
    if base:
        style.update({key: base[key] for key in STYLE_DEFAULTS if key in base})
    incoming = value if isinstance(value, Mapping) else {}
    for key in ("author", "subtitle", "cover_title", "header_text", "footer_text", "series"):
        if key in incoming:
            text = re.sub(r"\s+", " ", _printable(incoming.get(key))).strip()
            style[key] = text[:200]
    from ..author_fonts import is_author_font
    for key, choices in STYLE_CHOICES.items():
        if key in incoming:
            chosen = str(incoming.get(key) or "").strip()
            chosen_lower = chosen.lower()
            if chosen_lower in choices:
                style[key] = chosen_lower
            elif key in ("font", "heading_font") and is_author_font(chosen):
                style[key] = chosen
            elif key not in ("author", "subtitle"):
                raise ManuscriptError(f"{key.replace('_', ' ').capitalize()} must be one of "
                                      + ", ".join(choices))
    if "font_size" in incoming:
        try:
            size = int(incoming.get("font_size"))
        except (TypeError, ValueError) as exc:
            raise ManuscriptError("Font size must be a whole number") from exc
        if size < MIN_FONT_SIZE or size > MAX_FONT_SIZE:
            raise ManuscriptError(f"Font size must be between {MIN_FONT_SIZE} and {MAX_FONT_SIZE}")
        style["font_size"] = size
    if "campaign" in incoming:
        chosen = str(incoming.get("campaign") or "").strip()
        if chosen and not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", chosen):
            raise ManuscriptError("Choose one of the world’s campaigns")
        style["campaign"] = chosen
    for key in ("chapter_numbers", "cover_enabled", "contents_page", "copyright_notice", "dramatis_personae", "glossary",
                "crop_marks", "ebook_maps", "ebook_footnotes", "ebook_fonts"):
        if key in incoming:
            style[key] = bool(incoming.get(key))
    # Matter pages keep their line breaks: a copyright page is several short
    # lines, and an author's note may run to paragraphs.
    for key, _heading, _where in MATTER_PAGES:
        if key in incoming:
            text = _printable(incoming.get(key)).replace("\r\n", "\n").replace("\r", "\n")
            text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{3,}", "\n\n", text)).strip()
            if len(text) > MAX_MATTER_CHARS:
                raise ManuscriptError(f"Front and back matter pages hold at most {MAX_MATTER_CHARS:,} characters")
            style[key] = text
    for key, low, high in (("page_start", 1, 9999), ("cover_shade", 0, 85), ("cover_title_size", 24, 80)):
        if key in incoming:
            try:
                number = int(incoming[key])
            except (TypeError, ValueError) as exc:
                raise ManuscriptError(f"{key} must be a whole number") from exc
            if not low <= number <= high:
                raise ManuscriptError(f"{key} must be between {low} and {high}")
            style[key] = number
    if "publication_date" in incoming:
        when = str(incoming.get("publication_date") or "").strip()
        if when:
            try:
                time.strptime(when, "%Y-%m-%d")
            except ValueError as exc:
                raise ManuscriptError("Publication date must be a date like 2026-11-11") from exc
        style["publication_date"] = when
    _ebook_metadata(incoming, style)
    if "cover_image" in incoming:
        path = str(incoming["cover_image"] or "").strip()
        if path and not is_figure_path(path):
            raise ManuscriptError("Choose a saved map, plate or city plan for the cover")
        style["cover_image"] = path
    for key in ("cover_background", "cover_color"):
        if key in incoming:
            color = str(incoming[key]).lower()
            if not re.fullmatch(r"#[0-9a-f]{6}", color):
                raise ManuscriptError("Cover colors must be six-digit hex colors")
            style[key] = color
    # A saved manifest from before a field existed keeps the default silently.
    for key, choices in STYLE_CHOICES.items():
        current = style.get(key)
        if current not in choices and not (key in ("font", "heading_font") and is_author_font(current)):
            style[key] = STYLE_DEFAULTS[key]
    return style


def _load_manifest(book_dir: str, *, include_missing: bool = False) -> dict[str, Any]:
    data = read_json(os.path.join(book_dir, MANIFEST_NAME), None)
    if not isinstance(data, dict):
        raise ManuscriptNotFound("Book not found")
    chapters = []
    seen: set[str] = set()
    for row in data.get("chapters") or []:
        if not isinstance(row, Mapping):
            continue
        try:
            chapter = _normalise_chapter(row)
        except ManuscriptError:
            continue
        key = chapter["file"].casefold()
        if key in seen:
            continue
        seen.add(key)
        chapters.append(chapter)
    # A chapter file dropped into the folder by hand, or one whose manifest
    # row was lost, still belongs to the book: adopt it at the end.
    for name in sorted(os.listdir(book_dir)):
        if not name.lower().endswith(".md") or name.startswith("."):
            continue
        stem = name[:-3]
        if stem.casefold() in seen:
            continue
        try:
            chapter = _normalise_chapter({"file": stem, "title": stem})
        except ManuscriptError:
            continue
        seen.add(stem.casefold())
        chapters.append(chapter)
    # Two rows with one id (a copied manifest row, a file adopted under a
    # renamed chapter's first name): the later one is given its own.
    uids: set[str] = set()
    for chapter in chapters:
        attempt = 0
        while chapter["uid"] in uids:
            attempt += 1
            chapter["uid"] = _derived_uid(chapter["file"], attempt)
        uids.add(chapter["uid"])
    if not include_missing:
        chapters = [row for row in chapters
                    if os.path.isfile(os.path.join(book_dir, row["file"] + ".md"))]
    try:
        style = normalise_style(data.get("style") or {})
    except ManuscriptError:
        style = dict(STYLE_DEFAULTS)
    return {
        "schema_version": SCHEMA_VERSION,
        "title": str(data.get("title") or os.path.basename(book_dir)).strip()
        or os.path.basename(book_dir),
        "created_at": int(data.get("created_at") or 0),
        "updated_at": int(data.get("updated_at") or 0),
        "style": style,
        "goals": normalise_goals(data.get("goals")),
        "ideas": normalise_ideas(data.get("ideas")),
        **normalise_planning(data),
        # The book this one follows in a series, whose facts carry on here.
        "series_follows": clean_follows(data.get("series_follows")),
        "export_presets": normalise_presets(data.get("export_presets")),
        "chapters": chapters,
    }


def _save_manifest(book_dir: str, manifest: dict[str, Any]) -> None:
    manifest["schema_version"] = SCHEMA_VERSION
    manifest["updated_at"] = int(time.time())
    atomic_write_json(os.path.join(book_dir, MANIFEST_NAME), manifest)


def _find_chapter(manifest: dict[str, Any], chapter: Any) -> dict[str, Any]:
    stem = clean_title(chapter, what="Chapter")
    for row in manifest["chapters"]:
        if row["file"].casefold() == stem.casefold():
            return row
    raise ManuscriptNotFound("Chapter not found")
# --------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------

# What a chapter file measures is a pure function of its bytes, and every
# manuscript command answers with the whole listing — so an autosave used to
# re-read and re-count every word of every book in the world before it could
# reply. Remember each file's measurements against what the filesystem says
# about it; a file nobody touched is never read twice.
_MEASURED: "OrderedDict[tuple[Any, ...], dict[str, Any]]" = OrderedDict()
_MEASURED_MAX = 4096
_MEASURED_LOCK = threading.Lock()


def _measured(path: str) -> dict[str, Any]:
    """Words, version and scene split for one chapter file.

    Keyed by inode, size and modification time: every write here goes
    through ``os.replace``, so a changed chapter always arrives as a
    different key and is measured again.
    """
    try:
        info = os.stat(path)
        key = (path, info.st_ino, info.st_size, info.st_mtime_ns)
    except OSError:
        return {"words": 0, "version": _version(""), "scenes": []}
    with _MEASURED_LOCK:
        hit = _MEASURED.get(key)
        if hit is not None:
            _MEASURED.move_to_end(key)
            return hit
    try:
        text = _read_text(path)
    except OSError:
        return {"words": 0, "version": _version(""), "scenes": []}
    measured = {
        "words": count_words(text),
        "suggestions": suggestion_count(text),
        "suggested_words": suggested_words(text),
        "version": _version(text),
        "scenes": scene_splits(text),
    }
    from .drafting import placeholders
    measured["placeholders"] = placeholders(text)
    with _MEASURED_LOCK:
        _MEASURED[key] = measured
        while len(_MEASURED) > _MEASURED_MAX:
            _MEASURED.popitem(last=False)
    return measured


def _chapter_summary(book_dir: str, row: dict[str, Any]) -> dict[str, Any]:
    measured = _measured(os.path.join(book_dir, row["file"] + ".md"))
    return {
        **row,
        "words": measured["words"],
        "version": measured["version"],
        "scenes": scene_rows_from(measured["scenes"], row.get("scenes")),
        "placeholders": measured.get("placeholders", []),
        "suggestions": measured.get("suggestions", 0),
        "suggested_words": measured.get("suggested_words", 0),
    }


def _book_summary(book_dir: str) -> dict[str, Any]:
    from .drafting import list_darlings
    from .research import list_research
    manifest = _load_manifest(book_dir)
    chapters = [_chapter_summary(book_dir, row) for row in manifest["chapters"]]
    return {
        "id": os.path.basename(book_dir),
        "title": manifest["title"],
        "created_at": manifest["created_at"],
        "updated_at": manifest["updated_at"],
        "style": manifest["style"],
        "goals": normalise_goals(manifest.get("goals")),
        "ideas": manifest.get("ideas") or [],
        **{key: manifest.get(key) or ({} if key == "corkboard" else []) for key in PLANNING_KEYS},
        "series_follows": manifest.get("series_follows", ""),
        # The character facts earlier books of the series leave standing.
        "series_facts": book_series_facts(book_dir, manifest),
        # The built-in export presets and the author's own (presets.py).
        "export_presets": preset_rows(manifest),
        "darlings": list_darlings(book_dir),
        # The book's research shelf: pictures, PDFs and clippings (research.py).
        "research": list_research(book_dir),
        "chapters": chapters,
        "words": sum(row["words"] for row in chapters),
        "target_words": sum(row["target_words"] for row in chapters),
        "insights_report": _saved_report(book_dir),
    }


# A series reads every earlier book's manifest, and every manuscript command
# answers with the whole listing: on a five-book series of forty chapters
# that was more than half of each autosave's reply. An earlier book is
# rarely the one being written, so its manifest is kept against what the
# filesystem says about it and its folder (a chapter added or removed).
_SIBLINGS: "OrderedDict[str, tuple[tuple[Any, ...], dict[str, Any]]]" = OrderedDict()
_SIBLINGS_MAX = 64


def sibling_manifest(book_dir: str, book_id: str) -> dict[str, Any] | None:
    """Another book of the same world by its id, or None when it is gone.
    The manifest is shared: callers read it and never change it."""
    if not book_id or book_id != os.path.basename(book_id) or book_id.startswith((".", "_")):
        return None
    folder = os.path.join(os.path.dirname(book_dir), book_id)
    try:
        info, place = os.stat(os.path.join(folder, MANIFEST_NAME)), os.stat(folder)
    except OSError:
        return None
    key = (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, place.st_mtime_ns)
    with _MEASURED_LOCK:
        hit = _SIBLINGS.get(folder)
        if hit is not None and hit[0] == key:
            _SIBLINGS.move_to_end(folder)
            return hit[1]
    try:
        manifest = _load_manifest(folder)
    except (ManuscriptNotFound, ManuscriptError, OSError):
        return None
    with _MEASURED_LOCK:
        _SIBLINGS[folder] = (key, manifest)
        while len(_SIBLINGS) > _SIBLINGS_MAX:
            _SIBLINGS.popitem(last=False)
    return manifest


def book_series_facts(book_dir: str, manifest: Mapping[str, Any]) -> list[dict[str, str]]:
    """The facts the earlier books of this book's series leave standing."""
    return series_facts(manifest, lambda book_id: sibling_manifest(book_dir, book_id),
                        os.path.basename(book_dir))


def _saved_report(book_dir: str) -> dict[str, Any] | None:
    """Where the latest saved Insights report is, for the Word appendix."""
    from .report_files import latest_report
    found = latest_report(book_dir)
    return {key: found[key] for key in ("path", "scope", "stamp")} if found else None
# --------------------------------------------------------------------------
# Mutations
# --------------------------------------------------------------------------

def _claim_history_path(history_dir: str, base: str) -> str:
    """Two saves inside one millisecond share a stamp, so claim the name exclusively.

    Saves arrive on the server's request threads, so testing for the file and
    then writing it would let one save overwrite the other's copy.
    """
    index = 1
    while True:
        name = base if index == 1 else f"{base}-{index}"
        path = os.path.join(history_dir, name + ".md")
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            index += 1


def _record_history(book_dir: str, stem: str, previous: str) -> None:
    history_dir = os.path.join(book_dir, HISTORY_DIR, stem)
    os.makedirs(history_dir, exist_ok=True)
    _atomic_write_text(_claim_history_path(history_dir, _stamp()), previous)
    copies = sorted((name for name in os.listdir(history_dir) if name.endswith(".md")),
                    key=_history_key)
    for name in copies[:-HISTORY_KEEP] if len(copies) > HISTORY_KEEP else []:
        try:
            os.unlink(os.path.join(history_dir, name))
        except OSError:
            pass


def _move_to_trash(world_dir: str, source: str, label: str) -> str:
    trash = os.path.join(_novels_root(world_dir), TRASH_DIR)
    os.makedirs(trash, exist_ok=True)
    target = os.path.join(trash, f"{label}-{_stamp()}")
    index = 2
    while os.path.exists(target):
        target = os.path.join(trash, f"{label}-{_stamp()}-{index}")
        index += 1
    move_path(source, target)
    return target


def _write_trash_meta(folder: str, payload: Mapping[str, Any]) -> None:
    atomic_write_json(os.path.join(folder, TRASH_META), {
        **dict(payload), "deleted_at": int(time.time()),
    })


def _trash_folder(world_dir: str, item: Any) -> str:
    name = str(item or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ManuscriptError("Trash item is not recognised")
    root = os.path.join(_novels_root(world_dir), TRASH_DIR)
    folder = os.path.join(root, name)
    if not _inside(root, folder) or not os.path.isdir(folder):
        raise ManuscriptNotFound("Trash item not found")
    return folder


def list_manuscript_trash(world_dir: str) -> list[dict[str, Any]]:
    """Recoverable books and chapters, newest first.

    Older trash made before schema version 2 remains visible. A legacy chapter
    cannot always be assigned to a book safely, so it is named but marked as
    unavailable instead of being guessed into the wrong manuscript.
    """
    root = os.path.join(_novels_root(world_dir), TRASH_DIR)
    rows: list[dict[str, Any]] = []
    if not os.path.isdir(root):
        return rows
    for name in os.listdir(root):
        folder = os.path.join(root, name)
        if not os.path.isdir(folder):
            continue
        meta = read_json(os.path.join(folder, TRASH_META), {})
        if not isinstance(meta, Mapping):
            meta = {}
        kind = str(meta.get("kind") or "")
        try:
            deleted_at = int(meta.get("deleted_at") or 0)
        except (TypeError, ValueError):
            deleted_at = 0
        if not deleted_at:
            try:
                deleted_at = int(os.path.getmtime(folder))
            except OSError:
                deleted_at = 0
        if kind == "book" or os.path.isfile(os.path.join(folder, MANIFEST_NAME)):
            try:
                summary = _book_summary(folder)
            except (OSError, ValueError, KeyError):
                summary = {"title": str(meta.get("title") or name), "chapters": [], "words": 0}
            rows.append({
                "id": name, "kind": "book", "title": summary["title"],
                "book": str(meta.get("book") or summary["title"]),
                "chapters": len(summary.get("chapters") or []),
                "words": int(summary.get("words") or 0),
                "deleted_at": deleted_at, "can_restore": True,
            })
            continue
        chapter_files = sorted(file for file in os.listdir(folder)
                               if file.lower().endswith(".md") and not file.startswith("."))
        chapter_meta = meta.get("chapter") if isinstance(meta.get("chapter"), Mapping) else {}
        file = str(chapter_meta.get("file") or (chapter_files[0][:-3] if chapter_files else ""))
        source = os.path.join(folder, file + ".md") if file else ""
        try:
            words = count_words(_read_text(source)) if source and os.path.isfile(source) else 0
        except OSError:
            words = 0
        book = str(meta.get("book") or "")
        rows.append({
            "id": name, "kind": "chapter", "title": str(chapter_meta.get("title") or file or name),
            "book": book, "book_title": str(meta.get("book_title") or book),
            "words": words, "deleted_at": deleted_at,
            "can_restore": bool(book and source and os.path.isfile(source)),
        })
    rows.sort(key=lambda row: (-row["deleted_at"], row["title"].casefold()))
    return rows
