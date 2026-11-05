"""Relations between a world's realms: one stance for every pair, and vassalage.

The lore forge suggests relations from borders and language. Those are story
options, not measured political facts. This turns them into a table --
alliance, friendly, neutral, suspicious, rivalry, war or no contact -- and
lets an author set any of them, and say which realm is whose vassal.

The author's choices are lore overrides (``diplomacy``: ``pairs`` keyed
``"<id>|<id>"`` with the two realm ids sorted, and ``vassals`` mapping a
vassal's id to its overlord's), applied after every other edit, so they
survive rebuilds like any canon edit. Applying them writes each realm's
``relations`` and keeps its ``allies`` and ``rivals`` lists in step with the
table, so the Compendium, the dossiers and the handbooks never say two things.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

#: From closest to most hostile; the order lists read in.
STANCES = ("alliance", "friendly", "neutral", "suspicious", "rivalry", "war", "no contact")
LABELS = {"alliance": "Allied", "friendly": "Friendly", "neutral": "Neutral",
          "suspicious": "Suspicious", "rivalry": "Rivals", "war": "At war", "no contact": "No contact"}
COLOURS = {"alliance": "#2e7d3a", "friendly": "#7fb069", "neutral": "#b8b2a2",
           "suspicious": "#d9a441", "rivalry": "#d9772f", "war": "#b0271f", "no contact": "#6b6b6b"}
MAX_PAIRS = 5000


def pair_key(a: str, b: str) -> str:
    first, second = sorted((str(a), str(b)))
    return f"{first}|{second}"


def clean_overrides(value: Any, realm_ids: Optional[set] = None) -> Dict[str, Any]:
    """An author's diplomacy, with anything unusable left out (not an error)."""
    value = value if isinstance(value, Mapping) else {}
    pairs: Dict[str, str] = {}
    for key, stance in list((value.get("pairs") or {}).items())[:MAX_PAIRS]:
        parts = str(key).split("|")
        if len(parts) != 2 or parts[0] == parts[1] or stance not in STANCES:
            continue
        if realm_ids is not None and not set(parts) <= realm_ids:
            continue
        pairs[pair_key(*parts)] = stance
    vassals: Dict[str, str] = {}
    for vassal, overlord in (value.get("vassals") or {}).items():
        vassal, overlord = str(vassal), str(overlord or "")
        if not overlord or vassal == overlord:
            continue
        if realm_ids is not None and not {vassal, overlord} <= realm_ids:
            continue
        vassals[vassal] = overlord
    # No realm may end up its own overlord through a chain: a loop contradicts
    # itself, so every realm in it loses its overlord (not just the first
    # one found, which would depend on the order the edits were saved in).
    looped = set()
    for start in vassals:
        path, cursor = [start], vassals.get(start)
        while cursor is not None and cursor not in path:
            path.append(cursor)
            cursor = vassals.get(cursor)
        if cursor is not None:
            looped.update(path[path.index(cursor):])
    return {"pairs": pairs, "vassals": {vassal: lord for vassal, lord in vassals.items() if vassal not in looped}}


def generated(realms: List[Mapping[str, Any]]) -> Dict[str, str]:
    """The stances the world's own lore implies, for every pair of realms.

    Allies stay allied and bordering rivals stay rivals; realms of one people
    are suggested as friendly; neutral is a default, not evidence of contact.
    """
    by_name = {str(row.get("name")): str(row.get("id")) for row in realms if row.get("id")}
    table: Dict[str, str] = {}
    ids = [str(row["id"]) for row in realms if row.get("id")]
    culture = {str(row["id"]): row.get("culture_id") for row in realms if row.get("id")}
    for index, a in enumerate(ids):
        for b in ids[index + 1:]:
            table[pair_key(a, b)] = "friendly" if culture[a] and culture[a] == culture[b] else "neutral"
    for row in realms:
        own = str(row.get("id") or "")
        for name in row.get("rivals") or []:
            other = by_name.get(str(name))
            if own and other and other != own:
                table[pair_key(own, other)] = "rivalry"
        for name in row.get("allies") or []:
            other = by_name.get(str(name))
            if own and other and other != own:
                table[pair_key(own, other)] = "alliance"
    # Peoples an ocean keeps out of contact (world/contact.py) have no
    # relation at all, whatever else was suggested.
    known = set(ids)
    for row in realms:
        own = str(row.get("id") or "")
        for other in row.get("out_of_contact_ids") or []:
            other = str(other)
            if own and other in known and other != own:
                table[pair_key(own, other)] = "no contact"
    return table


def apply(lore: Dict[str, Any], overrides: Any) -> Dict[str, Any]:
    """Write the relations into the lore, in place, and return the table.

    Each realm gets ``relations`` (every other realm with its stance and
    whether an author set it), ``overlord`` and ``vassals``, and its
    ``allies`` and ``rivals`` follow the table (rivals include realms at war).
    """
    realms = [row for row in lore.get("realms") or [] if isinstance(row, dict) and row.get("id")]
    ids = {str(row["id"]) for row in realms}
    names = {str(row["id"]): str(row.get("name") or row["id"]) for row in realms}
    mine = clean_overrides(overrides, ids)
    table = generated(realms)
    # Older lore editors author ally/rival lists rather than pair overrides.
    # Preserve that provenance when normalizing them into the shared table.
    from .lore_status import field_status, set_field_status
    by_name = {name: own for own, name in names.items()}
    authored_pairs = set(mine["pairs"])
    for row in realms:
        for field in ("allies", "rivals"):
            if field_status(row, field) == "author":
                for name in row.get(field) or []:
                    other = by_name.get(str(name))
                    if other and other != str(row["id"]):
                        authored_pairs.add(pair_key(row["id"], other))
    if lore.get("generated_lore") == "none":
        # An ocean the author keeps out of contact is not invented lore.
        table = {key: stance if key in authored_pairs or stance == "no contact" else "neutral"
                 for key, stance in table.items()}
    table.update(mine["pairs"])
    rank = {stance: index for index, stance in enumerate(STANCES)}
    # A tongue that marks its stress (Ýrsona) still files under Y.
    from .names import _unaccent
    for row in realms:
        own = str(row["id"])
        relations = []
        for other in sorted(ids - {own}, key=lambda key: _unaccent(names[key]).lower()):
            key = pair_key(own, other)
            relations.append({"id": other, "name": names[other], "stance": table.get(key, "neutral"),
                              "authored": key in authored_pairs})
        relations.sort(key=lambda item: (rank[item["stance"]], _unaccent(item["name"]).lower()))
        row["relations"] = relations
        row["allies"] = [item["name"] for item in relations if item["stance"] == "alliance"]
        row["rivals"] = [item["name"] for item in relations if item["stance"] in ("rivalry", "war")]
        row["at_war"] = [item["name"] for item in relations if item["stance"] == "war"]
        for field, stances in (("allies", {"alliance"}), ("rivals", {"rivalry", "war"}),
                               ("at_war", {"war"})):
            members = [item for item in relations if item["stance"] in stances]
            status = ("unset" if not members else "author" if all(item["authored"] for item in members)
                      else "mixed" if any(item["authored"] for item in members) else "generated_suggestion")
            set_field_status(row, field, status)
        overlord = mine["vassals"].get(own)
        row["overlord"] = names.get(overlord) if overlord else None
        row["vassals"] = sorted((names[vassal] for vassal, lord in mine["vassals"].items() if lord == own),
                                key=str.lower)
    lore["diplomacy"] = {
        "stances": [{"id": stance, "label": LABELS[stance], "colour": COLOURS[stance]} for stance in STANCES],
        "pairs": [{"a": key.split("|")[0], "b": key.split("|")[1], "stance": stance,
                   "authored": key in authored_pairs}
                  for key, stance in sorted(table.items())],
        "vassals": [{"vassal": vassal, "overlord": lord} for vassal, lord in sorted(mine["vassals"].items())],
    }
    return lore["diplomacy"]


def notable(realm: Mapping[str, Any]) -> List[Tuple[str, List[str]]]:
    """A realm's relations worth saying: every stance but neutral, in order.

    The realms an ocean keeps out of contact are said once, in the realm's
    ``known_world`` sentence, not listed pair by pair; one the author set to
    No contact is still listed.
    """
    grouped = {}
    for item in realm.get("relations") or []:
        if item.get("stance") == "no contact" and not item.get("authored") \
                and realm.get("known_world"):
            continue
        if item.get("stance") != "neutral":
            grouped.setdefault((item["stance"], bool(item.get("authored"))), []).append(item["name"])
    return [(LABELS[stance] + ("" if authored else " (suggested)"), grouped[stance, authored])
            for stance in STANCES for authored in (True, False) if (stance, authored) in grouped]
