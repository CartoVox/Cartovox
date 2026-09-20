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
from typing import Iterable, List, Sequence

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


def selection(node_ids: Sequence[str], environ=None) -> List[str] | None:
    """The ids this job should run, or None when sharding is switched off."""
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
    return partition(node_ids, shards)[index - 1]
