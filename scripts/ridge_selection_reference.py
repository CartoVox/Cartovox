"""Original ridge placement for exact before/after checks and serial timing.

This changes only the style's spacing search. Simulation, publication reuse,
candidate ordering and the last-300 acceptance window remain identical.
"""
import numpy as np


def ridge_marks(sheet, threshold_m=1500.0, spacing_px=13.0, cap=2600):
    from world.styles import _blur
    mask = sheet.mask & (sheet.elev > threshold_m)
    if not mask.any():
        return np.zeros((0, 3))
    broad = _blur(sheet.elev, max(4.0, spacing_px * 3.0))
    ridgeness = (sheet.elev - broad) * mask
    threshold = float(np.percentile(ridgeness[mask], 62))
    candidates = mask & (ridgeness > threshold)
    ys, xs = np.nonzero(candidates)
    if not len(ys):
        return np.zeros((0, 3))
    order = np.argsort(-ridgeness[ys, xs])
    ys, xs = ys[order], xs[order]
    step = max(1, len(ys) // 60000)
    taken_y, taken_x, out = [], [], []
    squared = spacing_px * spacing_px
    for y, x in zip(ys[::step], xs[::step]):
        ok = True
        for ty, tx in zip(taken_y[-300:], taken_x[-300:]):
            if (y - ty) ** 2 + (x - tx) ** 2 < squared:
                ok = False
                break
        if ok:
            taken_y.append(y)
            taken_x.append(x)
            out.append((y, x, float(np.clip((sheet.elev[y, x] - threshold_m)
                                          / 2600.0, 0.15, 1.0))))
            if len(out) >= cap:
                break
    return np.array(out)


def install():
    from world.styles import _Sheet
    _Sheet.ridge_marks = ridge_marks
