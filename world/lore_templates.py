"""Reusable writing prompts, kept as author-owned Markdown in the vault.

Only our named template files are read; unrelated pages in Templates stay
untouched. The ordinary vault export/return and world backup carry these files.
Templates never contain a saved entry's map scope or identity.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid

from .lore_import import Conflict, clean_page_text, safe_folder
from .map_documents import synchronized
from .windows_safe import replace_file

FOLDER = "codex/Templates"
MAX_TEMPLATES = 32
MAX_TEXT_BYTES = 64 * 1024
ID = re.compile(r"cartovox-template-[0-9a-f]{32}\Z")
BUILTINS = (
    ("character", "Character", ("Role and desire", "Appearance and voice", "Relationships", "Conflict and change")),
    ("place", "Place", ("First impression", "People and daily life", "History", "Story hooks")),
    ("faction", "Faction", ("Purpose and beliefs", "Members and leadership", "Resources and influence", "Allies and rivals")),
    ("event", "Event", ("When and where", "Causes", "What happened", "Consequences")),
    ("magic", "Magic or law", ("What it does", "Rules and limits", "Cost", "Who knows and uses it")),
    ("faith", "Faith", ("What is worshipped", "Teachings and taboos", "Rites and holy days",
                        "Clergy and holy places", "Schisms and heresies")),
    ("creature", "Creature or species", ("Appearance and size", "Where it lives", "Diet and habits",
                                         "Lifespan and young", "What people believe about it")),
    ("item", "Item", ("Description", "Origin and maker", "Powers or uses", "Owners through time")),
    ("era", "Era of history", ("When it began and ended", "Who held power", "Defining events",
                               "How it ended", "What it left behind")),
    ("phenomenon", "Phenomenon", ("What is seen", "Where and when it happens", "Causes, known and believed",
                                  "Effects on people and land")),
)

#: The infobox each kind of page offers when it is written in CartoVox, as
#: Kanka's attribute templates and World Anvil's article sidebars do. A
#: field left empty is not shown; the author may add others of their own.
#: Imported records keep the fields they came with.
KIND_FIELDS = {
    "character": ("Born", "Died", "People", "Faith", "Home", "Allegiance", "Role"),
    "place": ("Kind of place", "Region", "Population", "Ruled by", "Founded"),
    "faction": ("Kind of faction", "Leader", "Seat", "Founded", "Members", "Aims"),
    "event": ("Date", "Place", "Sides", "Outcome"),
    "magic": ("Source", "Cost", "Who uses it", "Limits"),
    "faith": ("Worshipped", "Holy place", "Clergy", "Holy days"),
    "creature": ("Habitat", "Size", "Diet", "Lifespan", "Danger"),
    "item": ("Kind of item", "Maker", "Made", "Owner", "Powers"),
    "era": ("Began", "Ended", "Ruling power", "Defining event"),
    "phenomenon": ("Where", "When", "Cause", "Effects"),
}


def kind_fields(category):
    """The infobox fields a kind of page is written with, in order."""
    return list(KIND_FIELDS.get(str(category or ""), ()))


#: How many infobox fields an author's own template may name, and how long each name is.
MAX_TEMPLATE_FIELDS = 24
MAX_FIELD_NAME = 60


def clean_template_fields(value):
    """The infobox fields an author's template is written with: names in
    their order, each once, as ``kind_fields`` gives a built-in kind's."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError("A template's fields are a list of names")
    out, seen = [], set()
    for raw in value:
        name = re.sub(r"\s+", " ", str(raw or "")).strip()
        if not name or name.casefold() in seen or name.casefold() in ("tags", "tag"):
            continue
        if len(name) > MAX_FIELD_NAME or any(ord(char) < 32 for char in name):
            raise ValueError(f"A field name is at most {MAX_FIELD_NAME} characters")
        seen.add(name.casefold())
        out.append(name)
    if len(out) > MAX_TEMPLATE_FIELDS:
        raise ValueError(f"A template names at most {MAX_TEMPLATE_FIELDS} fields")
    return out


def _values(name, category, text):
    from .lore_scope import CATEGORY_LABELS
    if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 120
            or any(ord(char) < 32 for char in name)):
        raise ValueError("Give the template a name of 1–120 characters")
    if not isinstance(category, str) or category not in CATEGORY_LABELS:
        raise ValueError("Choose a supported template category")
    text = clean_page_text(text)
    if not text.strip() or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError("Template text must contain 1–64 KiB of writing prompts")
    return name.strip(), category, text


@synchronized
def library(root):
    folder = safe_folder(root, FOLDER)
    rows, hashes = [], []
    for path in sorted(folder.glob("cartovox-template-*.md")):
        if not ID.fullmatch(path.stem):
            continue
        safe_folder(root, f"{FOLDER}/{path.name}")
        if len(rows) >= MAX_TEMPLATES or path.stat().st_size > MAX_TEXT_BYTES + 1024:
            raise ValueError("The saved template library exceeds its supported size")
        raw = path.read_text(encoding="utf-8")
        try:
            header, text = raw.split("\n---\n\n", 1)
            metadata = dict(line.split(": ", 1) for line in header.removeprefix("---\n").splitlines())
            if metadata.get("cartovox_template") != "1":
                raise ValueError("Unsupported template format")
            name, category, text = _values(json.loads(metadata["title"]), metadata["category"], text)
            # The infobox it is written with; a template saved before it could
            # name one has its kind's.
            fields = (clean_template_fields(json.loads(metadata["fields"])) if "fields" in metadata
                      else kind_fields(category))
        except (ValueError, KeyError) as error:
            raise ValueError(f"Template {path.name} is damaged; keep the file and repair it in the vault") from error
        rows.append(dict(id=path.stem, name=name, category=category, text=text, fields=fields, custom=True))
        hashes.append((path.name, hashlib.sha256(raw.encode()).hexdigest()))
    revision = hashlib.sha256(json.dumps(hashes).encode()).hexdigest()
    defaults = [dict(id=f"builtin-{category}", name=name, category=category,
                     text="\n\n".join(f"## {heading}\n\n" for heading in headings).rstrip() + "\n",
                     fields=kind_fields(category), custom=False) for category, name, headings in BUILTINS]
    return dict(templates=defaults + rows, revision=revision)


@synchronized
def change(root, revision, *, operation="save", identifier=None, name=None, category=None, text=None,
           fields=None):
    current = library(root)
    if revision != current["revision"]:
        raise Conflict("Templates changed elsewhere; reopen Templates before saving")
    folder = safe_folder(root, FOLDER)
    if operation == "delete":
        if not isinstance(identifier, str) or not ID.fullmatch(identifier):
            raise ValueError("Only your own templates can be removed")
        path = safe_folder(root, f"{FOLDER}/{identifier}.md")
        if not path.is_file():
            raise ValueError("That template is no longer saved")
        path.unlink()
    elif operation == "save":
        name, category, text = _values(name, category, text)
        fields = clean_template_fields(fields) if fields is not None else kind_fields(category)
        if len(current["templates"]) - len(BUILTINS) >= MAX_TEMPLATES:
            raise ValueError("Remove a saved template before adding another (32 maximum)")
        identifier = f"cartovox-template-{uuid.uuid4().hex}"
        folder.mkdir(parents=True, exist_ok=True)
        path = safe_folder(root, f"{FOLDER}/{identifier}.md")
        raw = (f"---\ncartovox_template: 1\ntitle: {json.dumps(name, ensure_ascii=False)}\ncategory: {category}\n"
               f"fields: {json.dumps(fields, ensure_ascii=False)}\n---\n\n{text}")
        descriptor, temporary = tempfile.mkstemp(prefix=".template-", dir=folder)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            replace_file(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    else:
        raise ValueError("Unknown template operation")
    return dict(library(root), saved=identifier)
