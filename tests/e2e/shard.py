"""Split the browser suite across parallel CI jobs.

The browser job could not finish. It ran under a twenty-minute budget and
reached eight per cent of the suite before the runner killed it, which is
almost certainly how the suite came to be a hundred and twenty-nine failures
deep without anyone hearing about it: CI never got far enough to say so.

Eight hundred and fifty-two browser journeys do not fit in one job, so they
run in several. The division is by *test*, not by file, and that is not a
detail: one file holds a hundred and fifty journeys -- eighteen per cent of
the suite, and eighteen minutes on a developer's machine, nearer an hour on
a runner. Divided by file it is indivisible, and it alone would set how long
CI takes however many jobs were added beside it.

The property that matters more than balance is that the division is total
and disjoint: every test runs in exactly one shard. A scheme that quietly
drops tests makes the suite pass by running less of itself, which is the
one failure a test suite must never have. The tests beside this hold that
first and balance second.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, List, Mapping, Sequence

#: Files that must not share a runner with the rest of the suite.
#:
#: The visual gate photographs the Library and asserts it holds exactly one
#: card. Other journeys create worlds of their own and leave them behind, so
#: a screen sharing a runner with them reflows and reports a stylesheet
#: change that is really a test-order change. Its own comments said so long
#: before there were shards; sharding is what makes it possible to honour.
ISOLATED = ("test_visual_baselines.py",)

SHARDS_ENV = "ATLAS_E2E_SHARDS"
INDEX_ENV = "ATLAS_E2E_SHARD"
#: A JSON file of measured seconds per test (see `load_weights`).
WEIGHTS_ENV = "ATLAS_E2E_WEIGHTS"


def _isolated(node_id: str, isolated: Iterable[str]) -> bool:
    name = Path(str(node_id).split("::", 1)[0]).name
    return name in set(isolated)


def partition(node_ids: Sequence[str], shards: int,
              isolated: Iterable[str] = ISOLATED) -> List[List[str]]:
    """Divide test ids into `shards` groups.

    Ordinary tests are dealt round-robin across the shards available to them,
    which splits a large file instead of letting it own a runner. Tests that
    must stand alone take the last shard.

    Deterministic: every job in the matrix computes the whole division from
    the same sorted collection and then keeps its own share, so no two jobs
    can disagree about who runs what.
    """
    if shards < 1:
        raise ValueError("a suite needs at least one shard")
    ordered = sorted(node_ids)
    alone = [node for node in ordered if _isolated(node, isolated)]
    rest = [node for node in ordered if not _isolated(node, isolated)]

    groups: List[List[str]] = [[] for _ in range(shards)]
    # With one shard, or with nothing to isolate, everything shares.
    open_slots = shards - 1 if (alone and shards > 1) else shards
    for position, node in enumerate(rest):
        groups[position % open_slots].append(node)
    if alone:
        groups[open_slots if shards > 1 else 0].extend(alone)
    return groups


def junit_key(node_id: str) -> str:
    """A node id as JUnit (and so `durations.json`) names the same test.

    `tests/e2e/test_x.py::TestY::test_z[desktop]` is recorded as
    `tests.e2e.test_x.TestY::test_z[desktop]`.
    """
    parts = str(node_id).split("::")
    module = parts[0][:-3] if parts[0].endswith(".py") else parts[0]
    classname = ".".join([module.replace("/", ".")] + parts[1:-1])
    return f"{classname}::{parts[-1]}" if len(parts) > 1 else classname


def balanced(node_ids: Sequence[str], shards: int,
             weights: Mapping[str, float],
             groups: Mapping[str, str] | None = None,
             isolated: Iterable[str] = ISOLATED) -> List[List[str]]:
    """Divide test ids into `shards` groups of about equal measured time.

    `weights` is seconds per test from an earlier run (keyed by node id);
    a test it does not know costs the median of those it does. Tests that
    share a `groups` key go to one shard together -- a file whose journeys
    build the same world builds it once there (tests/e2e/prebuilt.py)
    instead of once on every shard. The heaviest unit goes to the lightest
    shard, in turn (longest processing time first).

    The tests that must stand alone go first, onto the last shard, and run
    first there (conftest orders them): nothing has run in that process
    before them, which is all their isolation ever needed, and the shard
    then takes ordinary work rather than idling for most of the run.

    Total, disjoint and deterministic, like `partition`.
    """
    if shards < 1:
        raise ValueError("a suite needs at least one shard")
    groups = groups or {}
    isolated = tuple(isolated)
    ordered = sorted(node_ids)
    known = sorted(float(weights[node]) for node in ordered if node in weights)
    typical = known[len(known) // 2] if known else 1.0

    def cost(node: str) -> float:
        return float(weights.get(node, typical))

    loads = [0.0] * shards
    result: List[List[str]] = [[] for _ in range(shards)]
    alone = [node for node in ordered if _isolated(node, isolated)]
    if alone:
        result[-1].extend(alone)
        loads[-1] += sum(cost(node) for node in alone)
    units: dict[str, List[str]] = {}
    for node in ordered:
        if not _isolated(node, isolated):
            units.setdefault(groups.get(node) or node, []).append(node)
    by_weight = sorted(units.items(),
                       key=lambda unit: (-sum(cost(n) for n in unit[1]), unit[0]))
    for _, members in by_weight:
        lightest = min(range(shards), key=lambda index: (loads[index], index))
        result[lightest].extend(members)
        loads[lightest] += sum(cost(node) for node in members)
    return result


def load_weights(environ=None) -> dict[str, float]:
    """Measured seconds per test, from the file `WEIGHTS_ENV` names.

    The file maps JUnit names (`junit_key`) to seconds; run_local_ci.py
    writes it from the last run's `durations.json`. Missing or unreadable
    means no weights: every test then counts the same.
    """
    import json
    env = os.environ if environ is None else environ
    path = env.get(WEIGHTS_ENV)
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(key): float(value) for key, value in data.items()}


def selection(node_ids: Sequence[str], environ=None,
              groups: Mapping[str, str] | None = None) -> List[str] | None:
    """The ids this job should run, or None when sharding is switched off.

    The division balances measured time (`WEIGHTS_ENV`; without it every
    test counts the same) and keeps `groups` together.
    """
    env = os.environ if environ is None else environ
    try:
        shards = int(env.get(SHARDS_ENV) or 0)
        index = int(env.get(INDEX_ENV) or 0)
    except ValueError as error:
        raise SystemExit(f"{SHARDS_ENV}/{INDEX_ENV} must be whole numbers") from error
    if shards <= 1:
        return None
    if not 1 <= index <= shards:
        raise SystemExit(
            f"{INDEX_ENV}={index} is outside 1..{shards}; a job asked for a "
            "shard that does not exist, so part of the suite would not run")
    # Without measured times every test counts the same. The division is
    # still `balanced`, not `partition`: the visual gate's shard takes
    # ordinary work after its screens instead of idling, which with two
    # shards (a per-merge check) would leave one doing all the journeys.
    measured = load_weights(env)
    weights = {node: measured[junit_key(node)] for node in node_ids
               if junit_key(node) in measured}
    return balanced(node_ids, shards, weights, groups)[index - 1]
