"""A quick non-player character for the table, from the world's own peoples.

The tabletop's "Quick NPC" asks for someone the party might meet at the
scene's linked place: a given name in the tongue spoken there (built the way
the world names its people, world/gazetteer.py `_person_names`), the people
and realm they belong to, and a role, a manner and a want to play them by.
Each press gives someone new, keeping one of the faiths of the realm the
place lies in where the lore records any. The role, manner and want are interface
messages, said in the reader's language; the world is only read, until the
game master keeps someone as a character page (:func:`keep`).
"""
from __future__ import annotations

import secrets
from typing import Any, Dict, Optional

#: Who the party meets, by what the place is: a settlement, a river crossing
#: or wild country.
ROLES = {
    "settled": ("innkeeper", "market trader", "smith", "town guard", "priest", "scribe", "stable hand",
                "tax collector"),
    "river": ("ferry keeper", "fisher", "boat hand"),
    "wild": ("hunter", "herder", "pilgrim", "charcoal burner", "outlaw", "hermit"),
}
MANNERS = ("wary", "talkative", "proud", "kindly", "nervous", "blunt", "pious", "greedy", "weary", "curious",
           "superstitious", "cheerful")
WANTS = ("wants news from far away", "wants to be paid first", "wants someone found", "wants to leave this place",
         "wants revenge on a neighbour", "wants a debt forgotten", "wants protection on the road",
         "wants a secret kept", "wants to sell something odd", "wants the strangers gone")


def _settlement_id(world: Any, feature: Optional[Dict[str, Any]], folder: str) -> Optional[str]:
    """The settlement whose tongue is spoken at the place."""
    cities = world.etymology.get("cities") or {}
    if feature and str(feature.get("id")) in cities:
        return str(feature["id"])
    if feature and feature.get("lat") is not None:
        from .cell_inspector import inspect_world_cell
        civ = inspect_world_cell(folder, feature["lat"], feature["lon"]).get("civilization") or {}
        near = (civ.get("settlement") or civ.get("nearest_settlement") or {}).get("id")
        if near and str(near) in cities:
            return str(near)
    return next(iter(sorted(cities)), None)


def _faith(lore: Dict[str, Any], realm: Optional[Dict[str, Any]], pick: Any) -> str:
    """A faith kept where the place lies: one of its realm's written faiths
    (world_lore.json religions, by follower realm or the realm they are
    recorded for); "" where the lore records none for it. A faith the world
    only asks about ("Faith question for ...") is not yet one to keep."""
    if not realm:
        return ""
    ids = {str(realm.get("id") or "")}
    names = {str(realm.get("name") or "").casefold()}
    kept = []
    for row in lore.get("religions") or []:
        if not isinstance(row, dict) or not row.get("name") or str(row["name"]).startswith("Faith question"):
            continue
        followers = {str(value) for value in row.get("follower_realm_ids") or []}
        own = {str(row.get(key) or "") for key in ("realm_id", "realm")}
        if followers & ids or own & ids or {value.casefold() for value in own} & names - {""}:
            kept.append(str(row["name"]))
    return pick.choice(sorted(kept)) if kept else ""


def keep(identifier: str, npc: Any) -> Dict[str, Any]:
    """Keep a quick NPC as a character page in the scene's linked world.

    ``npc`` is what :func:`make` answered (the role, manner and want as the
    reader's own words) with the token's GM notes as ``notes``. The page
    takes their home, realm, people, faith and role, and the notes as its summary;
    an existing page of the same name is never overwritten.
    """
    from . import scene_links
    from .manuscript.characters import create_character
    if not isinstance(npc, dict):
        raise ValueError("Send the quick NPC to keep")
    link = scene_links.read(identifier).get("link")
    if not link:
        raise ValueError("Link this scene to a world in Scene Studio first.")
    folder, manifest = scene_links.world(link["world_id"])
    if manifest.get("created_at") != link.get("world_created_at"):
        raise ValueError("The linked world has changed; link the scene again.")
    from .given_forms import PRONOUNS, clean_form
    field = lambda key: str(npc.get(key) or "")[:200]
    fields = {"home": field("home"), "realm": field("realm"), "culture": field("people"), "faith": field("faith"),
              "role": field("role")}
    form = clean_form(npc.get("form"))
    if form:
        fields["pronouns"] = PRONOUNS[form]
    row = create_character(str(folder), npc.get("name"), fields, str(npc.get("notes") or "")[:4000])
    return {**row, "world_id": link["world_id"], "world_created_at": link["world_created_at"]}


def make(identifier: str, pick: Any = secrets.SystemRandom(), gender: str = "") -> Dict[str, Any]:
    """Someone the party meets. ``gender`` (feminine, masculine or neutral)
    asks for a given name in that form, where the tongue marks one; ""
    gives any, or a form drawn for them when the world gives its people
    one (world/given_forms.py)."""
    from . import scene_links
    from .gazetteer import _World
    from .lore_map import build_lore_overlay
    from .names import Language, installed_tongues
    from .tongues import specs_from_world_dir
    import numpy as np

    link = scene_links.read(identifier).get("link")
    if not link:
        raise ValueError("Link this scene to a world in Scene Studio first.")
    folder, _manifest = scene_links.world(link["world_id"])
    world = _World(str(folder))
    feature = None
    if link.get("feature_id"):
        feature = next((row for row in build_lore_overlay(str(folder))["features"]
                        if row["id"] == link["feature_id"]), None)
    city = _settlement_id(world, feature, str(folder))
    record = (world.etymology.get("cities") or {}).get(city or "", {})
    language = record.get("lang")
    if not language:
        raise ValueError("This world has no tongue to name people in.")
    from .given_forms import CAST_SHARES, cast_on, clean_form, family_forms, forms_of, in_form
    from .name_forge import taken_names
    form = clean_form(gender)
    if not form and cast_on(str(folder)):
        # The world gives its people a form: someone met is one of them.
        form = pick.choices([name for name, _share in CAST_SHARES],
                            [share for _name, share in CAST_SHARES])[0]
    # Never someone with a name the world already holds.
    taken = taken_names(str(folder))
    with installed_tongues(specs_from_world_dir(str(folder))):
        speaker = Language(language, pick.randrange(2 ** 31))
        forms = forms_of(language, speaker.spec, family_forms(str(folder)).get(language))
        form = form if forms.get("marks") else ""
        made = None
        for _attempt in range(40):
            rng = np.random.default_rng(pick.randrange(2 ** 31))
            drafted = in_form(speaker, rng, speaker.draft(rng, "person"), form, forms)
            if drafted and drafted[1].casefold() not in taken:
                made = speaker.record("person", drafted)
                break
        if made is None:
            form = ""
            made = speaker.compose(np.random.default_rng(pick.randrange(2 ** 31)), "person")
    # The realm whose settlements include this one (world_lore.json
    # realm_settlements: realm id -> [{id, name}]).
    held = world.lore.get("realm_settlements") or {}
    realm = next((row for row in world.lore.get("realms") or []
                  if any(str(item.get("id")) == city for item in held.get(row.get("id"), []) or []
                         if isinstance(item, dict))), None)
    culture = next((row for row in world.lore.get("cultures") or []
                    if realm and row.get("id") == realm.get("culture_id")), None)
    from .settlement_faith import settlement_faiths
    faith = settlement_faiths(world.lore).get(city) or _faith(world.lore, realm, pick)
    river = bool(feature and feature.get("category") in ("ports",))
    settled = bool(feature and feature.get("category") in ("settlements", "capitals", "ports", "markets"))
    roles = ROLES["settled"] if settled else ROLES["wild"]
    if river:
        roles = roles + ROLES["river"]
    return {
        "name": str(made.get("name") or ""),
        "say": made.get("say") or "",
        "meaning": " + ".join(str(root.get("meaning")) for root in made.get("roots") or [] if root.get("meaning")),
        "people": (culture or {}).get("demonym") or "",
        "realm": (realm or {}).get("name") or "",
        "home": record.get("name") or "",
        "role": pick.choice(roles),
        "manner": pick.choice(MANNERS),
        "want": pick.choice(WANTS),
        "form": form,
        "faith": faith,
    }
