"""Settlement faiths: the author's words, otherwise the realm's written faiths.

Read from applied lore without copying defaults into author-owned overrides.
Changing a realm's faith therefore reaches its towns on the next read.
"""
from __future__ import annotations

from typing import Any, Mapping


def settlement_faiths(lore: Mapping[str, Any]) -> dict[str, str]:
    from .culture_maps import _faith_realms

    realms = [row for row in lore.get("realms") or [] if isinstance(row, Mapping)]
    by_id = {str(row.get("id")): index for index, row in enumerate(realms)}
    by_name = {str(row.get("name") or "").casefold(): index
               for index, row in enumerate(realms) if row.get("name")}
    faiths: dict[int, set[str]] = {}
    for row in lore.get("religions") or []:
        if not isinstance(row, Mapping):
            continue
        name = str(row.get("name") or "").strip()
        if not name or name.startswith("Faith question"):
            continue
        followers = set(_faith_realms(row, by_name, by_id))
        followers.update(by_name[str(value).casefold()] for value in row.get("followers") or []
                         if str(value).casefold() in by_name)
        for index in followers:
            faiths.setdefault(index, set()).add(name)
    out = {}
    held = lore.get("realm_settlements") or {}
    for index, realm in enumerate(realms):
        value = ", ".join(sorted(faiths.get(index, ()), key=str.casefold))
        if not value:
            continue
        for place in held.get(str(realm.get("id")), ()) or ():
            if isinstance(place, Mapping) and place.get("id"):
                out[str(place["id"])] = value
    for row in lore.get("settlements") or []:
        if isinstance(row, Mapping) and row.get("id") and str(row.get("faith") or "").strip():
            out[str(row["id"])] = str(row["faith"]).strip()
    return out


def home_faith(lore: Mapping[str, Any], home: Any) -> str:
    """A named or id-addressed home's faith; ambiguous town names stay empty."""
    home = str(home or "").strip()
    if not home:
        return ""
    faiths = settlement_faiths(lore)
    key = home.removeprefix("cities:")
    if key in faiths:
        return faiths[key]
    places = [place for rows in (lore.get("realm_settlements") or {}).values()
              for place in rows or () if isinstance(place, Mapping)]
    places += [row for row in lore.get("settlements") or [] if isinstance(row, Mapping)]
    matches = {str(row["id"]) for row in places if row.get("id")
               and str(row.get("name") or "").casefold() == home.casefold()}
    return faiths.get(next(iter(matches)), "") if len(matches) == 1 else ""
