"""The pictures of the world website's articles (world/world_website.py).

A page of the author's lore embeds pictures in its text (``![[map.png]]``,
``![alt](map.png)``) and carries others beside it; a page of the world's own
vault embeds its city plan and arms. The site holds each once, drawn again at
a reader's size: a fresh encoding drops what the file says of itself (where a
photograph was taken, who drew it), and its name in the site is of its bytes,
so no file name tells a player anything.

On the players' site a picture is shown only where its page shows it to them.
Left out are the pictures of a page that is not shared, or that is about a
place they have not found; of a secret block, even where the page shows the
same one again in the open; of a paragraph the players do not get, and of
everything under a heading that names what is hidden; and any whose own name
or caption names it. A picture attached to a page and shown nowhere in its
text is theirs only where the page keeps no secrets: nothing says whether
that picture is one of them.
"""
from __future__ import annotations

import hashlib
import html
import io
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Set, Tuple
from urllib.parse import unquote

from PIL import Image, ImageOps

from .lore_import import ATTACHMENT_SIGNATURES, EMBED_RE

#: The longest side of a picture on the site, in pixels: a page's text is
#: 800 wide, and a screen of twice its density shows 1,600 at most.
LONGEST_PX = 1280
#: What the longest a picture may be to be opened at all.
MOST_PIXELS = 80_000_000
#: How tall a page shows a picture: a portrait fits a laptop's screen.
TALLEST_PX = 720
#: How tall a page shows the arms of its realm.
ARMS_PX = 180
FOLDER = "pictures"
#: The world's own vault, the only place a vault page's picture is taken from.
VAULT = "codex/_generated"
_EMBED = re.compile(r"!\[\[([^\]|#\n]+)(?:#[^\]|\n]*)?(?:\|([^\]\n]*))?\]\]"
                    r"|!\[([^\]\n]*)\]\(<?([^)>\n]+?)>?(?:\s+\"[^\"\n]*\")?\)")
_HEADING = re.compile(r"^\s*(#{1,6})\s+(.*)$")


def _plain(text: Any) -> str:
    return " " + " ".join(re.findall(r"\w+", str(text or "").replace("_", " ").casefold())) + " "


def _names_hidden(text: Any, hidden: Iterable[str]) -> bool:
    """Whether a name, a caption or a heading names something hidden, however
    it is cased or joined (``sunken-door.png``)."""
    said = _plain(text)
    return any(_plain(name) in said for name in hidden if _plain(name).strip())


def _file(target: Any) -> str:
    """The file an embed names, without its folders."""
    return unquote(str(target or "")).replace("\\", "/").rsplit("/", 1)[-1].strip()


def embedded(text: Any) -> List[str]:
    """The files a text embeds, in order."""
    return list(dict.fromkeys(_file(match[1] or match[2]) for match in EMBED_RE.finditer(str(text or ""))))


def _under_hidden_headings(text: str, hidden: Set[str]) -> Set[str]:
    level, found = 0, set()
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading:
            if level and len(heading[1]) <= level:
                level = 0
            if not level and _names_hidden(heading[2], hidden):
                level = len(heading[1])
        if level:
            found.update(embedded(line))
    return found


def of_entry(row: Mapping[str, Any], hidden: Optional[Set[str]] = None) -> Dict[str, Any]:
    """Which pictures of a lore page its site page may show: ``files``, name
    to the world's path, and ``beside``, those its text does not show.

    ``row`` is the author's own (world/lore_scope.py ``catalog``), never one
    already cut for the players. ``hidden`` is None on the author's site, else
    the names the players must not read."""
    from .lore_scope import split_secrets
    paths = [str(path) for path in row.get("pictures") or ()]
    if not paths:
        return {"files": {}, "beside": []}
    text = str(row.get("text") or "")
    folder = paths[0].rsplit("/", 1)[0]
    files = {_file(path): path for path in paths}
    for name in embedded(text):         # past the most a gallery lists
        if Path(name).suffix.lower() in ATTACHMENT_SIGNATURES:
            files.setdefault(name, f"{folder}/{name}")
    if hidden is None:
        shown = set(embedded(text))
        return {"files": files, "beside": [name for name in files if name not in shown]}
    if not row.get("players") or _names_hidden(row.get("title"), hidden) or any(
            _names_hidden(entry.get("name"), hidden) for entry in (row.get("scope") or {}).get("entries") or ()):
        return {"files": {}, "beside": []}
    from .player_vault import player_text
    public = split_secrets(text)[0]
    named = set(embedded(text))
    # Whatever the secrets embed: what the text without them no longer has as often.
    everywhere = [_file(match[1] or match[2]) for match in EMBED_RE.finditer(text)]
    in_open = [_file(match[1] or match[2]) for match in EMBED_RE.finditer(public)]
    secret = {name for name in named if everywhere.count(name) > in_open.count(name)}
    seen = set(embedded(player_text(text, hidden))) - secret - _under_hidden_headings(public, hidden)
    files = {name: path for name, path in files.items()
             if (name in seen or name not in named) and not _names_hidden(name, hidden)}
    beside = [] if split_secrets(text)[1] else [name for name in files if name not in named]
    return {"files": {name: path for name, path in files.items() if name in seen or name in beside},
            "beside": beside}


def of_vault_page(folder: str, text: Any) -> Dict[str, Any]:
    """The pictures a page of the world's own vault embeds (the author's site
    only): each by its path from the page's ``folder``."""
    root = Path(VAULT)
    files = {}
    for match in EMBED_RE.finditer(str(text or "")):
        target = unquote(match[1] or match[2] or "").strip()
        parts: List[str] = []
        for part in [*Path(folder).parts, *target.replace("\\", "/").split("/")]:
            if part == "..":
                parts = parts[:-1]
            elif part not in (".", ""):
                parts.append(part)
        path = Path(*parts) if parts else root
        if "://" not in target and path.is_relative_to(root):
            files[_file(target)] = path.as_posix()
    return {"files": files, "beside": []}


class Pictures:
    """The site's pictures, each made once, the first time a page shows it."""

    def __init__(self, world_dir: str, write: Callable[[str, bytes], Any]):
        self.root = Path(world_dir).resolve()
        self.write = write
        self.made: Dict[str, Optional[Tuple[str, int, int]]] = {}
        self.names: Set[str] = set()

    def place(self, path: str) -> Optional[Tuple[str, int, int]]:
        """``(name in the site, width, height)`` of the picture at ``path`` in
        the world, or None for one that is not there or not a picture."""
        if path not in self.made:
            try:
                self.made[path] = self._make(path)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                self.made[path] = None
        return self.made[path]

    def _make(self, path: str) -> Optional[Tuple[str, int, int]]:
        source = (self.root / path).resolve()
        if not source.is_relative_to(self.root) or not source.is_file():
            return None
        suffix = source.suffix.lower()
        if suffix == ".svg" and source.is_relative_to(self.root / VAULT):
            # The arms and flags the world draws itself; no one else's SVG.
            body = source.read_bytes()
            box = re.search(rb'viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)"', body)
            wide = float(box[1]) / float(box[2]) if box and float(box[2]) else 5 / 6
            return self._keep(body, "svg", round(ARMS_PX * wide), ARMS_PX)
        if suffix not in ATTACHMENT_SIGNATURES:
            return None
        with Image.open(source) as opened:
            if opened.width * opened.height > MOST_PIXELS:
                return None
            if opened.format == "JPEG":
                opened.draft("RGB", (LONGEST_PX, LONGEST_PX))
            image = ImageOps.exif_transpose(opened)
            clear = "A" in image.getbands() or "transparency" in image.info
            image = image.convert("RGBA" if clear else "RGB")
        image.thumbnail((LONGEST_PX, LONGEST_PX), Image.Resampling.LANCZOS)
        if clear and image.getchannel("A").getextrema()[0] == 255:
            image, clear = image.convert("RGB"), False
        image.info.clear()
        out = io.BytesIO()
        if clear:
            image.save(out, "PNG", optimize=True)
        else:
            image.save(out, "JPEG", quality=84, optimize=True, progressive=True)
        return self._keep(out.getvalue(), "png" if clear else "jpg", *image.size)

    def _keep(self, body: bytes, suffix: str, width: int, height: int) -> Tuple[str, int, int]:
        name = f"{FOLDER}/{hashlib.sha256(body).hexdigest()[:20]}.{suffix}"
        if name not in self.names:
            self.names.add(name)
            self.write(name, body)
        return name, width, height

    def page(self, entry: Mapping[str, Any], prefix: str) -> "PagePictures":
        return PagePictures(self, entry or {}, prefix)


class PagePictures:
    """One page's pictures, as its text asks for them."""

    def __init__(self, site: Pictures, entry: Mapping[str, Any], prefix: str):
        self.site, self.prefix = site, prefix
        self.files: Mapping[str, str] = entry.get("files") or {}
        self.beside: List[str] = list(entry.get("beside") or ())

    def _image(self, name: str, alt: str) -> str:
        path = self.files.get(name)
        found = self.site.place(path) if path else None
        if found is None:
            return ""
        file, width, height = found
        if height > TALLEST_PX:
            width, height = max(1, round(width * TALLEST_PX / height)), TALLEST_PX
        return (f'<img src="{self.prefix}{file}" width="{width}" height="{height}" '
                f'alt="{html.escape(alt)}" loading="lazy">')

    @staticmethod
    def _asked(match: "re.Match[str]") -> Tuple[str, str]:
        name = _file(match[1] or match[4])
        alt = (match[2] if match[1] else match[3]) or ""
        # Obsidian writes a width where a caption goes: ![[map.png|300]].
        return name, "" if re.fullmatch(r"\s*\d+(?:x\d+)?\s*", alt) else alt.strip()

    def inline(self, text: str, keep: Callable[[str], str]) -> str:
        """``text`` with each picture it embeds handed to ``keep`` as HTML."""
        def one(match):
            made = self._image(*self._asked(match))
            return keep(made) if made else ""
        return _EMBED.sub(one, text)

    def alone(self, line: str) -> Optional[str]:
        """A line of nothing but pictures, each a figure of its own, or None."""
        found = list(_EMBED.finditer(line))
        if not found or _EMBED.sub("", line).strip():
            return None
        return "\n".join(filter(None, (self.figure(*self._asked(match)) for match in found)))

    def figure(self, name: str, alt: str = "") -> str:
        image = self._image(name, alt)
        if not image:
            return ""
        return f"<figure>{image}" + (f"<figcaption>{html.escape(alt)}</figcaption>" if alt else "") + "</figure>"

    def gallery(self) -> str:
        made = "".join(filter(None, (self.figure(name) for name in self.beside)))
        return f'<section class="gallery">{made}</section>' if made else ""


def without(text: Any) -> str:
    """``text`` with its pictures left out."""
    return _EMBED.sub("", str(text or ""))
