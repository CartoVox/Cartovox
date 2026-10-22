"""Bounded, explicit candidate seed sources; absent plans preserve automatic search."""
import math
import re
from collections.abc import Mapping

MAX_SEED = 2_147_483_647


def integer(value, label, minimum=0):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not minimum <= value <= MAX_SEED or not math.isfinite(value) or int(value) != value):
        raise ValueError(f"{label} must be a whole number from {minimum} to {MAX_SEED:,}.")
    return int(value)


def normalise(raw):
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("Seed source must be an object.")
    mode = raw.get("mode", "auto")
    if mode == "auto":
        return None
    if mode == "stream":
        return {"mode": mode, "seed": integer(raw.get("seed"), "Search sequence seed")}
    if mode == "sequential":
        return {"mode": mode, "start": integer(raw.get("start"), "Starting world seed"),
                "step": integer(raw.get("step", 1), "Seed step", 1)}
    if mode != "list":
        raise ValueError("Choose automatic, fixed sequence, sequential seeds or a seed list.")
    values = raw.get("seeds")
    if isinstance(values, str):
        if len(values) > 8192:
            raise ValueError("Use at most 512 seed entries.")
        words = [word for word in re.split(r"[,;\s]+", values.strip()) if word]
        if not words or any(not re.fullmatch(r"[0-9]+", word) for word in words):
            raise ValueError("Separate whole-number world seeds with spaces, commas, semicolons or new lines.")
        values = [int(word) for word in words]
    if not isinstance(values, list) or not 1 <= len(values) <= 512:
        raise ValueError("Enter from 1 to 512 world seeds.")
    seeds = list(dict.fromkeys(integer(value, "World seed") for value in values))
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
        raise ValueError("This seed sequence ends beyond 2,147,483,647. Reduce the start, step or search depth.")
    return plan, count, budget


def explicit_seeds(plan, budget):
    if not plan or plan["mode"] == "stream":
        return None
    if plan["mode"] == "list":
        return list(plan["seeds"])
    return [plan["start"] + index * plan["step"] for index in range(budget)]
