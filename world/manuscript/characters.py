"""Characters: author-made people pages in the Compendium vault.

``codex/characters/<Name>.md`` opens with a small front-matter block (name,
aliases, pronouns, home, realm, culture, faith, tongue, born, birthplace, role)
and then
ordinary Markdown; house, parents, typed family_links, spouses and died make the
character's family tree. The gazetteer indexes these pages as the ``characters``
kind, so a character is a mention the editor recognises, a dossier the
World panel opens, and a name the Insights table counts.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Mapping, Optional

from ..manifest import read_json
from .base import MAX_TITLE_CHARS, ManuscriptError
from .storage import _atomic_write_text, _inside, _read_text, _version, clean_title
from ..map_documents import synchronized

CHARACTERS_DIR = os.path.join("codex", "characters")
#: house, parents, spouses and died make family trees (world/family.py).
#: faith is one of the world's faiths by name, or the author's own words.
#: birthplace is a place by name, like home; the natal sky is drawn there.
FIELDS = ("aliases", "pronouns", "home", "realm", "culture", "faith", "tongue", "born", "birthplace",
          "role", "house", "parents", "spouses", "died")
MAX_FIELD_CHARS = 200
MAX_SUMMARY_CHARS = 4_000
_FRONT_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*\n?", re.S)


def characters_root(world_dir: str) -> str:
    return os.path.join(os.path.realpath(world_dir), CHARACTERS_DIR)


def parse_front_matter(text: str) -> Dict[str, str]:
    """``key: value`` lines between the opening ``---`` fences."""
    match = _FRONT_RE.match(str(text or ""))
    if not match:
        return {}
    fields: Dict[str, str] = {}
    for line in match.group(1).split("\n"):
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        if re.fullmatch(r"[a-z_]+", key):
            fields[key] = value.strip().strip('"')
    return fields


def _clean_field(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:MAX_FIELD_CHARS]


def character_page(name: str, fields: Mapping[str, Any], summary: str = "") -> str:
    lines = ["---", f"name: {name}"]
    for key in FIELDS:
        if fields.get("family_links") and key in {"parents", "spouses"}:
            value = re.sub(r"\s+", " ", str(fields.get(key) or "")).strip()
        else:
            value = _clean_field(fields.get(key))
        if value:
            lines.append(f"{key}: {value}")
    if fields.get("family_links"):
        from ..family import decode_links, encode_links
        lines.append("family_links: " + encode_links(decode_links(fields["family_links"], strict=True)))
    lines.extend(["---", "", f"# {name}", ""])
    body = str(summary or "").strip()
    lines.append(body if body else "*Who they are, what they want, what they fear.*")
    lines.extend(["", "## Appears in", "", "## Notes", ""])
    return "\n".join(lines) + "\n"


def list_characters(world_dir: str, *, snapshot: bool = False) -> List[Dict[str, Any]]:
    """Every character page, with its front matter."""
    root = characters_root(world_dir)
    rows: List[Dict[str, Any]] = []
    if not os.path.isdir(root):
        return rows
    for name in sorted(os.listdir(root)):
        if not name.lower().endswith(".md") or name.startswith("."):
            continue
        path = os.path.join(root, name)
        try:
            text = _read_text(path)
        except OSError:
            continue
        fields = parse_front_matter(text.replace("\r\n", "\n"))
        stem = name[:-3]
        aliases = [alias.strip() for alias in str(fields.get("aliases") or "").split(",") if alias.strip()]
        rows.append({
            "id": stem, "name": fields.get("name") or stem, "aliases": aliases,
            "fields": {key: fields.get(key, "") for key in (*FIELDS, "family_links")},
            **({"text": text, "version": _version(text)} if snapshot else {}),
            "path": f"{CHARACTERS_DIR.replace(os.sep, '/')}/{name}",
            "updated_at": int(os.stat(path).st_mtime),
        })
    return rows


@synchronized
def create_character(world_dir: str, name: Any, fields: Optional[Mapping[str, Any]] = None,
                     summary: Any = "") -> Dict[str, Any]:
    """Write a new character page; an existing page is never overwritten."""
    title = clean_title(name, what="Character name")
    if len(title) > MAX_TITLE_CHARS:
        raise ManuscriptError("Character name is too long")
    if fields is not None and not isinstance(fields, Mapping):
        raise ManuscriptError("Character fields must be an object")
    text = str(summary or "")
    if len(text) > MAX_SUMMARY_CHARS:
        raise ManuscriptError("Character summary is too long")
    root = characters_root(world_dir)
    path = os.path.realpath(os.path.join(root, title + ".md"))
    if not _inside(root, path):
        raise ManuscriptError("Character name is not allowed")
    if os.path.exists(path):
        raise ManuscriptError(f"A character page named {title!r} already exists")
    os.makedirs(root, exist_ok=True)
    values = dict(fields or {})
    if not str(values.get("faith") or "").strip() and values.get("home"):
        from ..settlement_faith import home_faith
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        values["faith"] = home_faith(lore, values["home"])
    _atomic_write_text(path, character_page(title, values, text))
    row = next((item for item in list_characters(world_dir) if item["id"] == title), None)
    return row or {"id": title, "name": title, "aliases": [], "fields": {}, "path": f"codex/characters/{title}.md",
                   "updated_at": int(time.time())}
