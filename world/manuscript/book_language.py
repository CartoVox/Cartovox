"""The language a book prints its own words in.

A book's text is the author's; the words the book adds around it -- the
Contents page, the headings of the back pages, "Chapter 3", a standard
copyright notice and its date -- are set in the book's language. That is
its style's ``language``, or with "auto" (the default) the interface
language the author exports from. Every export and the Read view
(web/manuscript-text.js `bookWords`) print the same words, all from the
interface catalogue (tools/localisation/messages.tsv).
"""

from __future__ import annotations

import re
import time
from typing import Any, Mapping

from ..ui_text import LANGUAGES, Text, language, say

#: The style's choices: "auto" follows the interface language.
BOOK_LANGUAGES = ("auto",) + LANGUAGES

#: A chapter title that already names itself ("Chapter 9", "Prologue") in
#: any of the book languages is printed without a number before it.
#: A chapter whose title names itself (or is the import's front matter):
#: printed as it is, and not counted when the chapters are numbered.
NAMED_CHAPTER_RE = re.compile(
    r"^(chapter|prologue|epilogue|kapitel|prolog|epilog|chapitre|épilogue|cap[ií]tulo|"
    r"pr[oó]logo|ep[ií]logo|rozdzia[lł]|front matter)\b", re.I)

_MONTHS = ("{day} January {year}", "{day} February {year}", "{day} March {year}",
           "{day} April {year}", "{day} May {year}", "{day} June {year}", "{day} July {year}",
           "{day} August {year}", "{day} September {year}", "{day} October {year}",
           "{day} November {year}", "{day} December {year}")


def book_language(style: Mapping[str, Any], interface: Any = None) -> str:
    """The language code the book prints in: its own choice, else ``interface``."""
    chosen = str(style.get("language") or "auto")
    return language(interface) if chosen not in LANGUAGES else chosen


def words(key: str, code: str, **values: Any) -> str:
    """One of the book's own words in language ``code``."""
    return say(Text(key, **values), code)


def chapter_numbers(titles: list[str]) -> list[int]:
    """Each chapter's number as its heading prints it: a Prologue, an
    Epilogue, an imported "Front matter" or a chapter that names itself
    takes no number of its own. A Prologue used to take 1, so the book's
    first chapter printed as "Chapter 2" (QA116S turn 4). A named row keeps
    the count so far; its heading is its title whatever the number."""
    out, count = [], 0
    for title in titles:
        if not NAMED_CHAPTER_RE.match(str(title or "")):
            count += 1
        out.append(max(count, 1))
    return out


def chapter_heading(title: str, number: int, code: str) -> str:
    """A numbered chapter's heading: "Chapter 3: The Ford", in ``code``."""
    if NAMED_CHAPTER_RE.match(title):
        return title
    return words("Chapter {number}: {title}", code, number=number, title=title)


def roman(number: int) -> str:
    """``number`` in Roman numerals, as a Part is numbered: 4 is "IV"."""
    out = ""
    for value, letters in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                           (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        count, number = divmod(number, value)
        out += letters * count
    return out


def part_label(number: int, code: str) -> str:
    """A Part's label in the book's language: "Part II", "Teil II"…"""
    return words("Part {number}", code, number=roman(number))


def book_parts(chapters: list[Mapping[str, Any]], code: str) -> list[dict[str, str] | None]:
    """For each chapter, the Part it opens -- its label and title -- or None.

    A chapter row's ``part`` is the title of a Part that begins there; the
    Parts are numbered in book order. web/manuscript-text.js `bookParts` is
    the same rule for the Read view.
    """
    out: list[dict[str, str] | None] = []
    number = 0
    for row in chapters:
        title = str(row.get("part") or "").strip()
        if not title:
            out.append(None)
            continue
        number += 1
        label = part_label(number, code)
        # As one line ("Part II: The Road"), the way the book's language
        # joins a label to a title (French sets a space before the colon).
        out.append({"label": label, "title": title,
                    "line": words("{part}: {title}", code, part=label, title=title)})
    return out


def publication_day(style: Mapping[str, Any]) -> time.struct_time | None:
    """The book's fixed publication date, when the author set one."""
    value = str(style.get("publication_date") or "")
    try:
        return time.strptime(value, "%Y-%m-%d") if value else None
    except ValueError:
        return None


def long_date(when: time.struct_time, code: str) -> str:
    """A date as a book prints it: "11 November 2026", "11. November 2026"…"""
    return words(_MONTHS[when.tm_mon - 1], code, day=when.tm_mday, year=when.tm_year)


def copyright_text(style: Mapping[str, Any], code: str, when: time.struct_time | None = None) -> str:
    """The copyright page: the standard notice when the book asks for it,
    then the author's own lines."""
    own = str(style.get("copyright") or "").strip()
    if not style.get("copyright_notice"):
        return own
    # The edition's date is the book's own publication date when it has
    # one, so every export of that edition prints the same notice.
    when = when or publication_day(style) or time.localtime()
    author = str(style.get("author") or "").strip()
    first = (words("Copyright © {year} {author}", code, year=when.tm_year, author=author) if author
             else words("Copyright © {year}", code, year=when.tm_year))
    notice = "\n\n".join((
        first + "\n" + words("All rights reserved.", code),
        words("No part of this book may be reproduced in any form without the author’s written "
              "permission, except for brief quotations in a review.", code),
        words("This is a work of fiction. Names, characters, places and events are the author’s "
              "invention; any likeness to real people or events is coincidental.", code),
        words("This edition: {date}", code, date=long_date(when, code)),
    ))
    return notice + ("\n\n" + own if own else "")
