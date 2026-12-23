"""Family trees in and out as GEDCOM 5.5.1, the genealogy programs' common file.

Export reads the families the character pages write down (world/family.py):
each person is an individual (their house as the surname, born and died as
written, a page or only a name on someone else's page), and each set of
parents, or each married pair, is a family with its children. Fictional
dates are kept as GEDCOM date phrases, in brackets, so no program reads
"312 of the Crown" as an error.

Import reads the individuals and families of a GEDCOM file and says, before
anything is written, which character pages it would make and which empty
fields of existing pages (matched by name or alias) it would fill: house,
parents, spouses, born, died and pronouns. A field an author has written is
never overwritten. Applying makes those pages and fills those fields.
"""
from __future__ import annotations

from collections import defaultdict
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import family
from .map_documents import synchronized

MAX_LINE = 240
MAX_IMPORT_BYTES = 4_000_000
MAX_IMPORT_PEOPLE = 400
_YEAR = re.compile(r"^\d{1,4}( BC)?$")
#: A date already written the way genealogy programs write one.
_GEDCOM_DATE = re.compile(r"^((ABT|BEF|AFT|CAL|EST) )?((\d{1,2} )?(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC) )?\d{3,4}$")
_LINE = re.compile(r"^\s*(\d+)\s+(?:(@[^@]+@)\s+)?(\S+)(?:\s(.*))?$")


def _date(text: str) -> str:
    """A written date as GEDCOM keeps it: a plain year or a GEDCOM date as it
    is, anything else as a date phrase."""
    text = str(text or "").strip()
    if not text:
        return ""
    if _YEAR.match(text) or _GEDCOM_DATE.match(text):
        return text
    return f"({text.replace('(', '[').replace(')', ']')})"


def _undate(text: str) -> str:
    text = str(text or "").strip()
    if text.startswith("(") and text.endswith(")"):
        return text[1:-1].strip()
    return text


def _sex(pronouns: str) -> str:
    words = set(re.findall(r"[a-z]+", str(pronouns or "").lower()))
    if words & {"she", "her", "hers"}:
        return "F"
    if words & {"he", "him", "his"}:
        return "M"
    return "U"


def _value_lines(level: int, tag: str, text: str) -> List[str]:
    """One value, split with CONT at newlines and CONC past the line limit."""
    out: List[str] = []
    for index, line in enumerate(str(text).split("\n")):
        head = f"{level} {tag} " if index == 0 else f"{level + 1} CONT "
        chunks = [line[i:i + MAX_LINE] for i in range(0, len(line), MAX_LINE)] or [""]
        out.append((head + chunks[0]).rstrip())
        out.extend(f"{level + 1} CONC {chunk}" for chunk in chunks[1:])
    return out


def _split_name(name: str, house: str) -> Tuple[str, str]:
    name, house = str(name or "").strip(), str(house or "").strip()
    if house and name.endswith(" " + house):
        return name[: -len(house) - 1].strip(), house
    return name, house


def families(g: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every family in a family graph: its partners (one or two) and children."""
    found: Dict[frozenset, Dict[str, Any]] = {}
    for child, parents in sorted(g.get("parents", {}).items()):
        # GEDCOM assigns a pedigree to one entire FAMC. Keep unlike
        # links separate and never truncate a third parent.
        groups = defaultdict(list)
        for parent in parents:
            link = g.get("relations", {}).get(("parent", parent, child), {})
            groups[link.get("status", "birth"), bool(link.get("secret"))].append(parent)
        for group in groups.values():
            for offset in range(0, len(group), 2):
                key = frozenset(group[offset:offset + 2])
                found.setdefault(key, {"partners": sorted(key), "children": []})["children"].append(child)
    for a, others in sorted(g.get("spouses", {}).items()):
        for b in others:
            found.setdefault(frozenset((a, b)), {"partners": sorted((a, b)), "children": []})
    return sorted(found.values(), key=lambda row: (row["partners"], row["children"]))


def export(world_dir: str, world_name: str = "") -> str:
    """Every family the character pages name, as a GEDCOM 5.5.1 file."""
    from .family import edge_key, world_graph
    from .manuscript.characters import list_characters
    characters = list_characters(world_dir)
    fields = {row["id"]: row.get("fields") or {} for row in characters}
    paths = {row["id"]: row.get("path") or "" for row in characters}
    g = world_graph(world_dir, characters)
    people = g["people"]
    # Only people in a family go in a family file; a lone page is not a tree.
    kin = {key for key, value in g["parents"].items() if value} | {p for v in g["parents"].values() for p in v}
    kin |= set(g["spouses"]) | set(g.get("siblings", {}))
    order = sorted(kin, key=lambda key: (str(people[key]["name"]).casefold(), key))
    xref = {key: f"@I{index + 1}@" for index, key in enumerate(order)}
    rows = families(g)
    fam_ref = {index: f"@F{index + 1}@" for index in range(len(rows))}
    unions, parent_sets = defaultdict(list), defaultdict(list)
    for index, row in enumerate(rows):
        for partner in row["partners"]:
            unions[partner].append(index)
        for child in row["children"]:
            parent_sets[child].append(index)
    lines = ["0 HEAD", "1 SOUR CARTOVOX", "2 NAME CartoVox", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED",
             "1 CHAR UTF-8"]
    if world_name:
        lines += _value_lines(1, "NOTE", f"Family trees of {world_name}, from its character pages")
    for key in order:
        person = people[key]
        given, house = _split_name(person["name"], person.get("house") or "")
        lines.append(f"0 {xref[key]} INDI")
        lines.append(f"1 NAME {given} /{house}/".rstrip())
        lines.append(f"2 GIVN {given}")
        if house:
            lines.append(f"2 SURN {house}")
            if f"{given} {house}" != person["name"]:
                # The page is "Mira", not "Mira Vale": without its own name
                # the file would come back as a second page for them.
                lines.append(f"2 _CVX_NAME {person['name']}")
        lines.append(f"1 SEX {_sex(fields.get(key, {}).get('pronouns'))}")
        if person.get("born") or person.get("birthplace"):
            lines.append("1 BIRT")
            if person.get("born"):
                lines.append(f"2 DATE {_date(person['born'])}")
            if person.get("birthplace"):
                lines += _value_lines(2, "PLAC", person["birthplace"])
        if person.get("died"):
            lines += ["1 DEAT", f"2 DATE {_date(person['died'])}"]
        if person.get("page"):
            lines += _value_lines(1, "NOTE", f"Character page {paths.get(key) or key}")
        else:
            lines += _value_lines(1, "NOTE", "Named on a character page; no page of their own yet")
        for sibling in g.get("siblings", {}).get(key, ()):
            if sibling > key:
                lines.append(f"1 _CVX_SIBLING {xref[sibling]}")
                if g["relations"]["sibling", key, sibling].get("secret"):
                    lines.append("2 _CVX_SECRET Y")
        for index in unions[key]:
            lines.append(f"1 FAMS {fam_ref[index]}")
        for index in parent_sets[key]:
            row = rows[index]
            lines.append(f"1 FAMC {fam_ref[index]}")
            link = g["relations"].get(("parent", row["partners"][0], key), {})
            status = link.get("status", "birth")
            pedigree = {"birth": "birth", "adopted": "adopted", "fostered": "foster"}.get(status)
            if pedigree:
                lines.append(f"2 PEDI {pedigree}")
            else:
                lines += _value_lines(2, "_CVX_STATUS", status)
            if link.get("secret"):
                lines.append("2 _CVX_SECRET Y")
    for index, row in enumerate(rows):
        lines.append(f"0 {fam_ref[index]} FAM")
        partners = sorted(row["partners"], key=lambda key: 0 if _sex(fields.get(key, {}).get("pronouns")) == "M"
                          else 2 if _sex(fields.get(key, {}).get("pronouns")) == "F" else 1)
        for role, key in zip(("HUSB", "WIFE"), partners):
            lines.append(f"1 {role} {xref[key]}")
        if len(partners) == 2 and partners[1] in g["spouses"].get(partners[0], ()):
            details = g["relations"].get(edge_key("spouse", *partners), {})
            status = details.get("status", "married")
            events = {"married": ("MARR",), "betrothed": ("ENGA",), "divorced": ("MARR", "DIV"),
                      "widowed": ("MARR",)}.get(status, ())
            lines.extend(f"1 {tag} Y" for tag in events)
            if status not in ("married", "betrothed", "divorced"):
                lines += _value_lines(1, "_CVX_STATUS", status)
            if details.get("secret"):
                lines.append("1 _CVX_SECRET Y")
        elif len(partners) == 2:
            lines.append("1 _CVX_COPARENTS Y")
        lines += [f"1 CHIL {xref[child]}" for child in row["children"]]
    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def parse(text: str) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """The individuals and families of a GEDCOM file, by their references."""
    people: Dict[str, Dict[str, Any]] = {}
    fams: Dict[str, Dict[str, Any]] = {}
    record: Optional[Dict[str, Any]] = None
    event = ""
    for raw in str(text or "").lstrip("﻿").splitlines():
        match = _LINE.match(raw)
        if not match:
            continue
        level, ref, tag, value = int(match.group(1)), match.group(2), match.group(3).upper(), match.group(4) or ""
        if level == 0:
            event = ""
            if tag == "INDI" and ref:
                record = people.setdefault(ref, {"name": "", "given": "", "surname": "", "sex": "",
                                                 "born": "", "birthplace": "", "died": "", "fams": [],
                                                 "famc": []})
            elif tag == "FAM" and ref:
                record = fams.setdefault(ref, {"partners": [], "children": []})
            else:
                record = None
            continue
        if record is None:
            continue
        if "fams" in record:
            if level == 1:
                event = tag
                if tag == "NAME" and not record["name"]:
                    surname = re.search(r"/([^/]*)/", value)
                    record["surname"] = surname.group(1).strip() if surname else ""
                    record["name"] = re.sub(r"\s+", " ", value.replace("/", " ")).strip()
                elif tag == "SEX":
                    record["sex"] = value.strip().upper()[:1]
                elif tag == "FAMS":
                    record["fams"].append(value.strip())
                elif tag == "FAMC":
                    record["famc"].append(value.strip())
                elif tag == "_CVX_SIBLING":
                    record.setdefault("siblings", {})[value.strip()] = False
            elif level == 2 and event == "_CVX_SIBLING" and tag == "_CVX_SECRET":
                siblings = record["siblings"]
                siblings[next(reversed(siblings))] = value == "Y"
            elif level == 2 and event == "FAMC" and tag in ("_CVX_STATUS", "_CVX_SECRET"):
                record.setdefault(tag, {})[record["famc"][-1]] = value.strip()
            elif level == 2 and tag == "PEDI" and event == "FAMC" and record["famc"]:
                record.setdefault("pedigrees", {})[record["famc"][-1]] = value.strip().lower()
            elif level == 2 and tag == "DATE" and event in ("BIRT", "DEAT"):
                record["born" if event == "BIRT" else "died"] = _undate(value)
            elif level == 2 and tag == "PLAC" and event == "BIRT":
                record["birthplace"] = value.strip()
            elif level == 2 and tag == "_CVX_NAME" and event == "NAME" and value.strip():
                record["name"] = value.strip()
            elif level == 2 and tag == "GIVN":
                record["given"] = value.strip()
        elif level == 1:
            if tag in ("HUSB", "WIFE"):
                record["partners"].append(value.strip())
            elif tag == "CHIL":
                record["children"].append(value.strip())
            elif tag in ("_CVX_STATUS", "_CVX_SECRET", "_CVX_COPARENTS"):
                record[tag] = value.strip()
            elif tag in ("MARR", "DIV", "ENGA") and value.strip().upper() != "N":
                record.setdefault("events", []).append(tag)
    return people, fams


def _import_links(people, fams, ids, display, existing):
    """Resolve references once, then write each pair only on its canonical page."""
    docs, pairs = defaultdict(dict), set()
    fields = {row["id"]: row["fields"] for row in existing}

    def add(kind, first, second, status, secret):
        if first not in ids or second not in ids or ids[first] == ids[second]:
            return
        pair = family.edge_key(kind, ids[first], ids[second])
        _, a, b = pair
        if pair in pairs:
            return
        owner, target = (b, a) if kind == "parent" else (a, b)
        affected = [b] if kind == "parent" else [a, b]
        field = {"parent": "parents", "spouse": "spouses"}.get(kind)
        # Import is fill-only. Do not add a reciprocal shadow capable of
        # reintroducing a relationship an existing page already controls.
        if any(fields.get(key, {}).get("family_links") or (field and fields.get(key, {}).get(field))
               for key in affected):
            return
        pairs.add(pair)
        docs[owner].setdefault("links", []).append({"kind": kind, "id": target, "status": status, "secret": secret})
        if field:
            for key in affected:
                docs[key].setdefault(field, []).append(display[a if key == b else b])

    for ref, person in people.items():
        for other, secret in person.get("siblings", {}).items():
            add("sibling", ref, other, "sibling", secret)
        for fam in person["famc"]:
            if fam in fams and ref not in fams[fam]["children"]:
                fams[fam]["children"].append(ref)
    for ref, row in fams.items():
        partners = list(dict.fromkeys(row["partners"]))
        for child in row["children"]:
            person = people.get(child, {})
            pedigree = person.get("pedigrees", {}).get(ref, "birth")
            status = person.get("_CVX_STATUS", {}).get(ref) or {"foster": "fostered"}.get(pedigree, pedigree)
            for parent in partners:
                add("parent", parent, child, status, person.get("_CVX_SECRET", {}).get(ref) == "Y")
        if len(partners) == 2 and row.get("_CVX_COPARENTS") != "Y":
            events = row.get("events", [])
            status = "divorced" if "DIV" in events else "married" if "MARR" in events else (
                "betrothed" if "ENGA" in events else "married")
            add("spouse", *partners, row.get("_CVX_STATUS") or status, row.get("_CVX_SECRET") == "Y")
    return docs


def plan(world_dir: str, text: str) -> Dict[str, Any]:
    """What importing ``text`` would do: pages made, empty fields filled, people skipped."""
    from .manuscript.characters import list_characters
    if len(str(text or "").encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValueError("That GEDCOM file is too large to read here")
    people, fams = parse(text)
    if not people:
        raise ValueError("No individuals were found in that file; is it a GEDCOM file?")
    if len(people) > MAX_IMPORT_PEOPLE:
        raise ValueError(f"That file names {len(people)} people; CartoVox reads at most {MAX_IMPORT_PEOPLE}")
    existing = list_characters(world_dir)
    by_name: Dict[str, Mapping[str, Any]] = {}
    for row in existing:
        for name in [row["name"], row["id"], *(row.get("aliases") or [])]:
            by_name.setdefault(str(name).casefold(), row)
    names = {ref: person["name"] or person["given"] or ref.strip("@") for ref, person in people.items()}
    from .manuscript.storage import clean_title
    ids, display = {}, {}
    for ref, name in names.items():
        if not name.strip():
            continue
        page = by_name.get(name.casefold())
        key = page["id"] if page else clean_title(name, what="Character name")
        ids[ref], display[key] = key, page["name"] if page else key
    docs = _import_links(people, fams, ids, display, existing)
    create, update, skipped = [], [], []
    for ref, person in sorted(people.items(), key=lambda item: names[item[0]].casefold()):
        data = docs.get(ids.get(ref), {})
        wanted = {"house": person["surname"], "parents": ", ".join(data.get("parents", [])),
                  "spouses": ", ".join(data.get("spouses", [])),
                  "family_links": family.encode_links(data) if data else "",
                  "born": person["born"], "birthplace": person.get("birthplace", ""),
                  "died": person["died"],
                  "pronouns": {"M": "he/him", "F": "she/her"}.get(person["sex"], "")}
        wanted = {key: value for key, value in wanted.items() if value}
        if not names[ref].strip():
            skipped.append({"ref": ref, "why": "no name"})
            continue
        page = by_name.get(names[ref].casefold())
        if page is None:
            create.append({"name": names[ref], "fields": wanted})
            continue
        fill = {key: value for key, value in wanted.items() if not (page.get("fields") or {}).get(key)}
        if fill:
            update.append({"id": page["id"], "name": page["name"], "fill": fill})
        else:
            skipped.append({"ref": ref, "name": page["name"], "why": "already written"})
    return {"schema_version": 1, "people": len(people), "families": len(fams),
            "create": create, "update": update, "skipped": skipped}


@synchronized
def apply(world_dir: str, text: str) -> Dict[str, Any]:
    """Publish the same pages as the preview as a single versioned batch."""
    from .family_edits import _publish, _rewrite
    from .manuscript.characters import character_page, list_characters, _clean_field
    from .manuscript.storage import clean_title
    steps = plan(world_dir, text)
    current = {row["id"]: row["text"] for row in list_characters(world_dir, snapshot=True)}
    before, after = {}, {}
    made, filled = [], []
    for row in steps["create"]:
        key = clean_title(row["name"], what="Character name")
        if key in after or key in current:
            from .ui_text import Text
            raise ValueError(Text("That character already has a page. Choose it in the list."))
        before[key] = None
        after[key] = character_page(key, row["fields"], "Brought in from a GEDCOM family file.")
        made.append(key)
    for row in steps["update"]:
        key = row["id"]
        before[key] = current[key]
        values = {field: value if field in ("family_links", "parents", "spouses") else _clean_field(value)
                  for field, value in row["fill"].items()}
        after[key] = _rewrite(current[key], values)
        filled.append(key)
    _publish(world_dir, before, after)
    return {**steps, "made": made, "filled": filled}
