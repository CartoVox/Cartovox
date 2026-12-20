"""Positive, area-conservative column-moisture transport operators.

No global mass correction is applied. Units are proxy column concentration;
area times concentration is the extensive quantity transferred between cells.
"""
import numpy as np

from . import transport_kernel
from .sphere import zonal_spread


def _apart(out, field):
    """``out``, never ``field`` itself: every mixing step below writes a new
    plane, so the input needs no copy unless no step ran at all."""
    return out.copy() if out is field else out


def zonal_variance(grid, strength, offsets=(1,), weight=None):
    """Per row, the east-west spread (cells squared) ``exchange_mix`` of
    ``strength`` over ``offsets`` falls short of its north-south spread in km.

    An offset's links move s/4 of a cell to each side ``o`` cells away: s*o**2/2
    cells squared east-west, and north-south as the links' areas allow (less
    beside a pole); a row's mean link weight times that when the links are
    weighted. A row whose cells are cos(latitude) as wide as they are tall
    needs 1/cos**2 as much east-west to match in km (GR3). None for a grid that does not
    say how its rows stretch (it is taken as isotropic already).
    """
    stretch = getattr(grid, 'zonal_stretch', None)
    if stretch is None:
        return None
    stretch = np.asarray(stretch, dtype=float)
    s = 1 - (1-strength)**(1/len(offsets))
    area = np.asarray(grid.cell_area_km2, dtype=float)[:, 0]
    h = len(area)
    variance = np.zeros(h)
    for offset in offsets:
        o = max(1, int(offset))
        # North-south: the share each row sends o rows up and down, as the
        # links' min(A_i, A_j) give it (a closed edge sends none).
        reach = np.zeros(h)
        if o < h:
            shared = np.minimum(area[:-o], area[o:])
            reach[:-o] += shared/area[:-o]
            reach[o:] += shared/area[o:]
        variance += np.maximum(s*.25*o*o*(reach*stretch - 2.0), 0.0)
    if weight is not None:
        # Summed row by row in memory order, whatever layout the weight came
        # in (a window's crop is gathered by column): the same means either way.
        variance = variance*np.ascontiguousarray(weight, dtype=float).mean(axis=1)
    return variance


def _isotropic(out, field, variance):
    """``out`` spread east-west by ``variance`` (in place when ``out`` is a
    fresh plane, never ``field`` itself)."""
    if variance is None or out.ndim != 2 or variance.shape != out.shape[:1]:
        return out
    return zonal_spread(out, variance, out=None if out is field else out)


def exchange_mix(grid, field, strength, offsets=(1,), isotropic=True):
    """Symmetric pair exchanges on a periodic-longitude, closed-latitude graph.

    Each cardinal link has conductance s*min(A_i,A_j)/4. Thus total
    outgoing fraction is at most s, and the update is a convex combination.
    Wide offsets preserve the existing multiscale equatorial mixing length.

    ``isotropic`` then spreads each row east-west by what the links leave
    short of the north-south reach in km (``zonal_variance``): a positive,
    row-mean-preserving periodic kernel, so the area total is kept. A row's
    cells share one area, so a row's mean is its share of the total.
    """
    if not 0 <= strength <= 1:
        raise ValueError('moisture mixing strength must lie in [0, 1]')
    s = 1 - (1-strength)**(1/len(offsets))
    area = grid.cell_area_km2
    out = np.asarray(field, dtype=float)
    for offset in offsets:
        o = max(1, int(offset))
        if out.ndim == 2 and transport_kernel.exchange_usable(out.size):
            # The same sums in the same order, compiled, with the grid-only
            # terms built once rather than on every call: this runs for every
            # tracer on every moisture step.
            cx, cy, retain = _exchange_terms(grid, s, o)
            mixed = transport_kernel.exchange_offset(out, cx, cy, retain,
                                                     area, o)
            if mixed is not None:
                out = mixed
                continue
        outgoing = np.zeros_like(out)
        incoming = np.zeros_like(out)
        neighbour = np.roll(out, -o, axis=1)
        conductance = s*.25*np.minimum(area, np.roll(area, -o, axis=1))
        outgoing += conductance + np.roll(conductance, o, axis=1)
        incoming += conductance*neighbour + np.roll(conductance*out, o, axis=1)
        if o < grid.h:
            conductance = s*.25*np.minimum(area[:-o], area[o:])
            outgoing[:-o] += conductance
            outgoing[o:] += conductance
            incoming[:-o] += conductance*out[o:]
            incoming[o:] += conductance*out[:-o]
        out = out*(1-outgoing/area) + incoming/area
    if isotropic:
        out = _isotropic(out, field, zonal_variance(grid, strength, offsets))
    return _apart(out, field)


def exchange_many(grid, fields, strength, offsets=(1,), isotropic=True):
    """``exchange_mix`` of each field, the compiled kernel mixing them together.

    Every result is bit for bit its own ``exchange_mix``: the kernel reads the
    grid's conductances once per offset for all the fields instead of once
    per field.
    """
    fields = list(fields)
    if not 0 <= strength <= 1:
        raise ValueError('moisture mixing strength must lie in [0, 1]')
    outs = [np.asarray(field, dtype=float) for field in fields]
    if len(outs) < 2 or outs[0].ndim != 2 or not transport_kernel.exchange_usable(outs[0].size):
        return [exchange_mix(grid, field, strength, offsets, isotropic) for field in fields]
    s = 1 - (1-strength)**(1/len(offsets))
    area = grid.cell_area_km2
    for offset in offsets:
        o = max(1, int(offset))
        cx, cy, retain = _exchange_terms(grid, s, o)
        mixed = transport_kernel.exchange_offset_many(outs, cx, cy, retain, area, o)
        if mixed is None:
            return [exchange_mix(grid, field, strength, offsets, isotropic) for field in fields]
        outs = mixed
    variance = zonal_variance(grid, strength, offsets) if isotropic else None
    return [_apart(_isotropic(out, field, variance), field) for out, field in zip(outs, fields)]


def weighted_exchange(grid, strength, offsets, weight, extra_variance=None):
    """``exchange_mix`` with each link's conductance scaled by its cells' weight.

    A link carries the mean of the weights of the two cells it joins, so the
    exchange stays symmetric and conserves the field; ``weight`` 1 everywhere
    is ``exchange_mix``. A weight is held to what keeps every cell's outgoing
    share within what it holds, so the update stays a convex combination.
    The planes are built once: the returned function mixes any field on this
    grid with them.

    Isotropic as ``exchange_mix`` is, with each row's east-west spread scaled
    by the row's mean weight. ``extra_variance`` (per row, cells squared) is
    spread in the same transform: the east-west share of a mixing applied
    next with ``isotropic=False``, so a step costs one transform a field.
    """
    if not 0 <= strength <= 1:
        raise ValueError('moisture mixing strength must lie in [0, 1]')
    s = 1 - (1-strength)**(1/len(offsets))
    area = np.ascontiguousarray(grid.cell_area_km2, dtype=float)
    weight = np.clip(np.broadcast_to(np.asarray(weight, dtype=float), area.shape),
                     0.0, 1.0/max(s, 1e-12))
    terms = []
    for offset in offsets:
        o = max(1, int(offset))
        outgoing = np.zeros_like(area)
        cx = (s*.25*np.minimum(area, np.roll(area, -o, axis=1))
              * .5*(weight + np.roll(weight, -o, axis=1)))
        outgoing += cx + np.roll(cx, o, axis=1)
        cy = None
        if o < grid.h:
            cy = np.ascontiguousarray(s*.25*np.minimum(area[:-o], area[o:])
                                      * .5*(weight[:-o] + weight[o:]))
            outgoing[:-o] += cy
            outgoing[o:] += cy
        retain = 1-outgoing/area
        if retain.min() < 0:
            raise ValueError('weighted moisture mixing would move more than a cell holds')
        terms.append((o, np.ascontiguousarray(cx), cy,
                      np.ascontiguousarray(retain)))
    variance = zonal_variance(grid, strength, offsets, weight)
    if extra_variance is not None:
        variance = (np.asarray(extra_variance, dtype=float) if variance is None
                    else variance + extra_variance)

    def mix_one(field):
        out = np.asarray(field, dtype=float)
        for o, cx, cy, retain in terms:
            if out.ndim == 2 and transport_kernel.exchange_usable(out.size):
                mixed = transport_kernel.exchange_offset(out, cx, cy, retain,
                                                         area, o)
                if mixed is not None:
                    out = mixed
                    continue
            incoming = 0 + (cx*np.roll(out, -o, axis=1)
                            + np.roll(cx*out, o, axis=1))
            if cy is not None:
                incoming[:-o] += cy*out[o:]
                incoming[o:] += cy*out[:-o]
            out = out*retain + incoming/area
        return _apart(_isotropic(out, field, variance), field)

    def mix_many(fields):
        """``mix`` of each field; the kernel mixes them in one pass per offset."""
        fields = list(fields)
        outs = [np.asarray(field, dtype=float) for field in fields]
        if len(outs) > 1 and outs[0].ndim == 2 and transport_kernel.exchange_usable(outs[0].size):
            for o, cx, cy, retain in terms:
                mixed = transport_kernel.exchange_offset_many(outs, cx, cy,
                                                              retain, area, o)
                if mixed is None:
                    return [mix_one(field) for field in fields]
                outs = mixed
            return [_apart(_isotropic(out, field, variance), field)
                    for out, field in zip(outs, fields)]
        return [mix_one(field) for field in fields]

    # Both entry points call the scalar implementation. A back-reference
    # from .many to its owner would keep the arrays alive until cyclic GC.
    def mix(field):
        return mix_one(field)

    mix.many = mix_many
    mix.mixing = (terms, variance)
    return mix


def _exchange_terms(grid, s, o):
    """The grid-only planes of one ``exchange_mix`` offset, built once.

    Exactly the conductances and retained share the NumPy form computes on
    every call: ``cx`` links (j, i) to (j, i+o), ``cy`` row j to row j+o
    (``None`` when the offset spans the grid), ``retain`` is 1 - outgoing/A.
    """
    cache = getattr(grid, '_exchange_terms_cache', None)
    if cache is None:
        cache = {}
        grid._exchange_terms_cache = cache
    key = (float(s), int(o))
    terms = cache.get(key)
    if terms is None:
        area = np.ascontiguousarray(grid.cell_area_km2, dtype=float)
        outgoing = np.zeros_like(area)
        cx = s*.25*np.minimum(area, np.roll(area, -o, axis=1))
        outgoing += cx + np.roll(cx, o, axis=1)
        cy = None
        if o < grid.h:
            cy = np.ascontiguousarray(s*.25*np.minimum(area[:-o], area[o:]))
            outgoing[:-o] += cy
            outgoing[o:] += cy
        terms = (np.ascontiguousarray(cx), cy,
                 np.ascontiguousarray(1-outgoing/area))
        cache[key] = terms
    return terms


def eddy_offsets(grid, length_km):
    k = max(1, int(round(length_km/(np.pi*grid.radius_km/grid.h))))
    return (k, max(1, k//2), max(1, k//4), max(1, k//8))


def _reduced_geometry(grid):
    """Group only cells with zonal/meridional aspect ratio below 1/2.

    This geometric accuracy policy retains native low-latitude detail. Polar
    groups approach one meridional-cell width; every native face is mapped by
    both endpoints, including overlap edges between different group counts.
    """
    cached = getattr(grid, '_moisture_reduced_geometry', None)
    if cached is not None:
        return cached
    h, w = grid.h, grid.w
    ratio = grid.dlon_km[:, 0]/grid.dlat_km
    count = np.where(ratio >= .5, w,
                     np.maximum(1, np.floor(w*ratio).astype(int)))
    starts = np.r_[0, np.cumsum(count)]
    cells = np.arange(w)[None, :]*count[:, None]//w + starts[:-1, None]
    area = np.bincount(cells.ravel(), weights=grid.cell_area_km2.ravel(),
                       minlength=starts[-1])
    east_to = np.roll(cells, -1, axis=1)
    east_mask = cells != east_to
    src = np.r_[cells[east_mask], cells[:-1].ravel()]
    dst = np.r_[east_to[east_mask], cells[1:].ravel()]
    # Encode each directed pair in one integer. Sorting these keys keeps
    # the same lexicographic order without NumPy's structured record sort.
    pairs, inverse = np.unique(src.astype(np.int64)*len(area) + dst, return_inverse=True)
    src, dst = np.divmod(pairs, len(area))
    membership = np.bincount(cells.ravel(), minlength=len(area))
    diagnostics = {
        'native_cell_count': h*w,
        'transport_cell_count': len(area),
        'maximum_group_members': int(membership.max()),
        'grouped_area_fraction': float(area[membership > 1].sum()/area.sum()),
        'minimum_native_zonal_to_meridional_aspect': float(ratio.min()),
        'grouping_aspect_threshold': .5,
    }
    cached = (cells, area, src, dst, inverse, east_mask,
              diagnostics)
    grid._moisture_reduced_geometry = cached
    return cached


def _project_face_flow(grid, u, v, dt):
    """Fixed-column Hodge projection, km² of carrier area per full timestep.

    Latitude-only metric coefficients allow longitude FFT plus batched Thomas
    solves. The null zonal mode fixes the north-row potential as a gauge.
    A streamfunction curl reconstruction gives balanced local faces without
    amplifying the potential solve's residual by tiny polar cell areas.
    """
    h, w = grid.h, grid.w
    u, v = np.asarray(u, dtype=float), np.asarray(v, dtype=float)
    fx = .5*(u+np.roll(u, -1, axis=1))*dt/1000*grid.dlat_km
    face_width = (2*np.pi*grid.radius_km/w
                  * np.cos(np.deg2rad(90-np.arange(1, h)*180/h)))
    fy = -.5*(v[:-1]+v[1:])*dt/1000*face_width[:, None]
    cx = grid.dlat_km/grid.dlon_km[:, 0]
    cy = face_width/grid.dlat_km
    rhs = fx-np.roll(fx, 1, axis=1)
    rhs[:-1] += fy
    rhs[1:] -= fy
    spectrum = np.fft.rfft(rhs, axis=1)
    eig = 2-2*np.cos(2*np.pi*np.arange(w//2+1)/w)
    diag = (cx[:, None]*eig[None, :]
            + np.pad(cy, (0, 1))[:, None] + np.pad(cy, (1, 0))[:, None])
    upper, lower = -np.pad(cy, (0, 1)), -np.pad(cy, (1, 0))
    diag[0, 0], spectrum[0, 0] = 1, 0
    modified_upper = np.zeros_like(diag)
    solution = np.empty_like(spectrum)
    modified_upper[0] = upper[0]/diag[0]
    modified_upper[0, 0] = 0
    solution[0] = spectrum[0]/diag[0]
    for i in range(1, h):
        den = diag[i]-lower[i]*modified_upper[i-1]
        modified_upper[i] = upper[i]/den
        solution[i] = (spectrum[i]-lower[i]*solution[i-1])/den
    for i in range(h-2, -1, -1):
        solution[i] -= modified_upper[i]*solution[i+1]
    phi = np.fft.irfft(solution, n=w, axis=1)
    projected_x = fx-cx[:, None]*(phi-np.roll(phi, -1, axis=1))
    projected_y = fy-cy[:, None]*(phi[:-1]-phi[1:])
    # Closed latitude requires zero zonal-mean meridional flow. The correction
    # is to geometry-only face flux, never to humidity or a source tracer.
    projected_y -= projected_y.mean(axis=1, keepdims=True)
    psi = -np.cumsum(projected_y, axis=1)
    projected_y = np.roll(psi, 1, axis=1)-psi
    zonal_mean = projected_x.mean(axis=1, keepdims=True)
    projected_x = np.zeros_like(fx)
    projected_x[:-1] += psi
    projected_x[1:] -= psi
    projected_x += zonal_mean
    div = projected_x-np.roll(projected_x, 1, axis=1)
    div[:-1] += projected_y
    div[1:] -= projected_y
    out = np.maximum(projected_x, 0)+np.maximum(-np.roll(projected_x, 1, axis=1), 0)
    out[:-1] += np.maximum(projected_y, 0)
    out[1:] += np.maximum(-projected_y, 0)
    raw_norm = np.sum(fx*fx)+np.sum(fy*fy)
    removed_norm = np.sum((projected_x-fx)**2)+np.sum((projected_y-fy)**2)
    diagnostics = {
        'face_flow_removed_rms_relative': float(np.sqrt(removed_norm/max(raw_norm, 1e-30))),
        'maximum_native_carrier_divergence_fraction': float(np.max(np.abs(div)/grid.cell_area_km2)),
        'maximum_native_outgoing_courant': float(np.max(out/grid.cell_area_km2)),
    }
    return projected_x, projected_y, diagnostics


def _kernel_gather(grid, cells, carriers):
    """The grid-to-carrier layout the kernel's gather reads, built once per grid."""
    cached = getattr(grid, '_moisture_kernel_gather', None)
    if cached is None:
        cached = (transport_kernel.gather_layout(cells, carriers),
                  np.ascontiguousarray(grid.cell_area_km2, dtype=np.float64))
        grid._moisture_kernel_gather = cached
    return cached


def projected_sampler(grid, u, v, dt, pace=None, whole=True):
    """Positive fixed-column transport; one scatter per directed donor edge.

    The full uncapped CFL timestep and reduced-grid geometry are unchanged.
    Signed faces are oriented once, avoiding two mostly-zero scatters.

    ``pace``, if given, is called with a 0..1 fraction after each substep. The
    climate stage is one long solve with nothing to report in between, so this
    is how a build says it is still working instead of looking hung.

    ``whole=False`` is for a solve on part of the planet, which keeps only the
    edges feeding its own cells (world/climate_window.py) and lays them out
    for the kernel itself, so the planet's layout is not built.
    """
    if dt < 0:
        raise ValueError("moisture timestep must be nonnegative")
    cells, area, src, dst, inverse, mask, geometry = _reduced_geometry(grid)
    # Each intermediate is let go as soon as the next is made: four seasons
    # build their six flows side by side, and at Full one flow's
    # intermediates were some 170 MB at once against the 30 MB it keeps.
    fx, fy, diagnostics = _project_face_flow(grid, u, v, dt)
    flow = np.bincount(inverse, weights=np.r_[fx[mask], fy.ravel()],
                       minlength=len(src)).astype(float, copy=False)
    del fx, fy
    nonzero = flow != 0
    flow, src, dst = flow[nonzero], src[nonzero], dst[nonzero]
    del nonzero
    forward = flow >= 0
    donor = np.where(forward, src, dst)
    receiver = np.where(forward, dst, src)
    del forward, src, dst
    volume = np.abs(flow)
    del flow
    outgoing = np.bincount(donor, weights=volume, minlength=len(area))
    incoming = np.bincount(receiver, weights=volume, minlength=len(area))
    divergence = float(np.max(np.abs(incoming-outgoing)/area))
    del incoming
    courant = float(np.max(outgoing/area))
    substeps = max(1, int(np.ceil(courant)))
    volume /= substeps
    keep = 1-outgoing/(substeps*area)
    del outgoing
    diagnostics.update(geometry)
    diagnostics.update({
        'maximum_transport_outgoing_courant': courant,
        'cfl_substeps': substeps,
        'cached_flow_bytes': volume.nbytes+keep.nbytes+donor.nbytes+receiver.nbytes,
        'maximum_transport_carrier_divergence_fraction': divergence,
        'positive_oriented_edge_count': len(volume),
    })

    # The compiled kernel needs the carrier's incoming edges in one contiguous
    # run per cell; it is built here, once per projected flow, rather than on
    # every one of the substeps (world/transport_kernel.py). Without the
    # library the reference loop below runs unchanged.
    grouped = None
    starts = None
    if whole and transport_kernel.usable(len(area)):
        reach = transport_kernel.edge_reach(receiver, donor)
        starts, donor_grouped, volume_grouped = transport_kernel.receiver_groups(
            receiver, donor, volume, len(area))
        grouped = (starts, donor_grouped, volume_grouped, reach,
                   _kernel_gather(grid, cells, len(area)))
        # The grouped edges are the flow from here on. ``np.bincount`` sums
        # each cell's bin in the order its edges come, and the grouping is a
        # stable sort by receiver, so the reference loop and a window's crop
        # give the same numbers from them; the edges in their first order
        # were a second copy held as long as the flow (six flows a season,
        # some 40 MB each at Full). The receivers are worked out from
        # ``starts`` only if the reference loop is needed.
        donor, volume, receiver = donor_grouped, volume_grouped, None

    def gather(field):
        return np.bincount(cells.ravel(),
                           weights=(np.asarray(field, dtype=float)*grid.cell_area_km2).ravel(),
                           minlength=len(area))/area

    def apply_one(field):
        if not np.any(field):
            return np.zeros_like(field, dtype=float)
        if grouped is not None:
            # The kernel gathers onto the carrier, steps and puts the result
            # back on the grid, reproducing this function exactly; the
            # fallback below is kept for every machine it was not built for.
            advanced = transport_kernel.run_substeps_many(
                grouped[1], grouped[2], keep, area, grouped[0], [field],
                substeps, pace=pace, reach=grouped[3], grid=grouped[4])
            if advanced is not None:
                return advanced[0]
        q = gather(field)
        edges_to = receiver if receiver is not None else transport_kernel.receivers(starts)
        for step in range(substeps):
            mass = np.bincount(edges_to, weights=volume*q[donor], minlength=len(area))
            q = keep*q+mass/area
            if pace is not None:
                pace((step+1)/substeps)
        return q[cells]

    def apply_many(fields):
        """``apply`` to each field; tracers go through the kernel together.

        Every field's result is bit for bit its own ``apply``: the kernel
        carries the set with one read of each edge, and the substeps report
        once for the set rather than once per field.
        """
        fields = list(fields)
        live = [index for index, field in enumerate(fields) if np.any(field)]
        if grouped is not None and len(live) > 1:
            advanced = transport_kernel.run_substeps_many(
                grouped[1], grouped[2], keep, area, grouped[0],
                [fields[index] for index in live], substeps, pace=pace,
                reach=grouped[3], grid=grouped[4])
            if advanced is not None:
                out = [np.zeros_like(field, dtype=float) for field in fields]
                for index, moved in zip(live, advanced):
                    out[index] = moved
                return out
        return [apply_one(field) for field in fields]
    # Both entry points call the scalar implementation. A back-reference
    # from .many to its owner would keep the arrays alive until cyclic GC.
    def apply(field):
        return apply_one(field)

    apply.diagnostics = diagnostics
    apply.many = apply_many
    # The oriented carrier graph itself, for a solve on part of the planet
    # (world/climate_window.py), which keeps the edges that feed its cells.
    apply.flow = {'cells': cells, 'area': area, 'donor': donor,
                  'receiver': receiver, 'starts': starts, 'volume': volume, 'keep': keep,
                  'substeps': substeps, 'pace': pace,
                  'reach': reach if grouped is not None else None}
    return apply
