"""Dynasty & succession studio: family trees, house arms, reigns, succession laws and poster exports.

Builds on ``world/gedcom.py``, ``world/family.py``, ``world/manuscript/characters.py``,
and ``world/heraldry.py``. Author dynasty overlays (cadet and illegitimate branches,
regnal numbers, reign dates, thrones and succession laws, plus sketched dynasty
members) live in ``dynasties.json`` beside the world and are preserved across rebuilds.
The calculated current heir feeds Manuscript continuity checks so prose naming the
wrong heir is flagged.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import family, gedcom
from .manifest import atomic_write_json, read_json
from .map_documents import synchronized
from .ui_text import Text

FILE = "dynasties.json"
BRANCHES: Tuple[str, ...] = ("main", "cadet", "illegitimate")
SUCCESSION_LAWS: Tuple[str, ...] = (
    "primogeniture",
    "female_preference",
    "agnatic",
    "female_only",
    "absolute",
    "tanistry",
    "elective",
    "custom",
)
# The five hereditary laws share one walk: the ruler's descendants, then
# collaterals. Sex and birth order are what differ between them.
_HEREDITARY: Tuple[str, ...] = (
    "primogeniture",
    "female_preference",
    "agnatic",
    "female_only",
    "absolute",
)
LAW_LABELS: Dict[str, str] = {
    "primogeniture": "Male-preference primogeniture",
    "female_preference": "Female-preference primogeniture",
    "agnatic": "Agnatic (Salic) primogeniture",
    "female_only": "Female-only primogeniture",
    "absolute": "Absolute cognatic primogeniture",
    "tanistry": "Tanistry",
    "elective": "Elective monarchy",
    "custom": "Your own law",
}
CUSTOM_SEX: Tuple[str, ...] = ("any", "male", "female")
CUSTOM_ORDER: Tuple[str, ...] = ("eldest", "youngest", "elective")
# children: the ruler's descendants only.
# siblings: those, plus the ruler's siblings and their descendants.
# cousins: those, plus uncles, aunts and their descendants (cousins).
CUSTOM_KIN: Tuple[str, ...] = ("children", "siblings", "cousins")
MAX_MEMBERS = 400
MAX_THRONES = 40
_YEAR_RE = re.compile(r"-?\d{1,6}")
_ID_RE = re.compile(r"^[A-Za-z0-9_.\-: ]{1,120}$")


def _clean_text(value: Any, limit: int = 120) -> str:
    return " ".join(str(value or "").replace("\r", " ").split())[:limit]


def _parse_year(value: Any) -> Optional[int]:
    m = _YEAR_RE.search(str(value or ""))
    return int(m.group(0)) if m else None


def _is_living(member: Mapping[str, Any]) -> bool:
    return not str(member.get("died") or "").strip()


def _sex(member: Mapping[str, Any]) -> str:
    raw = str(member.get("sex") or "").strip().upper()
    if raw in ("M", "F", "U"):
        return raw
    return gedcom._sex(str(member.get("pronouns") or ""))


def _path(world_dir: str) -> str:
    return os.path.join(world_dir, FILE)


def _revision(raw: Any) -> str:
    return hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _load_saved(world_dir: str) -> Dict[str, Any]:
    data = read_json(_path(world_dir), None)
    if not isinstance(data, Mapping):
        return {"version": 1, "members": {}, "thrones": []}
    members = data.get("members") if isinstance(data.get("members"), Mapping) else {}
    thrones = data.get("thrones") if isinstance(data.get("thrones"), list) else []
    return {"version": 1, "members": dict(members), "thrones": list(thrones)}


def _house_arms_map(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """Map lowercased house/realm names to heraldry SVG + blazon."""
    out: Dict[str, Dict[str, Any]] = {}
    try:
        from . import arms_images, heraldry
        more = heraldry.more_arms(world_dir, write_files=False)
        for row in (more.get("houses") or []) + (more.get("places") or []):
            name = str(row.get("name") or "").strip()
            if not name or not row.get("spec"):
                continue
            svg = None
            if row.get("image"):
                art = arms_images.artwork(world_dir, "arms", row["image"], title=name)
                if art is not None:
                    svg = art[0].decode("utf-8")
            if svg is None:
                svg = heraldry.svg(row["spec"], size=44, title=name)
            entry = {"name": name, "blazon": str(row.get("blazon") or ""), "svg": svg}
            out[name.casefold()] = entry
            if name.casefold().startswith("house "):
                out[name[6:].strip().casefold()] = entry
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import arms_images, heraldry
        arms_doc = read_json(os.path.join(world_dir, "arms", "arms.json"), {}) or {}
        for row in arms_doc.get("realms") or ():
            name = str(row.get("name") or "").strip()
            if not name or not row.get("spec") or name.casefold() in out:
                continue
            svg = None
            if row.get("image"):
                art = arms_images.artwork(world_dir, "arms", row["image"], title=name)
                if art is not None:
                    svg = art[0].decode("utf-8")
            if svg is None:
                svg = heraldry.svg(row["spec"], size=44, title=name)
            out[name.casefold()] = {
                "name": name,
                "blazon": str(row.get("blazon") or ""),
                "svg": svg,
            }
    except Exception:  # noqa: BLE001
        pass
    return out


def _birth_sort_key(member: Mapping[str, Any]) -> Tuple[int, str]:
    yr = _parse_year(member.get("born"))
    return (yr if yr is not None else 10 ** 9, str(member.get("name") or "").casefold())


def _clean_custom(raw: Mapping[str, Any]) -> Dict[str, str]:
    """Author parameters for a law they wrote. Missing or unknown values
    fall back to absolute-style eldest children, and the name may be blank."""
    sex = str(raw.get("sex") or "any").strip().lower()
    if sex not in CUSTOM_SEX:
        sex = "any"
    order = str(raw.get("order") or "eldest").strip().lower()
    if order not in CUSTOM_ORDER:
        order = "eldest"
    kin = str(raw.get("kin") or "children").strip().lower()
    if kin not in CUSTOM_KIN:
        kin = "children"
    return {
        "name": _clean_text(raw.get("name"), 80),
        "sex": sex,
        "order": order,
        "kin": kin,
    }


def _custom_spec(throne: Mapping[str, Any]) -> Dict[str, str]:
    nested = throne.get("custom")
    return _clean_custom(nested if isinstance(nested, Mapping) else {})


def calculate_succession(members: Sequence[Mapping[str, Any]], throne: Mapping[str, Any]) -> Dict[str, Any]:
    """Compute ordered line of succession and current heir under the chosen law."""
    law = str(throne.get("law") or "primogeniture").strip().lower()
    if law not in SUCCESSION_LAWS:
        law = "primogeniture"
    by_id = {str(m["id"]): m for m in members if m.get("id")}
    ruler_id = str(throne.get("ruler_id") or "").strip()
    elective_id = str(throne.get("elective_heir_id") or "").strip()
    ruler = by_id.get(ruler_id)

    children_map: Dict[str, List[Dict[str, Any]]] = {}
    for m in members:
        for pid in m.get("parents") or ():
            if pid in by_id:
                children_map.setdefault(str(pid), []).append(m)

    def eligible_branch(m: Mapping[str, Any]) -> bool:
        return str(m.get("branch") or "main") != "illegitimate"

    def eligible_sex(m: Mapping[str, Any]) -> bool:
        sex = _sex(m)
        # Agnatic (Salic) is the male line: women, and anyone through them, are out.
        # Female-only is the mirror: men, and anyone through them, are out.
        # Unknown sex stays eligible in both, as it always has for agnatic.
        if law == "agnatic":
            return sex != "F"
        if law == "female_only":
            return sex != "M"
        return True

    def order_children(parent_id: str) -> List[Dict[str, Any]]:
        kids = [c for c in children_map.get(parent_id, ()) if eligible_branch(c) and eligible_sex(c)]
        if law == "primogeniture":
            # Male-preference: sons (or unknown sex) before daughters, then by birth year.
            kids.sort(key=lambda c: (1 if _sex(c) == "F" else 0, _birth_sort_key(c)))
        elif law == "female_preference":
            # Female-preference: daughters (or unknown sex) before sons, then by birth year.
            kids.sort(key=lambda c: (1 if _sex(c) == "M" else 0, _birth_sort_key(c)))
        else:
            kids.sort(key=_birth_sort_key)
        return kids

    line: List[Dict[str, Any]] = []
    seen: set = set()
    if ruler:
        seen.add(ruler["id"])

    def add_candidate(m: Mapping[str, Any], reason: str) -> None:
        mid = str(m["id"])
        if mid in seen or not eligible_branch(m) or not eligible_sex(m) or not _is_living(m):
            return
        seen.add(mid)
        line.append({"id": mid, "name": str(m["name"]), "reason": reason})

    def walk_descendants(node_id: str, label: str, depth: int = 0) -> None:
        if depth > 10:
            return
        for child in order_children(node_id):
            cid = str(child["id"])
            if cid in seen:
                continue
            if _is_living(child):
                add_candidate(child, label)
            else:
                seen.add(cid)
            walk_descendants(cid, Text("descendant in line"), depth + 1)

    if law in _HEREDITARY:
        if ruler:
            walk_descendants(ruler["id"], Text("eldest eligible child") if not line else Text("child in line"))
            # Walk up parents for collateral siblings/uncles/aunts if needed.
            ancestors = list(ruler.get("parents") or ())
            visited_anc = {ruler["id"]}
            while ancestors:
                parent_id = str(ancestors.pop(0))
                if parent_id in visited_anc or parent_id not in by_id:
                    continue
                visited_anc.add(parent_id)
                for sib in order_children(parent_id):
                    if str(sib["id"]) == ruler["id"]:
                        continue
                    if _is_living(sib):
                        add_candidate(sib, Text("collateral kin"))
                    walk_descendants(str(sib["id"]), Text("collateral descendant"), 1)
                ancestors.extend(by_id[parent_id].get("parents") or ())
        else:
            # No ruler chosen yet: sort all eligible living main/cadet members by birth.
            for m in sorted(members, key=_birth_sort_key):
                add_candidate(m, Text("senior eligible member"))

    elif law == "custom":
        spec = _custom_spec(throne)
        youngest = spec["order"] == "youngest"

        def sex_ok(member: Mapping[str, Any]) -> bool:
            sex = _sex(member)
            if spec["sex"] == "male":
                return sex != "F"
            if spec["sex"] == "female":
                return sex != "M"
            return True

        def by_age(member: Mapping[str, Any]) -> Tuple[Any, ...]:
            if not youngest:
                return _birth_sort_key(member)
            year = _parse_year(member.get("born"))
            # A missing year sorts last, then the later birth, then the name.
            return (year is None, -(year or 0), str(member.get("name") or "").casefold())

        def ranked_children(parent_id: str) -> List[Dict[str, Any]]:
            kids = [c for c in children_map.get(parent_id, ()) if eligible_branch(c)]
            kids.sort(key=by_age)
            return kids

        def take(member: Mapping[str, Any], reason: str) -> None:
            # Wrong sex or a death does not end the line: an eligible
            # descendant still stands in that person's place.
            if str(member["id"]) in seen:
                return
            if sex_ok(member) and _is_living(member) and eligible_branch(member):
                add_candidate(member, reason)
            else:
                seen.add(str(member["id"]))

        def walk(node_id: str, label: str, depth: int = 0) -> None:
            if depth > 10:
                return
            for child in ranked_children(node_id):
                take(child, label)
                walk(str(child["id"]), Text("descendant in line"), depth + 1)

        def collaterals(person_id: str) -> None:
            person = by_id.get(person_id)
            if not person:
                return
            for parent_id in person.get("parents") or ():
                for sib in ranked_children(str(parent_id)):
                    if str(sib["id"]) == person_id:
                        continue
                    take(sib, Text("collateral kin"))
                    walk(str(sib["id"]), Text("collateral descendant"), 1)

        if spec["order"] == "elective" and elective_id in by_id and elective_id != ruler_id:
            chosen = by_id[elective_id]
            if _is_living(chosen) and eligible_branch(chosen) and sex_ok(chosen):
                add_candidate(chosen, Text("elected heir"))
        if ruler:
            if youngest:
                direct = Text("youngest eligible child")
            elif spec["order"] == "elective":
                direct = Text("eligible elector candidate")
            else:
                direct = Text("eldest eligible child")
            walk(str(ruler["id"]), direct)
            if spec["kin"] in ("siblings", "cousins"):
                collaterals(str(ruler["id"]))
            if spec["kin"] == "cousins":
                for parent_id in ruler.get("parents") or ():
                    collaterals(str(parent_id))
        else:
            for member in sorted(members, key=by_age):
                if sex_ok(member):
                    add_candidate(member, Text("senior eligible member"))

    elif law == "tanistry":
        # Designated tanist first, then senior living adult kin of the house (siblings/uncles before children).
        house = str((ruler or {}).get("house") or throne.get("house") or "").casefold()
        if elective_id and elective_id in by_id and elective_id != ruler_id:
            cand = by_id[elective_id]
            if _is_living(cand) and eligible_branch(cand):
                add_candidate(cand, Text("designated tanist"))
        same_house = [
            m for m in members
            if str(m["id"]) != ruler_id and _is_living(m) and eligible_branch(m)
            and (not house or str(m.get("house") or "").casefold() == house)
        ]
        # Seniority: older kin first (siblings/uncles before younger offspring).
        same_house.sort(key=lambda m: (1 if ruler_id in (m.get("parents") or ()) else 0, _birth_sort_key(m)))
        for m in same_house:
            add_candidate(m, Text("senior house kin"))
        if ruler:
            walk_descendants(ruler["id"], Text("descendant"))

    elif law == "elective":
        if elective_id and elective_id in by_id and elective_id != ruler_id:
            cand = by_id[elective_id]
            if _is_living(cand):
                add_candidate(cand, Text("elected heir"))
        house = str((ruler or {}).get("house") or throne.get("house") or "").casefold()
        pool = [
            m for m in members
            if str(m["id"]) != ruler_id and _is_living(m) and eligible_branch(m)
        ]
        pool.sort(key=lambda m: (0 if house and str(m.get("house") or "").casefold() == house else 1, _birth_sort_key(m)))
        for m in pool:
            add_candidate(m, Text("eligible elector candidate"))

    current_heir = line[0] if line else None
    label = LAW_LABELS[law]
    if law == "custom":
        written = _custom_spec(throne)["name"]
        if written:
            label = written
    return {
        "law": law,
        "law_label": label,
        "ruler_id": ruler_id,
        "ruler_name": str(ruler["name"]) if ruler else "",
        "current_heir": current_heir,
        "line_of_succession": line[:12],
    }


def _clean_member_overlay(mid: str, raw: Mapping[str, Any]) -> Dict[str, Any]:
    branch = str(raw.get("branch") or "main").strip().lower()
    if branch not in BRANCHES:
        branch = "main"
    parents = [str(p).strip() for p in (raw.get("parents") or ()) if str(p).strip() and str(p).strip() != mid][:2]
    spouses = [str(s).strip() for s in (raw.get("spouses") or ()) if str(s).strip() and str(s).strip() != mid][:6]
    sex = str(raw.get("sex") or "").strip().upper()
    if sex not in ("M", "F", "U", ""):
        sex = ""
    return {
        "name": _clean_text(raw.get("name"), 120),
        "house": _clean_text(raw.get("house"), 100),
        "cadet_house": _clean_text(raw.get("cadet_house"), 100),
        "branch": branch,
        "parents": parents,
        "spouses": spouses,
        "born": _clean_text(raw.get("born"), 40),
        "died": _clean_text(raw.get("died"), 40),
        "sex": sex,
        "pronouns": _clean_text(raw.get("pronouns"), 40),
        "regnal_number": _clean_text(raw.get("regnal_number"), 20),
        "reign_start": _clean_text(raw.get("reign_start"), 40),
        "reign_end": _clean_text(raw.get("reign_end"), 40),
        "deleted": bool(raw.get("deleted")),
    }


def _clean_throne(raw: Mapping[str, Any], idx: int) -> Optional[Dict[str, Any]]:
    name = _clean_text(raw.get("name"), 120)
    if not name:
        return None
    tid = _clean_text(raw.get("id"), 64) or f"throne-{idx}"
    law = str(raw.get("law") or "primogeniture").strip().lower()
    if law not in SUCCESSION_LAWS:
        law = "primogeniture"
    # A throne that does not use a written law keeps exactly these keys, so a
    # save of an existing realm does not grow dynasties.json.
    throne = {
        "id": tid,
        "name": name,
        "house": _clean_text(raw.get("house"), 100),
        "law": law,
        "ruler_id": _clean_text(raw.get("ruler_id"), 120),
        "elective_heir_id": _clean_text(raw.get("elective_heir_id"), 120),
    }
    if law == "custom":
        nested = raw.get("custom")
        throne["custom"] = _clean_custom(nested if isinstance(nested, Mapping) else {})
    return throne


def _only_changes(world_dir: str, members: Mapping[str, Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """What the studio says about each member beyond the member's own page.

    A person with a character page keeps living there: a renamed page, a new
    birth year or a changed parent must reach the tree. The studio sends the
    whole tree on every save, so a field that only repeats the page is not
    kept, or that save would hold the old name for good.
    """
    pages = {row["id"]: row for row in
             read(world_dir, saved={"version": 1, "members": {}, "thrones": []})["members"]
             if row["from_character"]}
    out: Dict[str, Dict[str, Any]] = {}
    for mid, row in members.items():
        page = pages.get(mid)
        if page is None or row.get("deleted"):
            out[mid] = dict(row)
            continue
        kept = {}
        for key, value in row.items():
            own = page.get(key)
            if key in ("parents", "spouses"):
                same = set(value) == set((own or [])[:2 if key == "parents" else 6])
            else:
                same = (value or "") == (own or "") or (key == "sex" and value == "U" and not own)
            if not same:
                kept[key] = value
        if kept:
            out[mid] = kept
    return out


def _reign(member: Mapping[str, Any]) -> str:
    """"r. 420–451"; a reign with no end written ends with the ruler's life."""
    if not (member.get("reign_start") or member.get("reign_end")):
        return ""
    return f"r. {member.get('reign_start') or '?'}–{member.get('reign_end') or member.get('died') or 'present'}"


def read(world_dir: str, saved: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Read merged dynasty data (characters/GEDCOM + dynasties.json + heraldry + succession)."""
    from .manuscript import characters as ms_chars
    saved = _load_saved(world_dir) if saved is None else saved
    chars = ms_chars.list_characters(world_dir)
    g = family.graph(chars)
    arms_map = _house_arms_map(world_dir)

    by_id: Dict[str, Dict[str, Any]] = {}
    char_by_id = {c["id"]: c for c in chars}
    for pid, person in (g.get("people") or {}).items():
        c = char_by_id.get(pid) or {}
        fields = c.get("fields") or {}
        by_id[pid] = {
            "id": pid,
            "name": str(person.get("name") or pid),
            "house": str(person.get("house") or ""),
            "cadet_house": "",
            "branch": "main",
            "parents": list((g.get("parents") or {}).get(pid) or ()),
            "spouses": list((g.get("spouses") or {}).get(pid) or ()),
            "born": str(person.get("born") or ""),
            "died": str(person.get("died") or ""),
            "pronouns": str(fields.get("pronouns") or ""),
            "sex": gedcom._sex(str(fields.get("pronouns") or "")),
            "regnal_number": "",
            "reign_start": "",
            "reign_end": "",
            "from_character": bool(person.get("page")),
        }

    # Apply saved dynasty overlays and dynasty-sketched members.
    for mid, raw in (saved.get("members") or {}).items():
        if not isinstance(raw, Mapping):
            continue
        clean = _clean_member_overlay(str(mid), raw)
        if clean["deleted"]:
            by_id.pop(str(mid), None)
            continue
        if str(mid) in by_id:
            row = by_id[str(mid)]
            for key in ("name", "house", "cadet_house", "born", "died", "pronouns",
                        "sex", "regnal_number", "reign_start", "reign_end"):
                if clean[key]:
                    row[key] = clean[key]
            row["branch"] = clean["branch"]
            if "parents" in raw:
                row["parents"] = clean["parents"]
            if "spouses" in raw:
                row["spouses"] = clean["spouses"]
        else:
            if not clean["name"]:
                continue
            by_id[str(mid)] = {
                "id": str(mid),
                **{k: clean[k] for k in clean if k != "deleted"},
                "sex": clean["sex"] or gedcom._sex(clean["pronouns"]),
                "from_character": False,
            }

    # The chart owns a relation after its first page edit, including
    # an explicit removal of a link supplied by the house.
    for kind, first, second in g["relations"]:
        if first not in by_id or second not in by_id:
            continue
        if kind == "parent" and first not in by_id[second]["parents"]:
            by_id[second]["parents"].append(first)
        elif kind == "spouse" and second not in by_id[first]["spouses"]:
            by_id[first]["spouses"].append(second)
    for kind, first, second in g["removed"]:
        if kind == "parent" and second in by_id:
            by_id[second]["parents"] = [p for p in by_id[second]["parents"] if p != first]
        if kind == "spouse":
            for own, other in ((first, second), (second, first)):
                if own in by_id:
                    by_id[own]["spouses"] = [p for p in by_id[own]["spouses"] if p != other]

    # Ensure spouse links are symmetric and filter dangling ids.
    valid_ids = set(by_id)
    for row in by_id.values():
        row["parents"] = [p for p in row["parents"] if p in valid_ids and p != row["id"]]
        row["spouses"] = [s for s in row["spouses"] if s in valid_ids and s != row["id"]]
    for row in by_id.values():
        for sp in list(row["spouses"]):
            if row["id"] not in by_id[sp]["spouses"]:
                by_id[sp]["spouses"].append(row["id"])

    # Attach house arms where available.
    houses_out: Dict[str, Dict[str, Any]] = {}
    for row in by_id.values():
        house_key = (row.get("cadet_house") or row.get("house") or "").strip()
        arms = arms_map.get(house_key.casefold()) or arms_map.get((row.get("house") or "").strip().casefold())
        row["arms_svg"] = arms["svg"] if arms else ""
        if house_key and house_key.casefold() not in houses_out:
            houses_out[house_key.casefold()] = {
                "name": house_key,
                "blazon": arms["blazon"] if arms else "",
                "svg": arms["svg"] if arms else "",
            }

    members_list = sorted(by_id.values(), key=lambda m: (_birth_sort_key(m), m["id"]))
    fams = gedcom.families({
        "people": by_id,
        "parents": {m["id"]: m["parents"] for m in members_list if m["parents"]},
        "spouses": {m["id"]: m["spouses"] for m in members_list if m["spouses"]},
    })

    thrones_out = []
    for idx, raw_t in enumerate(saved.get("thrones") or (), 1):
        if not isinstance(raw_t, Mapping):
            continue
        t_clean = _clean_throne(raw_t, idx)
        if not t_clean:
            continue
        calc = calculate_succession(members_list, t_clean)
        thrones_out.append({**t_clean, **calc})

    return {
        "revision": _revision(saved),
        "members": members_list,
        "families": fams,
        "houses": list(houses_out.values()),
        "thrones": thrones_out,
        "laws": [{"id": key, "label": LAW_LABELS[key]} for key in SUCCESSION_LAWS],
    }


@synchronized
def update(world_dir: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Save dynasty member overlays and thrones to ``dynasties.json``."""
    if not isinstance(payload, Mapping):
        raise ValueError("Dynasty payload must be an object")
    current = _load_saved(world_dir)
    expected = payload.get("revision")
    if expected is not None and str(expected) != _revision(current):
        raise ValueError("Dynasty data changed elsewhere; reload before saving.")

    members = dict(current.get("members") or {})
    if "members" in payload:
        incoming = payload.get("members")
        if not isinstance(incoming, Mapping):
            raise ValueError("members must be an object keyed by id")
        for mid, raw in list(incoming.items())[:MAX_MEMBERS]:
            sid = str(mid or "").strip()
            if not sid or not _ID_RE.fullmatch(sid):
                raise ValueError("Invalid dynasty member id")
            if raw is None:
                members.pop(sid, None)
            elif isinstance(raw, Mapping):
                members[sid] = _clean_member_overlay(sid, raw)
            else:
                raise ValueError("Each dynasty member must be an object")

    thrones = list(current.get("thrones") or [])
    if "thrones" in payload:
        incoming_t = payload.get("thrones")
        if not isinstance(incoming_t, list):
            raise ValueError("thrones must be a list")
        thrones = []
        for idx, raw_t in enumerate(incoming_t[:MAX_THRONES], 1):
            if not isinstance(raw_t, Mapping):
                continue
            cleaned = _clean_throne(raw_t, idx)
            if cleaned:
                thrones.append(cleaned)

    if "members" in payload:
        members = _only_changes(world_dir, members)
    saved = {"version": 1, "members": members, "thrones": thrones}
    atomic_write_json(_path(world_dir), saved)
    return read(world_dir)


# ---------------------------------------------------------------------------
# Manuscript continuity check: prose naming the wrong heir
# ---------------------------------------------------------------------------

_HEIR_SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]?")
_HEIR_WORD_RE = re.compile(r"\b(?:heir(?:\s+apparent|\s+presumptive)?|crown\s+prince|crown\s+princess|tanist)\b", re.I)


def succession_issues(world_dir: str, segments: Sequence[Mapping[str, Any]],
                      labels: Mapping[str, str]) -> List[Dict[str, Any]]:
    """Flag manuscript prose that names the wrong heir for a configured throne."""
    from .manuscript.continuity_checks import excerpt, finding

    data = read(world_dir)
    thrones = [t for t in data.get("thrones") or () if t.get("current_heir")]
    if not thrones:
        return []
    members = data.get("members") or []
    # Build name patterns for every dynasty member (longest first).
    member_names = sorted(
        [(str(m["name"]).strip(), str(m["id"])) for m in members if str(m.get("name") or "").strip()],
        key=lambda pair: -len(pair[0]),
    )
    if not member_names:
        return []

    findings: List[Dict[str, Any]] = []
    for seg in segments:
        sid = seg.get("id")
        scene_label = labels.get(sid, "")
        text = str(seg.get("text") or "")
        for sent_match in _HEIR_SENTENCE_RE.finditer(text):
            sentence = sent_match.group(0)
            if not _HEIR_WORD_RE.search(sentence):
                continue
            low = sentence.casefold()
            # Which thrones does this sentence refer to? If only one throne exists in the world,
            # "heir to the throne" applies to it; otherwise match throne name, house, or ruler name.
            matched_thrones = []
            for throne in thrones:
                cues = [throne["name"], throne.get("house") or "", throne.get("ruler_name") or ""]
                if any(cue and cue.casefold() in low for cue in cues):
                    matched_thrones.append(throne)
            if not matched_thrones and len(thrones) == 1:
                matched_thrones = list(thrones)
            if not matched_thrones:
                continue

            # Find dynasty members named in this sentence (excluding the current ruler).
            for throne in matched_thrones:
                actual = throne["current_heir"]
                actual_id = str(actual["id"])
                actual_name = str(actual["name"])
                ruler_id = str(throne.get("ruler_id") or "")
                # If the actual heir is explicitly named as heir in this sentence, do not false-positive.
                actual_pat = re.compile(r"(?<!\w)" + re.escape(actual_name) + r"(?!\w)", re.I)
                if actual_pat.search(sentence):
                    continue
                for cand_name, cand_id in member_names:
                    if cand_id in (actual_id, ruler_id):
                        continue
                    pat = re.compile(r"(?<!\w)" + re.escape(cand_name) + r"(?!\w)", re.I)
                    hit = pat.search(sentence)
                    if not hit:
                        continue
                    pos = sent_match.start() + hit.start()
                    findings.append(finding(
                        sid,
                        scene_label,
                        "succession",
                        f"{cand_name} is named heir to {throne['name']}, but under {throne['law_label']} the current heir is {actual_name}.",
                        quote=cand_name,
                        excerpt=excerpt(text, pos, pos + len(cand_name)),
                        world=actual_name,
                        confidence="high",
                        subjects=[cand_name, actual_name, throne["name"]],
                    ))
                    break
    return findings


# ---------------------------------------------------------------------------
# Dynasty poster export (SVG and PDF)
# ---------------------------------------------------------------------------

def _layout_tree(members: Sequence[Mapping[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Tuple[str, str, str]], int, int]:
    """Assign (x, y) coordinates to every dynasty member by generation."""
    by_id = {m["id"]: m for m in members}
    gen: Dict[str, int] = {}

    def depth(mid: str, stack: set) -> int:
        if mid in gen:
            return gen[mid]
        m = by_id.get(mid)
        if not m or not m.get("parents"):
            gen[mid] = 0
            return 0
        vals = []
        for p in m["parents"]:
            if p in by_id and p not in stack:
                vals.append(depth(p, stack | {p}) + 1)
        gen[mid] = max(vals) if vals else 0
        return gen[mid]

    for m in members:
        depth(m["id"], {m["id"]})

    # Align spouses onto the same generation row when one has no parents.
    for m in members:
        for sp in m.get("spouses") or ():
            if sp in gen and not by_id[sp].get("parents") and m.get("parents"):
                gen[sp] = gen[m["id"]]

    rows: Dict[int, List[Mapping[str, Any]]] = {}
    for m in members:
        rows.setdefault(gen.get(m["id"], 0), []).append(m)

    card_w, card_h, gap_x, gap_y = 210, 96, 36, 72
    pad_x, pad_y = 56, 110
    nodes: List[Dict[str, Any]] = []
    pos: Dict[str, Tuple[int, int]] = {}
    max_cols = max((len(r) for r in rows.values()), default=1)
    width = max(720, pad_x * 2 + max_cols * card_w + max(0, max_cols - 1) * gap_x)

    for level in sorted(rows):
        row = rows[level]
        row_w = len(row) * card_w + max(0, len(row) - 1) * gap_x
        start_x = (width - row_w) // 2
        y = pad_y + level * (card_h + gap_y)
        for i, m in enumerate(row):
            x = start_x + i * (card_w + gap_x)
            pos[m["id"]] = (x, y)
            nodes.append({**m, "x": x, "y": y, "w": card_w, "h": card_h})

    edges: List[Tuple[str, str, str]] = []
    seen_sp = set()
    for m in members:
        mid = m["id"]
        for p in m.get("parents") or ():
            if p in pos:
                edges.append((p, mid, str(m.get("branch") or "main")))
        for sp in m.get("spouses") or ():
            if sp in pos:
                pair = tuple(sorted((mid, sp)))
                if pair not in seen_sp:
                    seen_sp.add(pair)
                    edges.append((pair[0], pair[1], "marriage"))

    height = max(460, pad_y + max(1, len(rows)) * (card_h + gap_y) + 90)
    return nodes, edges, width, height


def poster_svg(world_dir: str, *, title: Optional[str] = None, throne_id: Optional[str] = None) -> str:
    """Render a print-ready SVG dynasty poster with house arms, marriages, branches, reigns and heir."""
    data = read(world_dir)
    members = data["members"]
    thrones = data["thrones"]
    chosen_throne = next((t for t in thrones if t["id"] == throne_id), thrones[0] if thrones else None)
    heir_id = (chosen_throne.get("current_heir") or {}).get("id") if chosen_throne else ""
    ruler_id = (chosen_throne or {}).get("ruler_id") or ""

    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    heading = title or (f"{chosen_throne['name']} — Dynasty & Succession" if chosen_throne else f"{manifest.get('name') or 'World'} — Dynasty Tree")
    nodes, edges, width, height = _layout_tree(members)
    by_id = {n["id"]: n for n in nodes}

    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><style>'
        'text { font-family: Georgia, "Times New Roman", serif; fill: #231c15; }'
        '.sub { font-family: system-ui, sans-serif; font-size: 11px; fill: #5f5344; }'
        '.badge { font-family: system-ui, sans-serif; font-size: 10px; font-weight: 700; }'
        '</style></defs>',
        f'<rect width="{width}" height="{height}" fill="#faf5ea"/>',
        f'<rect x="16" y="16" width="{width - 32}" height="{height - 32}" fill="none" stroke="#c8b99c" stroke-width="1.5" rx="6"/>',
        f'<text x="{width // 2}" y="54" text-anchor="middle" font-size="24" font-weight="700">{html.escape(heading)}</text>',
    ]
    if chosen_throne:
        heir_txt = (chosen_throne.get("current_heir") or {}).get("name") or "None"
        subtitle = f"{chosen_throne['law_label']} · Current heir: {heir_txt}"
        svg_parts.append(f'<text x="{width // 2}" y="78" text-anchor="middle" class="sub">{html.escape(subtitle)}</text>')

    # Edges first
    for src_id, dst_id, kind in edges:
        a, b = by_id[src_id], by_id[dst_id]
        if kind == "marriage":
            x1, y1 = a["x"] + a["w"], a["y"] + a["h"] // 2
            x2, y2 = b["x"], b["y"] + b["h"] // 2
            if a["x"] > b["x"]:
                x1, x2 = b["x"] + b["w"], a["x"]
            mx = (x1 + x2) // 2
            svg_parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#8b3e24" stroke-width="2"/>')
            svg_parts.append(f'<text x="{mx}" y="{y1 - 5}" text-anchor="middle" font-size="12" fill="#8b3e24">⚭</text>')
        else:
            x1, y1 = a["x"] + a["w"] // 2, a["y"] + a["h"]
            x2, y2 = b["x"] + b["w"] // 2, b["y"]
            my = (y1 + y2) // 2
            dash = ' stroke-dasharray="6,4"' if kind == "cadet" else (' stroke-dasharray="2,4"' if kind == "illegitimate" else "")
            stroke = "#4b6b8a" if kind == "cadet" else ("#8a6a4b" if kind == "illegitimate" else "#6d604e")
            svg_parts.append(f'<path d="M{x1},{y1} V{my} H{x2} V{y2}" fill="none" stroke="{stroke}" stroke-width="1.8"{dash}/>')

    # Member cards
    for n in nodes:
        x, y, w, h = n["x"], n["y"], n["w"], n["h"]
        is_heir = n["id"] == heir_id
        is_ruler = n["id"] == ruler_id
        border = "#b37414" if is_ruler else ("#1f5f7a" if is_heir else "#bfa989")
        fill = "#fff9ed" if is_ruler else ("#eef6fa" if is_heir else "#fffdf8")
        dash = ' stroke-dasharray="4,3"' if n["branch"] == "cadet" else (' stroke-dasharray="2,3"' if n["branch"] == "illegitimate" else "")
        svg_parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{border}" stroke-width="2"{dash}/>')
        display = f"{n['name']} {n['regnal_number']}".strip()
        svg_parts.append(f'<text x="{x + 12}" y="{y + 24}" font-size="{_fitted(display, 14, w - 24, bold=True)}" font-weight="700">{html.escape(display)}</text>')
        house_line = n.get("cadet_house") or n.get("house") or ""
        if n["branch"] == "cadet":
            house_line = f"{house_line} (cadet)".strip()
        elif n["branch"] == "illegitimate":
            house_line = f"{house_line} (illegitimate)".strip()
        if house_line:
            svg_parts.append(f'<text x="{x + 12}" y="{y + 42}" class="sub" style="font-size:{_fitted(house_line, 11, w - 24)}px">{html.escape(house_line)}</text>')
        reign = _reign(n)
        life = " – ".join(v for v in (n.get("born"), n.get("died")) if v)
        meta = " · ".join(v for v in (reign, life) if v)
        if meta:
            svg_parts.append(f'<text x="{x + 12}" y="{y + 60}" class="sub" style="font-size:{_fitted(meta, 11, w - 24)}px">{html.escape(meta)}</text>')
        if is_ruler:
            svg_parts.append(f'<text x="{x + 12}" y="{y + 80}" class="badge" fill="#8b5a0b">RULER</text>')
        elif is_heir:
            svg_parts.append(f'<text x="{x + 12}" y="{y + 80}" class="badge" fill="#1f5f7a">CURRENT HEIR</text>')

    # Footer succession order
    if chosen_throne and chosen_throne.get("line_of_succession"):
        order_txt = "Succession: " + " → ".join(
            f"{i + 1}. {r['name']}" for i, r in enumerate(chosen_throne["line_of_succession"][:6])
        )
        svg_parts.append(f'<text x="{width // 2}" y="{height - 30}" text-anchor="middle" class="sub">{html.escape(order_txt)}</text>')

    svg_parts.append("</svg>")
    return "\n".join(svg_parts)


def _fitted(text: str, size: float, room: float, *, bold: bool = False) -> float:
    """The type size at which ``text`` fits ``room``, no larger than ``size``:
    a long name is set smaller, never cut."""
    from PIL import ImageFont
    from .glyph_fallback import font_length, mpl_font_dir
    face = ImageFont.truetype(os.path.join(mpl_font_dir() or "", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), 100)
    wide = font_length(text, face) * size / 100.0
    return round(size * min(1.0, room / wide), 2) if wide else size


#: How the PDF poster grows with the family: card units to the inch, and the
#: largest side a PDF page may have.
POSTER_UNITS_PER_IN = 85.0
POSTER_MAX_IN = 195.0


def poster_pdf(world_dir: str, *, title: Optional[str] = None, throne_id: Optional[str] = None) -> bytes:
    """Render a print-ready landscape PDF dynasty poster using bundled matplotlib."""
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyBboxPatch

    data = read(world_dir)
    members = data["members"]
    thrones = data["thrones"]
    chosen_throne = next((t for t in thrones if t["id"] == throne_id), thrones[0] if thrones else None)
    heir_id = (chosen_throne.get("current_heir") or {}).get("id") if chosen_throne else ""
    ruler_id = (chosen_throne or {}).get("ruler_id") or ""
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    heading = title or (f"{chosen_throne['name']} — Dynasty & Succession" if chosen_throne else f"{manifest.get('name') or 'World'} — Dynasty Tree")
    nodes, edges, width, height = _layout_tree(members)
    by_id = {n["id"]: n for n in nodes}

    buf = io.BytesIO()
    # The sheet grows with the family, so that every card stays readable; only
    # past the largest page a PDF may have does the type grow smaller.
    small = min(1.0, POSTER_MAX_IN * POSTER_UNITS_PER_IN / max(width, height))
    page_w = max(11.69, width * small / POSTER_UNITS_PER_IN)
    page_h = max(8.27, height * small / POSTER_UNITS_PER_IN)
    unit_pt = page_w * 0.94 * 72.0 / width
    fig = Figure(figsize=(page_w, page_h), facecolor="#faf5ea")
    ax = fig.add_axes((0.03, 0.04, 0.94, 0.92))
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.set_axis_off()
    ax.text(width / 2, 42, heading, ha="center", va="center", fontsize=15, fontweight="bold", color="#231c15")
    if chosen_throne:
        heir_txt = (chosen_throne.get("current_heir") or {}).get("name") or "None"
        ax.text(width / 2, 68, f"{chosen_throne['law_label']} · Current heir: {heir_txt}",
                ha="center", va="center", fontsize=9, color="#5f5344")

    for src_id, dst_id, kind in edges:
        a, b = by_id[src_id], by_id[dst_id]
        if kind == "marriage":
            x1, y1 = a["x"] + a["w"], a["y"] + a["h"] / 2
            x2, y2 = b["x"], b["y"] + b["h"] / 2
            if a["x"] > b["x"]:
                x1, x2 = b["x"] + b["w"], a["x"]
            ax.plot([x1, x2], [y1, y2], color="#8b3e24", lw=1.4)
        else:
            x1, y1 = a["x"] + a["w"] / 2, a["y"] + a["h"]
            x2, y2 = b["x"] + b["w"] / 2, b["y"]
            my = (y1 + y2) / 2
            ls = "--" if kind == "cadet" else (":" if kind == "illegitimate" else "-")
            ax.plot([x1, x1, x2, x2], [y1, my, my, y2], color="#6d604e", lw=1.2, linestyle=ls)

    for n in nodes:
        x, y, w, h = n["x"], n["y"], n["w"], n["h"]
        is_ruler = n["id"] == ruler_id
        is_heir = n["id"] == heir_id
        edge = "#b37414" if is_ruler else ("#1f5f7a" if is_heir else "#bfa989")
        face = "#fff9ed" if is_ruler else ("#eef6fa" if is_heir else "#fffdf8")
        patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=6",
                               facecolor=face, edgecolor=edge, linewidth=1.4)
        ax.add_patch(patch)
        display = f"{n['name']} {n['regnal_number']}".strip()
        ax.text(x + 10, y + 22, display, fontsize=_fitted(display, 8.5 * small, (w - 20) * unit_pt, bold=True), fontweight="bold", color="#231c15")
        house_line = n.get("cadet_house") or n.get("house") or ""
        if n["branch"] != "main":
            house_line = f"{house_line} ({n['branch']})".strip()
        if house_line:
            ax.text(x + 10, y + 40, house_line, fontsize=_fitted(house_line, 7 * small, (w - 20) * unit_pt), color="#5f5344")
        reign = _reign(n)
        life = " – ".join(v for v in (n.get("born"), n.get("died")) if v)
        meta = " · ".join(v for v in (reign, life) if v)
        if meta:
            ax.text(x + 10, y + 58, meta, fontsize=_fitted(meta, 6.5 * small, (w - 20) * unit_pt), color="#5f5344")
        if is_ruler or is_heir:
            ax.text(x + 10, y + 78, "RULER" if is_ruler else "CURRENT HEIR", fontsize=6.5 * small,
                    fontweight="bold", color="#8b5a0b" if is_ruler else "#1f5f7a")

    with PdfPages(buf, metadata={"Title": heading, "Author": "CartoVox"}) as pdf:
        pdf.savefig(fig)
    return buf.getvalue()
