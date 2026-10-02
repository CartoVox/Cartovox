"""Is this history plausible? Measured checks in the style of ``world/health.py``.

A history that produces a continent-spanning empire in year 40 is worse than
no history. Each check below measures one thing a Living History run did and
compares it with a band read from Earth's own pre-modern record. The bands
are deliberately wide -- a fantasy world may be more turbulent than medieval
Europe -- but outside them a run reads as a generator rather than as history,
and the author should know before they write against it.

Reference rates the bands come from (orders of magnitude, not targets):

* **Growth of the largest state.** Even the fastest pre-modern conquests
  (the Mongols, the early Caliphate, Alexander) took decades to double a
  state that was already large; a realm that more than doubles its share of
  the world in fifty years is the year-40 empire the spec warns about.
* **Turnover.** Of Europe's independent polities between 1000 and 1500, very
  roughly a tenth to a third disappeared in any given century (annexed,
  united or broken up); a few percent is a quiet century, half is a
  catastrophe.
* **Border churn.** In a typical pre-modern century a tenth to a quarter of
  a region's land changed rulers at least once.
* **Population.** Pre-modern growth averaged about 0.05-0.2% a year, with
  crashes (the Black Death took a third of Europe) and recoveries.
* **Famine.** Regional famines struck most agrarian states once or several
  times a century.
* **Plague.** Great pandemics came a few times a millennium, regional
  epidemics more often: from one in several centuries to about three a century.
* **War.** A pre-modern state fought a border-changing war about once or a
  few times a century.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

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

    start_share = float(share[0]) if share.size else 0.0
    early = float(share[: min(50, share.size)].max()) if share.size else 0.0
    ratio = early / max(start_share, 1e-9)
    add("history.early_empire", _band(ratio, 0.0, 1.6, 0.0, 2.2),
        "No realm balloons in the first fifty years",
        f"The largest realm held {start_share:.1%} of the land at the start and at most {early:.1%} in the first "
        f"fifty years ({ratio:.2f}×).",
        {"start_share": round(start_share, 4), "first_fifty_max_share": round(early, 4), "ratio": round(ratio, 3)},
        "Pass at 1.6× or less; a warning to 2.2×. Even the fastest pre-modern conquests took decades to double a large state.")

    peak = float(share.max()) if share.size else 0.0
    peak_ratio = peak / max(start_share, 1e-9)
    add("history.largest_realm", _band(peak_ratio, 0.0, 2.5, 0.0, 3.5) if peak > 0.15 else "pass",
        "No realm swallows the world",
        f"The largest realm peaked at {peak:.1%} of the world's land ({peak_ratio:.2f}× the largest at the start).",
        {"peak_share": round(peak, 4), "ratio_to_start": round(peak_ratio, 3)},
        "Pass when the peak stays under 15% of the land or within 2.5× the starting largest.")

    ended = [row for row in realms if row.get("ended") is not None and not row.get("too_small")
             and row.get("ended") != row.get("founded")]
    turnover = len(ended) / max(initial_realms, 1) / centuries
    add("history.turnover", _band(turnover, 0.015, 0.4, 0.0, 0.6),
        "Realms rise and fall at an Earth-like pace",
        f"{len(ended)} realm{'s' if len(ended) != 1 else ''} ended over {span} years: "
        f"{turnover:.2f} of the starting count per century.",
        {"ended": len(ended), "initial": initial_realms, "per_century_share": round(turnover, 3)},
        "Pass between 0.015 and 0.4 of the starting realms per century.")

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

    growth = (population[-1] / max(population[0], 1e-9)) ** (1.0 / max(span, 1)) - 1.0
    add("history.population", _band(growth * 100, -0.1, 0.3, -0.3, 0.6),
        "Population grows at a pre-modern pace",
        f"The world's people went from {population[0] / 1e6:.0f} to {population[-1] / 1e6:.0f} million: "
        f"{growth * 100:+.3f}% a year.",
        {"start": round(float(population[0])), "end": round(float(population[-1])),
         "annual_percent": round(growth * 100, 4)},
        "Pass between -0.1% and +0.3% a year on average.")

    def count(kind: str) -> int:
        return sum(1 for row in events if row.get("kind") == kind)
    realm_centuries = float(counts.mean()) * centuries if counts.size else initial_realms * centuries
    famines = count("famine") / max(realm_centuries, 1e-9)
    add("history.famine", _band(famines, 0.2, 6.0, 0.05, 10.0),
        "Famines come as often as they did in agrarian states",
        f"{count('famine')} famines: {famines:.2f} per realm per century.",
        {"famines": count("famine"), "per_realm_century": round(famines, 3)},
        "Pass between 0.2 and 6 per realm per century.")
    plagues = count("plague") / centuries
    add("history.plague", _band(plagues, 0.2, 3.0, 0.0, 5.0),
        "Plagues spread a few times a century",
        f"{count('plague')} plagues in {span} years: {plagues:.2f} per century.",
        {"plagues": count("plague"), "per_century": round(plagues, 3)},
        "Pass between 0.2 and 3 per century: one great plague in four or five centuries is Earth's own record.")
    wars = (count("conquest") + count("annexation")) / max(realm_centuries, 1e-9)
    add("history.war", _band(wars, 0.3, 5.0, 0.1, 8.0),
        "Wars change borders about as often as pre-modern wars did",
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
    return {"schema_version": SCHEMA_VERSION, "status": overall, "summary": summary, "checks": checks}
