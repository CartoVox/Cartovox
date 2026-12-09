"""Author readings on a gazetteer page. Simulation measurements remain reproducible.

Fields with a canon owner (e.g. a ruler or a market) use its existing override
path. Readings specific to this page are sparse, keyed by section and field.
Only the interactive entry response needs the form descriptions.
"""
from __future__ import annotations

import json
import math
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


def validate_pages(pages):
    """Only text, finite measurements and explicit connection removals are stored."""
    if not isinstance(pages, dict):
        raise ValueError(Text("Invalid field"))
    for entry, page in pages.items():
        kind, sep, fid = entry.partition(":")
        if not sep or not fid or kind not in KINDS or not isinstance(page, dict):
            raise ValueError(Text("Invalid field"))
        fields, links = page.get("fields", {}), page.get("connections", {})
        if not isinstance(fields, dict) or not isinstance(links, dict):
            raise ValueError(Text("Invalid field"))
        for value in fields.values():
            if not (isinstance(value, str) and len(value) <= 20000
                    or type(value) in (int, float) and abs(value) <= 1e15 and math.isfinite(value)):
                raise ValueError(Text("Invalid field"))
        if any(value is not None and not isinstance(value, str) for value in links.values()):
            raise ValueError(Text("Invalid field"))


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
        numeric = isinstance(row[key], (int, float)) or key in ("temperature_c", "rain_mm", "daylight_hours")
        if (type(value) in (float, int) if numeric else isinstance(value, str)):
            row[key] = value
            if badge:
                row["status"] = "authored"
        field(group, label, row[key], [*base, code], reset=code in words, numeric=numeric)
        return code in words

    edit = page.get("edit") or {}
    entity = edit.get("id", fid)
    groups["identity"] = Text("Name")
    field("identity", Text("Name"), page["name"], ["renames", kind, entity], required=True)
    reading("identity", ["subtitle"], Text("Description"), page, "subtitle")
    pronunciation = page.get("pronunciation") or {}
    for key, label in (("say", "Pronunciation"), ("ipa", "IPA"), ("gloss", "Meaning")):
        if pronunciation:
            reading("name", ["pronunciation", key], Text(label), pronunciation, key)
    for key, label in (("lat", "Latitude"), ("lon", "Longitude")):
        if page.get("location"):
            reading("identity", ["location", key], Text(label), page["location"], key)
    if kind == "cities":
        from .city_world import settlement_area_targets
        from .lore_override import SETTLEMENT_PROSE_LABELS
        if editing:
            field("identity", Text("Area (km²)"), settlement_area_targets(world.dir).get(fid),
                  ["settlements", fid, "target_area_km2"], numeric=True)
        record = next((item for item in world.lore.get("settlements", []) if item.get("id") == fid), {})
        groups["written"] = Text("What you have written")
        for key, label in SETTLEMENT_PROSE_LABELS:
            field("written", Text(label), record.get(key, ""), ["settlements", fid, key])
    realm = world.lore_realm_by_fid.get(fid, {}) if kind == "realms" else {}
    if realm:
        for key, label in REALM_FIELDS:
            path = key.split(".")
            record = (realm.get("ruler") or {}) if len(path) == 2 else realm
            field("realm", Text(label), record.get(path[-1]) or "", ["realms", entity, *path])
    if kind == "cities":
        from .markets import GOODS, installed_goods, market_of, good_word
        market = market_of(world.lore, fid)
        if market and market.get("settlement") == fid:
            if editing:
                with installed_goods(world.lore.get("own_goods")):
                    field("market", Text("Potential goods"), sorted(market.get("supply") or {}),
                          ["markets", "edits", market["id"]], goods=True,
                          generated=sorted(market.get("generated_supply", market.get("supply")) or {}),
                          choices=[{"id": key, "name": good_word(key)} for key in GOODS])
            for key, label in (("famous_for", "Famous for"), ("notes", "Notes")):
                field("market", Text(label), market.get(key) or "", ["markets", "edits", market["id"], key])

        specialty = (world.lore.get("town_specialties") or {}).get(fid, {})
        for key, label in (("name", "Author specialty"), ("description", "Description")):
            field("market", Text(label), specialty.get(key) or "", ["markets", "town_specialties", fid, key])

    if kind in ("cities", "realms") and editing:
        from .regiments import UNITS, WORDS, at_station, of_realm
        forces = at_station(world.lore, fid) if kind == "cities" else of_realm(world.lore, entity)
        for regiment in forces:
            reg_id = regiment["id"]
            group = "regiment:" + reg_id
            groups[group] = regiment["name"]
            bucket = "added" if reg_id.startswith("regiment_author_") else "edits"
            path = ["regiments", bucket, reg_id]
            field(group, Text("Name"), regiment["name"], [*path, "name"], required=True)
            stations = world.lore.get("realm_settlements", {}).get(regiment["realm_id"], [])
            field(group, Text("Station"), regiment.get("station") or "", [*path, "station"],
                  choices=[{"id": row["id"], "name": row["name"]} for row in stations])
            for unit in UNITS[regiment["kind"]]:
                field(group, Text(WORDS[unit]), regiment.get("units", {}).get(unit, 0), [*path, "units", unit],
                      numeric=True, whole=True)
            field(group, Text("Notes"), regiment.get("notes") or "", [*path, "notes"])

    sections = {row["id"]: row for row in page["sections"]}
    for section in page["sections"]:
        group = section["id"]
        if group in ("written", "roster") and kind == "cities":
            continue  # the same authored fields, including blanks, above
        seen = Counter()
        for fact in section.get("facts", []):
            label = fact["label"]
            tag = getattr(label, "key", str(label))
            n = seen[tag]
            seen[tag] += 1
            if realm and group == "realm" and label in dict(REALM_FIELDS).values():
                continue
            if kind == "cities" and group == "market" and label in ("Famous for", "Author specialty"):
                continue
            for key in ("value", "note"):
                if key in fact:
                    reading(group, ["fact", tag, n, key], label if key == "value" else
                            Text("{field} — notes", field=label), fact, key, badge=True)
        for key in ("paragraphs", "items"):
            for n, item in enumerate(section.get(key, [])):
                if isinstance(item, str):
                    if reading(group, [key, n], section["title"], section[key], n):
                        section["status"] = "authored"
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
            if reading("senses", [sense, n], Text(sense), cell, "value"):
                page.setdefault("authored_senses", {}).setdefault(sense, []).append(n)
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
    records("roll-tables", "Tables to roll", page.get("roll_tables", []), (("title", "Title"),), "id")
    for table in page.get("roll_tables", []):
        for n, row in enumerate(table["entries"]):
            reading("roll-tables", [table["id"], n, "text"], table["title"], row, "text")
            reading("roll-tables", [table["id"], n, "weight"], Text("Weight"), row, "weight")
    records("figures", "Figures", page["figures"], (("label", "Caption"),), "path")
    records("tongue-figures", "Script", page.get("tongue_figures", []),
            (("title", "Title"), ("note", "Notes")), "kind")
    records("pages", "Pages", page["pages"], (("title", "Title"), ("label", "Description")), "path")

    groups["year"] = Text("A year here")
    for season in page["seasons"]:
        prefix = [season["id"]]
        label = season["label"]
        for key, word in (("label", "Season"), ("local_label", "Local name"), ("temperature_c", "Temperature (°C)"),
                          ("rain_mm", "Rainfall (mm)"), ("daylight_hours", "Daylight (hours)"),
                          ("wind_from", "Wind")):
            reading("year", [*prefix, key], Text("{name} · {field}", name=label, field=Text(word)), season, key)
        for n in range(len(season.get("notes", []))):
            reading("year", [*prefix, "notes", n], label, season["notes"], n)

    for group, title, rows in (("roads", "Roads out", page["neighbours"]),
                               ("reach", "Within reach", page["landmarks"])):
        groups[group] = Text(title)
        for row in rows:
            label = row["name"]
            for key, word in (("name", "Name"), ("tier", "Tier"), ("realm", "Realm"), ("bearing", "Bearing"),
                              ("kind_label", "Kind"), ("distance_km", "Distance (km)")):
                if row.get(key) is not None:
                    reading(group, [row["id"], key], Text("{name} · {field}", name=label, field=Text(word)), row, key)
            route = row.get("route") or {}
            for key, word in (("kind", "Route"), ("length_km", "Distance (km)")):
                if route.get(key) is not None:
                    reading(group, [row["id"], "route", key], Text("{name} · {field}", name=label, field=Text(word)),
                            route, key)
            for trip in row.get("travel", []):
                reading(group, [row["id"], trip["mode"]], Text("{name} · {field}", name=label, field=trip["label"]),
                        trip, "days")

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
