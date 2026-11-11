"""Scenario diagnostics in the style of ``world/health.py``.

These are deliberately broad product-design bands for an agrarian-inspired
fictional history. They measure runaway growth, churn and event frequency;
they have not been fitted to a historical dataset. Passing does not validate
Earth-like realism, political causality or a world's particular technology.
Pins are checked separately as explicit author constraints.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

from .ui_text import signed_figure

SCHEMA_VERSION = 1


def _band(value: float, lo: float, hi: float, warn_lo: float, warn_hi: float) -> str:
    if lo <= value <= hi:
        return "pass"
    if warn_lo <= value <= warn_hi:
        return "warning"
    return "error"


def history_health(stats: Mapping[str, Sequence[Any]], events: Sequence[Mapping[str, Any]],
                   realms: Sequence[Mapping[str, Any]], pins: Sequence[Mapping[str, Any]], *,
                   span: int, initial_realms: int) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    centuries = max(span / 100.0, 1e-9)
    share = np.asarray(stats.get("max_share") or [0.0], float)
    counts = np.asarray(stats.get("realms") or [initial_realms], float)
    population = np.asarray(stats.get("population") or [1.0], float)
    transfers = np.asarray(stats.get("transfers") or [0], float)

    def add(check_id: str, status: str, title: str, message: str, evidence: Mapping[str, Any],
            expectation: str) -> None:
        checks.append({"id": check_id, "system": "History", "status": status, "title": title,
                       "message": message, "evidence": dict(evidence), "expectation": expectation})

    food = stats.get('food_budget')
    if food:
        errors = [float(row['max_relative_error']) for row in food]
        for row in food:
            values = [float(row[key]) for key in ('opening', 'production', 'need', 'consumed', 'closing', 'discarded', 'unmet')]
            if not np.isfinite(values).all() or min(values) < 0:
                errors.append(float('inf'))
                continue
            opening, production, need, consumed, closing, discarded, unmet = values
            errors.extend([abs(opening + production - consumed - closing - discarded) / max(opening + production, 1),
                           abs(need - consumed - unmet) / max(need, 1)])
        # Population/ownership changes between food steps cannot rescale stock.
        errors += [abs(float(b['opening']) - float(a['closing'])) / max(float(a['closing']), 1)
                   for a, b in zip(food, food[1:])]
        worst = max(errors) if all(np.isfinite(errors)) else float('inf')
        okay = worst <= 1e-10 and len(food) == span
        add('history.food_conservation', 'pass' if okay else 'error',
            'Food stocks balance between years and connected regions',
            f"{len(food)} annual ledgers checked; maximum relative discrepancy {worst:.2g}.",
            {'years': len(food), 'expected_years': span, 'max_relative_error': worst if np.isfinite(worst) else None},
            'Opening stock plus harvest equals consumption, closing stock and discarded surplus; regional transfers sum to zero. Relative tolerance 1e-10.')

    from .history_engine import FAMINE_LOCAL_SHARE, FAMINE_OPENING_FLOOR, LAND_BASIS
    from .history_events import people as _people
    # Shares are of the history parcels' land, which leaves lakes out, as the
    # lore's realm territory shares do; this one is of the end of the first
    # year, so it can differ from the lore's by that year's changes.
    start_share = float(share[0]) if share.size else 0.0
    early = float(share[: min(50, share.size)].max()) if share.size else 0.0
    ratio = early / max(start_share, 1e-9)
    add("history.early_empire", _band(ratio, 0.0, 1.6, 0.0, 2.2),
        "No realm balloons in the first fifty years",
        f"The largest realm held {start_share:.1%} of {LAND_BASIS} at the end of the first year and at most "
        f"{early:.1%} in the first fifty years ({ratio:.2f}×).",
        {"start_share": round(start_share, 4), "first_fifty_max_share": round(early, 4), "ratio": round(ratio, 3),
         "share_basis": LAND_BASIS},
        "Scenario guardrail: pass at 1.6× or less; a warning to 2.2×.")

    peak = float(share.max()) if share.size else 0.0
    peak_ratio = peak / max(start_share, 1e-9)
    add("history.largest_realm", _band(peak_ratio, 0.0, 2.5, 0.0, 3.5) if peak > 0.15 else "pass",
        "No realm swallows the world",
        f"The largest realm peaked at {peak:.1%} of {LAND_BASIS} ({peak_ratio:.2f}× the largest at the end of "
        "the first year).",
        {"peak_share": round(peak, 4), "ratio_to_start": round(peak_ratio, 3), "share_basis": LAND_BASIS},
        "Pass when the peak stays under 15% of the land or within 2.5× the starting largest.")

    # Realms founded during the run end too, so endings are counted against
    # every realm standing, year by year, as famines and wars are.
    ended = [row for row in realms if row.get("ended") is not None and not row.get("too_small")
             and row.get("ended") != row.get("founded")]
    from_start = sum(1 for row in ended if row.get("origin") == "world")
    born = sum(1 for row in realms if row.get("origin") != "world")
    standing = float(counts.mean()) if counts.size else float(initial_realms)
    turnover = len(ended) / max(standing, 1e-9) / centuries
    add("history.turnover", _band(turnover, 0.015, 0.4, 0.0, 0.6),
        "Realm turnover stays within the scenario range",
        f"{len(ended)} realm{'s' if len(ended) != 1 else ''} ended over {span} years ({from_start} of the "
        f"{initial_realms} at the start and {len(ended) - from_start} of the {born} founded during the run), "
        f"with {standing:.1f} standing in an average year: {turnover:.2f} endings per realm per century.",
        {"ended": len(ended), "ended_from_start": from_start, "ended_founded_in_run": len(ended) - from_start,
         "initial": initial_realms, "founded_in_run": born, "mean_standing": round(standing, 2),
         "per_realm_century": round(turnover, 3)},
        "Pass between 0.015 and 0.4 endings per realm per century, counting the realms standing each year.")

    owned_cells = max(int(stats.get("owned_parcels", [1])[0]) if isinstance(stats.get("owned_parcels"), list)
                      else int(stats.get("owned_parcels") or 1), 1)
    churn = float(transfers.sum()) / owned_cells / centuries
    add("history.border_churn", _band(churn, 0.04, 0.45, 0.01, 0.8),
        "Borders move, but not every year",
        f"Ground changed hands {int(transfers.sum())} times over {span} years: {churn:.2f} of the held "
        "provinces per century.",
        {"transfers": int(transfers.sum()), "held_parcels": owned_cells, "per_century_share": round(churn, 3)},
        "Pass between 0.04 and 0.45 of the held provinces per century.")

    final = counts[-1] if counts.size else initial_realms
    drift = final / max(initial_realms, 1)
    add("history.realm_count", _band(drift, 0.5, 1.9, 0.3, 2.6),
        "The number of realms stays in proportion",
        f"{initial_realms} realms at the start, {int(final)} at the end (low {int(counts.min())}, high {int(counts.max())}).",
        {"start": initial_realms, "end": int(final), "min": int(counts.min()), "max": int(counts.max())},
        "Pass when the end count is between half and 1.9× the start.")

    initial_population = float(stats.get('initial_population', population[0]))
    growth = ((population[-1] / max(initial_population, 1e-9)) ** (1.0 / max(span, 1)) - 1.0
              if initial_population or population[-1] else 0.)
    add("history.population", _band(growth * 100, -0.1, 0.3, -0.3, 0.6),
        "Population growth stays within the scenario range",
        f"The world's people went from {initial_population / 1e6:.0f} to {population[-1] / 1e6:.0f} million: "
        f"{signed_figure(growth * 100, 3)}% a year.",
        {"start": round(initial_population), "end": round(float(population[-1])),
         "annual_percent": round(growth * 100, 4)},
        "Pass between -0.1% and +0.3% a year on average.")

    def count(kind: str) -> int:
        return sum(1 for row in events if row.get("kind") == kind)
    realm_centuries = float(counts.mean()) * centuries if counts.size else initial_realms * centuries
    famines = count("famine") / max(realm_centuries, 1e-9)
    # What a famine is, and how much of the scenario's hunger the famines
    # tell: deaths on unclaimed ground are told by the hunger events there,
    # a realm's hunger under the threshold in every province by its lean
    # years, or by none when it killed under 0.1% of the realm
    # (history.hunger_told reconciles the four).
    small = sum(1 for row in events if row.get("kind") == "famine"
                and float(row.get("deaths_share") or 0.0) < 0.001)
    hunger = stats.get("hunger_deaths") if isinstance(stats.get("hunger_deaths"), Mapping) else {}
    total, told = float(hunger.get("total") or 0.0), float(hunger.get("in_famines") or 0.0)
    unclaimed = float(hunger.get("unclaimed") or 0.0)
    told_text = (f" Famines tell {_people(told)} of the {_people(total)} hunger deaths in the food "
                 f"ledger; {_people(unclaimed)} fell on unclaimed ground, where no realm records a famine "
                 "and hunger events tell them."
                 if total > 0 else "")
    add("history.famine", _band(famines, 0.2, 6.0, 0.05, 10.0),
        "Famine frequency stays within the scenario range",
        f"{count('famine')} famines: {famines:.2f} per realm per century. A famine is recorded when hunger kills "
        f"{FAMINE_LOCAL_SHARE:.1%} of one province's people in a year; {small} of them killed under 0.1% of "
        f"their realm.{told_text}",
        {"famines": count("famine"), "per_realm_century": round(famines, 3),
         "local_share_threshold": FAMINE_LOCAL_SHARE, "under_tenth_percent_of_realm": small,
         "hunger_deaths": round(total), "hunger_deaths_in_famines": round(told),
         "hunger_deaths_unclaimed": round(unclaimed)},
        "Pass between 0.2 and 6 per realm per century.")
    if hunger:
        # Deaths told against deaths counted: the famines', the lean years'
        # and the hunger events' own deaths against the parts of the ledger
        # they claim, and the parts against the ledger's total, which is half
        # the unmet need of the annual food budgets.
        under = float(hunger.get("under_threshold") or 0.0)
        lean_told = float(hunger.get("in_lean_years") or 0.0)
        in_famines = sum(float(row.get("deaths") or 0.0) for row in events if row.get("kind") == "famine")
        leans = [row for row in events if row.get("kind") == "lean_year"]
        in_leans = sum(float(row.get("deaths") or 0.0) for row in leans)
        lines = [row for row in events if row.get("kind") == "hunger"]
        in_lines = sum(float(row.get("deaths") or 0.0) for row in lines)
        ledger = 0.5 * sum(float(row.get("unmet") or 0.0) for row in food) if food else total
        gaps = {"famines": in_famines - told, "lean_years": in_leans - lean_told,
                "hunger_events": in_lines - unclaimed,
                "parts": told + lean_told + unclaimed + under - total, "ledger": total - ledger}
        worst = (max(abs(value) for value in gaps.values()) / max(total, 1.0)
                 if np.isfinite(list(gaps.values())).all() else float("inf"))
        reconciled = worst <= 1e-9
        add("history.hunger_told", "pass" if reconciled else "error",
            "Every hunger death is told, or said to be untold",
            (f"The food ledger's {_people(total)} hunger deaths: famines tell {_people(in_famines)}, "
             f"{len(leans)} lean year{'s' if len(leans) != 1 else ''} tell {_people(in_leans)}, "
             f"{len(lines)} hunger event{'s' if len(lines) != 1 else ''} on unclaimed ground tell "
             f"{_people(in_lines)}, and {_people(under)} fell in realms' years of hunger that killed under "
             f"{FAMINE_LOCAL_SHARE:.1%} of every province's people and under {FAMINE_OPENING_FLOOR:.1%} of the "
             "realm's, which shook no realm and no event tells."
             + ("" if reconciled else f" They do not add up: the largest gap is {worst:.2g} of the total.")),
            {"hunger_deaths": round(total), "in_famines": round(in_famines), "in_lean_years": round(in_leans),
             "lean_years": len(leans), "on_unclaimed_ground": round(in_lines),
             "hunger_events": len(lines), "under_threshold": round(under),
             "ledger_hunger_deaths": round(ledger) if np.isfinite(ledger) else None, "max_relative_gap": worst if np.isfinite(worst) else None},
            "Famine events' deaths equal the ledger's deaths in realms' famines, the lean years' those in "
            "realms' hunger under the famine threshold that killed 0.1% of the realm or more, the hunger "
            "events' those on unclaimed ground, and these with the realms' hunger under both sum to the "
            "ledger's hunger deaths (half its unmet need). Relative tolerance 1e-9.")
    plagues = count("plague") / centuries
    add("history.plague", _band(plagues, 0.2, 3.0, 0.0, 5.0),
        "Plagues spread a few times a century",
        f"{count('plague')} plagues in {span} years: {plagues:.2f} per century.",
        {"plagues": count("plague"), "per_century": round(plagues, 3)},
        "Scenario guardrail: pass between 0.2 and 3 per century.")
    wars = (count("conquest") + count("annexation")) / max(realm_centuries, 1e-9)
    add("history.war", _band(wars, 0.3, 5.0, 0.1, 8.0),
        "Border-changing wars stay within the scenario range",
        f"{count('conquest') + count('annexation')} wars changed borders: {wars:.2f} per realm per century "
        f"({count('war')} more ended with no ground changing hands).",
        {"border_wars": count("conquest") + count("annexation"), "stalemates": count("war"),
         "per_realm_century": round(wars, 3)},
        "Pass between 0.3 and 5 per realm per century.")

    broken = [row for row in pins if row.get("status") == "broken"]
    forced = [row for row in pins if row.get("status") == "held_by_pin"]
    add("history.pins", "warning" if broken else "pass",
        "Every pin held",
        (f"{len(broken)} pin{'s' if len(broken) != 1 else ''} could not hold: "
         + "; ".join(f"{row['text']} ({row.get('reason')})" for row in broken[:4])) if broken else
        (f"All {len(pins)} pins held; {len(forced)} only because the pin forced the outcome." if pins
         else "No pins were set."),
        {"pins": len(pins), "held_by_pin": len(forced), "broken": len(broken)},
        "A pin is a hard constraint: it should always hold.")

    summary = {status: sum(1 for row in checks if row["status"] == status) for status in ("pass", "warning", "error")}
    overall = "error" if summary["error"] else ("warning" if summary["warning"] else "pass")
    return {"schema_version": SCHEMA_VERSION, "status": overall, "summary": summary, "checks": checks,
            "basis": "scenario_guardrails",
            "limits": "The food ledger checks numerical conservation. Other design ranges flag extreme simulated outcomes; they are not calibrated historical rates or proof of realism."}
