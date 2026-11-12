"""Bounded, explicit candidate seed sources; absent plans preserve automatic search."""
import math
import re
from collections.abc import Mapping

from .ui_text import Figure, Text

MAX_SEED = 2_147_483_647


def integer(value, label, minimum=0):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not minimum <= value <= MAX_SEED or not math.isfinite(value) or int(value) != value):
        raise ValueError(Text("{label} must be a whole number from {minimum} to {maximum}.",
                              label=label, minimum=minimum, maximum=Figure(MAX_SEED, ",")))
    return int(value)


def normalise(raw):
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError(Text("Seed source must be an object."))
    mode = raw.get("mode", "auto")
    if mode == "auto":
        return None
    if mode == "stream":
        return {"mode": mode, "seed": integer(raw.get("seed"), Text("Search sequence seed"))}
    if mode == "sequential":
        return {"mode": mode, "start": integer(raw.get("start"), Text("Starting world seed")),
                "step": integer(raw.get("step", 1), Text("Seed step"), 1)}
    if mode != "list":
        raise ValueError(Text("Choose automatic, fixed sequence, sequential seeds or a seed list."))
    values = raw.get("seeds")
    if isinstance(values, str):
        if len(values) > 8192:
            raise ValueError(Text("Use at most 512 seed entries."))
        words = [word for word in re.split(r"[,;\s]+", values.strip()) if word]
        if not words or any(not re.fullmatch(r"[0-9]+", word) for word in words):
            raise ValueError(Text("Separate whole-number world seeds with spaces, commas, semicolons or new lines."))
        values = [int(word) for word in words]
    if not isinstance(values, list) or not 1 <= len(values) <= 512:
        raise ValueError(Text("Enter from 1 to 512 world seeds."))
    seeds = list(dict.fromkeys(integer(value, Text("World seed")) for value in values))
    return {"mode": "list", "seeds": seeds}


def prepare(raw, count, budget):
    """The plan, shortlist size and seeds to try, read once by the route."""
    count = max(1, min(int(count), 24))
    budget = max(count, min(int(budget), 512))
    plan = normalise(raw)
    if plan and plan["mode"] == "list":
        budget = len(plan["seeds"])
        count = min(count, budget)
    if plan and plan["mode"] == "sequential" and plan["start"] + (budget - 1) * plan["step"] > MAX_SEED:
        raise ValueError(Text("This seed sequence ends beyond 2,147,483,647. Reduce the start, step or search depth."))
    return plan, count, budget


def explicit_seeds(plan, budget):
    if not plan or plan["mode"] == "stream":
        return None
    if plan["mode"] == "list":
        return list(plan["seeds"])
    return [plan["start"] + index * plan["step"] for index in range(budget)]
