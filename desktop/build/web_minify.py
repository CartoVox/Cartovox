"""Strip comments and indentation from the interface before it is sealed.

Deliberately conservative: it removes comments and leading indentation and
collapses blank lines, and changes nothing else. Line breaks stay where they
were, so JavaScript's automatic semicolons fall exactly as before; strings,
template literals and regular expressions are copied byte for byte. It does
not rename anything. What it takes away is the part of the code that
explains it.
"""
from __future__ import annotations

import re

_REGEX_AFTER_WORDS = frozenset(
    "return typeof instanceof in of new delete void throw case do else yield await".split())
_IDENT = re.compile(r"[A-Za-z0-9_$\u0080-￿]")


def _regex_allowed(out: list) -> bool:
    """Whether a '/' here starts a regular expression rather than dividing."""
    stripped = "".join(out[-64:]).rstrip()
    if not stripped:
        return True
    last = stripped[-1]
    if last in ")]":
        return False
    if last in "+-" and len(stripped) >= 2 and stripped[-2] == last:
        return False  # x++ / y
    if _IDENT.match(last):
        word = re.search(r"[A-Za-z_$][A-Za-z0-9_$]*$", stripped)
        return bool(word and word.group(0) in _REGEX_AFTER_WORDS)
    return True


def _skip_blank(source: str, i: int) -> int:
    """Past the indentation and blank lines that follow a line break."""
    n = len(source)
    while i < n and source[i] in " \t\r\n\f\v":
        i += 1
    return i


def strip_js(source: str) -> str:
    out: list = []
    i, n = 0, len(source)
    # Each entry is the brace depth of a ${ } inside a template literal.
    template_exprs: list = []
    in_template = False
    i = _skip_blank(source, 0)
    while i < n:
        ch = source[i]
        if in_template:
            if ch == "\\":
                out.append(source[i:i + 2]); i += 2; continue
            if ch == "`":
                out.append(ch); i += 1; in_template = False; continue
            if ch == "$" and source.startswith("${", i):
                out.append("${"); i += 2; in_template = False
                template_exprs.append(0); continue
            out.append(ch); i += 1; continue
        if ch == "\n":
            # Code only: the line break stays (automatic semicolons depend on
            # it), its indentation and any blank lines after it go.
            while out and out[-1] in (" ", "\t", "\r"):
                out.pop()
            if out and out[-1] != "\n":
                out.append("\n")
            i = _skip_blank(source, i + 1)
            continue
        if ch in "'\"":
            j = i + 1
            while j < n and source[j] != ch:
                if source[j] == "\\":
                    j += 1
                elif source[j] == "\n":
                    break
                j += 1
            out.append(source[i:j + 1]); i = j + 1; continue
        if ch == "`":
            out.append(ch); i += 1; in_template = True; continue
        if ch == "{" and template_exprs:
            template_exprs[-1] += 1
        elif ch == "}" and template_exprs:
            if template_exprs[-1] == 0:
                template_exprs.pop()
                out.append(ch); i += 1; in_template = True; continue
            template_exprs[-1] -= 1
        if ch == "/" and i + 1 < n:
            nxt = source[i + 1]
            if nxt == "/":
                j = source.find("\n", i)
                i = n if j < 0 else j
                continue
            if nxt == "*":
                j = source.find("*/", i + 2)
                body = source[i:(n if j < 0 else j + 2)]
                i = n if j < 0 else j + 2
                if body.startswith("/*!") or "@license" in body:
                    out.append(body)
                elif "\n" in body:
                    source = source[:i] + "\n" + source[i:]
                    n += 1
                else:
                    out.append(" ")
                continue
            if _regex_allowed(out):
                j = i + 1
                in_class = False
                while j < n:
                    c = source[j]
                    if c == "\\":
                        j += 2; continue
                    if c == "\n":
                        break
                    if c == "[":
                        in_class = True
                    elif c == "]":
                        in_class = False
                    elif c == "/" and not in_class:
                        break
                    j += 1
                j += 1
                while j < n and source[j].isalpha():
                    j += 1
                out.append(source[i:j]); i = j; continue
        out.append(ch); i += 1
    return "".join(out).rstrip() + "\n"


def _tidy_lines(text: str) -> str:
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line) + "\n"


def strip_css(source: str) -> str:
    out: list = []
    i, n = 0, len(source)
    while i < n:
        ch = source[i]
        if ch in "'\"":
            j = i + 1
            while j < n and source[j] != ch:
                j += 2 if source[j] == "\\" else 1
            out.append(source[i:j + 1]); i = j + 1; continue
        if source.startswith("/*", i):
            j = source.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        out.append(ch); i += 1
    return _tidy_lines("".join(out))


_BLOCK = re.compile(r"(<(script|style|pre|textarea)\b[^>]*>)(.*?)(</\2\s*>)", re.I | re.S)


def strip_html(source: str) -> str:
    """Comments out, indentation out; scripts and styles stripped in place;
    pre and textarea untouched."""
    pieces, last = [], 0
    for match in _BLOCK.finditer(source):
        pieces.append(("markup", source[last:match.start()]))
        tag = match.group(2).lower()
        pieces.append(("open", match.group(1)))
        body = match.group(3)
        if tag == "script" and ("src=" not in match.group(1).lower()) and \
                "application/json" not in match.group(1).lower():
            pieces.append(("raw", strip_js(body).rstrip("\n")))
        elif tag == "style":
            pieces.append(("raw", strip_css(body).rstrip("\n")))
        else:
            pieces.append(("raw", body))
        pieces.append(("close", match.group(4)))
        last = match.end()
    pieces.append(("markup", source[last:]))
    out = []
    for kind, text in pieces:
        if kind == "markup":
            text = re.sub(r"<!--(?!\[if).*?-->", "", text, flags=re.S)
            text = "\n".join(line.strip() for line in text.split("\n"))
            text = re.sub(r"\n{2,}", "\n", text)
        out.append(text)
    return "".join(out).strip() + "\n"


def minify_asset(relative: str, data: bytes) -> bytes:
    """The bytes the sealed pack carries for one interface file."""
    name = relative.lower()
    if name.endswith(".min.js") or name.startswith("vendor/"):
        return data
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    if name.endswith((".js", ".mjs")):
        return strip_js(text).encode("utf-8")
    if name.endswith(".css"):
        return strip_css(text).encode("utf-8")
    if name.endswith(".html"):
        return strip_html(text).encode("utf-8")
    return data
