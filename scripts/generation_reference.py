"""Benchmark-only kernels before buffer reuse (98d4f16).

Frozen reference implementations; never imported by the application. Keeping
these here lets a Windows source bundle compare the same solver and budgets
without needing Git or a second checkout.
"""
import numpy as np

def smooth(self, field, passes=1, weight=0.5):
    """Cheap diffusive smoothing that respects sphere topology."""
    out = field.astype(np.float64, copy=True)
    for _ in range(passes):
        nb = self.neighbors8(out)
        # weight cardinal neighbours more than diagonals
        avg = (nb[0] + nb[2] + nb[4] + nb[6]) * 0.175 + (
            nb[1] + nb[3] + nb[5] + nb[7]
        ) * 0.075
        out = out * (1.0 - weight) + avg * weight
    return out

def _eddy_mix(self, field, strength, length_km):
    """
    Transient-eddy transport.

    A steady seasonal-mean wind field has closed circulations, so pure
    advection never carries ocean air deep into a continent -- interiors
    starve and the whole landmass turns to desert. On a real planet most of
    the inland and poleward moisture flux is done by travelling storms,
    which a mean field cannot represent. This is that flux: a wide-stencil
    mixing step with an atmospheric eddy diffusivity of order 2e6 m^2/s.
    """
    g = self.g
    cell_km = np.pi * g.radius_km / g.h
    k = max(1, int(round(length_km / cell_km)))

    # Applied at a single offset k, this stencil is a comb filter: its gain
    # is cos(k*w), which is exactly 1 for every wavelength that divides k.
    # Those survive untouched while everything else is smoothed away, and
    # the result is hard latitudinal striping across the whole planet at a
    # fixed wavelength. Cascading several offsets gives each scale a
    # different comb, so no wavelength escapes all of them.
    out = field
    offs = [o for o in (k, max(1, k // 2), max(1, k // 4), max(1, k // 8))]
    s = 1.0 - (1.0 - strength) ** (1.0 / len(offs))
    for o in offs:
        wide = (
            g.roll_x(out, o) + g.roll_x(out, -o)
            + g.roll_y(out, o) + g.roll_y(out, -o)
        ) * 0.25
        out = out * (1.0 - s) + wide * s
    return out

def _advection_sampler(self, u, v, dt):
    """Prepare interpolation for fields sharing this flow and time step.

    Wrap longitude and clamp latitude exactly as the transport did before.
    Keep the two weight multiplications separate: precombining them changes
    rounding and can propagate through later simulation stages.
    """
    g = self.g
    h, w = g.h, g.w
    # Convert m/s * s into cell offsets
    dx = u * dt / (g.dlon_km * 1000.0)
    dy = -v * dt / (g.dlat_km * 1000.0)          # north is decreasing row
    dx = np.clip(dx, -w * 0.25, w * 0.25)
    dy = np.clip(dy, -h * 0.25, h * 0.25)

    # The cell-index planes never change for a grid; building them on
    # every one of a few thousand calls was a measurable share of the
    # climate stage. Flat gathers read the same cells as 2-D indexing.
    cache = getattr(self, "_trace_grid", None)
    if cache is None or cache[0] != (h, w):
        jj, ii = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
        cache = ((h, w), jj.astype(np.float64), ii.astype(np.float64))
        self._trace_grid = cache
    _shape, jj, ii = cache
    src_x = ii - dx
    src_y = np.clip(jj - dy, 0.0, h - 1.0)

    x0 = np.floor(src_x).astype(np.int64)
    y0 = np.floor(src_y).astype(np.int64)
    fx = src_x - x0
    fy = src_y - y0
    x0 %= w
    x1 = (x0 + 1) % w
    y0 = np.clip(y0, 0, h - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)

    row0 = y0 * w
    row1 = y1 * w
    i00, i01 = row0 + x0, row0 + x1
    i10, i11 = row1 + x0, row1 + x1
    gx = 1 - fx
    gy = 1 - fy

    def sample(field):
        flat = np.ascontiguousarray(field).reshape(-1)
        return (
            flat[i00] * gx * gy
            + flat[i01] * fx * gy
            + flat[i10] * gx * fy
            + flat[i11] * fx * fy
        )

    return sample

def _box(a, k):
    """
    Two passes of a separable box filter, radius `k` cells.

    Written to hold as few full-size temporaries as it can: on a supersampled
    continent plate one array is a couple of hundred megabytes, and the naive
    pad/cumsum/vstack form kept four of them alive at once for every blur in
    the renderer.
    """
    out = np.asarray(a, np.float32)
    win = 2 * k + 1
    for _ in range(2):
        for axis in (0, 1):
            n = out.shape[axis]
            # One scratch buffer with the leading zero row/column built in, so
            # the running sum needs neither a pad nor a stack.
            shape = ((n + 2 * k + 1, out.shape[1]) if axis == 0
                     else (out.shape[0], n + 2 * k + 1))
            c = np.empty(shape, np.float32)
            if axis == 0:
                c[0] = 0.0
                c[1:k + 1] = out[0]
                c[k + 1:k + 1 + n] = out
                c[k + 1 + n:] = out[-1]
            else:
                c[:, 0] = 0.0
                c[:, 1:k + 1] = out[:, :1]
                c[:, k + 1:k + 1 + n] = out
                c[:, k + 1 + n:] = out[:, -1:]
            np.cumsum(c, axis=axis, out=c)
            if axis == 0:
                out = c[win:] - c[:-win]
            else:
                out = c[:, win:] - c[:, :-win]
            out /= win
            del c
    return out

def install():
    from world.sphere import Grid
    from world.climate import Climate
    import world.atlas as atlas
    Grid.smooth = smooth
    Climate._eddy_mix = _eddy_mix
    Climate._advection_sampler = _advection_sampler
    atlas._box = _box
