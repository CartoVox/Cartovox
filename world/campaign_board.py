"""The campaign board: a game master's plans for sessions and arcs.

A campaign keeps one board: lanes ("Ideas", "Next session", "In play",
"Done", renamed or added to as the game master likes) holding cards for
sessions, scenes, quests and hooks, people and threats. A card has its
notes, a campaign day, links to things in the world (places, story pins,
realms, regiments and fleets, journeys, Chronicle events, manuscript scenes),
an optional progress clock (a faction's plan or a threat drawing nearer, in
4, 6, 8 or 12 segments, ticked by hand, at the end of each session, or by
the world itself: while a realm is at war, or at each bad harvest at a
market, world/living_world.py) and
whether the players are shown it. Players never see a card that is not
shown to them: player mode and the player handout read `player_cards`.

The board is saved whole, inside the campaign (campaigns.json), and every
save names the revision it was made from, the way the lore overrides are
saved: a save made from an older read is refused with the board as it now
stands, so two windows never overwrite each other's plans.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, List, Mapping, Optional

from . import annotations as anno
from .ui_text import Text, kept, messages

MAX_LANES = 12
MAX_CARDS = 400
MAX_LINKS = 24
MAX_BODY = 8000
MAX_DAY = 1_000_000
CARD_KINDS = ("session", "scene", "quest", "npc", "threat")
KIND_LABELS = {"session": "Session", "scene": "Scene", "quest": "Quest or hook",
               "npc": "Person", "threat": "Threat"}
#: What a card can point at, and what each is called on the page.
LINK_KINDS = {"place": "Place", "pin": "Story pin", "realm": "Realm", "force": "Regiment or fleet",
              "journey": "Journey", "event": "Chronicle event", "scene": "Manuscript scene"}
#: How many segments a progress clock may have.
CLOCK_SEGMENTS = (4, 6, 8, 12)
#: What in the world may move a clock (world/living_world.py), and how
#: often a war moves one, in days.
DRIVER_KINDS = ("war", "famine")
WAR_EVERY_DAYS = (1, 60)
DEFAULT_LANES = (("lane_ideas", Text("Ideas")), ("lane_next", Text("Next session")),
                 ("lane_play", Text("In play")), ("lane_done", Text("Done")))

_text = anno.text


class BoardConflict(Exception):
    """A save made from an older read of the board than the one saved now."""

    def __init__(self, board: Mapping[str, Any], held: str):
        super().__init__("The campaign board changed in another window since this one read it.")
        self.board = board
        self.revision = held


def empty() -> Dict[str, Any]:
    """A new board: the four first lanes, named in the reader's language
    until the game master renames them (world/ui_text.py)."""
    lanes = [{"id": key, "title": title} for key, title in DEFAULT_LANES]
    for lane in lanes:
        lane["i18n"] = messages(lane, ("title",))
    return {"lanes": lanes, "cards": []}


def _day(value: Any) -> Optional[int]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return max(0, min(MAX_DAY, int(value)))
    except (TypeError, ValueError):
        return None


def _link(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping):
        return None
    kind, ident = _text(value.get("kind"), 20), _text(value.get("id"), 160)
    if kind not in LINK_KINDS or not ident:
        return None
    link = {"kind": kind, "id": ident, "label": _text(value.get("label"), 160) or ident}
    if kind == "event":
        link["branch"] = _text(value.get("branch"), 80) or "canon"
    if kind == "scene":
        link["book"] = _text(value.get("book"), 200)
        link["chapter"] = _text(value.get("chapter"), 200)
        if not link["book"] or not link["chapter"]:
            return None
    # A place a rebuild did not find (world/name_continuity.py): the link
    # stays to say what the card pointed at, and opens nothing.
    if value.get("released") is True:
        link["released"] = True
    return link


def _links(values: Any) -> List[Dict[str, Any]]:
    out, seen = [], set()
    for value in values if isinstance(values, list) else []:
        link = _link(value)
        key = link and (link["kind"], link["id"], link.get("book"), link.get("chapter"),
                        link.get("released", False))
        if link and key not in seen:
            seen.add(key)
            out.append(link)
        if len(out) >= MAX_LINKS:
            break
    return out


def _clock(value: Any) -> Optional[Dict[str, Any]]:
    """A card's progress clock: its segments, how many are filled, and
    whether it ticks at the end of every session."""
    if not isinstance(value, Mapping):
        return None
    try:
        segments = int(value.get("segments"))
    except (TypeError, ValueError):
        return None
    if segments not in CLOCK_SEGMENTS:
        return None
    try:
        filled = int(value.get("filled") or 0)
    except (TypeError, ValueError):
        filled = 0
    clock = {"segments": segments, "filled": max(0, min(segments, filled)),
             "session_end": bool(value.get("session_end", False))}
    driver = _driver(value.get("driver"))
    if driver:
        clock["driver"] = driver
    return clock


def _driver(value: Any) -> Optional[Dict[str, Any]]:
    """What in the world moves a clock: a realm's war (every so many days),
    or a bad harvest at a market or at any market of a realm."""
    if not isinstance(value, Mapping) or value.get("kind") not in DRIVER_KINDS:
        return None
    realm, market = _text(value.get("realm"), 40), _text(value.get("market"), 80)
    # The name the realm or market was chosen by, for the pages that say it.
    label = _text(value.get("label"), 160) or market or realm
    if value["kind"] == "war":
        if not realm:
            return None
        try:
            every = int(value.get("every_days") or 7)
        except (TypeError, ValueError):
            every = 7
        return {"kind": "war", "realm": realm, "label": label,
                "every_days": max(WAR_EVERY_DAYS[0], min(WAR_EVERY_DAYS[1], every))}
    if not realm and not market:
        return None
    return {"kind": "famine", **({"market": market} if market else {"realm": realm}), "label": label}


def tick(board: Any, card_id: Any, step: Any) -> Dict[str, Any]:
    """Fill (or empty) segments of one card's clock; the board as it now stands."""
    board = clean(board)
    card = next((row for row in board["cards"] if row["id"] == _text(card_id, 80)), None)
    if card is None:
        raise KeyError("Card not found")
    if not card["clock"]:
        raise ValueError("This card has no progress clock")
    try:
        step = int(step)
    except (TypeError, ValueError):
        raise ValueError("Tick a clock by a whole number of segments") from None
    clock = card["clock"]
    clock["filled"] = max(0, min(clock["segments"], clock["filled"] + step))
    return board


def session_end(board: Any) -> List[str]:
    """Tick every clock set to move at the end of a session; the cards ticked.

    The board is changed in place, as the session that ends changes it."""
    ticked = []
    for card in board.get("cards") or []:
        clock = card.get("clock")
        if clock and clock.get("session_end") and clock["filled"] < clock["segments"]:
            clock["filled"] += 1
            ticked.append(card["title"])
    return ticked


def driver_text(clock: Optional[Mapping[str, Any]]) -> str:
    """What moves a clock, in a few words for the game master's pages."""
    driver = (clock or {}).get("driver")
    if not driver:
        return ""
    if driver["kind"] == "war":
        return Text("moves every {count} days while {realm} is at war", count=driver["every_days"],
                    realm=driver["label"])
    return Text("moves at each bad harvest in {where}", where=driver["label"])


def clock_text(clock: Optional[Mapping[str, Any]]) -> str:
    if not clock:
        return ""
    text = f"{clock['filled']}/{clock['segments']}"
    return text + (" (full)" if clock["filled"] >= clock["segments"] else "")


def _card(value: Mapping[str, Any], lanes: Iterable[str]) -> Dict[str, Any]:
    kind = _text(value.get("kind"), 20)
    lane = _text(value.get("lane"), 80)
    lanes = list(lanes)
    return {
        "id": _text(value.get("id"), 80) or anno.identifier("card"),
        # A card whose lane was removed waits in the first one.
        "lane": lane if lane in lanes else lanes[0],
        "kind": kind if kind in CARD_KINDS else "scene",
        "title": _text(value.get("title"), 160) or "Untitled card",
        # The game master's notes, plain text or Markdown as the notes are
        # everywhere else; players read them only on a card shown to them.
        "body": str(value.get("body") or "").replace("\r\n", "\n").strip()[:MAX_BODY],
        # A campaign day, as the clock counts them (0 is the first day).
        "day": _day(value.get("day")),
        "player_visible": bool(value.get("player_visible", False)),
        "links": _links(value.get("links")),
        "clock": _clock(value.get("clock")),
    }


def clean(value: Any) -> Dict[str, Any]:
    """The board as saved: bounded, every card in a lane that exists."""
    if not isinstance(value, Mapping):
        return empty()
    lanes, seen = [], set()
    for row in value.get("lanes") if isinstance(value.get("lanes"), list) else []:
        if not isinstance(row, Mapping):
            continue
        lane_id = _text(row.get("id"), 80) or anno.identifier("lane")
        if lane_id in seen:
            continue
        seen.add(lane_id)
        lane = {"id": lane_id, "title": _text(row.get("title"), 60) or "Lane"}
        said = kept({**row, "title": lane["title"]}, ("title",))
        if said:
            lane["i18n"] = said
        lanes.append(lane)
        if len(lanes) >= MAX_LANES:
            break
    if not lanes:
        lanes = empty()["lanes"]
    ids = [lane["id"] for lane in lanes]
    cards, seen = [], set()
    for row in value.get("cards") if isinstance(value.get("cards"), list) else []:
        if not isinstance(row, Mapping):
            continue
        card = _card(row, ids)
        if card["id"] in seen:
            continue
        seen.add(card["id"])
        cards.append(card)
        if len(cards) >= MAX_CARDS:
            break
    # Cards are kept lane by lane, in each lane's order.
    cards.sort(key=lambda card: ids.index(card["lane"]))
    return {"lanes": lanes, "cards": cards}


def revision(board: Any) -> str:
    """What a save names: the hash of the board as it would be saved."""
    text = json.dumps(clean(board), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def save(campaign: Dict[str, Any], board: Any, made_from: Any) -> None:
    """Replace the campaign's board, if the save was made from the board saved now."""
    if not isinstance(made_from, str) or not made_from:
        raise ValueError("This save did not say which saved board it changes. "
                         "Reload the campaign and make the change again.")
    held = revision(campaign.get("board"))
    if made_from != held:
        raise BoardConflict(clean(campaign.get("board")), held)
    if not isinstance(board, Mapping):
        raise ValueError("Send the whole board")
    campaign["board"] = clean(board)


def _date(card_day: Optional[int], date_label) -> str:
    if card_day is None:
        return ""
    return date_label(card_day) if date_label else f"Day {card_day + 1}"


def player_cards(board: Any, date_label=None) -> List[Dict[str, Any]]:
    """The cards the players are shown, lane by lane: no links, no hidden
    card, never a secret block of a card that is shown (world/lore_scope.py
    ``split_secrets``), and never what in the world moves a clock."""
    from .lore_scope import split_secrets
    board = clean(board)
    titles = {lane["id"]: lane["title"] for lane in board["lanes"]}
    return [{"lane": titles[card["lane"]], "title": card["title"], "kind": KIND_LABELS[card["kind"]],
             "date": _date(card["day"], date_label), "body": split_secrets(card["body"])[0].strip(),
             **({"clock": {key: value for key, value in card["clock"].items() if key != "driver"}}
                if card["clock"] else {})}
            for card in board["cards"] if card["player_visible"]]


def markdown(campaign: Mapping[str, Any], date_label=None, world_name: str = "") -> str:
    """The whole board for the game master, as a Markdown page."""
    board = clean(campaign.get("board"))
    name = str(campaign.get("name") or "Campaign")
    lines = [f"# {name}: campaign board", ""]
    about = [part for part in (world_name, str(campaign.get("clock_label") or "")) if part]
    if about:
        lines += [" · ".join(about), ""]
    lines += ["Game master's copy: every card, including the ones players are not shown.", ""]
    for lane in board["lanes"]:
        cards = [card for card in board["cards"] if card["lane"] == lane["id"]]
        lines += [f"## {lane['title']}", ""]
        if not cards:
            lines += ["No cards.", ""]
        for card in cards:
            facts = [KIND_LABELS[card["kind"]], _date(card["day"], date_label),
                     "shown to players" if card["player_visible"] else "GM only",
                     f"clock {clock_text(card['clock'])}" if card["clock"] else "",
                     driver_text(card["clock"])]
            lines += [f"### {card['title']}", "", "*" + " · ".join(fact for fact in facts if fact) + "*", ""]
            if card["body"]:
                lines += [card["body"], ""]
            if card["links"]:
                lines += ["Linked:", ""]
                lines += [f"- {LINK_KINDS[link['kind']]}: {link['label']}"
                          + (" (not found when the world was rebuilt)" if link.get("released") else "")
                          for link in card["links"]]
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"
