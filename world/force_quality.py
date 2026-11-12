"""How good a saved regiment or fleet is: raw levies, regulars, veterans or elite.

The saved military lore records what a force is made of, never how good it
is, and the battle simulator (world/battle_sim.py ``QUALITY``) needs a
quality for every contingent. This module reads one from what is already
saved, on every read, and never writes it anywhere: the military lore stays
as the author left it, and the game master can still choose another quality
for any battle.

The rule, in two steps on the ladder raw → regular → veteran → elite:

1. **What the force is** sets where it starts.

   * A **levy** starts as raw levies: its name says so (levy, militia,
     muster, fyrd, conscripts, peasants), or it alone holds more men than its
     realm's whole suggested standing budget (``military_reference``,
     world/regiments.py), so most of it must have been mustered.
   * A **guard** starts as elite: its name says so (guard, household, royal,
     bodyguard, companions, elite) and it holds at most
     :data:`GUARD_MAX_SHARE` of its realm's soldiers. A "guard" holding more
     is the realm's main army, and starts as regulars.
   * Every other regiment, and every fleet, is a standing force: regulars.

2. **The realm's recent past**, read from the world's Living History run
   when it has a current one, moves it one step each, never past raw or
   elite. "Recent" is counted back from the run's last year (or the year the
   realm ended), the latest the world's history goes.

   * Its last war in :data:`RECENT_WAR_YEARS`, won or held: one step up
     ("fought in the Varn war, 1220–1224"). A war it lost gives no step: the
     survivors of a defeat are not counted veterans.
   * Its technology at least :data:`TECH_EDGE` steps above the median living
     realm's: one step up; as far below it: one step down.
   * A famine in its last :data:`RECENT_FAMINE_YEARS`: one step down.

Without a Living History run, or with one made before the world last
changed, the type alone decides, and the answer says so.
"""
from __future__ import annotations

import os
import statistics
from typing import Any, Dict, List, Mapping, Optional

from .manifest import read_json
from .ui_text import Figure, Joined, Text, messages

LADDER = ("raw", "regular", "veteran", "elite")
LABELS = {"raw": "Raw levies", "regular": "Regulars", "veteran": "Veterans", "elite": "Elite"}
#: Name words that make a force a levy, or a guard (whole words, any case).
LEVY_WORDS = ("levy", "levies", "militia", "militias", "muster", "fyrd", "conscripts", "peasants")
GUARD_WORDS = ("guard", "guards", "household", "royal", "bodyguard", "companions", "elite")
#: A guard is a picked part of its realm's army: at most this share of the
#: soldiers in its realm's saved armies.
GUARD_MAX_SHARE = 0.5
#: A war ended this many years before the realm's last year still has its
#: soldiers in the ranks: about a generation of service.
RECENT_WAR_YEARS = 25
#: A famine this recent still thins and weakens the ranks.
RECENT_FAMINE_YEARS = 10
#: Technology steps above (or below) the median living realm that make a
#: force better (or worse) armed and fed.
TECH_EDGE = 2
WAR_KINDS = ("war", "conquest", "annexation", "revolt")
RUN_FILE = "history_run.json"


def _words(text: Any) -> set:
    return set("".join(ch if ch.isalpha() else " " for ch in str(text or "").lower()).split())


def _total(row: Mapping[str, Any]) -> int:
    from .regiments import total
    try:
        return total(row.get("kind"), row.get("units") or {})
    except (TypeError, ValueError):
        return 0


def _years(start: int, end: Optional[int]) -> str:
    return f"{start}–{end}" if end is not None and end > start else f"{start}"


def kind_of(row: Mapping[str, Any], lore: Mapping[str, Any]) -> Dict[str, Any]:
    """What the force is (levy, standing or guard), its starting quality and why."""
    realm_id = str(row.get("realm_id") or "")
    if row.get("kind") == "fleet":
        return {"type": "standing", "quality": "regular", "reason": Text("a standing fleet")}
    words = _words(row.get("name")) | _words(str(row.get("template") or "").replace("{}", ""))
    men = _total(row)
    budget = (((lore.get("military_reference") or {}).get("realms") or {}).get(realm_id) or {}).get("personnel_budget")
    if words & set(LEVY_WORDS):
        return {"type": "levy", "quality": "raw", "reason": Text("a levy")}
    if isinstance(budget, (int, float)) and budget > 0 and men > budget:
        return {"type": "levy", "quality": "raw",
                "reason": Text("a levy: {men} men, more than its realm's whole standing budget of {budget}",
                               men=Figure(men, ","), budget=Figure(int(budget), ","))}
    if words & set(GUARD_WORDS):
        armies = sum(_total(other) for other in lore.get("regiments") or []
                     if isinstance(other, Mapping) and other.get("kind") == "army"
                     and str(other.get("realm_id") or "") == realm_id)
        share = men / armies if armies else 1.0
        if share <= GUARD_MAX_SHARE:
            return {"type": "guard", "quality": "elite", "reason": Text("its realm's guard")}
        return {"type": "standing", "quality": "regular",
                "reason": Text("its realm's main army: {share} of its soldiers, not a picked guard",
                               share=f"{share:.0%}")}
    return {"type": "standing", "quality": "regular", "reason": Text("a standing regiment")}


def history_of(run: Mapping[str, Any], realm_id: str) -> Optional[List[Dict[str, Any]]]:
    """The steps a Living History run gives a realm's forces: [{step, reason}], or None if it never knew it."""
    realms = [row for row in run.get("realms") or [] if isinstance(row, Mapping)]
    index = next((i for i, row in enumerate(realms) if str(row.get("id")) == realm_id), None)
    if index is None:
        return None
    realm = realms[index]
    params = run.get("params") or {}
    try:
        last = int(params["start_year"]) + int(params["span"]) - 1
    except (KeyError, TypeError, ValueError):
        last = max((int(row.get("end_year") or row.get("year") or 0) for row in run.get("events") or []), default=0)
    if isinstance(realm.get("ended"), int):
        last = min(last, realm["ended"])
    names = {str(row.get("id")): str(row.get("name") or row.get("id")) for row in realms}
    events = [row for row in run.get("events") or [] if isinstance(row, Mapping)
              and realm_id in [str(r) for r in row.get("realms") or []]
              and int(row.get("year") or 0) <= last]
    steps: List[Dict[str, Any]] = []

    wars = [row for row in events if row.get("kind") in WAR_KINDS
            and int(row.get("end_year") or row["year"]) >= last - RECENT_WAR_YEARS]
    if wars:
        war = max(wars, key=lambda row: (int(row.get("end_year") or row["year"]), int(row["year"])))
        years = _years(int(war["year"]), war.get("end_year"))
        if war.get("kind") == "revolt":
            steps.append({"step": 1, "reason": Text("put down a revolt, {years}", years=years)})
        else:
            other = next((names.get(str(r), str(r)) for r in war.get("realms") or [] if str(r) != realm_id), "")
            # "the Varn war"; a longer name reads "the war with the Empire of Tonoryu".
            name = (Text("the {realm} war", realm=other) if other and " " not in other
                    else Text("the war with the {realm}", realm=other)
                    if " of " in other and not other.lower().startswith("the ")
                    else Text("the war with {realm}", realm=other) if other else Text("a war"))
            if str(war.get("loser")) == realm_id:
                # A defeat gives no veterans' step; the docs say why.
                steps.append({"step": 0, "reason": Text("lost {war}, {years}", war=name, years=years)})
            else:
                steps.append({"step": 1, "reason": Text("fought in {war}, {years}", war=name, years=years)})

    levels = ((run.get("stats") or {}).get("technology") or [])
    if levels and isinstance(levels[-1], list) and len(levels[-1]) == 2:
        row = levels[-1][1] or []
        living = [int(v) for v in row if isinstance(v, (int, float))]
        mine = next((entry[1][index] for entry in reversed(levels)
                     if isinstance(entry, list) and len(entry) == 2 and index < len(entry[1] or [])
                     and isinstance(entry[1][index], (int, float))), None)
        if living and mine is not None:
            median = statistics.median(living)
            edge = int(mine) - median
            if edge >= TECH_EDGE:
                steps.append({"step": 1, "reason": Text("its realm's technology (step {step}) is ahead of "
                                                        "most realms' (step {median})",
                                                        step=int(mine), median=f"{median:g}")})
            elif edge <= -TECH_EDGE:
                steps.append({"step": -1, "reason": Text("its realm's technology (step {step}) is behind "
                                                         "most realms' (step {median})",
                                                         step=int(mine), median=f"{median:g}")})

    famines = [row for row in events if row.get("kind") == "famine" and int(row["year"]) >= last - RECENT_FAMINE_YEARS]
    if famines:
        steps.append({"step": -1, "reason": Text("famine in {year}",
                                                 year=max(int(row['year']) for row in famines))})
    return steps


def derive(row: Mapping[str, Any], lore: Mapping[str, Any], run: Optional[Mapping[str, Any]],
           note: str = "", memo: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A saved force's quality, the reasons it is that, and where they came from.

    ``run`` is the world's current Living History run, or None; ``note`` says
    why there is none. ``memo`` keeps each realm's reading across its forces.
    """
    start = kind_of(row, lore)
    realm_id = str(row.get("realm_id") or "")
    memo = {} if memo is None else memo
    if run is not None and realm_id not in memo:
        memo[realm_id] = history_of(run, realm_id)
    history = memo.get(realm_id) if run is not None else None
    if run is not None and history is None:
        note = Text("Living History does not know this realm: read from its type alone.")
    elif history == []:
        note = Text("Living History: no recent war or famine, and technology level with most realms.")
    steps = history or []
    rung = LADDER.index(start["quality"]) + sum(step["step"] for step in steps)
    quality = LADDER[max(0, min(len(LADDER) - 1, rung))]
    # A standing force (regulars) says only what moved it, when anything did.
    plain = start["type"] == "standing"
    reasons = ([] if plain and steps else [start["reason"]]) + [step["reason"] for step in steps]
    found = {"quality": quality, "label": Text(LABELS[quality]), "type": start["type"],
             "reasons": reasons,
             "text": Text("{quality} ({reasons})", quality=Text(LABELS[quality]), reasons=Joined(reasons, "; ")),
             "basis": "living_history" if history is not None else "type", "note": note}
    # The English is what the force's details read; the sidecar says it in
    # the reader's language (world/ui_text.py).
    said = messages(found, ("label", "text", "note"))
    if said is not None:
        found["i18n"] = said
    return found


def current_run(world_dir: str) -> Dict[str, Any]:
    """The world's Living History run if it is current: {run, note}."""
    run = read_json(os.path.join(world_dir, RUN_FILE), None)
    if not isinstance(run, Mapping):
        return {"run": None, "note": Text("No Living History run: read from its type alone.")}
    try:
        from .history_ground import saved_fingerprint
        current = saved_fingerprint(world_dir) == run.get("fingerprint")
    except Exception:  # noqa: BLE001 - an unreadable world reads as changed
        current = False
    if not current:
        return {"run": None, "note": Text("Living History was run before this world last changed; "
                                          "run it again to read its wars. Read from its type alone.")}
    return {"run": run, "note": ""}
