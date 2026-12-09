"""Author readings on a gazetteer page. Simulation measurements remain reproducible.

Fields with a canon owner (e.g. a ruler or a market) use its existing override
path. Readings specific to this page are sparse, keyed by section and field.
Only the interactive entry response needs the form descriptions.
"""
from __future__ import annotations

import json
from collections import Counter

from .ui_text import Text

KINDS = {"cities", "realms", "tongues"}
COMMON = {"name": "The name", "people": "People and power", "foodways": "Cuisine and material culture",
          "story": "Story material"}
SECTIONS = {
    "cities": {**COMMON, "market": "Market", "armies": "Garrison", "livelihood": "Livelihood"},
    "realms": {**COMMON, "realm": "The realm", "armies": "Armies and fleets", "trade": "Trade",
               "story-capital": "At the capital"},
    "tongues": {"tongue": "The tongue", "names": "Names in this tongue", "changes": "Sound changes",
                "phrasebook": "Phrasebook"},
}
REALM_FIELDS = (
    ("history", "History"), ("government_desc", "How it governs"), ("motto", "Motto"),
    ("strategic_strength", "Strength"), ("strategic_vulnerability", "Weakness"),
    ("ruler.name", "Ruler"), ("ruler.title", "Ruler’s title"),
    ("ruler.personality", "Ruler’s character"), ("ruler.secret_motive", "Ruler’s secret"),
)


def prepare(world, page, editing):
    kind = page["kind"]
    if kind not in KINDS:
        return
    entry = page["id"]
    fid = entry.split(":", 1)[1]
    own = world.dossier_pages.get(entry, {})
    if not editing and not own:
        return
    fields = []
    base = ["dossier_pages", entry, "fields"]
    words = own.get("fields", {})
    groups = {row["id"]: row["title"] for row in page["sections"]}
    groups.update({key: groups.get(key, Text(label)) for key, label in SECTIONS[kind].items()})

    def field(group, label, value, path, **options):
        if editing:
            fields.append(dict(group=group, heading=groups.get(group, Text(group)), label=label,
                               value=value, path=path, **options))

    def reading(group, parts, label, row, key, badge=False):
        code = json.dumps([group, *parts], ensure_ascii=False, separators=(",", ":"))
        value = words.get(code)
        if isinstance(value, str):
            row[key] = value
            if badge:
                row["status"] = "authored"
        field(group, label, row[key], [*base, code], reset=code in words)

    edit = page.get("edit") or {}
    entity = edit.get("id", fid)
    groups["identity"] = Text("Name")
    field("identity", Text("Name"), page["name"], ["renames", kind, entity], required=True)
    reading("identity", ["subtitle"], Text("Description"), page, "subtitle")
    if kind == "cities":
        from .lore_override import SETTLEMENT_PROSE_LABELS
        record = next((item for item in world.lore.get("settlements", []) if item.get("id") == fid), {})
        groups["written"] = Text("What you have written")
        for key, label in SETTLEMENT_PROSE_LABELS:
            field("written", Text(label), record.get(key, ""), ["settlements", fid, key])
    realm = world.lore_realm_by_fid.get(fid, {}) if kind == "realms" else {}
    if realm:
        for key, label in REALM_FIELDS:
            path = key.split(".")
            record = realm.get("ruler") or {} if len(path) == 2 else realm
            field("realm", Text(label), record.get(path[-1]) or "", ["realms", entity, *path])
    if kind == "cities":
        from .markets import market_of
        market = market_of(world.lore, fid)
        if market and market.get("settlement") == fid:
            for key, label in (("famous_for", "Famous for"), ("notes", "Notes")):
                field("market", Text(label), market.get(key) or "", ["markets", "edits", market["id"], key])

    sections = {row["id"]: row for row in page["sections"]}
    for section in page["sections"]:
        group = section["id"]
        if group == "written" and kind == "cities":
            continue  # the same authored fields, including blanks, above
        seen = Counter()
        for fact in section.get("facts", []):
            label = fact["label"]
            tag = getattr(label, "key", str(label))
            n = seen[tag]
            seen[tag] += 1
            if realm and group == "realm" and label in dict(REALM_FIELDS).values():
                continue
            if kind == "cities" and group == "market" and label == "Famous for":
                continue
            for key in ("value", "note"):
                if key in fact:
                    reading(group, ["fact", tag, n, key], label if key == "value" else
                            Text("{field} — notes", field=label), fact, key, badge=True)
        for key in ("paragraphs", "items"):
            for n, item in enumerate(section.get(key, [])):
                if isinstance(item, str):
                    reading(group, [key, n], section["title"], section[key], n)
                elif isinstance(item, dict):
                    identity = item.get("id") or str(item.get("title") or n)
                    for part in ("title", "text", "question", "evidence", "age"):
                        if item.get(part):
                            reading(group, [key, identity, part], Text(part.title()), item, part, badge=True)
    for group in SECTIONS[kind]:
        note = {"value": ""}
        reading(group, ["notes"], Text("Notes"), note, "value")
        if note["value"]:
            if group not in sections:
                sections[group] = {"id": group, "title": groups[group], "facts": []}
                page["sections"].append(sections[group])
            sections[group]["facts"].append({"label": Text("Notes"), "value": note["value"], "status": "authored"})

    groups["senses"] = Text("On the page")
    for sense in ("sight", "sound", "smell", "touch", "living"):
        lines = page["senses"].get(sense) or []
        for n in range(len(lines) or 1):
            cell = {"value": lines[n] if lines else ""}
            reading("senses", [sense, n], Text(sense), cell, "value")
            if lines:
                lines[n] = cell["value"]
            elif cell["value"]:
                page["senses"][sense] = [cell["value"]]

    def records(group, title, rows, keys, identity):
        groups[group] = Text(title)
        for n, row in enumerate(rows):
            token = row.get(identity) or str(n)
            for key, label in keys:
                if isinstance(row.get(key), str):
                    reading(group, [token, key], Text(label), row, key)

    records("lexicon", "Lexicon", page["lexicon"], (("form", "Root"), ("meaning", "Meaning")), "form")
    name_fields = (("name", "Name"), ("say", "Pronunciation"), ("meaning", "Meaning"))
    records("person-names", "Names for a character", page.get("person_names", []), name_fields, "name")
    forms = page.get("person_names_by_form") or {}
    for form, rows in forms.get("names", {}).items():
        records("person-" + form, form.capitalize(), rows, name_fields, "name")
        endings = forms.get("endings", {}).get(form, [])
        for n in range(len(endings)):
            reading("person-" + form, ["endings", n], Text("Endings"), endings, n)
    records("figures", "Figures", page["figures"], (("label", "Caption"),), "path")
    records("tongue-figures", "Script", page.get("tongue_figures", []),
            (("title", "Title"), ("note", "Notes")), "kind")
    records("pages", "Pages", page["pages"], (("title", "Title"), ("label", "Description")), "path")

    groups["caveats"] = Text("Notes")
    for n in range(len(page["caveats"])):
        reading("caveats", [n], Text("Notes"), page["caveats"], n)
    # Connections keep target ids, so a renamed page still opens correctly.
    changes = own.get("connections", {})
    if changes:
        from .gazetteer import build_gazetteer_index
        index = {row["id"]: row for row in build_gazetteer_index(world.dir)["entries"]}
        related = {row["id"]: row for row in page["related"]}
        for target, relation in changes.items():
            if relation is None:
                related.pop(target, None)
            elif isinstance(relation, str) and target in index and target != entry:
                row = index[target]
                related[target] = dict(id=target, name=row["name"], kind=row["kind"], relation=relation)
        page["related"] = list(related.values())
    if editing:
        page["page_fields"] = fields
