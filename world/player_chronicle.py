"""A player-facing chronicle: the history a game master can hand to the table.

The Chronicle in Write is the game master's working history: proposals, causes,
measured evidence and every event. This booklet is the other reading: the
eras, their summaries, the realms and peoples, and the wars, plagues and
famines a player could know, with hidden and GM-only material left out.

It reads the same saved ``historical_map.json`` as the Chronicle. A campaign
may narrow it: events written by play appear only when that campaign shows
the battle, border or news to its players. Author-written secret blocks are
removed with world/lore_scope.split_secrets. Nothing here changes the world.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from .manifest import load_manifest
from .print_text import markdown_pdf

#: Fields an author or a campaign uses to keep a Chronicle entry private.
PRIVATE_KEYS = ("hidden", "gm_only", "gmOnly", "private", "spoiler")


def _truth(value: Any) -> bool:
    return value is True or str(value).strip().lower() in {"true", "yes", "1", "hidden", "gm", "gm_only", "private"}


def _is_private(row: Mapping[str, Any]) -> bool:
    if any(_truth(row.get(key)) for key in PRIVATE_KEYS):
        return True
    if row.get("player_visible") is False:
        return True
    return str(row.get("visibility") or "").strip().lower() in {"hidden", "gm", "gm_only", "private"}


def _campaign(world_dir: str, campaign_id: Optional[str]) -> Optional[Mapping[str, Any]]:
    try:
        from .campaign import load_campaigns
        data = load_campaigns(world_dir)
        wanted = str(campaign_id or data.get("active_id") or "")
        return next((row for row in data.get("campaigns") or [] if str(row.get("id")) == wanted), None)
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _play_visible(event: Mapping[str, Any], campaign: Optional[Mapping[str, Any]]) -> bool:
    """Whether a play-written event is one this campaign has revealed."""
    source = str(event.get("source_event_id") or "")
    if not source.startswith("play:"):
        return True
    if campaign is None:
        return False
    prefix = f"play:{campaign.get('id')}:"
    if not source.startswith(prefix):
        return False
    tail = source[len(prefix):]
    if tail.startswith("battle:"):
        battle_id = tail.split(":", 1)[1]
        battle = next((row for row in campaign.get("battles") or []
                       if str(row.get("id")) == battle_id), None)
        return bool(battle and battle.get("player_visible"))
    if tail.startswith("news:"):
        news_id = tail.split(":", 1)[1]
        return any(str(row.get("id")) == news_id
                   for row in (campaign.get("living") or {}).get("revealed") or [])
    if tail.startswith("conquest:"):
        change_id = tail.split(":", 1)[1]
        change = next((row for row in campaign.get("territory") or []
                       if str(row.get("id")) == change_id), None)
        return bool(change and change.get("player_visible", True))
    # A play event with a kind this booklet does not know is still private
    # unless the campaign has a visible record of it.
    return False


def _public_text(value: Any) -> str:
    from .lore_scope import without_secrets
    return " ".join(without_secrets(value).split())


def _event_rows(era: Mapping[str, Any], campaign: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    rows = []
    for event in era.get("events") or []:
        if not isinstance(event, Mapping):
            continue
        if _is_private(event) or event.get("canon_status") == "generated_proposal":
            continue
        if not _play_visible(event, campaign):
            continue
        title = _public_text(event.get("title") or "")
        description = _public_text(event.get("description") or "")
        participants = [_public_text(name) for name in event.get("participants") or []]
        participants = [name for name in participants if name]
        if not title and not description:
            continue
        rows.append({"title": title or "An event", "description": description,
                     "participants": participants, "year": event.get("year"),
                     "end_year": event.get("end_year"), "type": event.get("type") or "other"})
    rows.sort(key=lambda row: (0 if row["year"] is None else row["year"], row["title"]))
    return rows


def contents(world_dir: str, campaign_id: Optional[str] = None) -> Dict[str, Any]:
    """The booklet's eras and public events."""
    from .historical_maps import load_historical_map
    data = load_historical_map(world_dir)
    campaign = _campaign(world_dir, campaign_id)
    eras = []
    for era in data.get("eras") or []:
        if not isinstance(era, Mapping) or _is_private(era):
            continue
        rows = _event_rows(era, campaign)
        summary = _public_text(era.get("summary") or "")
        if not rows and not summary:
            continue
        eras.append({"title": _public_text(era.get("title") or "") or "An era",
                     "year_label": _public_text(era.get("year_label") or ""),
                     "summary": summary, "events": rows})
    manifest = load_manifest(world_dir) or {}
    return {"world": str(manifest.get("name") or "The world"),
            "campaign": str(campaign.get("id") or "") if campaign else "",
            "campaign_name": str(campaign.get("player_title") or campaign.get("name") or "") if campaign else "",
            "eras": eras}


def markdown(book: Mapping[str, Any]) -> str:
    """The player chronicle as the plain Markdown print_text reads."""
    title = f"{book['world']} — A player chronicle"
    lines = [f"# {title}", "", "*The history the people of this world would know.*", ""]
    if not book["eras"]:
        lines += ["No public history has been written yet.", ""]
        return "\n".join(lines).rstrip() + "\n"
    for era in book["eras"]:
        heading = era["title"] + (f" · {era['year_label']}" if era["year_label"] else "")
        lines += [f"## {heading}", ""]
        if era["summary"]:
            lines += [era["summary"], ""]
        for event in era["events"]:
            line = f"- **{event['title']}**"
            if event["description"]:
                line += f" — {event['description']}"
            if event["participants"]:
                line += f" *({', '.join(event['participants'])})*"
            lines.append(line)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def pdf(world_dir: str, campaign_id: Optional[str] = None, *, paper: str = "a4",
        title: str = "") -> bytes:
    """The player chronicle as a PDF, using the shared print-text pages."""
    book = contents(world_dir, campaign_id)
    return markdown_pdf(markdown(book), title=title or f"{book['world']} — A player chronicle",
                        paper=paper)
