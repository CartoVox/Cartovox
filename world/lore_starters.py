"""Lore sets and Add several: an author's first pages, seeded from the world.

A Compendium with only generated pages offers a set of pages to start from:

* **Writer's bible** -- three main characters, each a character page
  (codex/characters) at home in a real town of a real realm and named in its
  people's tongue; an era page for each era of the world's own history; a
  themes page that asks the questions the world raises; and a contents page
  that links them all.
* **GM's world book** -- a faction for each of the first realms, at its
  capital, with its rivals and allies from the world's diplomacy; a page of
  rumours from the world's places of power, story hooks and quarrels; a page
  of secrets the game master decides; and a contents page.

**Add several** makes one page for each name in a list, of one kind: a
character page for people, a record of that kind for anything else.

Every page links the world's real names with ``[[ ]]``. Nothing existing is
ever overwritten: a page whose title the vault already has is shown as
already there and is not made again. The author sees every page first and
unticks what they do not want. Lore pages go into one ordinary reviewed lore
batch (world/lore_import.py), so they are the author's lore like any import:
in Your lore, the vault, the gazetteer, Import history and its trash.

The preview's ``token`` names what it showed; a world or vault that changed
before the pages are made is refused (``lore_import.Conflict``, a 409) rather
than written from a plan the author did not see.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from typing import Any, Dict, List, Mapping, Optional

from .manifest import read_json
from .ui_text import Text

SETS = ("writers_bible", "gm_world_book")
SET_TITLES = {"writers_bible": "Writer's bible", "gm_world_book": "GM's world book"}
#: The kinds Add several makes, as the lore import's record types; a
#: character is a character page instead.
SEVERAL_KINDS = ("character", "place", "faction", "creature", "item", "event", "faith", "note")
MAX_SEVERAL = 50
MAX_FACTIONS = 6
MAX_ERAS = 12
MAX_PROMPTS = 5
MAX_RUMOURS = 10


def _link(name: Any) -> str:
    """A wiki link to a name the world has, or the name as written."""
    name = " ".join(str(name or "").split())
    return f"[[{name}]]" if name and not any(char in name for char in "[]|#") else name


def _plain(text: Any) -> str:
    from .roll_table_templates import _plain as plain
    return " ".join(plain(text).split())


class _World:
    def __init__(self, world_dir: str):
        self.dir = world_dir
        self.lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        self.name = str(self.lore.get("world_name") or os.path.basename(os.path.normpath(world_dir)))
        self.realms = [row for row in self.lore.get("realms") or [] if isinstance(row, Mapping) and row.get("name")]
        self.settlements = self.lore.get("realm_settlements") or {}

    def realm_key(self, realm: Mapping[str, Any]) -> str:
        ident = str(realm.get("id") or "")
        return f"C{ident.split('_', 1)[1]}" if ident.startswith("realm_") else ident

    def towns(self, realm: Mapping[str, Any]) -> List[str]:
        return [str(row.get("name")) for row in self.settlements.get(str(realm.get("id"))) or []
                if isinstance(row, Mapping) and row.get("name")]

    def names(self, realm: Mapping[str, Any], count: int, salt: str, gender: str = "") -> List[str]:
        """Person names in the realm's people's tongue (world/name_forge.py)."""
        from .manuscript.characters import list_characters
        from .name_forge import forge, taken_names
        try:
            # The world's place names are kept clear of, its characters not:
            # a character the set made keeps its name in the next preview,
            # which then shows it as already there.
            taken = taken_names(self.dir) - {str(row["name"]).casefold() for row in list_characters(self.dir)}
            rows = forge(self.dir, realm=str(realm.get("id") or ""), kind="person", count=count,
                         salt=salt, lore=self.lore, taken=taken, gender=gender)["names"]
        except (LookupError, OSError, ValueError, KeyError):
            return []
        return [str(row["name"]) for row in rows if row.get("name")]

    def form(self, salt: str) -> str:
        """The form a starter character's name is given in: none until the
        author gives the world's people one (world/given_forms.py)."""
        from .given_forms import cast_forms, cast_on
        return cast_forms(salt, 1)[0] if cast_on(self.dir) else ""


def _existing(world_dir: str) -> set:
    """Every title the vault already has, characters included, casefolded."""
    from . import lore_import
    from .manuscript.characters import list_characters
    names, _truncated = lore_import.existing_names(world_dir)
    taken = set(names)
    for row in list_characters(world_dir):
        taken.add(str(row["id"]).casefold())
        taken.add(str(row["name"]).casefold())
    return taken


def _item(key: str, title: str, kind: str, markdown: str = "", *, fields: Optional[Mapping[str, str]] = None,
          summary: str = "", scope: Optional[Mapping[str, Any]] = None, about: str = "") -> Dict[str, Any]:
    """One page a set would make. ``kind`` "character" is a character page;
    any other is a page in the lore batch, of that record type."""
    row = {"key": key, "title": " ".join(title.split())[:120], "kind": kind, "about": about[:200]}
    if kind == "character":
        row.update(fields=dict(fields or {}), summary=summary)
    else:
        row.update(markdown=markdown, scope=scope)
    return row


def _writers_bible(world: _World) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    roles = (("protagonist", "Protagonist", "Who they are when the book opens, what they want, and what stands "
                                            "in the way."),
             ("rival", "Rival", "Who wants the same thing for a different reason."),
             ("mentor", "Mentor", "Who knows more than they tell, and why they help."))
    # The protagonist and mentor from the first realm, the rival from the next.
    homes = [world.realms[0], world.realms[1] if len(world.realms) > 1 else world.realms[0], world.realms[0]] \
        if world.realms else []
    for index, ((key, role, prompt), realm) in enumerate(zip(roles, homes)):
        towns = world.towns(realm)
        home = towns[min(len(towns) - 1, 1 if key == "mentor" else 0)] if towns else str(realm.get("capital") or "")
        form = world.form(f"writers-bible-{index}")
        names = world.names(realm, 3, f"writers-bible-{index}", gender=form)
        name = names[index % len(names)] if names else f"{role} of {home}"
        culture = str(realm.get("culture_name") or "")
        fields = {"home": home, "realm": str(realm["name"]), "culture": culture, "role": role}
        if form and names:
            from .given_forms import PRONOUNS
            fields["pronouns"] = PRONOUNS[form]
        summary = "\n".join([
            f"*{role} (a placeholder: rename them, or keep the name).* {prompt}", "",
            f"Born in {_link(home)}, in {_link(realm['name'])}" + (f", one of {_link(culture)}." if culture else "."),
        ])
        items.append(_item(f"character:{key}", name, "character", fields=fields,
                           summary=summary, about=f"{role} · {home}"))
    for index, era in enumerate((world.lore.get("timeline") or [])[:MAX_ERAS]):
        if not isinstance(era, Mapping) or not era.get("era"):
            continue
        lines = [f"# {era['era']}", ""]
        if era.get("summary"):
            lines += [str(era["summary"]), ""]
        events = [row for row in era.get("events") or [] if isinstance(row, Mapping) and row.get("event")]
        if events:
            lines += ["## What the world records", ""]
            lines += [f"- {row.get('year') or 'Undated'}: {row['event']}" for row in events[:12]]
            lines.append("")
        lines += ["## In the story", "", "*What happened in this era that your characters still live with?*", ""]
        items.append(_item(f"era:{index}", str(era["era"]), "era", "\n".join(lines), scope={"world": True},
                           about=f"{len(events)} events" if events else ""))
    prompts = [row for row in world.lore.get("author_questions") or [] if isinstance(row, Mapping) and row.get("question")]
    lines = [f"# Themes of {world.name}", "", "*What the books are about, under what happens in them.*", "",
             "## Questions the world raises", ""]
    for row in prompts[:MAX_PROMPTS]:
        where = f" ({_link(row['realm_name'])})" if row.get("realm_name") else ""
        lines.append(f"- {row['question']}{where}")
    lines += ["", "## The book's own questions", "", "- ", ""]
    items.append(_item("themes", f"Themes of {world.name}", "note", "\n".join(lines), scope={"world": True}))
    return items


def _gm_world_book(world: _World) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    by_id = {str(row.get("id")): row for row in world.realms}
    pairs = [row for row in (world.lore.get("diplomacy") or {}).get("pairs") or [] if isinstance(row, Mapping)]
    labels = {row.get("id"): row.get("label") for row in (world.lore.get("diplomacy") or {}).get("stances") or []
              if isinstance(row, Mapping)}
    for realm in world.realms[:MAX_FACTIONS]:
        capital = str(realm.get("capital") or "")
        title = f"The court at {capital}" if capital else f"The court of {realm['name']}"
        lines = [f"# {title}", "",
                 f"Those who rule {_link(realm['name'])}"
                 + (f" from {_link(capital)}" if capital else "")
                 + (f", a {str(realm['government_type']).lower()}" if realm.get("government_type") else "") + ".", ""]
        if realm.get("government_desc"):
            lines += [str(realm["government_desc"]), ""]
        ties = []
        for pair in pairs:
            if pair.get("stance") in (None, "neutral", "no contact"):
                continue
            other = pair.get("b") if pair.get("a") == realm.get("id") else pair.get("a") if pair.get("b") == realm.get("id") else None
            if other in by_id:
                ties.append(f"- {labels.get(pair['stance'], pair['stance'])}: {_link(by_id[other]['name'])}")
        if ties:
            lines += ["## Friends and enemies", "", *ties[:8], ""]
        lines += ["## What they want", "", "- ", "", "## Who leads them", "", "- ", ""]
        key = world.realm_key(realm)
        items.append(_item(f"faction:{realm.get('id')}", title, "faction", "\n".join(lines),
                           scope={"entries": [{"id": f"realms:{key}", "name": str(realm["name"])}]} if key else None,
                           about=str(realm["name"])))
    rumours = []
    for row in world.lore.get("places_of_power") or []:
        if isinstance(row, Mapping) and row.get("name"):
            rumours.append(f"- Folk speak of {_link(row['name'])}: "
                           f"{_plain(row.get('supernatural_phenomenon') or row.get('origin_legend') or row.get('kind'))}.")
    for hook in world.lore.get("story_hooks") or []:
        if isinstance(hook, Mapping) and hook.get("title"):
            rumours.append(f"- {hook['title']}: {str(hook.get('synopsis') or '').strip()}")
    for pair in pairs:
        if pair.get("stance") in ("war", "rivalry", "suspicious") and pair.get("a") in by_id and pair.get("b") in by_id:
            rumours.append(f"- Talk in {_link(by_id[pair['a']]['name'])} is of {_link(by_id[pair['b']]['name'])}: "
                           f"the two are {str(labels.get(pair['stance'], pair['stance'])).lower()}.")
    lines = ["# Rumours", "", "*What the party may hear in a tavern. Some are true.*", "", *rumours[:MAX_RUMOURS], "- ", ""]
    items.append(_item("rumours", "Rumours", "note", "\n".join(lines), scope={"world": True},
                       about=f"{min(len(rumours), MAX_RUMOURS)} rumours"))
    secrets = []
    for row in world.lore.get("interpretation_alternatives") or []:
        if not isinstance(row, Mapping) or not row.get("subject"):
            continue
        for alt in (row.get("alternatives") or [])[:1]:
            if isinstance(alt, Mapping) and alt.get("type"):
                secrets.append(f"- {_link(row['subject'])} looks like a {str(row.get('current_suggestion') or 'realm').lower()}, "
                               f"but is it really a {str(alt['type']).lower()}? {_plain(alt.get('description'))}")
    for row in (world.lore.get("author_questions") or [])[:MAX_PROMPTS]:
        if isinstance(row, Mapping) and row.get("question"):
            secrets.append(f"- {row['question']}")
    lines = ["# Secrets", "", "*For the game master only: what is really going on. Decide each, then keep it "
             "from the players until they earn it.*", "", *secrets[:MAX_RUMOURS], "- ", ""]
    items.append(_item("secrets", "Secrets", "note", "\n".join(lines), scope={"world": True},
                       about=f"{min(len(secrets), MAX_RUMOURS)} secrets"))
    return items


def _contents(title: str, world: _World, items: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """The page that links the rest of a set."""
    lines = [f"# {title}", "", f"Where this {title.lower()} for {_link(world.name)} begins. Every page here is "
             "yours to change, rename or delete.", ""]
    groups = (("character", "Characters"), ("era", "History"), ("faction", "Factions"), ("note", "Notes"))
    for kind, heading in groups:
        rows = [row for row in items if row["kind"] == kind]
        if rows:
            lines += [f"## {heading}", "", *[f"- {_link(row['title'])}" for row in rows], ""]
    return _item("contents", title, "note", "\n".join(lines), scope={"world": True})


def _token(kind: str, items: List[Mapping[str, Any]]) -> str:
    return hashlib.sha256(json.dumps([kind, items], sort_keys=True).encode("utf-8")).hexdigest()[:32]


def _with_state(world_dir: str, kind: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    taken = _existing(world_dir)
    for row in items:
        row["exists"] = row["title"].casefold() in taken
    return {"set": kind, "items": items, "token": _token(kind, items)}


def plan_set(world_dir: str, set_id: Any) -> Dict[str, Any]:
    """The pages one lore set would make, each marked if the vault has it."""
    if set_id not in SETS:
        raise ValueError(Text("Choose the writer's bible or the GM's world book"))
    world = _World(world_dir)
    if not world.realms:
        raise ValueError(Text("This world has no realms yet to start a lore set from"))
    items = _writers_bible(world) if set_id == "writers_bible" else _gm_world_book(world)
    # The contents page is listed first and made from what is chosen.
    items.insert(0, _contents(SET_TITLES[set_id], world, items))
    return _with_state(world_dir, str(set_id), items)


def _several_names(text: Any) -> List[str]:
    if not isinstance(text, str):
        raise ValueError(Text("Write the names, one on each line"))
    names = list(dict.fromkeys(" ".join(line.split()).strip(" -*•")[:120]
                               for line in text.splitlines() if line.strip(" -*•\t")))
    if not names:
        raise ValueError(Text("Write the names, one on each line"))
    if len(names) > MAX_SEVERAL:
        raise ValueError(Text("Add at most {count} at a time", count=MAX_SEVERAL))
    return names


def plan_several(world_dir: str, text: Any, kind: Any) -> Dict[str, Any]:
    """One page for each name in a list, all of one kind."""
    if kind not in SEVERAL_KINDS:
        raise ValueError(Text("Choose what kind of page to make"))
    items = []
    for index, name in enumerate(_several_names(text)):
        if kind == "character":
            items.append(_item(f"name:{index}", name, "character"))
        else:
            items.append(_item(f"name:{index}", name, str(kind), f"# {name}\n\n*What it is, and why it matters.*\n"))
    return _with_state(world_dir, f"several:{kind}", items)


def _files(items: List[Mapping[str, Any]]) -> tuple:
    """The lore batch's files and record types, one Markdown page per item."""
    files, conversion = [], {}
    for index, row in enumerate(items, 1):
        files.append({"name": f"{row['title']}.md".replace("/", "-").replace("\\", "-"),
                      "data": base64.b64encode(row["markdown"].encode("utf-8")).decode("ascii")})
        if row["kind"] != "note" or row.get("scope"):
            conversion[str(index)] = {"type": row["kind"], "coordinates": False,
                                      **({"scope": row["scope"]} if row.get("scope") else {})}
    return files, conversion


def make(world_dir: str, planned: Mapping[str, Any], token: Any, selected: Any) -> Dict[str, Any]:
    """Make the chosen pages of a plan the author was shown."""
    from . import lore_import
    from .manuscript.characters import create_character
    from .manuscript.base import ManuscriptError
    if not token or str(token) != planned["token"]:
        raise lore_import.Conflict(Text("The world or its lore changed since these pages were shown. "
                                        "Look at them again before you make them."))
    if not isinstance(selected, list) or not all(isinstance(key, str) for key in selected):
        raise ValueError(Text("Choose the pages to make"))
    chosen = [row for row in planned["items"] if row["key"] in set(selected) and not row["exists"]]
    if not chosen:
        raise ValueError(Text("Choose at least one page that is not already there"))
    contents = next((row for row in chosen if row["key"] == "contents"), None)
    if contents is not None:
        # The contents page links what is made, not what was left unticked.
        world = _World(world_dir)
        rest = [row for row in chosen if row is not contents]
        contents = _contents(contents["title"], world, rest)
        chosen = [contents, *rest]
    pages = [row for row in chosen if row["kind"] != "character"]
    batch = None
    if any((row.get("scope") or {}).get("entries") for row in pages):
        # A faction is filed under its realm only where the gazetteer has the
        # realm; elsewhere it is left unfiled rather than refused.
        from .lore_scope import _entries_by_id
        known = _entries_by_id(world_dir)
        for row in pages:
            entries = [entry for entry in (row.get("scope") or {}).get("entries") or [] if entry["id"] in known]
            if (row.get("scope") or {}).get("entries"):
                row["scope"] = {"entries": entries} if entries else None
    if pages:
        files, conversion = _files(pages)
        report, _decoded = lore_import.prepare(world_dir, files, conversion)
        ids = [page["id"] for page in report["pages"] if not page["error"]]
        batch = lore_import.commit(world_dir, files, report["token"], ids, report["conversion"])
    made, kept = [], []
    for row in chosen:
        if row["kind"] != "character":
            continue
        try:
            made.append(create_character(world_dir, row["title"], row.get("fields") or {}, row.get("summary") or ""))
        except ManuscriptError:
            # Made in another window since the preview: theirs stays.
            kept.append(row["title"])
    return {"made": len(pages) + len(made), "batch": batch["id"] if batch else None,
            "characters": [row["id"] for row in made], "kept": kept}


def make_set(world_dir: str, set_id: Any, token: Any, selected: Any) -> Dict[str, Any]:
    return make(world_dir, plan_set(world_dir, set_id), token, selected)


def make_several(world_dir: str, text: Any, kind: Any, token: Any, selected: Any) -> Dict[str, Any]:
    return make(world_dir, plan_several(world_dir, text, kind), token, selected)
