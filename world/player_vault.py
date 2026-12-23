"""A campaign's Compendium for its players: an Obsidian vault of what the party knows.

The author's vault holds everything the world knows, story material included.
A game master handing lore to players wants what the party could know, and
nothing that spoils a secret. A player vault is built from one campaign, by
the rules its player view already applies:

* the lands, seas, ranges, rivers, lakes, deserts, continents, realms,
  cultures and tongues of the world are public geography and appear;
* a town appears when the campaign shows it on the map (its category is
  visible), and a place of power or an author landmark only once the
  campaign has revealed it;
* a character the author has written a page for appears only once the party
  has met them (``known_characters``: revealed in the campaign, or on a
  token the players can see), and then by name alone, since a character's
  page is the author's working notes; the token sheet uses the same rule;
* each page is the place's dossier without its story material, and without
  any line that names a place the players have not been shown;
* no manuscripts or game-master summaries, and of the author's notes and
  imported lore only the pages they chose to share with the players, each
  without its secret blocks (world/lore_scope.py ``split_secrets``).

Pages link to each other with ``[[wiki links]]`` only where both ends are in
the vault, so a link never leads to a page the players do not have.
"""

from __future__ import annotations

import io
import os
import json
import re
import zipfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

from .gazetteer import build_gazetteer_entry, build_gazetteer_index, bulk_world
from .lore_map import build_lore_overlay
from .player_handout import _campaign, campaign_features, visible
from .windows_safe import windows_safe_name

#: Kinds that are public geography: always in a player vault.
PUBLIC_KINDS = ("continents", "oceans", "waters", "lands", "ranges", "rivers", "lakes",
                "deserts", "biomes", "realms", "cultures", "tongues")
#: Kinds that are in a vault only when the campaign shows the place on the map.
SHOWN_KINDS = ("cities", "regionplaces", "powers")
#: How a campaign reveals a character: their Compendium entry's id, as the
#: gazetteer writes it, in ``revealed_feature_ids``.
CHARACTER_PREFIX = "characters:"
#: Folder per kind, in the order the index lists them.
FOLDERS = {"realms": "Realms", "cities": "Settlements", "regionplaces": "Settlements", "powers": "Places of power",
           "continents": "Continents", "lands": "Lands", "ranges": "Mountain ranges",
           "rivers": "Rivers", "lakes": "Lakes", "deserts": "Deserts", "waters": "Seas",
           "oceans": "Oceans", "biomes": "Biomes", "cultures": "Cultures", "tongues": "Tongues",
           "characters": "Characters"}


def known_characters(world_dir: str, campaign: Mapping[str, Any]) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The character pages the party knows of, and the ones it does not.

    A character is known once the campaign has revealed them (their Compendium id,
    ``characters:<page>``, in ``revealed_feature_ids``) or once they stand on
    the table as a token the players can see, by their name or an alias.
    """
    try:
        from .manuscript.characters import list_characters
        people = list_characters(world_dir)
    except (OSError, ValueError, KeyError):
        return [], []
    revealed = set(campaign.get("revealed_feature_ids") or [])
    on_table = {str(token.get("name") or "").strip().casefold()
                for token in campaign.get("tokens") or [] if token.get("player_visible", True)}
    known, unknown = [], []
    for person in people:
        names = [person.get("name"), *(person.get("aliases") or [])]
        met = (f"{CHARACTER_PREFIX}{person['id']}" in revealed
               or any(str(name).strip().casefold() in on_table for name in names if name))
        (known if met else unknown).append(person)
    return known, unknown


def _file_name(name: str, kind: str = "") -> str:
    """A page's file name: what Obsidian links by, and what Windows can hold
    (a realm called Aux is ``Aux (Realm)``)."""
    cleaned = re.sub(r'[\\/:*?"<>|#^\[\]]+', " ", str(name)).strip().rstrip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)[:120].rstrip(" .")
    return windows_safe_name(cleaned, f" ({kind})" if kind else "_") or "Untitled"


def _entries(world_dir: str, campaign: Mapping[str, Any]) -> tuple[List[Dict[str, Any]], Set[str]]:
    """The gazetteer entries the party knows, and the names it must not see."""
    from .campaign_fog import visible as unfogged
    overlay = build_lore_overlay(world_dir)
    radius_km = float((overlay.get("planet") or {}).get("radius_km") or 6371.0)
    shown: Set[str] = set()
    hidden_names: Set[str] = set()
    for feature in campaign_features(overlay, campaign):
        # A place still under the campaign's fog is as unknown as a secret.
        if visible(feature, campaign) and unfogged(campaign.get("fog"), float(feature["lon"]),
                                                    float(feature["lat"]), radius_km):
            shown.add(str(feature["id"]))
        elif feature.get("category") in ("wonders", "story_pins") and feature.get("name"):
            hidden_names.add(str(feature["name"]))
    kept = []
    index = build_gazetteer_index(world_dir).get("entries") or []
    from .region_share import home_map, own_places
    if home_map(world_dir) is not None:
        # A region world's vault holds its region: the towns the players are
        # shown, and the seas, rivers and peoples that lie in it.
        shown |= {row["id"] for row in own_places(world_dir)
                  if visible(row, campaign) and unfogged(campaign.get("fog"), row["lon"], row["lat"], radius_km)}
        index = [entry for entry in index if entry.get("in_region") is not False and entry.get("kind") != "cities"]
    for entry in index:
        kind = entry.get("kind")
        if kind in PUBLIC_KINDS:
            kept.append(entry)
        elif kind in SHOWN_KINDS:
            if str(entry["id"]).split(":", 1)[-1] in shown:
                kept.append(entry)
            elif kind == "powers":
                hidden_names.add(str(entry.get("name") or ""))
    met, strangers = known_characters(world_dir, campaign)
    met_ids = {f"{CHARACTER_PREFIX}{person['id']}" for person in met}
    kept += [entry for entry in index if entry.get("kind") == "characters" and entry["id"] in met_ids]
    # A line naming someone the party has not met gives them away.
    for person in strangers:
        hidden_names.update(str(name) for name in [person.get("name"), *(person.get("aliases") or [])] if name)
    return kept, {name for name in hidden_names if len(name) >= 3}


def _mentions(text: str, names: Iterable[str]) -> bool:
    return any(name in text for name in names)


def page(dossier: Mapping[str, Any], included: Mapping[str, str],
         hidden_names: Set[str]) -> str:
    """One place as Markdown: its dossier without story material or secrets."""
    kind = str(dossier.get("kind_label") or dossier.get("kind") or "Place")
    location = dossier.get("location") or {}
    front = ["---", f"kind: {json.dumps(kind, ensure_ascii=False)}"]
    if location.get("lat") is not None and location.get("lon") is not None:
        front.append(f"location: [{location['lat']}, {location['lon']}]")
    front.append("---")
    lines = front + ["", f"# {dossier.get('name') or 'Untitled'}", ""]
    said = dossier.get("pronunciation") or {}
    if said.get("say"):
        gloss = f" — “{said['gloss']}”" if said.get("gloss") else ""
        lines += [f"*{said['say']}*{gloss}", ""]
    for section in dossier.get("sections") or []:
        # Story material is the GM's, and so is what a realm has under arms;
        # the author's books, imported notes and filed lore are the author's.
        if str(section.get("id") or "").startswith("story") or section.get("id") in (
                "armies", "books", "imported", "lore", "campaigns", "secrets"):
            continue
        facts = [fact for fact in section.get("facts") or []
                 if fact.get("value") not in (None, "")
                 and not _mentions(f"{fact.get('label', '')} {fact.get('value', '')}", hidden_names)]
        if not facts:
            continue
        lines += [f"## {section.get('title') or 'Notes'}", ""]
        lines += [f"- **{fact.get('label', '')}:** {fact['value']}" for fact in facts]
        lines.append("")
    related = [row for row in dossier.get("related") or [] if row.get("id") in included]
    if related:
        lines += ["## Related", ""]
        lines += [f"- {row.get('relation') or 'related'}: [[{included[row['id']]}]]" for row in related]
        lines.append("")
    neighbours = [row for row in dossier.get("neighbours") or [] if row.get("id") in included]
    if neighbours:
        lines += ["## Neighbours", ""]
        for row in neighbours:
            reach = ", ".join(part for part in (
                f"{row['distance_km']:,} km" if isinstance(row.get("distance_km"), (int, float)) else "",
                str(row.get("bearing") or "")) if part)
            lines.append(f"- [[{included[row['id']]}]]" + (f" — {reach}" if reach else ""))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


#: The folder the pages of the author's lore shared with the players go in.
SHARED_FOLDER = "Lore"
_WIKI_LINK = re.compile(r"(!?)\[\[([^\]|#]+)(#[^\]|]*)?(?:\|([^\]]*))?\]\]")


def shared_lore(world_dir: str) -> List[Dict[str, Any]]:
    """The pages of the author's lore they chose to share with the players."""
    from .lore_scope import catalog
    try:
        rows = catalog(world_dir, text=True)["entries"]
    except (OSError, ValueError, KeyError):
        return []
    return [row for row in rows if row.get("players")]


def player_text(text: Any, hidden_names: Set[str]) -> str:
    """The author's words as a player may read them: no front matter, no
    secret block, and no paragraph that names a place the party has not been
    shown or someone it has not met."""
    from .lore_scope import split_secrets
    body = re.sub(r"^---\n.*?\n---\n", "", split_secrets(text)[0], flags=re.S)
    return "\n\n".join(part for part in body.split("\n\n")
                       if not _mentions(_WIKI_LINK.sub(lambda m: f"{m[2]} {m[4] or ''}", part), hidden_names))


def player_value(value: Any, hidden_names: Set[str]) -> Any:
    """A filed page's own fields for the players: each row of a list that
    names something hidden is left out, and any other such field is blank."""
    if isinstance(value, str):
        return "" if _mentions(value, hidden_names) else value
    if isinstance(value, Mapping):
        kept = {}
        for key, item in value.items():
            # The field's own name is read by the players, as its value is.
            if isinstance(key, str) and _mentions(key, hidden_names):
                continue
            kept[key] = player_value(item, hidden_names)
        return kept
    if isinstance(value, (list, tuple)):
        def named(row):
            words = row.get("name") or row.get("title") if isinstance(row, Mapping) else row
            return isinstance(words, str) and _mentions(words, hidden_names)
        return [player_value(row, hidden_names) for row in value if not named(row)]
    return value


def hidden_names(world_dir: str, campaign: Mapping[str, Any]) -> Set[str]:
    """The names a campaign's players must not read."""
    return _entries(world_dir, campaign)[1]


def shared_page(row: Mapping[str, Any], links: Mapping[str, str], hidden_names: Set[str]) -> str:
    """One shared lore page as the players read it.

    Its secrets are left out, and so is any paragraph that names a place the
    party has not been shown or someone it has not met. A link stays a link
    only to a page the vault holds; any other reads as its words.
    """
    body = player_text(row.get("text") or "", hidden_names)
    body = re.sub(r"^\s*#{1,6}\s+[^\n]*\n?", "", body, count=1)
    known = {name.split("|", 1)[0].casefold() for name in links.values()}

    def link(match: "re.Match[str]") -> str:
        if match[1]:
            return ""
        target = match[2].strip()
        if target.casefold() in known:
            return match[0]
        return (match[4] or target.rsplit("/", 1)[-1]).strip()

    kept = [part.strip() for part in body.split("\n\n") if part.strip()]
    front = ["---", f"kind: {json.dumps(str(row.get('category_label') or 'Note'), ensure_ascii=False)}", "---"]
    lines = front + ["", f"# {row.get('title') or 'Untitled'}", ""]
    fields = player_value(row.get("fields") or {}, hidden_names)
    facts = [f"- **{key}:** {value}" for key, value in fields.items() if value not in (None, "")]
    if facts:
        lines += facts + [""]
    lines.append("\n\n".join(_WIKI_LINK.sub(link, part) for part in kept))
    return "\n".join(lines).rstrip() + "\n"


def build(world_dir: str, campaign_id: Optional[str] = None) -> Dict[str, Any]:
    """The vault as a zip in memory, and what went into it."""
    campaign = _campaign(world_dir, campaign_id)
    entries, hidden_names = _entries(world_dir, campaign)
    title = str(campaign.get("player_title") or "The known world")
    root = _file_name(f"{title} — player vault")
    # Two places can share a name; the second keeps its kind in its file name.
    names: Dict[str, str] = {}
    taken: Set[str] = set()
    # A link points at the file and shows the name where Windows made them differ.
    links: Dict[str, str] = {}
    for entry in entries:
        kind = entry.get('kind_label') or entry.get('kind')
        base = _file_name(entry.get("name") or entry["id"], kind)
        name = base if base.lower() not in taken else _file_name(f"{base} ({kind})")
        taken.add(name.lower())
        names[entry["id"]] = name
        plain = _file_name(entry.get("name") or entry["id"])
        links[entry["id"]] = name if base == plain else f"{name}|{plain}"
    # The author's own pages they chose to share, after the world's places.
    shared = shared_lore(world_dir)
    shared_names: Dict[str, str] = {}
    for row in shared:
        base = _file_name(row.get("title") or row["id"])
        name = base if base.lower() not in taken else _file_name(f"{base} (Lore)")
        taken.add(name.lower())
        shared_names[row["id"]] = name
    counts: Dict[str, int] = {}
    buffer = io.BytesIO()
    # Hundreds of dossiers from one reading of the world, not one each.
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive, \
            bulk_world(world_dir) as world:
        for entry in entries:
            folder = FOLDERS.get(entry.get("kind"), "Places")
            if entry.get("kind") == "characters":
                # By name alone: the page itself is the author's notes.
                archive.writestr(f"{root}/{folder}/{names[entry['id']]}.md",
                                 f'---\nkind: "Character"\n---\n\n# {entry.get("name")}\n\n'
                                 "Someone the party has met.\n")
                counts[folder] = counts.get(folder, 0) + 1
                continue
            dossier = build_gazetteer_entry(world_dir, entry["id"], world=world)
            text = page(dossier, links, hidden_names)
            arms = next((row for row in dossier.get("figures") or [] if row.get("kind") == "arms"), None)
            source = os.path.join(world_dir, str(arms.get("path") or "")) if arms else ""
            if arms and os.path.isfile(source):
                # A realm's arms travel with its page, as the vault's own file.
                image = f"Arms of {names[entry['id']]}.svg"
                with open(source, "rb") as handle:
                    archive.writestr(f"{root}/Arms/{image}", handle.read())
                heading = f"# {dossier.get('name') or 'Untitled'}\n"
                text = text.replace(heading, heading + f"\n![[{image}]]\n", 1)
            archive.writestr(f"{root}/{folder}/{names[entry['id']]}.md", text)
            counts[folder] = counts.get(folder, 0) + 1
        for row in shared:
            archive.writestr(f"{root}/{SHARED_FOLDER}/{shared_names[row['id']]}.md",
                             shared_page(row, {**links, **shared_names}, hidden_names))
            counts[SHARED_FOLDER] = counts.get(SHARED_FOLDER, 0) + 1
        index = [f"# {title}", ""]
        summary = str(campaign.get("player_summary") or "").strip()
        if summary:
            index += [summary, ""]
        index += ["What the party knows of this world. Places not yet discovered are not here.", ""]
        for kind, folder in FOLDERS.items():
            members = sorted((links[e["id"]] for e in entries if e.get("kind") == kind), key=str.lower)
            if members:
                index += [f"## {folder}", ""] + [f"- [[{name}]]" for name in members] + [""]
        if shared:
            members = sorted(shared_names.values(), key=str.lower)
            index += [f"## {SHARED_FOLDER}", ""] + [f"- [[{name}]]" for name in members] + [""]
        archive.writestr(f"{root}/Index.md", "\n".join(index).rstrip() + "\n")
        from .free_reader import build as build_reader, FILENAME
        archive.writestr(f"{root}/{FILENAME}", build_reader())
    data = buffer.getvalue()
    return {"zip": data, "bytes": len(data), "pages": len(entries) + len(shared), "folders": counts,
            "root": root, "campaign": campaign.get("id")}
