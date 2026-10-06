"""Conservative, read-only wiki-link proposals for Compendium prose.

Use the same world entries and imported aliases the Compendium opens. Never
guess an ambiguous name, never rewrite Markdown syntax, never save a page.
"""
from __future__ import annotations

from collections import defaultdict
import re

from . import lore_import as li

MAX_NAMES = 20000
MAX_LINKS = 200


def _key(name):
    return " ".join(name.split()).casefold()


def targets(root):
    from .gazetteer import build_gazetteer_index
    from .lore_scope import catalog
    # The ordinary display reader skips damaged reports. An automatic edit
    # must know every competing name before calling a match unambiguous.
    folder = li.safe_folder(root, li.ACTIVE)
    if folder.exists():
        for path in folder.iterdir():
            if re.fullmatch(r"lore-[0-9a-f]{32}", path.name):
                li.report_at(li.batch_folder(root, path.name))
    aliases = li.alias_index(root)
    if aliases.get("truncated"):
        raise ValueError("Too many lore names for automatic linking; add links by hand")
    names = defaultdict(dict)

    def add(name, identifier, title, eligible=True):
        if (not isinstance(name, str) or not name.strip() or len(name) > 160
                or re.search(r"[\[\]|#<>/\\\x00-\x1f]", name)):
            return
        previous = names[_key(name)].get(identifier) or {}
        names[_key(name)][identifier] = dict(name=name.strip(), id=identifier, title=title,
                                              eligible=eligible or previous.get("eligible", False))

    for row in build_gazetteer_index(str(root))["entries"]:
        add(row["name"], row["id"], row["name"])
        # Geographic search synonyms are not names. Only character aliases
        # are names that the Compendium's resolver actually opens.
        for alias in row.get("aliases") or []:
            add(alias, row["id"], row["name"], eligible=row["kind"] == "characters")
    for row in catalog(str(root))["entries"]:
        identifier = (row.get("is") or {}).get("id") or row["id"]
        add(row["title"], identifier, row["title"])
        for alias in row.get("aliases") or []:
            add(alias, identifier, row["title"])
    ambiguous = set()
    for key, row in aliases["aliases"].items():
        if row.get("ambiguous"):
            ambiguous.add(key)
        else:
            add(row["name"], row.get("entity") or f"lore:{row['batch']}:{row['page']}", row["title"])
    if len(names) > MAX_NAMES:
        raise ValueError("Too many world names for automatic linking; add links by hand")
    return {key: (next(iter(rows.values())) if len(rows) == 1 and key not in ambiguous else None)
            for key, rows in names.items()}


def protected(text):
    """Conservative Markdown exclusions; plain prose is all we modify.

    Skipping an uncertain construct is preferable to damaging its syntax.
    Bracketed text and HTML-bearing lines are excluded in their entirety.
    """
    mask = bytearray(len(text))

    def mark(start, end):
        mask[start:end] = b"\1" * (end - start)

    lines = text.splitlines(keepends=True)
    position, fence, front = 0, None, bool(lines and lines[0].strip() == "---")
    for index, line in enumerate(lines):
        end = position + len(line)
        token = re.search(r"(`{3,}|~{3,})", line)
        if front:
            mark(position, end)
            if index and line.strip() in ("---", "..."):
                front = False
        elif fence:
            mark(position, end)
            if re.match(rf"\s*(?:>\s*)?{re.escape(fence[0])}{{{fence[1]},}}\s*$", line):
                fence = None
        elif token:
            # Includes nested quote/list fences; conservatively skip until
            # the matching closing delimiter, even for malformed Markdown.
            fence = (token[0][0], len(token[0]))
            mark(position, end)
        elif (re.match(r"^(?: {4}|\t| {0,3}#{1,6}(?:\s|$)| {0,3}\[[^\]]+\]:)", line)
              or (index + 1 < len(lines) and re.match(r"^ {0,3}(?:=+|-+)\s*$", lines[index + 1]))
              or re.search(r"<[^<>\n]*>", line)):
            mark(position, end)
        position = end
    # Existing wiki/Markdown links, images, shortcut references, and escapes.
    cursor = 0
    while cursor < len(text):
        if mask[cursor]:
            cursor += 1
            continue
        if text[cursor] == "\\":
            mark(cursor, min(cursor + 2, len(text)))
            cursor += 2
        elif text[cursor] == "`":
            run = re.match(r"`+", text[cursor:])[0]
            closing = re.search(rf"(?<!`){re.escape(run)}(?!`)", text[cursor + len(run):])
            end = (cursor + len(run) + closing.end() if closing else
                   text.find("\n", cursor) if "\n" in text[cursor:] else len(text))
            mark(cursor, end)
            cursor = end
        elif text[cursor] == "[":
            start, depth, cursor = cursor, 1, cursor + 1
            while cursor < len(text) and depth:
                char = text[cursor]
                if char == "\\":
                    cursor += 2
                    continue
                if char == "[":
                    depth += 1
                if char == "]":
                    depth -= 1
                cursor += 1
            # A following (...) destination or [...] reference is part of
            # the same protected link. Balance nested URL parentheses too.
            if cursor < len(text) and text[cursor] in "([":
                opener, closer = text[cursor], ")" if text[cursor] == "(" else "]"
                depth, cursor = 1, cursor + 1
                while cursor < len(text) and depth:
                    char = text[cursor]
                    if char == "\\":
                        cursor += 2
                        continue
                    if char == opener:
                        depth += 1
                    if char == closer:
                        depth -= 1
                    cursor += 1
            mark(start, min(cursor, len(text)))
        else:
            cursor += 1
    for pattern in (r"(?:https?|ftp)://[^\s<>]+", r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[\w-]+", r"<!--.*?(?:-->|\Z)"):
        for match in re.finditer(pattern, text, re.I | re.S):
            mark(match.start(), match.end())
    return mask


def propose(text, names, *, exclude="", title=""):
    text = li.clean_page_text(text)
    if not names:
        return dict(text=text, changes=[], ambiguous=0, limited=False)
    # Include ambiguous names in the longest-first match: a shorter unique
    # name inside an ambiguous longer name must not sneak through.
    spellings = [row["name"] if row else key for key, row in names.items()]
    spellings.sort(key=lambda name: (-len(name), name.casefold()))
    parts = [r"[ \t]+".join(re.escape(part) for part in name.split()) for name in spellings]
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", re.I)
    mask = protected(text)
    changes, pieces, last, ambiguous, limited = [], [], 0, 0, False
    size, limit = len(text.encode("utf-8")), None
    for match in pattern.finditer(text):
        if any(mask[match.start():match.end()]):
            continue
        row = names.get(_key(match[0]))
        if not row:
            ambiguous += 1
            continue
        if row.get("eligible") is False:
            continue
        if row["id"] == exclude or (title and _key(row["name"]) == _key(title)):
            continue
        if len(changes) >= MAX_LINKS:
            limited, limit = True, "count"
            break
        visible, target = match[0], row["name"]
        link = f"[[{target}]]" if visible == target else f"[[{target}|{visible}]]"
        added = len(link.encode("utf-8")) - len(visible.encode("utf-8"))
        if size + added > li.MAX_FILE_BYTES:
            limited, limit = True, "size"
            break
        size += added
        pieces.extend((text[last:match.start()], link))
        changes.append(dict(before=visible, after=link, target=row["title"], id=row["id"]))
        last = match.end()
    pieces.append(text[last:])
    return dict(text="".join(pieces), changes=changes, ambiguous=ambiguous, limited=limited, limit=limit)


def preview(root, text, *, exclude="", title=""):
    if not isinstance(exclude, str) or not isinstance(title, str):
        raise ValueError("Invalid link exclusion")
    text = li.clean_page_text(text)
    return propose(text, targets(root), exclude=exclude, title=title)
