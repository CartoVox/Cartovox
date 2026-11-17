"""Request-owned readings of repeated extensive flow on a changing forest.

Geometry, lake budgets and outlet choices are always solved by their owners.
Only accumulation is reused, after comparing every source and routing edge.
"""
import numpy as np

from .progress import checkpoint
from .read_cache import ReadCache
from .surface_flow import _accumulate_forest, forest_accumulate, forest_layers


class ForestReadings:
    """Keep one bounded, detached forest; reconstruct changed downstream cells.

    Recompute totals from sources and incoming tributaries, never by subtracting
    old flow. Both old and new downstream closures matter when a river moves.
    The current forest's layer and donor order preserves full-solve summation.
    Instances belong to one local rebuild and are not shared across requests.
    """

    def __init__(self, max_bytes):
        self.cache = ReadCache(max_bytes, max_entries=1)

    def clear(self):
        self.cache.clear()

    def accumulate(self, down, sources, *, stop=None, branches=None):
        down = np.asarray(down, dtype=np.int64).ravel()
        values = np.asarray(sources, dtype=float)
        # Avoid retaining or copying a world which cannot fit even before the
        # layer arrays and Python overhead. The ordinary path owns validation.
        if not down.size or 2 * values.nbytes + 25 * down.size > self.cache.max_bytes:
            self.clear()
            return forest_accumulate(down, sources, stop=stop, branches=branches)
        source = values.reshape(-1, down.size)
        second = np.full(down.size, -1, dtype=np.int64)
        share = np.zeros(down.size)
        if branches is not None and len(branches[0]):
            cells = np.asarray(branches[0], dtype=np.int64)
            second[cells], share[cells] = branches[1], branches[2]
        stopped = (np.zeros(down.size, dtype=bool) if stop is None
                   else np.asarray(stop, dtype=bool).ravel())
        if (not np.isfinite(source).all() or not np.isfinite(share).all()
                or (down >= down.size).any() or (second >= down.size).any()):
            self.clear()
            return forest_accumulate(down, sources, stop=stop, branches=branches)

        previous = self.cache.peek("forest")
        compatible = (previous is not None and previous[0].shape == down.shape
                      and previous[4].shape == source.shape)
        same_graph = (compatible and np.array_equal(down, previous[0])
                      and np.array_equal(second, previous[1]))
        layers = previous[6] if same_graph else forest_layers(down, branches)
        affected = None
        if compatible:
            old_down, old_second, old_share, old_stop, old_source, old_result, _ = previous
            # Compare float bits too: signed zero is not an input change we
            # should silently discard. Nonfinite inputs take the full path.
            changed = ((down != old_down) | (second != old_second)
                       | (share.view(np.uint64) != old_share.view(np.uint64))
                       | (stopped != old_stop)
                       | np.any(source.view(np.uint64) != old_source.view(np.uint64), axis=0))
            affected = changed.copy()
            frontier = np.flatnonzero(changed)
            affected_count = frontier.size
            while frontier.size:
                checkpoint()
                targets = np.concatenate((down[frontier], second[frontier],
                                          old_down[frontier], old_second[frontier]))
                targets = np.unique(targets[targets >= 0])
                frontier = targets[~affected[targets]]
                affected[frontier] = True
                affected_count += frontier.size
                if affected_count > down.size * 0.6:
                    affected = None
                    break
            if affected is not None and not affected.any():
                return old_result.copy().reshape(values.shape)

        if affected is None:
            result = source.copy()
        else:
            result = old_result.copy()
            result[:, affected] = source[:, affected]
        _accumulate_forest(result, down, second, share,
                           (down >= 0) & ~stopped, layers, within=affected)
        if np.isfinite(result).all():
            self.cache.put("forest", (down, second, share, stopped, source, result, layers))
        else:
            self.clear()
        return result.reshape(values.shape)
