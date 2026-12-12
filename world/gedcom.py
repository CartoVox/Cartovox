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

import os
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

MAX_LINE = 240
MAX_IMPORT_BYTES = 4_000_000
MAX_IMPORT_PEOPLE = 400
FILLABLE = ("house", "parents", "spouses", "born", "birthplace", "died", "pronouns")
_YEAR = re.compile(r"^\d{1,4}( BC)?$")
_LINE = re.compile(r"^\s*(\d+)\s+(?:(@[^@]+@)\s+)?(\S+)(?:\s(.*))?$")


def _date(text: str) -> str:
    """A written date as GEDCOM keeps it: a plain year as it is, anything
    else as a date phrase."""
    text = str(text or "").strip()
    if not text:
        return ""
    if _YEAR.match(text):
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
        key = frozenset(parents)
        if not key:
            continue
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
    kin |= set(g["spouses"])
    order = sorted(kin, key=lambda key: (str(people[key]["name"]).casefold(), key))
    xref = {key: f"@I{index + 1}@" for index, key in enumerate(order)}
    rows = families(g)
    fam_ref = {index: f"@F{index + 1}@" for index in range(len(rows))}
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
        for index, row in enumerate(rows):
            if key in row["partners"]:
                lines.append(f"1 FAMS {fam_ref[index]}")
            if key in row["children"]:
                lines.append(f"1 FAMC {fam_ref[index]}")
                # PEDI describes the child's link to the whole family, not to a single adult.
                statuses = {(g["relations"].get(edge_key("parent", p, key)) or {}).get("status")
                            for p in row["partners"]}
                if len(statuses) == 1:
                    pedigree = {"birth": "birth", "adopted": "adopted", "fostered": "foster"}.get(statuses.pop())
                    if pedigree:
                        lines.append(f"2 PEDI {pedigree}")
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
            elif level == 2 and tag == "PEDI" and event == "FAMC" and record["famc"]:
                record.setdefault("pedigrees", {})[record["famc"][-1]] = value.strip().lower()
            elif level == 2 and tag == "DATE" and event in ("BIRT", "DEAT"):
                record["born" if event == "BIRT" else "died"] = _undate(value)
            elif level == 2 and tag == "PLAC" and event == "BIRT":
                record["birthplace"] = value.strip()
            elif level == 2 and tag == "GIVN":
                record["given"] = value.strip()
        elif level == 1:
            if tag in ("HUSB", "WIFE"):
                record["partners"].append(value.strip())
            elif tag == "CHIL":
                record["children"].append(value.strip())
            elif tag in ("MARR", "DIV", "ENGA") and value.strip().upper() != "N":
                record.setdefault("events", []).append(tag)
    return people, fams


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
    create, update, skipped = [], [], []
    for ref, person in sorted(people.items(), key=lambda item: names[item[0]].casefold()):
        parents = [names[p] for fam in person["famc"] for p in (fams.get(fam) or {}).get("partners", []) if p in names]
        spouses = [names[p] for fam in person["fams"] for p in (fams.get(fam) or {}).get("partners", [])
                   if p in names and p != ref]
        wanted = {"house": person["surname"], "parents": ", ".join(dict.fromkeys(parents[:2])),
                  "spouses": ", ".join(dict.fromkeys(spouses)), "born": person["born"], "birthplace": person.get("birthplace", ""),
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


def _fill_page(world_dir: str, page_id: str, fill: Mapping[str, str]) -> None:
    """Add front-matter lines for empty fields of one character page."""
    from .manuscript.characters import CHARACTERS_DIR, _FRONT_RE, _clean_field, parse_front_matter
    from .manuscript.storage import _atomic_write_text, _inside, _read_text
    root = os.path.realpath(os.path.join(world_dir, CHARACTERS_DIR))
    path = os.path.realpath(os.path.join(root, page_id + ".md"))
    if not _inside(root, path) or not os.path.isfile(path):
        raise ValueError(f"No character page {page_id!r}")
    text = _read_text(path)
    current = parse_front_matter(text)
    added = [f"{key}: {_clean_field(value)}" for key, value in fill.items()
             if key in FILLABLE and not current.get(key) and _clean_field(value)]
    if not added:
        return
    match = _FRONT_RE.match(text)
    if match:
        block = match.group(1)
        # Drop an empty "key:" line the page already holds for a field we fill.
        kept = [line for line in block.split("\n")
                if not (":" in line and line.split(":", 1)[0].strip().lower() in fill and not line.split(":", 1)[1].strip())]
        text = "---\n" + "\n".join(kept + added) + "\n---\n" + text[match.end():]
    else:
        text = "---\n" + "\n".join(added) + "\n---\n" + text
    _atomic_write_text(path, text)


def apply(world_dir: str, text: str) -> Dict[str, Any]:
    """Make the pages and fill the fields :func:`plan` lists."""
    from .manuscript.characters import create_character
    steps = plan(world_dir, text)
    made, filled = [], []
    for row in steps["create"]:
        made.append(create_character(world_dir, row["name"], row["fields"],
                                     "Brought in from a GEDCOM family file.")["id"])
    for row in steps["update"]:
        _fill_page(world_dir, row["id"], row["fill"])
        filled.append(row["id"])
    return {**steps, "made": made, "filled": filled}
